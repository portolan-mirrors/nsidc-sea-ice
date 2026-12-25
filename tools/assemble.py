#!/usr/bin/env python3
"""Write the generated part of the catalog from the scan state.

Input, one of:
  work/files.parquet + work/sync.json   made by tools/scan.py and tools/sync.py (default)
  --from-published                       the published sync/files.parquet and sync/sync.json

Output, under catalog/:
  <pole>/references/{daily,monthly}.json   the virtual Zarr stores (tools/build_refs.py)
  <pole>/items.parquet                     stac-geoparquet mirror of every item
  <pole>/<decade>s/catalog.json ...        decade subcatalogs, then year subcatalogs
  <pole>/<decade>s/<year>/<id>/<id>.json   one item per pole and calendar month
and the tracked, generated files:
  catalog.json, <pole>/collection.json, <pole>/README.md, <pole>/styles/*.json,
  and the sensor table between the sensors markers of README.md

An item is one calendar month of one pole: the monthly NetCDF (when NSIDC
has made it) and every daily NetCDF of the month, each an asset pointing at
this mirror's byte-for-byte copy (tools/publish_data.py) with its size and
NSIDC's MD5, and a `via` link to NSIDC's original. The item JSON is written from the Parquet rows read
back, so the mirror and the items cannot drift (PORTO-FMT-042).

The overview COGs are made by tools/make_overview.py into
catalog/<pole>/overviews/. An overview asset's file:size and file:checksum are
refreshed only when its file is present; otherwise the tracked values stay
(CI does not download the overviews).

Run: python tools/assemble.py [--from-published]
"""
from __future__ import annotations

import argparse
import calendar
import hashlib
import json
import shutil
import sys
import tempfile
import urllib.request
from collections import defaultdict
from datetime import date, timezone
from pathlib import Path

import pyarrow.parquet as pq
import rustac

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_refs  # noqa: E402
import docs  # noqa: E402
from common import (CATALOG, DOI_URL, FILES, LANDING, POLES, PUBLIC_BASE,  # noqa: E402
                    UPSTREAM, UPSTREAM_COLLECTION, WORK, hosted_url, nav_links)
from meta import ANCILLARY, FIRST_FULL_YEAR, POLE, SENSORS  # noqa: E402

THUMBNAIL_SECTOR = {"north": "the Eurasian Arctic, Greenland Sea to Laptev Sea",
                    "south": "the Weddell Sea and the Antarctic Peninsula"}

SYNC = WORK / "sync.json"
COG_TYPE = "image/tiff; application=geotiff; profile=cloud-optimized"
NETCDF_TYPE = "application/x-netcdf"
STYLE_TYPE = "application/vnd.mapbox.style+json"
PORTOLAN = "https://schemas.portolan-sdi.org/portolan/v0.3.0/schema.json"
ITEM_EXT = [
    "https://stac-extensions.github.io/projection/v2.0.0/schema.json",
    "https://stac-extensions.github.io/file/v2.1.0/schema.json",
]
COLL_EXT = [
    PORTOLAN,
    "https://stac-extensions.github.io/file/v2.1.0/schema.json",
    "https://stac-extensions.github.io/projection/v2.0.0/schema.json",
    "https://stac-extensions.github.io/scientific/v1.0.0/schema.json",
]
LICENSE_LINKS = [
    {"rel": "license", "href": "https://www.usa.gov/government-works", "type": "text/html",
     "title": "U.S. Government Works: the license the data.gov record names"},
    {"rel": "related",
     "href": "https://catalog.data.gov/dataset/noaa-nsidc-climate-data-record-of-passive-microwave-sea-ice-concentration-version-6",
     "type": "text/html", "title": "The data.gov record of G02202 version 6 (license and access level)"},
]
CITATION = ("Meier, W. N., Fetterer, F., Windnagel, A. K., Stewart, J. S. & Stafford, T. (2026). "
            "NOAA/NSIDC Climate Data Record of Passive Microwave Sea Ice Concentration. "
            "(G02202, Version 6). [Data Set]. Boulder, Colorado USA. National Snow and Ice "
            "Data Center. https://doi.org/10.7265/b18j-z797.")
