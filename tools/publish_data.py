#!/usr/bin/env python3
"""Copy NSIDC's NetCDFs to this mirror's bucket, byte for byte.

NSIDC's server answers range requests but sends no CORS headers, so a browser
cannot read it. Every NetCDF in the scan state (work/files.parquet) and the
two ancillary grid files are therefore copied to

    <write_prefix>/<pole>/netcdf/{daily/<year>,monthly}/<name>
    <write_prefix>/ancillary/<name>

(common.hosted_rel), and the reference stores and items point at the copies.

A file is copied when the bucket has no object at its key, or the object's
size or ETag differs from the state's size and NSIDC MD5. Each copy is
downloaded from NSIDC, checked against the size and MD5 the scan recorded
(NSIDC's .mnf manifest; for the ancillary files, tools/meta.py), uploaded in
one PutObject with Content-MD5, and accepted only when the returned ETag is
that MD5. Nothing is deleted: a file NSIDC removes keeps its old copy, which
no reference points at any more.

Run it after tools/sync.py and before tools/publish.py, so no published
reference ever points at a missing object:

    python tools/publish_data.py            # dry run: count what would be copied
    python tools/publish_data.py --confirm  # copy
    python tools/publish_data.py --verify   # list the bucket and compare every object; no copy
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import sys
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import publish  # noqa: E402
from common import FILES, UPSTREAM, hosted_rel  # noqa: E402
from listing import UA  # noqa: E402
from meta import ANCILLARY  # noqa: E402

NETCDF_TYPE = "application/x-netcdf"
# NSIDC's server stopped accepting connections from the VM for hours after
# 12, then 4, parallel downloads at about 25 requests a second (2026-12-25).
# Stay polite: few workers and a cap on the request rate.
WORKERS = 2
RATE = 2.0  # NSIDC downloads started per second, across all workers
ATTEMPTS = 6
MAX_FAILURES = 10

_pace_lock = threading.Lock()
_next_start = [0.0]


def pace(rate: float) -> None:
    """Block until the next request may start, so all workers together stay under rate/s."""
    with _pace_lock:
        now = time.monotonic()
        wait = _next_start[0] - now
        _next_start[0] = max(now, _next_start[0]) + 1.0 / rate
    if wait > 0:
        time.sleep(wait)


def wanted(state: list[dict]) -> list[dict]:
    """One entry per object the catalog points at: url, key suffix, size, md5."""
    out = [{"url": r["url"], "rel": hosted_rel(r["url"]), "size": int(r["size"]), "md5": r["md5"]}
           for r in state]
    for a in ANCILLARY.values():
        url = f"{UPSTREAM}/ancillary/{a['name']}"
        out.append({"url": url, "rel": hosted_rel(url), "size": a["size"], "md5": a["md5"]})
    rels = [w["rel"] for w in out]
    if len(set(rels)) != len(rels):
        raise SystemExit("two upstream files map to one bucket key")
    return out


def todo(want: list[dict], index: dict[str, tuple[int, str]], prefix: str) -> list[dict]:
    """The entries whose object is missing or differs in size or ETag."""
    return [w for w in want if index.get(f"{prefix}/{w['rel']}") != (w["size"], w["md5"])]


def listing(client, bucket: str, prefix: str) -> dict[str, tuple[int, str]]:
    """Size and ETag of every copied object. A failed listing stops the run
    (unlike publish.remote_index, which would re-copy everything)."""
    index = {}
    pages = client.get_paginator("list_objects_v2")
    for sub in ("north/netcdf/", "south/netcdf/", "ancillary/"):
        for page in pages.paginate(Bucket=bucket, Prefix=f"{prefix}/{sub}"):
            for obj in page.get("Contents", []):
                index[obj["Key"]] = (int(obj["Size"]), obj["ETag"].strip('"'))
    return index


def fetch(url: str, rate: float = RATE) -> bytes:
    for i in range(ATTEMPTS):
        pace(rate)
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120) as r:
                return r.read()
        except Exception:
            if i == ATTEMPTS - 1:
                raise
            time.sleep(5 * 2 ** i)
    raise AssertionError


def copy_one(client, bucket: str, key: str, w: dict, rate: float = RATE) -> None:
    body = fetch(w["url"], rate)
    if len(body) != w["size"]:
        raise ValueError(f"{w['url']}: {len(body)} bytes, state says {w['size']}")
    digest = hashlib.md5(body)  # noqa: S324 - NSIDC's checksum and the S3 ETag
    if digest.hexdigest() != w["md5"]:
        raise ValueError(f"{w['url']}: MD5 {digest.hexdigest()}, state says {w['md5']}")
    for i in range(ATTEMPTS):
        try:
            resp = client.put_object(Bucket=bucket, Key=key, Body=body, ContentType=NETCDF_TYPE,
                                     ContentMD5=base64.b64encode(digest.digest()).decode())
            break
        except Exception as e:
            if i == ATTEMPTS - 1 or not publish.is_transient(e):
                raise
            time.sleep(2 ** i)
    etag = resp.get("ETag", "").strip('"')
    if etag != w["md5"]:
        raise ValueError(f"{key}: bucket ETag {etag!r}, expected {w['md5']}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--confirm", action="store_true", help="actually copy")
    ap.add_argument("--verify", action="store_true", help="compare only, exit 1 on any mismatch")
    ap.add_argument("--state", type=Path, default=FILES)
    ap.add_argument("--workers", type=int, default=WORKERS)
    ap.add_argument("--rate", type=float, default=RATE, help="NSIDC downloads per second")
    a = ap.parse_args()
    import pyarrow.parquet as pq
    if not a.state.exists():
        sys.exit(f"missing {a.state}; run tools/sync.py first")
    want = wanted(pq.read_table(a.state).to_pylist())
    config = publish.load_config()
    bucket, prefix = publish.split_s3_uri(config["write_prefix"])
    session = publish.aws_session(config)
    index = listing(publish.s3_client(session, config), bucket, prefix)
    need = todo(want, index, prefix)
    total = sum(w["size"] for w in need)
    print(f"{len(want)} objects wanted, {len(want) - len(need)} present and matching, "
          f"{len(need)} to copy ({total / 1e9:.2f} GB) to s3://{bucket}/{prefix}/", flush=True)
    if a.verify:
        for w in need[:20]:
            print(f"  missing or different: {w['rel']}", file=sys.stderr)
        return 1 if need else 0
    if not a.confirm:
        print("dry run. re-run with --confirm to copy.")
        return 0
    local = threading.local()

    def job(w: dict) -> None:
        if not hasattr(local, "client"):
            local.client = publish.s3_client(session, config)
        copy_one(local.client, bucket, f"{prefix}/{w['rel']}", w, a.rate)

    failed, done, t0 = [], 0, time.time()
    with ThreadPoolExecutor(a.workers) as pool:
        futs = {pool.submit(job, w): w for w in need}
        for f in as_completed(futs):
            try:
                f.result()
                done += 1
            except Exception as e:  # name every failure, keep copying the rest
                failed.append(f"{futs[f]['rel']}: {e}")
                if len(failed) >= MAX_FAILURES:
                    # Most likely NSIDC refusing connections: stop asking.
                    print(f"{len(failed)} failures: stopping; rerun later to copy the rest",
                          file=sys.stderr, flush=True)
                    pool.shutdown(wait=True, cancel_futures=True)
                    break
            if (done + len(failed)) % 250 == 0:
                print(f"  {done + len(failed)}/{len(need)}, {time.time() - t0:.0f} s", flush=True)
    print(f"copied {done} objects in {time.time() - t0:.0f} s, {len(failed)} failed")
    if failed:
        print("FAILED:\n  " + "\n  ".join(failed[:50]), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
