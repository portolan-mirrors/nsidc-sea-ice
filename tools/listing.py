#!/usr/bin/env python3
"""List the upstream NetCDF files and their checksum manifests.

Walks the nginx autoindex pages of the NOAA@NSIDC server:

  <pole>/daily/<year>/            sic_ps{n,s}25_<YYYYMMDD>_<sensor>_v06r00.nc
  <pole>/monthly/                 sic_ps{n,s}25_<YYYYMM>_<sensor>_v06r00.nc
  <pole>/checksums/{daily/<year>,monthly}/   <file>.mnf

About 110 small pages, so a full listing takes seconds and the sync lists
everything on every run (the change signal is (name, size, mtime)). Writes
work/listing.parquet, one row per NetCDF: pole, freq, name, url, size,
mtime (UTC), the date token, the sensor code, and whether a .mnf exists.

The aggregate/ folders (yearly and whole-record stacks of the same data) are
not listed: the virtual stores replace them.

Run: python tools/listing.py [--out work/listing.parquet]
"""
from __future__ import annotations

import argparse
import re
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import LISTING, POLES, UPSTREAM  # noqa: E402

ROW = re.compile(r'<a href="([^"?/][^"]*)">[^<]*</a>\s+(\d{2}-\w{3}-\d{4} \d{2}:\d{2})\s+(\S+)')
NAME = re.compile(r"^sic_ps([ns])25_(\d{6}|\d{8})_(\w+?)_v06r00\.nc$")
UA = {"User-Agent": "portolan-mirror-sync (+https://github.com/portolan-mirrors/nsidc-sea-ice)"}


def fetch(url: str, attempts: int = 5) -> str:
    for i in range(attempts):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
                return r.read().decode()
        except Exception:
            if i == attempts - 1:
                raise
            time.sleep(2 ** i)
    raise AssertionError


def entries(url: str) -> list[tuple[str, datetime | None, int | None]]:
    """(href, mtime, size) for each row of an autoindex page; size None for a folder."""
    out = []
    for href, stamp, size in ROW.findall(fetch(url)):
        mtime = datetime.strptime(stamp, "%d-%b-%Y %H:%M").replace(tzinfo=timezone.utc)
        out.append((href, mtime, None if size == "-" else int(size)))
    return out


def list_all() -> list[dict]:
    pages = []  # (pole, freq, data url, checksum url)
    for pole in POLES:
        years = [h.rstrip("/") for h, _, s in entries(f"{UPSTREAM}/{pole}/daily/") if s is None]
        if not years:
            raise SystemExit(f"no year folders under {pole}/daily/")
        for y in years:
            pages.append((pole, "daily", f"{UPSTREAM}/{pole}/daily/{y}/",
                          f"{UPSTREAM}/{pole}/checksums/daily/{y}/"))
        pages.append((pole, "monthly", f"{UPSTREAM}/{pole}/monthly/",
                      f"{UPSTREAM}/{pole}/checksums/monthly/"))

    def one(page):
        pole, freq, data, sums = page
        files = entries(data)
        try:
            mnf = {h[:-4] for h, _, _ in entries(sums) if h.endswith(".mnf")}
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise
            mnf = set()  # no checksum folder yet: every file in it is deferred
        rows = []
        for href, mtime, size in files:
            m = NAME.match(href)
            if size is None or not m:
                continue
            if (m.group(1) == "n") != (pole == "north"):
                raise SystemExit(f"{href} is under {pole}/")
            token = m.group(2)
            if (len(token) == 8) != (freq == "daily"):
                raise SystemExit(f"{href} is under {freq}/")
            rows.append({"pole": pole, "freq": freq, "name": href, "url": data + href,
                         "size": size, "mtime": mtime, "date": token,
                         "sensor": m.group(3), "has_mnf": href in mnf})
        return rows

    with ThreadPoolExecutor(8) as pool:
        rows = [r for part in pool.map(one, pages) for r in part]
    rows.sort(key=lambda r: (r["pole"], r["freq"], r["date"], r["name"]))
    return rows


def ancillary() -> dict[str, tuple[str, int]]:
    """{name: (mtime as RFC 3339, size)} of the files in ancillary/."""
    return {h: (m.strftime("%Y-%m-%dT%H:%M:%SZ"), s)
            for h, m, s in entries(f"{UPSTREAM}/ancillary/") if s is not None}


SCHEMA = pa.schema([("pole", pa.string()), ("freq", pa.string()), ("name", pa.string()),
                    ("url", pa.string()), ("size", pa.int64()),
                    ("mtime", pa.timestamp("s", tz="UTC")), ("date", pa.string()),
                    ("sensor", pa.string()), ("has_mnf", pa.bool_())])


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, default=LISTING)
    a = ap.parse_args()
    rows = list_all()
    dates = {}
    for r in rows:
        key = (r["pole"], r["freq"], r["date"])
        if key in dates:
            raise SystemExit(f"two files for {key}: {dates[key]} and {r['name']}")
        dates[key] = r["name"]
    a.out.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pylist(rows, schema=SCHEMA), a.out)
    for pole in POLES:
        for freq in ("daily", "monthly"):
            sel = [r for r in rows if r["pole"] == pole and r["freq"] == freq]
            print(f"{pole} {freq}: {len(sel)} files, {sum(r['size'] for r in sel) / 1e9:.2f} GB, "
                  f"{sel[0]['date']}..{sel[-1]['date']}, {sum(not r['has_mnf'] for r in sel)} without .mnf")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