PROVIDERS = [
    {"name": "NOAA/NSIDC Climate Data Record Program (National Snow and Ice Data Center)",
     "roles": ["producer", "licensor", "processor"], "url": LANDING},
    {"name": "Portolan mirrors on Source Cooperative", "roles": ["host"],
     "url": "https://source.coop/portolan-mirrors/nsidc-sea-ice", "email": "nissim@radiant.earth"},
]


# ---------------------------------------------------------------- helpers

def dump(path: Path, doc) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(doc, indent=2, ensure_ascii=False) + "\n"
    if not path.exists() or path.read_text() != text:
        path.write_text(text)


def sha256_multihash(path: Path) -> str:
    return "1220" + hashlib.sha256(path.read_bytes()).hexdigest()


def md5_multihash(hexdigest: str) -> str:
    # multihash: varint code 0xd5 (md5) = d5 01, length 16 = 10
    return "d50110" + hexdigest


def day(t: int) -> date:
    return date.fromordinal(date(1970, 1, 1).toordinal() + int(t))


def iso(d: date, end: bool = False) -> str:
    return f"{d.isoformat()}T{'23:59:59' if end else '00:00:00'}Z"


def month_end(y: int, m: int) -> date:
    return date(y, m, calendar.monthrange(y, m)[1])


def file_asset(r: dict, title: str, what: str) -> dict:
    platform, instrument = SENSORS[r["name"].split("_")[3]]
    return {
        "href": hosted_url(r["url"]),
        "type": NETCDF_TYPE,
        "roles": ["data"],
        "title": title,
        "description": (f"{what} from {platform} {instrument}: NSIDC's NetCDF4 file, copied "
                        "byte for byte to this mirror (the item's via links name NSIDC's "
                        "originals). Root group: the CDR concentration, its standard deviation and "
                        "flags; group cdr_supplementary: the raw NASA Team and Bootstrap fields "
                        "and the surface-type mask."),
        "platform": platform,
        "instruments": [instrument],
        "created": r["date_created"] or None,
        "file:size": int(r["size"]),
        "file:checksum": md5_multihash(r["md5"]),
    }


def via_link(r: dict) -> dict:
    """Provenance: the NSIDC original a copied NetCDF was taken from."""
    return {"rel": "via", "href": r["url"], "type": NETCDF_TYPE,
            "title": f"NSIDC original of {r['name']}"}


# ---------------------------------------------------------------- items

