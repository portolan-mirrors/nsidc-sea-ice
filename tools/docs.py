"""Generated documentation: collection descriptions, collection READMEs and subcatalog docs.

Every claim is quoted or paraphrased from NSIDC's user guide (UG, linked
below) or the data set page, or computed from the scan state. Counts and
dates are generated at each sync, never written by hand.
"""
from __future__ import annotations

from collections import Counter

from common import (DOI_URL, LANDING, PUBLIC_BASE, UPSTREAM,
                    browser_url, nav_markdown)
from meta import POLE, SENSORS

UG = "https://nsidc.org/sites/default/files/documents/user-guide/g02202-v006-userguide.pdf"
ATBD = "https://nsidc.org/sites/default/files/documents/technical-reference/cdrp-atbd-rev12-sea-ice-concentration-final.pdf"
DATAGOV = ("https://catalog.data.gov/dataset/"
           "noaa-nsidc-climate-data-record-of-passive-microwave-sea-ice-concentration-version-6")
NRT = "https://nsidc.org/data/g10016"


def ymd(token: str) -> str:
    if len(token) == 8:
        return f"{token[:4]}-{token[4:6]}-{token[6:]}"
    return f"{token[:4]}-{token[4:]}"


def collection_description(pole: str, s: dict) -> str:
    p = POLE[pole]
    d, m = s["daily"], s["monthly"]
    return (
        f"Daily and monthly sea ice concentration for the {p['hemisphere']} from NOAA/NSIDC's "
        "passive microwave Climate Data Record, version 6 "
        f"([G02202]({LANDING})), on the 25 km {p['grid_name']} grid ({p['epsg']}). "
        f"The record runs from {ymd(d['first'])} to {ymd(d['last'])} (daily) and "
        f"{ymd(m['first'])} to {ymd(m['last'])} (monthly). Two virtual Zarr stores "
        "(kerchunk references) open the whole daily or monthly record as one dataset and "
        "read each chunk from this mirror's byte-for-byte copies of NSIDC's NetCDF files; "
        "one item per calendar month links those files with their NSIDC MD5 checksums. Read [AGENTS.md](AGENTS.md) "
        "before querying."
    )


def store_table(pole: str, s: dict) -> str:
    rows = []
    for freq in ("daily", "monthly"):
        x = s[freq]
        rows.append(
            f"| [{freq}](references/{freq}.json) | {x['files']:,} | "
            f"{ymd(x['first'])} | {ymd(x['last'])} | {x['netcdf_bytes'] / 1e9:,.2f} |")
    return "\n".join([
        "| Store | NetCDF files | First | Last | NetCDF GB at NSIDC |",
        "|---|---:|---|---|---:|",
        *rows,
    ])


def sensor_table(items: list[dict]) -> str:
    first, last, months = {}, {}, Counter()
    for it in items:
        for c in it["properties"]["nsidc:sensors"]:
            k = it["properties"]["start_datetime"][:7]
            first.setdefault(c, k)
            last[c] = k
            months[c] += 1
    rows = [f"| `{c}` | {SENSORS[c][0]} | {SENSORS[c][1]} | {first[c]} | {last[c]} |"
            for c in SENSORS if c in first]
    return "\n".join(["| Code | Platform | Instrument | First month | Last month |",
                      "|---|---|---|---|---|", *rows])


