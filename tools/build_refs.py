#!/usr/bin/env python3
"""Write the four virtual Zarr stores: kerchunk reference files over the mirrored NetCDFs.

One store per pole and frequency, from the scan state (tools/scan.py):

  catalog/<pole>/references/daily.json     every daily file of the pole
  catalog/<pole>/references/monthly.json   every monthly file of the pole

Each is a kerchunk version 1 reference set: a Zarr v2 hierarchy whose chunk
keys point at byte ranges inside the NetCDFs, so a Zarr reader opens the whole
record as one dataset and fetches only the chunks it needs, by HTTP range
request. The files are this mirror's byte-for-byte copies of NSIDC's
(tools/publish_data.py) on data.source.coop, which sends CORS headers, so a
browser can read the chunks too; NSIDC's own server sends none. The URL
prefix is a kerchunk template (``{{u}}``), which fsspec expands.

The store holds the root-group variables of the files (the CDR
concentration and its flags and standard deviation). The ``cdr_supplementary``
group (NSIDC's raw NASA Team and Bootstrap fields, the melt-onset day and the
surface-type mask) is left out: its layout differs across sensors, and it is
in every linked NetCDF. Coordinates are inlined:

  time    int64 days since 1970-01-01, one entry per file, sorted
  x, y    the 25 km polar stereographic grid, checked identical in every file
  crs     the grid-mapping variable, attributes only
  sensor  the sensor code of each file's name (n07, F08, F11, F13, F17, am2)

Checks, each a hard failure: one file per time step; every file of a store
has the same variables, dtypes, chunking, filters and fill values; the same
x and y; and no chunk is inlined.

Run: python tools/build_refs.py [--state work/files.parquet] [--out catalog]
"""
from __future__ import annotations

import argparse
import base64
import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import CATALOG, FILES, FREQS, POLES, PUBLIC_BASE, hosted_rel  # noqa: E402

TEMPLATE = PUBLIC_BASE + "/"
SENSOR_ATTRS = {
    "long_name": "Sensor code from the file name",
    "comment": ("n07 Nimbus-7 SMMR; F08, F11, F13 DMSP SSM/I; F17 DMSP SSMIS; "
                "am2 GCOM-W1 AMSR2 (NSIDC G02202 v6 user guide, table 13)"),
}


def inline(arr: np.ndarray) -> str:
    return "base64:" + base64.b64encode(np.ascontiguousarray(arr).tobytes()).decode()


def zarray(shape, chunks, dtype: str, fill=None) -> str:
    return json.dumps({"shape": list(shape), "chunks": list(chunks), "dtype": dtype,
                       "fill_value": fill, "order": "C", "filters": None,
                       "compressor": None, "zarr_format": 2, "dimension_separator": "."})


def zattrs(attrs: dict, dims: list[str]) -> str:
    return json.dumps(dict(attrs, _ARRAY_DIMENSIONS=dims))