def build_items(rows: list[dict], pole: str) -> list[dict]:
    p = POLE[pole]
    by_month: dict[tuple[int, int], dict] = defaultdict(lambda: {"daily": [], "monthly": None})
    for r in rows:
        d = day(r["time"])
        key = (d.year, d.month)
        if r["freq"] == "daily":
            by_month[key]["daily"].append(r)
        else:
            if by_month[key]["monthly"] is not None:
                raise SystemExit(f"two monthly files for {pole} {key}")
            by_month[key]["monthly"] = r
    bbox = p["bbox"]
    w, s, e, n = bbox
    geom = {"type": "Polygon", "coordinates": [[[w, s], [e, s], [e, n], [w, n], [w, s]]]}
    items = []
    for (y, m), g in sorted(by_month.items()):
        daily = sorted(g["daily"], key=lambda r: r["time"])
        monthly = g["monthly"]
        assets = {}
        if monthly is not None:
            assets["monthly"] = file_asset(monthly, f"Monthly mean NetCDF, {calendar.month_name[m]} {y} (NSIDC)",
                                           f"Monthly mean sea ice concentration of {calendar.month_name[m]} {y}")
        for r in daily:
            d = day(r["time"])
            assets[f"daily-{d.day:02d}"] = file_asset(r, f"Daily NetCDF, {d.isoformat()} (NSIDC)",
                                                      f"Daily sea ice concentration of {d.isoformat()}")
        sensors = sorted({r["name"].split("_")[3] for r in daily + ([monthly] if monthly else [])},
                         key=list(SENSORS).index)
        created = [r["date_created"] for r in daily + ([monthly] if monthly else []) if r["date_created"]]
        start = date(y, m, 1)
        end = month_end(y, m)
        props = {
            "datetime": None,
            "start_datetime": iso(start),
            "end_datetime": iso(end, end=True),
            "title": f"{p['region']} sea ice concentration, {calendar.month_name[m]} {y}",
            "platform": SENSORS[sensors[-1]][0] if len(sensors) == 1 else None,
            "constellation": None,
            "instruments": sorted({SENSORS[c][1] for c in sensors}),
            "nsidc:sensors": sensors,
            "nsidc:daily_files": len(daily),
            "nsidc:has_monthly": monthly is not None,
            "nsidc:first_day": day(daily[0]["time"]).isoformat() if daily else None,
            "nsidc:last_day": day(daily[-1]["time"]).isoformat() if daily else None,
            "created": max(created) if created else None,
            "proj:code": p["epsg"],
            "proj:shape": p["shape"],
            "proj:transform": p["transform"],
            "year": y,
            "month": m,
        }
        props = {k: v for k, v in props.items() if v is not None or k == "datetime"}
        items.append({
            "type": "Feature",
            "stac_version": "1.1.0",
            "stac_extensions": ITEM_EXT,
            "id": f"{pole}-{y}-{m:02d}",
            "collection": pole,
            "geometry": geom,
            "bbox": bbox,
            "properties": props,
            "links": [via_link(r) for r in ([monthly] if monthly else []) + daily],
            "assets": assets,
        })
    return items


def write_parquet(items: list[dict], out: Path) -> list[dict]:
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d) / "items.parquet"
        rustac.write_sync(str(tmp), {"type": "FeatureCollection", "features": items})
        if not out.exists() or out.read_bytes() != tmp.read_bytes():
            shutil.copyfile(tmp, out)
    return rustac.read_sync(str(out))["features"]


def clean(item: dict) -> dict:
    """An item read back from Parquet, as JSON: drop nulls rustac adds."""
    item = json.loads(json.dumps(item, default=str))
    item["properties"] = {k: v for k, v in item["properties"].items()
                          if v is not None or k == "datetime"}
    for a in item["assets"].values():
        for k in [k for k, v in a.items() if v is None]:
            del a[k]
    item.pop("collection", None)
    item["collection"] = item.get("collection") or None
    return item


# ---------------------------------------------------------------- tree

def subcatalog(cid: str, title: str, description: str, rel: str, depth: int, parent: str,
               updated: str, children: list[dict]) -> dict:
    return {
        "type": "Catalog",
        "stac_version": "1.1.0",
        "stac_extensions": [PORTOLAN],
        "id": cid,
        "title": title,
        "description": description,
        "updated": updated,
        "links": [
            {"rel": "root", "href": "../" * depth + "catalog.json", "type": "application/json",
             "title": "NOAA/NSIDC Sea Ice Concentration CDR, version 6"},
            {"rel": "parent", "href": parent, "type": "application/json"},
            {"rel": "self", "href": f"{PUBLIC_BASE}/{rel}", "type": "application/json"},
            {"rel": "describedby", "href": "./README.md", "type": "text/markdown", "title": "README"},
            {"rel": "agents", "href": "./AGENTS.md", "type": "text/markdown", "title": "Agent guide"},
            *children,
            *nav_links(rel),
        ],
    }


