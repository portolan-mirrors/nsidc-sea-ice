#!/usr/bin/env python3
"""Read each new or changed upstream NetCDF once and record what the virtual stores need.

For every row of the listing whose (name, size, mtime) is not already in the
scan state, the file is downloaded to a temporary directory, its MD5 is
compared with NSIDC's .mnf manifest (and its size with the listing), and
kerchunk's HDF5 scanner records, for each root-group variable, the byte
offset and length of its one chunk. The file is then deleted. Nothing is
uploaded here: tools/publish_data.py copies the verified files to the bucket.

State: work/files.parquet, one row per file:
  pole, freq, name, url, size, mtime, md5, time (days since 1970-01-01),
  platform, sensor, date_created, source, software (per-file attributes), chunks (JSON {var: [offset, length] | null}),
  meta (JSON {var: {"zarray": ..., "zattrs": ...}} for the root variables),
  coords (JSON {x: [...], y: [...]}: the grid, checked identical per pole)

A file whose MD5 disagrees with its .mnf stops the run: the reference store
would point at bytes NSIDC did not publish.

Run: python tools/scan.py [--listing work/listing.parquet] [--state work/files.parquet]
     [--workers 8] [--limit N]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tempfile
import time
import urllib.request
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import h5py
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import FILES, LISTING, UPSTREAM  # noqa: E402
from listing import UA  # noqa: E402

# The coordinates and grid-mapping variables are inlined into the stores, not
# referenced; every other root-group dataset is a data variable.
COORDS = ("time", "x", "y", "crs")

# Root attributes that describe one file rather than the record. They go to
# their own columns (or are rebuilt for the store), so `meta` is identical
# across the files of one pole and frequency, which tools/build_refs.py checks.
PER_FILE = ("date_created", "time_coverage_start", "time_coverage_end", "platform", "sensor",
            "source", "software_version_id")

SCHEMA = pa.schema([
    ("pole", pa.string()), ("freq", pa.string()), ("name", pa.string()), ("url", pa.string()),
    ("size", pa.int64()), ("mtime", pa.timestamp("s", tz="UTC")), ("md5", pa.string()),
    ("time", pa.int64()), ("platform", pa.string()), ("sensor", pa.string()),
    ("date_created", pa.string()), ("source", pa.string()), ("software", pa.string()),
    ("chunks", pa.string()), ("meta", pa.string()),
    ("coords", pa.string()),
])


def get(url: str, attempts: int = 6) -> bytes:
    for i in range(attempts):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120) as r:
                return r.read()
        except Exception:
            if i == attempts - 1:
                raise
            time.sleep(2 ** i)
    raise AssertionError


def mnf_url(row: dict) -> str:
    sub = f"daily/{row['date'][:4]}" if row["freq"] == "daily" else "monthly"
    return f"{UPSTREAM}/{row['pole']}/checksums/{sub}/{row['name']}.mnf"


def text(v) -> str:
    if isinstance(v, bytes):
        return v.decode()
    if isinstance(v, np.ndarray):
        return "; ".join(text(x) for x in v.tolist())
    return str(v)


def scan_file(path: Path, row: dict) -> dict:
    """Chunk references and metadata of the root-group variables of one file."""
    from kerchunk.hdf import SingleHdf5ToZarr
    refs = SingleHdf5ToZarr(str(path), inline_threshold=0).translate()["refs"]
    with h5py.File(path, "r") as h:
        data_vars = sorted(k for k, v in h.items() if isinstance(v, h5py.Dataset) and k not in COORDS)
        t = h["time"][:]
        if t.shape != (1,):
            raise ValueError(f"{row['name']}: time has shape {t.shape}")
        coords = {"x": h["x"][:].tolist(), "y": h["y"][:].tolist()}
        attrs = {k: text(h.attrs[k]) for k in PER_FILE if k in h.attrs}
        units = text(h["time"].attrs.get("units", b""))
    if units != "days since 1970-01-01":
        raise ValueError(f"{row['name']}: time units {units!r}")
    chunks, meta = {}, {}
    for var in data_vars:
        zarray = json.loads(refs[f"{var}/.zarray"])
        if zarray["shape"][0] != 1 or zarray["chunks"] != zarray["shape"]:
            raise ValueError(f"{row['name']}: {var} is not one chunk per file: {zarray}")
        ref = refs.get(f"{var}/0.0.0")
        if ref is not None and (not isinstance(ref, list) or len(ref) != 3):
            raise ValueError(f"{row['name']}: {var} chunk is inlined or malformed")
        chunks[var] = None if ref is None else [int(ref[1]), int(ref[2])]
        meta[var] = {"zarray": zarray, "zattrs": json.loads(refs.get(f"{var}/.zattrs", "{}"))}
    meta["crs"] = {"zattrs": json.loads(refs.get("crs/.zattrs", "{}"))}
    meta["x"] = {"zattrs": json.loads(refs.get("x/.zattrs", "{}"))}
    meta["y"] = {"zattrs": json.loads(refs.get("y/.zattrs", "{}"))}
    meta["time"] = {"zattrs": json.loads(refs.get("time/.zattrs", "{}"))}
    root = json.loads(refs.get(".zattrs", "{}"))
    meta[""] = {"zattrs": {k: v for k, v in root.items() if k not in PER_FILE}}
    return {"time": int(t[0]), "platform": attrs.get("platform", ""),
            "sensor": attrs.get("sensor", ""), "date_created": attrs.get("date_created", ""),
            "source": attrs.get("source", ""), "software": attrs.get("software_version_id", ""),
            "chunks": json.dumps(chunks, sort_keys=True),
            "meta": json.dumps(meta, sort_keys=True),
            "coords": json.dumps(coords)}


def process(row: dict, tmp: Path) -> dict:
    body = get(row["url"])
    if len(body) != row["size"]:
        raise ValueError(f"{row['name']}: {len(body)} bytes, listing says {row['size']}")
    md5 = hashlib.md5(body).hexdigest()
    # Every published checksum is NSIDC's: a file without a manifest is never
    # accepted (tools/sync.py defers new ones until the manifest appears).
    if not row["has_mnf"]:
        raise ValueError(f"{row['name']}: no NSIDC checksum manifest")
    name, digest, size = get(mnf_url(row)).decode().strip().split(",")
    if name != row["name"] or digest != md5 or int(size) != row["size"]:
        raise ValueError(f"{row['name']}: manifest says {digest} {size}, read {md5} {len(body)}")
    path = tmp / f"{os.getpid()}-{row['name']}"
    path.write_bytes(body)
    try:
        scanned = scan_file(path, row)
    finally:
        path.unlink()
    out = {k: row[k] for k in ("pole", "freq", "name", "url", "size", "mtime")}
    out["md5"] = md5
    out.update(scanned)
    return out


def key(r: dict) -> tuple:
    return (r["pole"], r["freq"], r["name"], int(r["size"]), int(r["mtime"].timestamp()))


def pending(listing: list[dict], state: list[dict]) -> list[dict]:
    known = {key(r) for r in state}
    return [r for r in listing if key(r) not in known]


def merge(listing: list[dict], state: list[dict], new: list[dict]) -> list[dict]:
    """The state for exactly the listed files: new scans win, gone files drop."""
    by = {key(r): r for r in state}
    by.update({key(r): r for r in new})
    out = [by[key(r)] for r in listing if key(r) in by]
    out.sort(key=lambda r: (r["pole"], r["freq"], r["time"], r["name"]))
    return out


def read_rows(path: Path) -> list[dict]:
    return pq.read_table(path).to_pylist() if path.exists() else []


def write_rows(rows: list[dict], path: Path) -> None:
    tmp = path.with_suffix(".part.parquet")
    pq.write_table(pa.Table.from_pylist(rows, schema=SCHEMA), tmp, compression="zstd")
    tmp.replace(path)


def run(listing: list[dict], state: list[dict], workers: int = 8, limit: int = 0,
        checkpoint: Path | None = None) -> tuple[list[dict], list[dict], list[str]]:
    """Scan what the listing has and the state lacks. Returns (state, new rows, failures)."""
    todo = pending(listing, state)
    if limit:
        todo = todo[:limit]
    print(f"{len(listing)} listed, {len(state)} in state, {len(todo)} to scan", flush=True)
    new, failed = [], []
    t0 = time.time()
    with tempfile.TemporaryDirectory() as d, ProcessPoolExecutor(workers) as pool:
        futs = {pool.submit(process, r, Path(d)): r for r in todo}
        for i, f in enumerate(as_completed(futs), 1):
            try:
                new.append(f.result())
            except Exception as e:  # report every failure, then stop
                failed.append(f"{futs[f]['name']}: {e}")
            if i % 500 == 0:
                print(f"  {i}/{len(todo)} scanned, {time.time() - t0:.0f} s", flush=True)
                if checkpoint is not None:
                    write_rows(merge(listing, state, new), checkpoint)
    rows = merge(listing, state, new)
    print(f"scanned {len(new)} in {time.time() - t0:.0f} s; state holds {len(rows)} files")
    return rows, new, failed


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--listing", type=Path, default=LISTING)
    ap.add_argument("--state", type=Path, default=FILES)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--limit", type=int, default=0, help="scan at most N files (testing)")
    a = ap.parse_args()
    rows, _, failed = run(read_rows(a.listing), read_rows(a.state), a.workers, a.limit,
                          checkpoint=a.state)
    write_rows(rows, a.state)
    if failed:
        print("FAILED:\n  " + "\n  ".join(failed[:50]), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
