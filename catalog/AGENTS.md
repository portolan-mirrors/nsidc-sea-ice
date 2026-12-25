# AGENTS.md: NOAA/NSIDC Sea Ice Concentration CDR, version 6

Every claim here is quoted from NSIDC's
[user guide](https://nsidc.org/sites/default/files/documents/user-guide/g02202-v006-userguide.pdf)
or measured from the data, and the examples run in this repository's weekly docs check.

## What this catalog holds

The root is <https://data.source.coop/portolan-mirrors/nsidc-sea-ice/catalog.json>. Two
collections, one per pole, each with:

- `references/daily.json` and `references/monthly.json`: kerchunk reference files that
  open the pole's whole daily or monthly record as one xarray dataset. The chunks are
  read from this mirror's byte-for-byte copies of NSIDC's NetCDFs, under
  `<pole>/netcdf/` on data.source.coop (NSIDC's originals are on
  noaadata.apps.nsidc.org, which sends no CORS headers).
- `items.parquet`: one row per pole and calendar month, with the month's NetCDF links,
  sizes and NSIDC MD5 checksums. The same items are in the decade and year subcatalogs.
- four overview COGs and styles (three months and a change map), for the data browser only.

Start with the collection guide: [north](north/AGENTS.md) or [south](south/AGENTS.md).

## How to read it

Open a store with xarray. Install `xarray`, `kerchunk`, `fsspec`, `aiohttp` and `zarr`:

```python
import aiohttp  # noqa: F401  (the "kerchunk" engine reads https chunks through aiohttp)
import kerchunk  # noqa: F401  (provides xarray's "kerchunk" engine)
import xarray as xr

url = "https://data.source.coop/portolan-mirrors/nsidc-sea-ice/south/references/monthly.json"
ds = xr.open_dataset(url, engine="kerchunk", storage_options={"remote_protocol": "https"})
print(ds.cdr_seaice_conc_monthly.dims, str(ds.time.values[0])[:10])
```

```text
('time', 'y', 'x') 1978-11-01
```

Query the item index with DuckDB, for example the months with no monthly file yet:

```sql
SELECT id, "nsidc:daily_files" AS days
FROM read_parquet(['https://data.source.coop/portolan-mirrors/nsidc-sea-ice/north/items.parquet',
                   'https://data.source.coop/portolan-mirrors/nsidc-sea-ice/south/items.parquet'])
WHERE NOT "nsidc:has_monthly"
ORDER BY id;
```

## Join keys

The two poles are separate grids and share no cells. Join their stores on `time` (the
same day, or the first day of the same month): a global extent or area is the north
value plus the south value. In the item index, `year` and `month` join the two poles'
rows; ids are `<pole>-<YYYY>-<MM>`.

## Quirks that produce silently wrong answers

- Read the NetCDFs and chunks from this mirror, not from NSIDC: data.source.coop sends
  `Access-Control-Allow-Origin: *`, so browsers can read them, and NSIDC's server sends
  no CORS headers.
- Each pole is on its own polar stereographic grid with the Hughes 1980 ellipsoid
  (EPSG:3411 north, EPSG:3412 south; user guide, table 12), not WGS 84 and not the
  WGS 84 polar stereographic EPSG:3413 or EPSG:3976. The grid is not equal area, so weight cells by their
  true area; the collection guides show how.
- A concentration of 15 % or more is the threshold "commonly used to define the ice
  edge" and that "can be used to easily quantify the total extent" (user guide,
  section 1.3.4.2): the recipes count the true area of the cells at or above it.

## Structure

Structural links are relative; every catalog, collection and item also carries an
absolute `self` link. Collections contain decade subcatalogs, then year subcatalogs,
then one item per month.
