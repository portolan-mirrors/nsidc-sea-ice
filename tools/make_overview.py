#!/usr/bin/env python3
"""Render one monthly NetCDF into an overview COG for the data browser.

Usage: make_overview.py URL_OR_PATH OUT.tif --pole north|south

Reads ``cdr_seaice_conc_monthly`` and the ``cdr_supplementary/surface_type_mask``
of one monthly file and writes an 8-bit RGBA COG in Web Mercator:

- each ocean or pole-hole cell gets the colour of its concentration class
  (CLASSES below: below 15 % is open water, the extent threshold NSIDC's user
  guide names; then 15-30, 30-50, 50-70, 70-85, 85-95 and 95-100 %);
- land, coast and lake cells, and cells with no valid value, are transparent,
  so the basemap shows through.

The 25 km cells are warped with nearest-neighbour resampling to zoom 5
(4,892 m), so every pixel keeps a class colour of a real cell. Web Mercator
stops at 85.05 degrees, so the Arctic poleward of it is not shown (the
virtual stores and the NetCDFs hold it). Lossless DEFLATE, internal overviews
and per-band statistics over the valid pixels.
"""
from __future__ import annotations

import argparse
import io
import math
import sys
import tempfile
from pathlib import Path

import h5py
import numpy as np
import rasterio
from rasterio.crs import CRS
from rasterio.shutil import copy as rio_copy
from rasterio.transform import from_origin
from rasterio.warp import Resampling, calculate_default_transform, reproject

sys.path.insert(0, str(Path(__file__).resolve().parent))
from scan import get  # noqa: E402

ZOOM5 = 2 * math.pi * 6378137 / 256 / 2 ** 5
MERC_LAT = 85.0511287798066
# Upper bounds (percent, inclusive) of each class and its colour per pole.
CLASSES = [(14, "open water (< 15 %)"), (30, "15-30 %"), (50, "30-50 %"), (70, "50-70 %"),
           (85, "70-85 %"), (95, "85-95 %"), (100, "95-100 %")]
PALETTES = {
    # navy ocean to white ice through steel blues
    "north": ["#0b2545", "#2f5d8a", "#5b8db8", "#8db4d6", "#b9d3e9", "#dde9f4", "#ffffff"],
    # deep teal ocean to white ice through sea greens and lavender-greys
    "south": ["#0f3b3a", "#2e6b67", "#5b9690", "#8fb9b1", "#bcd6cf", "#e1ecea", "#ffffff"],
}
PROJ4 = {
    "north": "+proj=stere +lat_0=90 +lat_ts=70 +lon_0=-45 +k=1 +x_0=0 +y_0=0 "
             "+a=6378273 +b=6356889.449 +units=m +no_defs",
    "south": "+proj=stere +lat_0=-90 +lat_ts=-70 +lon_0=0 +k=1 +x_0=0 +y_0=0 "
             "+a=6378273 +b=6356889.449 +units=m +no_defs",
}
OCEAN, LAKE, POLEHOLE = 50, 75, 100
# --since: ice (15 % or more) in the earlier month against the later one.
CHANGE = [("open water in both", None), ("ice lost", "#d1495b"),
          ("ice gained", "#edae49"), ("ice in both", None)]  # None: from the pole's palette


def rgb(hexcolour: str) -> tuple[int, int, int]:
    h = hexcolour.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def read(src: str) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    if src.startswith("http"):
        body = io.BytesIO(get(src))  # with retries
    else:
        body = src
    with h5py.File(body, "r") as h:
        conc = h["cdr_seaice_conc_monthly"][0]
        mask = h["cdr_supplementary/surface_type_mask"][0]
        x = h["x"][:]
        y = h["y"][:]
    return conc, mask, x, y


def classify(conc: np.ndarray, mask: np.ndarray, pole: str) -> np.ndarray:
    """RGBA (4, ny, nx) uint8 in the native grid."""
    out = np.zeros((4,) + conc.shape, dtype=np.uint8)
    water = ((mask == OCEAN) | (mask == POLEHOLE)) & (conc <= 100)
    lower = -1
    for (upper, _), colour in zip(CLASSES, PALETTES[pole]):
        sel = water & (conc > lower) & (conc <= upper)
        for b, v in enumerate(rgb(colour)):
            out[b][sel] = v
        out[3][sel] = 255
        lower = upper
    return out


def classify_change(before: np.ndarray, after: np.ndarray, mask: np.ndarray,
                    pole: str) -> np.ndarray:
    """RGBA of the four change classes; land, lakes and fill in either month transparent."""
    out = np.zeros((4,) + after.shape, dtype=np.uint8)
    water = ((mask == OCEAN) | (mask == POLEHOLE)) & (before <= 100) & (after <= 100)
    was, now = before >= 15, after >= 15
    # ice in both: a pale class colour, not white, so it stands apart from a light basemap
    colours = [PALETTES[pole][0], CHANGE[1][1], CHANGE[2][1], PALETTES[pole][-3]]
    for sel, colour in zip([~was & ~now, was & ~now, ~was & now, was & now], colours):
        sel = sel & water
        for b, v in enumerate(rgb(colour)):
            out[b][sel] = v
        out[3][sel] = 255
    return out


