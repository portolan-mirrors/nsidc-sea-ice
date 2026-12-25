#!/usr/bin/env python3
"""Bring the mirror up to date with NSIDC's HTTPS folder. No agent in the loop.

Steps:
1. Read the scan state the published catalog was built from
   (<public_base>/sync/files.parquet), or work/files.parquet with --local-state.
2. List NSIDC's folders (tools/listing.py: about 110 index pages, seconds).
3. Compare (name, size, mtime) of every NetCDF with the state. Nothing new,
   changed or removed: stop, publish nothing (changed=false).
4. Scan only the new and changed files (tools/scan.py: download, MD5 against
   NSIDC's manifest, kerchunk byte ranges; the file is then deleted).
   A new file with no manifest yet waits for the next run.
5. Render the overview COGs the newest months need, and re-render one whose
   source file was just rescanned (tools/make_overview.py).
6. Rebuild the stores, items, index and docs (tools/assemble.py).
7. Re-render the thumbnails when a chiitiler server answers
   (tools/render_thumbnail.py); otherwise the previous images stay.

Writes work/files.parquet, work/listing.parquet, work/sync.json (the sync
time), work/sync/diff.json, and, under GitHub Actions, the outputs
`changed` and `summary`. Publishing is the caller's step (tools/publish.py,
then tools/publish_state.py), so a failed run publishes nothing.

Run: python tools/sync.py [--force] [--dry-run] [--local-state] [--workers 8]
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import listing as listing_mod  # noqa: E402
import scan  # noqa: E402
from common import CATALOG, FILES, LISTING, POLES, PUBLIC_BASE, ROOT, WORK  # noqa: E402

PROGRESS = WORK / "scan-progress.parquet"
BUILD_PENDING = WORK / "build-pending.json"
SYNC = WORK / "sync.json"
DIFF = WORK / "sync" / "diff.json"
PY = sys.executable


def output(**kv) -> None:
    path = os.environ.get("GITHUB_OUTPUT")
    for k, v in kv.items():
        print(f"{k}={v}")
        if path:
            with open(path, "a") as f:
                f.write(f"{k}={v}\n")


def published_state() -> list[dict]:
    """The published scan state, or [] before the first publish."""
    tmp = WORK / "published-files.parquet"
    try:
        with urllib.request.urlopen(f"{PUBLIC_BASE}/sync/files.parquet", timeout=120) as r:
            tmp.write_bytes(r.read())
    except urllib.error.HTTPError as e:
        if e.code == 404:
            print("no published state: first build")
            return []
        raise
    return scan.read_rows(tmp)


def diff(listed: list[dict], state: list[dict]) -> dict:
    known = {(r["pole"], r["freq"], r["name"]): r for r in state}
    listed_keys = {(r["pole"], r["freq"], r["name"]) for r in listed}
    added = [r for r in listed if (r["pole"], r["freq"], r["name"]) not in known]
    changed = [r for r in listed if (r["pole"], r["freq"], r["name"]) in known
               and scan.key(r) != scan.key(known[(r["pole"], r["freq"], r["name"])])]
    removed = [k for k in known if k not in listed_keys]
    return {"added": len(added), "changed": len(changed), "removed": len(removed),
            "added_names": [r["name"] for r in added][:200],
            "changed_names": [r["name"] for r in changed][:200],
            "removed_names": [k[2] for k in removed][:200]}


def defer_unverified(listed: list[dict], state: list[dict]) -> tuple[list[dict], list[str]]:
    """Hold back new files NSIDC has not yet published a checksum manifest for.

    They are left out of this run as if not yet listed, and picked up by the
    first run that sees their manifest. A known file keeps its place (it is not
    rescanned unless it changed, and a changed file without a manifest fails
    the scan)."""
    known = {(r["pole"], r["freq"], r["name"]) for r in state}
    keep, deferred = [], []
    for r in listed:
        if not r["has_mnf"] and (r["pole"], r["freq"], r["name"]) not in known:
            deferred.append(r["name"])
        else:
            keep.append(r)
    return keep, deferred


def overviews_to_render(plan: dict, new_names: set[str], exists, force: bool) -> list[dict]:
    """The overview months whose COG is missing, or whose source file was just
    (re)scanned, or all of them under --force."""
    return [o for o in plan.values()
            if force or not exists(o) or o["row"]["name"] in new_names
            or ("base" in o and o["base"]["name"] in new_names)]


def ancillary_changes(listed: dict[str, tuple[str, int]]) -> list[str]:
    from meta import ANCILLARY
    out = []
    for a in ANCILLARY.values():
        got = listed.get(a["name"])
        if got != (a["mtime"], a["size"]):
            out.append(f"{a['name']}: listed {got}, recorded {(a['mtime'], a['size'])}")
    return out


def run(*args: str) -> None:
    print("+", " ".join(args), flush=True)
    subprocess.run(args, check=True, cwd=ROOT)


def chiitiler_up(port: int) -> bool:
    try:
        urllib.request.urlopen(f"http://localhost:{port}/health", timeout=5)
        return True
    except urllib.error.HTTPError:
        return True  # answering, just not on that path
    except Exception:
        return False


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--force", action="store_true", help="rebuild even if nothing changed")
    ap.add_argument("--dry-run", action="store_true", help="list and compare only")
    ap.add_argument("--local-state", action="store_true",
                    help="start from work/files.parquet instead of the published state")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--chiitiler-port", type=int, default=13651)
    a = ap.parse_args()
    WORK.mkdir(parents=True, exist_ok=True)
    state = scan.read_rows(FILES) if a.local_state else published_state()
    listed = listing_mod.list_all()
    changed_anc = ancillary_changes(listing_mod.ancillary())
    if changed_anc:
        print("NSIDC changed an ancillary file the collections link with a fixed checksum; "
              "update ANCILLARY in tools/meta.py:\n  " + "\n  ".join(changed_anc), file=sys.stderr)
        return 1
    listed, deferred = defer_unverified(listed, state)
    if deferred:
        print(f"{len(deferred)} new NetCDF(s) wait for NSIDC's checksum manifest: "
              + ", ".join(deferred[:20]))
    import pyarrow as pa
    import pyarrow.parquet as pq
    pq.write_table(pa.Table.from_pylist(listed, schema=listing_mod.SCHEMA), LISTING)
    d = diff(listed, state)
    DIFF.parent.mkdir(parents=True, exist_ok=True)
    DIFF.write_text(json.dumps(d, indent=1))
    summary = f"{d['added']} added, {d['changed']} changed, {d['removed']} removed NetCDFs"
    print(summary)
    # Locally, work/files.parquet advances before the build; a build that then
    # failed leaves this marker, naming the rescanned files, so the rerun
    # builds again and re-renders their overviews.
    pending_build = (json.loads(BUILD_PENDING.read_text())
                     if a.local_state and BUILD_PENDING.exists() else None)
    if pending_build is not None:
        print(f"a previous build did not finish ({len(pending_build)} rescanned files): building")
    if not (d["added"] or d["changed"] or d["removed"]) and not a.force and pending_build is None:
        output(changed="false", summary=summary)
        return 0
    if a.dry_run:
        print("dry run: nothing scanned or rebuilt")
        output(changed="false", summary=summary)
        return 0
    # Locally, a failed or interrupted scan keeps its progress in a separate
    # file, used only to skip downloads on the rerun. The diff, the deferral
    # and the set of rescanned files stay measured against the last scanned
    # state (work/files.parquet), which is replaced only by a clean scan; a
    # failed build after it is caught by BUILD_PENDING.
    progress = scan.read_rows(PROGRESS) if a.local_state else []
    have = {scan.key(r): r for r in state}
    have.update({scan.key(r): r for r in progress})
    rows, _, failed = scan.run(listed, list(have.values()), a.workers,
                               checkpoint=PROGRESS if a.local_state else None)
    if failed:
        if a.local_state:
            scan.write_rows(rows, PROGRESS)
        print("FAILED:\n  " + "\n  ".join(failed[:50]), file=sys.stderr)
        return 1
    before = {scan.key(r) for r in state}
    new = [r for r in rows if scan.key(r) not in before]
    new_names = {r["name"] for r in new} | set(pending_build or [])
    if a.local_state:
        BUILD_PENDING.write_text(json.dumps(sorted(new_names)))
    scan.write_rows(rows, FILES)
    PROGRESS.unlink(missing_ok=True)
    SYNC.write_text(json.dumps({
        "synced": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "files": len(rows)}, indent=1) + "\n")
    import assemble
    for pole in POLES:
        plan = assemble.overview_plan(pole, [r for r in rows if r["pole"] == pole])
        def path(o, pole=pole):
            return CATALOG / pole / "overviews" / f"{pole}-{o['label']}.tif"
        for o in overviews_to_render(plan, new_names,
                                     lambda o: path(o).exists(), a.force):
            since = ["--since", o["base"]["url"]] if "base" in o else []
            run(PY, "tools/make_overview.py", o["row"]["url"], str(path(o)), "--pole", pole, *since)
    run(PY, "tools/assemble.py")
    if chiitiler_up(a.chiitiler_port):
        r = subprocess.run([PY, "tools/render_thumbnail.py", "--port", str(a.chiitiler_port)], cwd=ROOT)
        if r.returncode not in (0, 3):
            return r.returncode
        run(PY, "tools/assemble.py")  # record the new thumbnails' size and checksum
    else:
        print(f"no chiitiler on port {a.chiitiler_port}: the thumbnails stay as they are")
    BUILD_PENDING.unlink(missing_ok=True)
    output(changed="true", summary=summary)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