def decade_table(pole: str, items: list[dict]) -> str:
    dec = Counter(it["properties"]["year"] // 10 * 10 for it in items)
    return "Items by decade: " + ", ".join(
        f"[{d}s]({d}s/README.md) ({n})" for d, n in sorted(dec.items())) + "."


def missing_days(items: list[dict]) -> list[str]:
    """Days between the first and the last daily file that have no daily file."""
    from datetime import date, timedelta
    have = set()
    for it in items:
        for k in it["assets"]:
            if k.startswith("daily-"):
                have.add(f"{it['properties']['start_datetime'][:8]}{k[6:]}")
    if not have:
        return []
    d, end = date.fromisoformat(min(have)), date.fromisoformat(max(have))
    out = []
    while d <= end:
        if d.isoformat() not in have:
            out.append(d.isoformat())
        d += timedelta(days=1)
    return out


ROOT_README = "../README.md"


def schema_lines(pole: str, s: dict) -> list[str]:
    daily = ", ".join(f"`{v}`" for v in s["daily"]["variables"])
    monthly = ", ".join(f"`{v}`" for v in s["monthly"]["variables"])
    p = POLE[pole]
    return [
        f"- Daily store, dimensions (time, y, x) = ({s['daily']['files']:,}, "
        f"{p['shape'][0]}, {p['shape'][1]}): {daily}.",
        f"- Monthly store, ({s['monthly']['files']:,}, {p['shape'][0]}, {p['shape'][1]}): "
        f"{monthly}.",
        "- Both: `sensor` (the code of each time step's file), `time`, `y`, `x` (cell "
        "centres in metres on the grid) and `crs` (the grid mapping, with `proj4text` and "
        "`crs_wkt`).",
        "- " + p["schema_note"],
    ]


def collection_readme(pole: str, s: dict, items: list[dict]) -> str:
    """The collection README. What both poles share (the method, the variable
    meanings, the sensors, the common limitations and the full citation) is in
    the root README, once."""
    p = POLE[pole]
    gaps = missing_days(items)
    rel = f"{pole}/collection.json"
    missing_monthly = [it["id"] for it in items if not it["properties"]["nsidc:has_monthly"]]
    return "\n".join([
        f"# {p['title']}",
        "",
        nav_markdown(rel),
        "",
        "<!-- Generated by tools/assemble.py (tools/docs.py). Edit the generator, not this file. -->",
        "",
        collection_description(pole, s),
        "",
        f"## The {p['region']} record",
        "",
        p["story"],
        "",
        f"The method and the satellites: [catalog README]({ROOT_README}#how-nsidc-makes-it).",
        "",
        "## What is in this collection",
        "",
        store_table(pole, s),
        "",
        f"The reference files point into this mirror's copy of [NSIDC's {pole} folder]"
        f"({UPSTREAM}/{pole}/), at `{pole}/netcdf/` beside this collection: the same bytes, "
        "checked against NSIDC's MD5, on a host that sends CORS headers. "
        f"One STAC item per calendar month ({len(items):,} items, by decade and then year) "
        "links that month's monthly NetCDF and each daily NetCDF with its size and NSIDC's "
        "MD5; `items.parquet` holds the same items as stac-geoparquet.",
        "",
        decade_table(pole, items),
        "",
        f"The overviews and styles show the newest month, the newest {p['minimum_label']} "
        f"and {p['minimum_label']} 1979 in seven concentration classes ({p['palette_note']}), "
        f"and a fourth map of where the newest {p['minimum_label']} has lost or gained ice "
        f"against {p['minimum_label']} 1979.",
        "",
        "### Schema",
        "",
        *schema_lines(pole, s),
        "",
        f"Flag and fill decoding: [Variables]({ROOT_README}#variables).",
        "",
        "## Quickstart",
        "",
        "```python",
        'import aiohttp  # noqa: F401  (the "kerchunk" engine reads https chunks through aiohttp)',
        'import kerchunk  # noqa: F401  (provides xarray\'s "kerchunk" engine)',
        "import xarray as xr",
        "",
        f'url = "{PUBLIC_BASE}/{pole}/references/monthly.json"',
        'ds = xr.open_dataset(url, engine="kerchunk", storage_options={"remote_protocol": "https"})',
        f"low = ds.cdr_seaice_conc_monthly.sel(time=\"{p['quick'][0]}\")  # {p['quick'][1]}",
        'print("valid cells", int(low.notnull().sum()), "with ice (15 % or more)", int((low >= 0.15).sum()))',
        "# low.plot() draws the month (needs matplotlib)",
        "```",
        "",
        "```text",
        p["quick"][2],
        "```",
        "",
        f"The [agent guide](AGENTS.md) has {p['agents_teaser']}.",
        "",
        "## Known limitations",
        "",
        *[f"- {x}" for x in p["limitations"]],
        ("- Days with no daily file at NSIDC: " + ", ".join(gaps) + ".") if gaps else
        "- Every day from the first to the last daily file has a file.",
        ("- Months with daily files but no monthly file yet: "
         + ", ".join(f"`{i}`" for i in missing_monthly) + ".") if missing_monthly else
        "- Every month with daily files also has a monthly file.",
        f"- [Both poles]({ROOT_README}#known-limitations): the 1987-88 gap, accuracy, sensor "
        "changes.",
        "",
        "## License, citation and provenance",
        "",
        "A U.S. Government work ([data.gov](" + DATAGOV + ")); cite "
        f"[doi:10.7265/b18j-z797]({DOI_URL}) ([full citation]({ROOT_README}#license-and-citation)). "
        "Each NetCDF was checked against NSIDC's MD5 manifest when scanned; the "
        "[source repository](https://github.com/portolan-mirrors/nsidc-sea-ice) describes the "
        "daily sync.",
        "",
    ])


def root_sensor_block(items: list[dict]) -> str:
    """The sensor table in the root README, between its markers."""
    return "\n".join(["<!-- sensors:start (generated by tools/assemble.py) -->", "",
                      sensor_table(items), "", "<!-- sensors:end -->"])


def year_docs(pole: str, year: int, items: list[dict]) -> tuple[str, str]:
    p = POLE[pole]
    rel = f"{pole}/{year // 10 * 10}s/{year}/catalog.json"
    rows = "\n".join(
        f"| [{it['id']}]({it['id']}/{it['id']}.json) | {it['properties']['nsidc:daily_files']} | "
        f"{'yes' if it['properties']['nsidc:has_monthly'] else 'not yet'} | "
        f"{', '.join(it['properties']['nsidc:sensors'])} |"
        for it in items)
    readme = "\n".join([
        f"# {p['region']} sea ice concentration, {year}",
        "",
        nav_markdown(rel),
        "",
        f"The monthly items of {year} for the {p['hemisphere']}. Each links that month's "
        "NetCDFs, copied from NSIDC. See the [collection README](../../README.md) for the "
        "variables, license and limitations, and the [agent guide](AGENTS.md) before querying.",
        "",
        "| Item | Daily files | Monthly file | Sensors |",
        "|---|---:|---|---|",
        rows,
        "",
    ])
    agents = "\n".join([
        f"# Agent guide: {p['region']} sea ice, {year}",
        "",
        "The item JSON here is generated from the collection's `items.parquet`. To read the "
        "data, open the collection's virtual Zarr store (see the collection's "
        "[agent guide](../../AGENTS.md)) rather than these files one by one. Each month's "
        "daily file count and monthly NetCDF link:",
        "",
        "```sql",
        "SELECT id, \"nsidc:daily_files\" AS days, assets.monthly.href AS monthly",
        f"FROM read_parquet('{PUBLIC_BASE}/{pole}/items.parquet')",
        f"WHERE year = {year}",
        "ORDER BY id;",
        "```",
        "",
    ])
    return readme, agents


def decade_docs(pole: str, decade: int, years: dict[int, list[dict]]) -> tuple[str, str]:
    p = POLE[pole]
    rel = f"{pole}/{decade}s/catalog.json"
    rows = "\n".join(
        f"| [{y}]({browser_url(f'{pole}/{decade}s/{y}/catalog.json')}) | {len(its)} | "
        f"{sum(i['properties']['nsidc:daily_files'] for i in its)} | [README]({y}/README.md) |"
        for y, its in sorted(years.items()))
    readme = "\n".join([
        f"# {p['region']} sea ice concentration, the {decade}s",
        "",
        nav_markdown(rel),
        "",
        f"One subcatalog per year of the {decade}s for the {p['hemisphere']}. See the "
        "[collection README](../README.md) and this folder's [agent guide](AGENTS.md).",
        "",
        "| Year | Monthly items | Daily files | Docs |",
        "|---|---:|---:|---|",
        rows,
        "",
    ])
    agents = "\n".join([
        f"# Agent guide: {p['region']} sea ice, the {decade}s",
        "",
        "Generated from the collection's `items.parquet`. Read the collection's "
        "[agent guide](../AGENTS.md) for the stores and recipes. To count the decade's "
        "daily files per year:",
        "",
        "```sql",
        "SELECT year, sum(\"nsidc:daily_files\") AS daily_files",
        f"FROM read_parquet('{PUBLIC_BASE}/{pole}/items.parquet')",
        f"WHERE year BETWEEN {decade} AND {decade + 9}",
        "GROUP BY year ORDER BY year;",
        "```",
        "",
    ])
    return readme, agents
