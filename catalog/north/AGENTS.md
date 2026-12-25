# Agent guide: sea ice concentration, Northern Hemisphere

Every claim here is quoted from NSIDC's [user guide](https://nsidc.org/sites/default/files/documents/user-guide/g02202-v006-userguide.pdf)
(UG) or measured from the data, and every example below runs against the published
files in this repository's scheduled docs check. The collection's
[README](README.md) has the schema and the current record span; the
[catalog README](../README.md#variables) decodes the variables and lists the sensors.

## Pick the access path

| You want | Open |
|---|---|
| A time series, a climatology, any computation over many days or months | the virtual Zarr store, `references/monthly.json` or `references/daily.json` |
| One month's files, their checksums, or which sensor made them | `items.parquet` (DuckDB) or the item JSON |
| One NetCDF as NSIDC made it | the item's asset `href`: this mirror's byte-for-byte copy (the item's `via` link is NSIDC's original) |

The stores are kerchunk reference files. xarray reads them with the `kerchunk` engine
(the `kerchunk`, `fsspec`, `aiohttp`, `zarr` and `xarray` packages); each chunk is one
cell grid of one day or month, fetched by HTTP range request from this mirror's copy of NSIDC's file. Opening a
store downloads its whole reference file once (its `file:size` is in
`collection.json`); the daily one is the larger by far.

## Recipes

The September monthly-mean extent for every year to 2025, the area of cells at or
above 15 % concentration. The grid is polar stereographic with true scale at 70 N
(UG, section 1.4.2), so weight each cell by its true area, 625 km2 divided by the
map's areal scale factor at the cell centre:

```python
import aiohttp  # noqa: F401  (the "kerchunk" engine reads https chunks through aiohttp)
import kerchunk  # noqa: F401  (provides xarray's "kerchunk" engine)
import numpy as np
import pyproj
import xarray as xr

url = "https://data.source.coop/portolan-mirrors/nsidc-sea-ice/north/references/monthly.json"
ds = xr.open_dataset(url, engine="kerchunk", storage_options={"remote_protocol": "https"})

proj = pyproj.Proj(ds.crs.attrs["proj4text"])
x, y = np.meshgrid(ds.x.values, ds.y.values)
lon, lat = proj(x, y, inverse=True)
cell_area = xr.DataArray(625.0 / proj.get_factors(lon, lat).areal_scale, dims=("y", "x"))

sept = ds.cdr_seaice_conc_monthly.sel(time=ds.time.dt.month == 9).sel(time=slice("1979", "2025"))
extent = (cell_area.where(sept >= 0.15).sum(("y", "x")) / 1e6).load()  # million km2
for year, value in zip(extent.time.dt.year.values, extent.values):
    print(year, f"{value:.2f}")
```

```text
1979 7.43
1980 8.18
1981 7.63
1982 7.79
1983 7.97
1984 7.73
1985 7.37
1986 7.91
1987 7.79
1988 7.83
1989 7.32
1990 6.56
1991 6.89
1992 7.89
1993 6.81
1994 7.51
1995 6.41
1996 8.14
1997 7.01
1998 6.95
1999 6.69
2000 6.58
2001 6.96
2002 6.19
2003 6.36
2004 6.25
2005 5.77
2006 6.14
2007 4.48
2008 4.90
2009 5.62
2010 5.19
2011 4.73
2012 3.73
2013 5.47
2014 5.43
2015 4.92
2016 5.01
2017 4.98
2018 4.98
2019 4.55
2020 4.23
2021 5.23
2022 5.14
2023 4.56
2024 4.47
2025 4.96
```

The slice stops at 2025 so the stated output stays fixed; widen it to include newer
Septembers. These numbers come from the CDR's monthly mean concentration. NSIDC's
[Sea Ice Index](https://nsidc.org/data/g02135) is a different product with its own
method, so its September extents differ from these.

The daily minimum of 2025, with the sensor that observed it, from the daily store:

```python
import aiohttp  # noqa: F401  (the "kerchunk" engine reads https chunks through aiohttp)
import kerchunk  # noqa: F401  (provides xarray's "kerchunk" engine)
import numpy as np
import pyproj
import xarray as xr

url = "https://data.source.coop/portolan-mirrors/nsidc-sea-ice/north/references/daily.json"
ds = xr.open_dataset(url, engine="kerchunk", storage_options={"remote_protocol": "https"})
proj = pyproj.Proj(ds.crs.attrs["proj4text"])
x, y = np.meshgrid(ds.x.values, ds.y.values)
lon, lat = proj(x, y, inverse=True)
cell_area = xr.DataArray(625.0 / proj.get_factors(lon, lat).areal_scale, dims=("y", "x"))

days = ds.cdr_seaice_conc.sel(time=slice("2025-08-15", "2025-10-15"))
extent = (cell_area.where(days >= 0.15).sum(("y", "x")) / 1e6).load()
low = extent.idxmin().dt.strftime("%Y-%m-%d").item()
print("minimum", low, f"{extent.min().item():.2f} million km2")
print("sensor", ds.sensor.sel(time=low).item())
```

```text
minimum 2025-09-17 4.60 million km2
sensor am2
```

Which NetCDFs make up a month, with their sizes and NSIDC's MD5 (as a multihash,
`d50110` + hex):

```sql
SELECT id, "nsidc:daily_files" AS days, assets.monthly.href AS monthly_netcdf,
       assets.monthly."file:checksum" AS md5_multihash
FROM read_parquet('https://data.source.coop/portolan-mirrors/nsidc-sea-ice/north/items.parquet')
WHERE year = 2012 AND month = 9;
```

## Quirks that produce silently wrong answers

- Concentration is stored as bytes 0 to 100 with `scale_factor` 0.01; xarray decodes
  it to 0 to 1 and turns the fill value 255 into NaN (UG, section 1.3.4.1). Land,
  coast and lakes are fill, so a mean over the grid without a mask is a mean over ocean
  only.
- The Arctic pole hole is filled by spatial interpolation, and its size changes with
  the sensor, from 1.193 million km2 for SMMR to 0.0292 million km2 for SSMIS
  (UG, table 10). An extent that counts it, as the recipes do, is consistent; a
  trend in ice near the pole is not.
- Almost every day since 25 October 1978 has a daily file (the collection README lists
  the days with none), but some files are fill only: no data from 3 December 1987 to
  13 January 1988, and the gaps in UG table 14 (for example 3 July to 4 August 1984).
  The monthly files for July 1984, December 1987 and January 1988 are fill only. A sum
  over such a time step is 0, not missing: count the valid cells before using a time
  step. The daily store's `time` has no entry for a day without a file.
- `time` in the monthly store is the first day of the month.
- `cdr_seaice_conc_interp_temporal_flag` marks cells filled from other days; NSIDC
  advises that one-sided and long-gap fills are less reliable for regional work
  (UG, section 2.3.2.1).
- The CRS is NSIDC Sea Ice Polar Stereographic North (EPSG:3411) on the Hughes 1980
  ellipsoid, not WGS 84 (UG, table 12). Use `ds.crs.attrs["proj4text"]` or
  `crs_wkt` for coordinates; do not assume EPSG:3413.
- The stores hold the root group only. The raw NASA Team and Bootstrap fields, the
  melt-onset day and the surface-type mask are in each NetCDF's `cdr_supplementary`
  group: open one file with `xr.open_dataset(..., group="cdr_supplementary")`.
- A read of hundreds of chunks at once can meet connection timeouts; rerun, or load
  the time steps in batches.
- The daily store refreshes when NSIDC adds days; reopen it rather than caching the
  reference file.

## Related collections

[south](../south/AGENTS.md) is the same record for the Southern Hemisphere, on its own
grid (EPSG:3412); the two share no cells, and a global total is the sum of the two.