def build(rows: list[dict], pole: str, freq: str) -> tuple[dict, dict]:
    """The reference set for one store, and a summary for the catalog."""
    rows = sorted(rows, key=lambda r: r["time"])
    times = [r["time"] for r in rows]
    dup = [t for t, n in Counter(times).items() if n > 1]
    if dup:
        raise SystemExit(f"{pole} {freq}: more than one file for days {dup[:5]}")
    metas = [json.loads(r["meta"]) for r in rows]
    latest = metas[-1]
    data_vars = sorted(k for k, v in latest.items() if "zarray" in v)
    for r, m in zip(rows, metas):
        got = sorted(k for k, v in m.items() if "zarray" in v)
        if got != data_vars:
            raise SystemExit(f"{r['name']}: variables {got}, expected {data_vars}")
        for var in data_vars:
            a, b = dict(m[var]["zarray"]), dict(latest[var]["zarray"])
            if a != b:
                raise SystemExit(f"{r['name']}: {var} encoding {a} differs from {b}")
    coords = {r["coords"] for r in rows}
    if len(coords) != 1:
        raise SystemExit(f"{pole} {freq}: {len(coords)} different grids")
    grid = json.loads(coords.pop())
    x = np.asarray(grid["x"], dtype="<f8")
    y = np.asarray(grid["y"], dtype="<f8")
    n = len(rows)
    ny, nx = len(y), len(x)

    root = dict(latest[""]["zattrs"])
    root.update({
        "time_coverage_start": rows[0]["name"].split("_")[2],
        "time_coverage_end": rows[-1]["name"].split("_")[2],
        "comment": (f"Virtual Zarr store (kerchunk references) over {n} {freq} NetCDF files of "
                    f"NSIDC G02202 version 6, {pole}ern hemisphere, root group only. Chunks are "
                    "read from this mirror's byte-for-byte copies of the files of "
                    "https://noaadata.apps.nsidc.org/NOAA/G02202_V6/. "
                    "Built by https://github.com/portolan-mirrors/nsidc-sea-ice."),
    })
    refs = {".zgroup": json.dumps({"zarr_format": 2}), ".zattrs": json.dumps(root)}
    refs["time/.zarray"] = zarray([n], [n], "<i8")
    refs["time/.zattrs"] = zattrs(latest["time"]["zattrs"] | {}, ["time"])
    refs["time/0"] = inline(np.asarray(times, dtype="<i8"))
    for name, arr in (("x", x), ("y", y)):
        refs[f"{name}/.zarray"] = zarray([len(arr)], [len(arr)], "<f8", "NaN")
        refs[f"{name}/.zattrs"] = zattrs(latest[name]["zattrs"], [name])
        refs[f"{name}/0"] = inline(arr)
    refs["crs/.zarray"] = zarray([], [], "<i4")
    refs["crs/.zattrs"] = zattrs(latest["crs"]["zattrs"], [])
    refs["crs/0"] = inline(np.zeros((), dtype="<i4"))
    sensors = np.asarray([r["name"].split("_")[3] for r in rows], dtype="<U3")
    refs["sensor/.zarray"] = zarray([n], [n], "<U3", "")
    refs["sensor/.zattrs"] = zattrs(SENSOR_ATTRS, ["time"])
    refs["sensor/0"] = inline(sensors)
    unallocated = Counter()
    for var in data_vars:
        za = dict(latest[var]["zarray"])
        za["shape"] = [n, ny, nx]
        za["chunks"] = [1, ny, nx]
        refs[f"{var}/.zarray"] = json.dumps(za)
        refs[f"{var}/.zattrs"] = json.dumps(latest[var]["zattrs"])
        for i, r in enumerate(rows):
            ch = json.loads(r["chunks"])[var]
            if ch is None:  # HDF5 never wrote the chunk: Zarr returns the fill value
                unallocated[var] += 1
                continue
            refs[f"{var}/{i}.0.0"] = ["{{u}}" + hosted_rel(r["url"]), ch[0], ch[1]]
    meta = {k: json.loads(v) for k, v in refs.items()
            if k.rsplit("/", 1)[-1] in (".zgroup", ".zattrs", ".zarray")}
    refs[".zmetadata"] = json.dumps({"zarr_consolidated_format": 1, "metadata": meta})
    doc = {"version": 1, "templates": {"u": TEMPLATE}, "refs": refs}
    summary = {"pole": pole, "freq": freq, "files": n, "variables": data_vars,
               "first": rows[0]["name"].split("_")[2], "last": rows[-1]["name"].split("_")[2],
               "grid": [ny, nx], "unallocated_chunks": dict(unallocated),
               "netcdf_bytes": int(sum(r["size"] for r in rows))}
    return doc, summary


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--state", type=Path, default=FILES)
    ap.add_argument("--out", type=Path, default=CATALOG)
    a = ap.parse_args()
    rows = pq.read_table(a.state).to_pylist()
    for pole in POLES:
        for freq in FREQS:
            sel = [r for r in rows if r["pole"] == pole and r["freq"] == freq]
            if not sel:
                raise SystemExit(f"no scanned files for {pole} {freq}")
            doc, summary = build(sel, pole, freq)
            out = a.out / pole / "references" / f"{freq}.json"
            out.parent.mkdir(parents=True, exist_ok=True)
            tmp = out.with_suffix(".part")
            tmp.write_text(json.dumps(doc, separators=(",", ":"), sort_keys=True))
            tmp.replace(out)
            print(f"{out}: {out.stat().st_size / 1e6:.1f} MB, {json.dumps(summary)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