def write(rgba: np.ndarray, x: np.ndarray, y: np.ndarray, pole: str, out: Path) -> None:
    res = float(x[1] - x[0])
    transform = from_origin(float(x[0]) - res / 2, float(y[0]) + res / 2, res, res)
    src_crs = CRS.from_proj4(PROJ4[pole])
    dst_crs = CRS.from_epsg(3857)
    ny, nx = rgba.shape[1:]
    # Bounds of the native grid in Web Mercator, clipped to its latitude limit.
    t, w, h = calculate_default_transform(src_crs, dst_crs, nx, ny, *rasterio.transform.array_bounds(ny, nx, transform), resolution=ZOOM5)
    lim = 6378137 * math.log(math.tan(math.pi / 4 + math.radians(MERC_LAT) / 2))
    left, top = t.c, min(t.f, lim)
    bottom = max(t.f - h * ZOOM5, -lim)
    # snap to the zoom-5 pixel grid
    left = math.floor((left + lim) / ZOOM5) * ZOOM5 - lim
    top = lim - math.floor((lim - top) / ZOOM5) * ZOOM5
    width = int(math.ceil((min(t.c + w * ZOOM5, lim) - left) / ZOOM5))
    height = int(math.ceil((top - bottom) / ZOOM5))
    dst_t = from_origin(left, top, ZOOM5, ZOOM5)
    dst = np.zeros((4, height, width), dtype=np.uint8)
    for b in range(4):
        reproject(rgba[b], dst[b], src_transform=transform, src_crs=src_crs,
                  dst_transform=dst_t, dst_crs=dst_crs, resampling=Resampling.nearest,
                  src_nodata=None, dst_nodata=0)
    # crop to the rows and columns with data
    rows = np.flatnonzero(dst[3].any(axis=1))
    cols = np.flatnonzero(dst[3].any(axis=0))
    r0, r1, c0, c1 = rows[0], rows[-1] + 1, cols[0], cols[-1] + 1
    dst = dst[:, r0:r1, c0:c1]
    dst_t = from_origin(left + c0 * ZOOM5, top - r0 * ZOOM5, ZOOM5, ZOOM5)
    profile = {"driver": "GTiff", "dtype": "uint8", "count": 4, "height": dst.shape[1],
               "width": dst.shape[2], "crs": dst_crs, "transform": dst_t,
               "photometric": "RGB", "alpha": "YES", "compress": "deflate"}
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d) / "rgba.tif"
        with rasterio.open(tmp, "w", **profile) as ds:
            ds.write(dst)
            ds.colorinterp = [rasterio.enums.ColorInterp.red, rasterio.enums.ColorInterp.green,
                              rasterio.enums.ColorInterp.blue, rasterio.enums.ColorInterp.alpha]
            # statistics over the opaque pixels only
            valid = dst[3] == 255
            for b in range(4):
                v = dst[b][valid]
                ds.update_tags(b + 1, STATISTICS_MINIMUM=int(v.min()), STATISTICS_MAXIMUM=int(v.max()),
                               STATISTICS_MEAN=float(v.mean()), STATISTICS_STDDEV=float(v.std()),
                               STATISTICS_VALID_PERCENT=100.0 * valid.mean())
        out.parent.mkdir(parents=True, exist_ok=True)
        part = out.with_suffix(".part.tif")
        rio_copy(tmp, part, driver="COG", compress="DEFLATE", predictor="2",
                 overview_resampling="NEAREST", blocksize=256, bigtiff="NO")
        part.replace(out)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("src")
    ap.add_argument("out", type=Path)
    ap.add_argument("--pole", choices=sorted(PROJ4), required=True)
    ap.add_argument("--since", metavar="EARLIER_SRC",
                    help="map the change in ice (15 %% or more) from this earlier monthly file to SRC")
    a = ap.parse_args()
    conc, mask, x, y = read(a.src)
    if a.since:
        before, mask0, x0, y0 = read(a.since)
        if not (np.array_equal(x, x0) and np.array_equal(y, y0)):
            raise SystemExit("the two files are on different grids")
        rgba = classify_change(before, conc, mask, a.pole)
    else:
        rgba = classify(conc, mask, a.pole)
    if not rgba[3].any():
        raise SystemExit(f"{a.src}: no valid ocean cell")
    write(rgba, x, y, a.pole, a.out)
    print(a.out, a.out.stat().st_size)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