def write_tree(pole: str, items: list[dict], updated: str) -> list[dict]:
    """Decade and year subcatalogs and item JSON. Returns the collection's child links."""
    coll = CATALOG / pole
    for old in coll.glob("[12][0-9][0-9]0s"):
        shutil.rmtree(old)
    by_decade: dict[int, dict[int, list[dict]]] = defaultdict(lambda: defaultdict(list))
    for it in items:
        y = it["properties"]["year"]
        by_decade[y // 10 * 10][y].append(it)
    region = POLE[pole]["region"]
    decade_links = []
    for dec, years in sorted(by_decade.items()):
        dname = f"{dec}s"
        year_links = []
        for y, its in sorted(years.items()):
            ydir = coll / dname / str(y)
            item_links = []
            for it in its:
                iid = it["id"]
                doc = clean(it)
                doc["collection"] = pole
                doc["links"] = [
                    {"rel": "root", "href": "../../../../catalog.json", "type": "application/json"},
                    {"rel": "parent", "href": "../catalog.json", "type": "application/json"},
                    {"rel": "collection", "href": "../../../collection.json", "type": "application/json"},
                    {"rel": "self", "href": f"{PUBLIC_BASE}/{pole}/{dname}/{y}/{iid}/{iid}.json",
                     "type": "application/geo+json"},
                    {"rel": "cite-as", "href": DOI_URL, "type": "text/html", "title": "Dataset DOI"},
                    *[lk for lk in it["links"] if lk["rel"] == "via"],
                ]
                dump(ydir / iid / f"{iid}.json", doc)
                item_links.append({"rel": "item", "href": f"./{iid}/{iid}.json",
                                   "type": "application/geo+json", "title": it["properties"]["title"]})
            rel = f"{pole}/{dname}/{y}/catalog.json"
            readme, agents = docs.year_docs(pole, y, its)
            dump(ydir / "catalog.json", subcatalog(
                f"{pole}-{y}", f"{region} sea ice concentration, {y}",
                f"The {len(its)} monthly items of {y}: each links that month's daily and monthly "
                "NetCDFs, copied from NSIDC.", rel, 3, "../catalog.json", updated, item_links))
            (ydir / "README.md").write_text(readme)
            (ydir / "AGENTS.md").write_text(agents)
            year_links.append({"rel": "child", "href": f"./{y}/catalog.json",
                               "type": "application/json", "title": f"{region} {y}"})
        rel = f"{pole}/{dname}/catalog.json"
        readme, agents = docs.decade_docs(pole, dec, years)
        dump(coll / dname / "catalog.json", subcatalog(
            f"{pole}-{dname}", f"{region} sea ice concentration, the {dname}",
            f"The years {min(years)} to {max(years)}, one subcatalog per year.",
            rel, 2, "../collection.json", updated, year_links))
        (coll / dname / "README.md").write_text(readme)
        (coll / dname / "AGENTS.md").write_text(agents)
        decade_links.append({"rel": "child", "href": f"./{dname}/catalog.json",
                             "type": "application/json", "title": f"{region}, the {dname}"})
    return decade_links


# ---------------------------------------------------------------- collection

def local_file_fields(path: Path, tracked: dict | None) -> dict:
    if path.exists():
        return {"file:size": path.stat().st_size, "file:checksum": sha256_multihash(path)}
    if tracked and "file:size" in tracked:
        return {k: tracked[k] for k in ("file:size", "file:checksum") if k in tracked}
    return {}


def overview_plan(pole: str, rows: list[dict]) -> dict[str, dict]:
    """The overviews per pole: latest month, latest and first minimum month, and their change."""
    monthly = sorted((r for r in rows if r["freq"] == "monthly"), key=lambda r: r["time"])
    mm = POLE[pole]["minimum_month"]
    minima = [r for r in monthly if day(r["time"]).month == mm]
    first = [r for r in minima if day(r["time"]).year == FIRST_FULL_YEAR]
    plan = {"latest": monthly[-1], "minimum-latest": minima[-1], "minimum-first": first[0]}
    out = {k: {"row": r, "label": day(r["time"]).strftime("%Y-%m")} for k, r in plan.items()}
    # The change from the first to the newest minimum month (make_overview.py --since).
    out["change"] = {"row": minima[-1], "base": first[0],
                     "label": f"change-{out['minimum-first']['label']}-{out['minimum-latest']['label']}"}
    return out


STYLE_TEXT = {
    "latest": ("Latest month", "the newest monthly mean ({month})"),
    "minimum-latest": ("{minlabel} {year}", "the monthly mean of {month}, the newest year's "
                       "{minlabel}, the month of the annual extent minimum"),
    "minimum-first": ("{minlabel} {year}", "the monthly mean of {month}, the first full year's "
                      "{minlabel}, to compare with the newest one"),
}
STYLE_NAMES = {"latest": "latest-month", "minimum-latest": "minimum-latest",
               "minimum-first": "minimum-first", "change": "minimum-change"}


def change_months(label: str) -> tuple[str, str]:
    """('September 1979', 'September 2026') from 'change-1979-09-2026-09'."""
    parts = label.split("-")[1:]
    a, b = (date(int(parts[i]), int(parts[i + 1]), 1) for i in (0, 2))
    return (f"{calendar.month_name[a.month]} {a.year}", f"{calendar.month_name[b.month]} {b.year}")


def style_doc(pole: str, key: str, label: str) -> tuple[str, dict, str]:
    p = POLE[pole]
    url = f"{PUBLIC_BASE}/{pole}/overviews/{pole}-{label}.tif"
    if key == "change":
        first, latest = change_months(label)
        title = f"{p['minimum_label']} ice change since {first[-4:]}"
        desc = (f"Where the monthly mean of {first} and of {latest} had sea ice (15 % or more): "
                "red where it was ice then and open water now, amber where it was open water then "
                "and ice now, a pale class colour where it was ice in both and the open-water colour "
                "where it was open in both; land, lakes and cells with no data in either month are "
                "transparent. Needs maplibre-cog-protocol for the cog:// source.")
        name = f"{p['region']} sea ice, {first} against {latest}"
        return title, _style(url, name, desc), desc
    y, m = label.split("-")
    month = f"{calendar.month_name[int(m)]} {y}"
    title_t, desc_t = STYLE_TEXT[key]
    title = title_t.format(minlabel=p["minimum_label"], year=y)
    desc = ("Monthly sea ice concentration in seven classes (open water below 15 %, then 15-30, "
            f"30-50, 50-70, 70-85, 85-95 and 95-100 %), {p['palette_note']}; land and lakes are "
            f"transparent. Shows {desc_t.format(month=month, minlabel=p['minimum_label'])}. "
            "Needs maplibre-cog-protocol for the cog:// source.")
    return title, _style(url, f"{p['region']} sea ice concentration, {month}", desc), desc


def _style(url: str, name: str, desc: str) -> dict:
    return {
        "version": 8,
        "name": name,
        "sources": {"concentration": {
            "type": "raster", "url": f"cog://{url}", "tileSize": 256, "maxzoom": 5,
            "attribution": "NOAA/NSIDC Sea Ice Concentration CDR v6, doi:10.7265/b18j-z797"}},
        "layers": [{"id": "concentration", "type": "raster", "source": "concentration",
                    "paint": {"raster-resampling": "nearest"}}],
        "metadata": {"description": desc},
    }


def collection_doc(pole: str, rows: list[dict], items: list[dict], children: list[dict],
                   updated: str, source_updated: str, summaries: dict, tracked: dict | None) -> dict:
    p = POLE[pole]
    coll = CATALOG / pole
    tracked_assets = (tracked or {}).get("assets", {})
    daily = [r for r in rows if r["freq"] == "daily"]
    start = day(min(r["time"] for r in daily))
    end = day(max(r["time"] for r in daily))
    assets = {}
    for freq in ("daily", "monthly"):
        s = summaries[freq]
        key = f"zarr-{freq}"
        assets[key] = {
            "href": f"./references/{freq}.json",
            "type": "application/json",
            "roles": ["data", "index"],
            "title": f"Virtual Zarr store, {freq} ({s['files']} NetCDFs, kerchunk references)",
            "description": (
                f"Kerchunk version 1 reference file: one Zarr v2 dataset over every {freq} NetCDF "
                f"of the {p['hemisphere']} ({docs.ymd(s['first'])} to {docs.ymd(s['last'])}), dimensions (time, y, x) "
                f"= ({s['files']}, {s['grid'][0]}, {s['grid'][1]}). Each chunk is a byte range in "
                "this mirror's byte-for-byte copy of NSIDC's file on data.source.coop, read by "
                "HTTP range request (CORS enabled, so browsers can read it too). Open it with "
                "xarray (engine='kerchunk') or fsspec's reference file system; see AGENTS.md."),
            "nsidc:variables": s["variables"],
            **local_file_fields(coll / "references" / f"{freq}.json", tracked_assets.get(key)),
        }
    assets["items"] = {
        "href": "./items.parquet",
        "type": "application/vnd.apache.parquet",
        "roles": ["collection-mirror"],
        "title": "Item index (stac-geoparquet)",
        "description": "One row per item (pole and calendar month), with every NetCDF asset.",
        **local_file_fields(coll / "items.parquet", tracked_assets.get("items")),
    }
    plan = overview_plan(pole, rows)
    style_assets = {}
    for i, (key, o) in enumerate(plan.items()):
        label = o["label"]
        path = coll / "overviews" / f"{pole}-{label}.tif"
        prev = tracked_assets.get(f"overview-{key}")
        if prev and not prev["href"].endswith(f"{pole}-{label}.tif"):
            prev = None  # a new month: the tracked size and checksum describe the old file
        grid = ("8-bit RGBA, Web Mercator at zoom 5 (4,892 m), nearest-neighbour from the 25 km "
                "grid. Web Mercator stops at 85.05 degrees. Made by tools/make_overview.py")
        if key == "change":
            first, latest = change_months(label)
            fy, fm, ly, lm = (int(v) for v in label.split("-")[1:])
            title_a = f"Overview COG, ice change {first} to {latest}"
            desc_a = (f"Ice (15 % or more) in {first} against {latest} in four classes (lost, "
                      f"gained, ice in both, open in both) as {grid} from {o['base']['name']} "
                      f"and {o['row']['name']}.")
            start_m, end_m = date(fy, fm, 1), month_end(ly, lm)
        else:
            y, m = (int(v) for v in label.split("-"))
            month = f"{calendar.month_name[m]} {y}"
            title_a = f"Overview COG, {month}"
            desc_a = (f"Monthly concentration of {month} in seven classes as {grid} "
                      f"from {o['row']['name']}.")
            start_m, end_m = date(y, m, 1), month_end(y, m)
        assets[f"overview-{key}"] = {
            "href": f"./overviews/{pole}-{label}.tif",
            "type": COG_TYPE,
            "roles": ["visual", "overview"],
            "title": title_a,
            "description": desc_a,
            "start_datetime": iso(start_m),
            "end_datetime": iso(end_m, end=True),
            "proj:code": "EPSG:3857",
            **local_file_fields(path, prev),
        }
        title, sdoc, desc = style_doc(pole, key, label)
        sname = STYLE_NAMES[key]
        dump(coll / "styles" / f"{sname}.json", sdoc)
        style_assets[f"style-{sname}"] = {
            "href": f"./styles/{sname}.json",
            "type": STYLE_TYPE,
            "roles": ["style", "default"] if i == 0 else ["style"],
            "title": title,
            "description": desc,
            **local_file_fields(coll / "styles" / f"{sname}.json", None),
        }
    assets.update(style_assets)
    assets["thumbnail"] = {
        "href": "./thumbnail.png",
        "type": "image/png",
        "roles": ["thumbnail"],
        "title": "Thumbnail",
        "description": (f"The default style (the newest month) over {THUMBNAIL_SECTOR[pole]}, "
                        "on Esri's World Dark Gray canvas."),
        **local_file_fields(coll / "thumbnail.png", tracked_assets.get("thumbnail")),
    }
    anc = ANCILLARY[pole]
    assets["ancillary"] = {
        "href": hosted_url(f"{UPSTREAM}/ancillary/{anc['name']}"),
        "type": NETCDF_TYPE,
        "roles": ["metadata"],
        "title": "Ancillary grid file (NSIDC): latitude, longitude, surface type, pole-hole masks",
        "description": ("NSIDC's ancillary NetCDF for this grid: cell-centre latitude and "
                        "longitude, the surface-type mask, the land-adjacency field, the "
                        "monthly invalid-ice mask and the pole-hole bitmask per sensor. Copied byte "
                        "for byte; the collection's via link names NSIDC's original."),
        "file:size": anc["size"],
        "file:checksum": md5_multihash(anc["md5"]),
    }
    platforms = sorted({SENSORS[r["name"].split("_")[3]][0] for r in rows})
    instruments = sorted({SENSORS[r["name"].split("_")[3]][1] for r in rows})
    first_y, last_y = items[0]["properties"]["year"], items[-1]["properties"]["year"]
    desc = docs.collection_description(pole, summaries)
    links = [
        {"rel": "root", "href": "../catalog.json", "type": "application/json",
         "title": "NOAA/NSIDC Sea Ice Concentration CDR, version 6"},
        {"rel": "parent", "href": "../catalog.json", "type": "application/json"},
        {"rel": "self", "href": f"{PUBLIC_BASE}/{pole}/collection.json", "type": "application/json"},
        {"rel": "via", "href": f"{UPSTREAM}/ancillary/{anc['name']}", "type": NETCDF_TYPE,
         "title": "NSIDC original of the ancillary grid file"},
        {"rel": "describedby", "href": "./README.md", "type": "text/markdown", "title": "Collection README"},
        {"rel": "agents", "href": "./AGENTS.md", "type": "text/markdown", "title": "Collection agent guide"},
        {"rel": "via", "href": LANDING, "type": "text/html",
         "title": "NSIDC data set page for G02202 version 6"},
        {"rel": "canonical", "href": UPSTREAM_COLLECTION, "type": "application/json",
         "title": "NSIDC's own STAC collection for this data set (both poles)"},
        {"rel": "related", "href": f"{UPSTREAM}/{pole}/", "type": "text/html",
         "title": f"The {pole} folder on NSIDC's HTTPS server (daily, monthly, aggregate, checksums)"},
        {"rel": "related",
         "href": "https://nsidc.org/sites/default/files/documents/user-guide/g02202-v006-userguide.pdf",
         "type": "application/pdf", "title": "User guide, G02202 version 6 (NSIDC)"},
        {"rel": "related",
         "href": "https://nsidc.org/sites/default/files/documents/technical-reference/cdrp-atbd-rev12-sea-ice-concentration-final.pdf",
         "type": "application/pdf", "title": "Climate Algorithm Theoretical Basis Document, revision 12 (NSIDC)"},
        *LICENSE_LINKS,
        {"rel": "cite-as", "href": DOI_URL, "type": "text/html", "title": "Dataset DOI"},
        *children,
        *nav_links(f"{pole}/collection.json"),
    ]
    return {
        "type": "Collection",
        "stac_version": "1.1.0",
        "stac_extensions": COLL_EXT,
        "id": pole,
        "title": p["title"],
        "description": desc,
        "keywords": ["sea ice", "sea ice concentration", "sea ice extent", "climate data record",
                     "passive microwave", p["region"], "cryosphere", "NOAA", "NSIDC", "Zarr",
                     "kerchunk"],
        "license": "other",
        "providers": PROVIDERS,
        "extent": {
            "spatial": {"bbox": [p["bbox"]]},
            "temporal": {"interval": [[iso(start), iso(end, end=True)]]},
        },
        "summaries": {
            "platform": platforms,
            "instruments": instruments,
            "proj:code": [p["epsg"]],
            "nsidc:sensors": [c for c in SENSORS if any(r["name"].split("_")[3] == c for r in rows)],
            "year": {"minimum": first_y, "maximum": last_y},
        },
        "sci:doi": "10.7265/b18j-z797",
        "sci:citation": CITATION,
        "updated": updated,
        "nsidc:source_updated": source_updated,
        "assets": assets,
        "links": links,
    }


# ---------------------------------------------------------------- main

def fetch(url: str, out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(url, timeout=120) as r:
        out.write_bytes(r.read())


def write_block(path: Path, block: str, start: str, end: str) -> None:
    """Replace the generated block, from the start marker to the end marker, in a hand-written file."""
    text = path.read_text()
    a = text.index(start)
    b = text.index(end, a) + len(end)
    path.write_text(text[:a] + block + text[b:])


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--from-published", action="store_true",
                    help="read the scan state the published catalog was built from")
    a = ap.parse_args()
    if a.from_published:
        fetch(f"{PUBLIC_BASE}/sync/files.parquet", FILES)
        fetch(f"{PUBLIC_BASE}/sync/sync.json", SYNC)
    rows_all = pq.read_table(FILES).to_pylist()
    sync = json.loads(SYNC.read_text())
    updated = sync["synced"]
    all_items = []
    for pole in POLES:
        rows = [r for r in rows_all if r["pole"] == pole]
        sel_meta = json.loads(rows[-1]["meta"])[""]["zattrs"]
        POLE[pole]["bbox"] = [-180.0, round(float(sel_meta["geospatial_lat_min"][0] if isinstance(sel_meta["geospatial_lat_min"], list) else sel_meta["geospatial_lat_min"]), 4),
                              180.0, round(float(sel_meta["geospatial_lat_max"][0] if isinstance(sel_meta["geospatial_lat_max"], list) else sel_meta["geospatial_lat_max"]), 4)]
        summaries = {}
        for freq in ("daily", "monthly"):
            doc, s = build_refs.build([r for r in rows if r["freq"] == freq], pole, freq)
            out = CATALOG / pole / "references" / f"{freq}.json"
            out.parent.mkdir(parents=True, exist_ok=True)
            text = json.dumps(doc, separators=(",", ":"), sort_keys=True)
            if not out.exists() or out.read_text() != text:
                out.write_text(text)
            summaries[freq] = s
        items = build_items(rows, pole)
        items = write_parquet(items, CATALOG / pole / "items.parquet")
        children = write_tree(pole, items, updated)
        source_updated = max(r["mtime"] for r in rows).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        cpath = CATALOG / pole / "collection.json"
        tracked = json.loads(cpath.read_text()) if cpath.exists() else None
        dump(cpath, collection_doc(pole, rows, items, children, updated, source_updated,
                                   summaries, tracked))
        (CATALOG / pole / "README.md").write_text(docs.collection_readme(pole, summaries, items))
        all_items += items
        print(f"{pole}: {len(items)} items, " + ", ".join(
            f"{f} {s['files']} files {s['first']}..{s['last']}" for f, s in summaries.items()))
    # One sensor table for both poles in the root README: per sensor, its first
    # and last month in either pole (one pole can be a month ahead of the other).
    all_items.sort(key=lambda it: it["properties"]["start_datetime"])
    write_block(CATALOG / "README.md", docs.root_sensor_block(all_items),
                "<!-- sensors:start", "<!-- sensors:end -->")
    root = json.loads((CATALOG / "catalog.json").read_text())
    root["updated"] = updated
    dump(CATALOG / "catalog.json", root)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
