#!/usr/bin/env python3
"""Upload the sync state the published catalog was built from.

Writes work/files.parquet (the scan state: one row per NetCDF with its MD5
and chunk byte ranges), work/listing.parquet and work/sync.json (the sync
time) to <write_prefix>/sync/, outside the published catalog. The next sync
compares NSIDC's listing with the state and scans only what changed, and CI
rebuilds the generated tree from it (tools/assemble.py --from-published).
Run it only after tools/publish.py --confirm succeeded: the state must never
get ahead of the published catalog, or a change would be skipped.

Run: python tools/publish_state.py --confirm
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import publish  # noqa: E402
from common import FILES, LISTING, WORK  # noqa: E402

SYNC = WORK / "sync.json"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--confirm", action="store_true", help="actually upload")
    args = parser.parse_args()
    config = publish.load_config()
    bucket, prefix = publish.split_s3_uri(config["write_prefix"])
    # files.parquet last: it is what the next sync compares NSIDC's listing
    # with, so if any upload fails the old comparison state stays and the next
    # run rebuilds and republishes.
    files = [(LISTING, f"{prefix}/sync/listing.parquet", "application/vnd.apache.parquet"),
             (SYNC, f"{prefix}/sync/sync.json", "application/json"),
             (FILES, f"{prefix}/sync/files.parquet", "application/vnd.apache.parquet")]
    for local, key, _ in files:
        print(f"target: s3://{bucket}/{key}")
    if not args.confirm:
        print("dry run. re-run with --confirm to upload.")
        return 0
    missing = [str(p) for p, _, _ in files if not p.exists()]
    if missing:
        sys.exit(f"missing {missing}; run tools/sync.py first")
    session = publish.aws_session(config)
    for local, key, ctype in files:  # one at a time, in order, with publish's retries
        if publish.upload_all(session, bucket, [publish.Upload(local, key, ctype)], config):
            sys.exit(f"upload of {key} failed; the later state files were not uploaded")
    print("uploaded the sync state")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
