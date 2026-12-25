# Agent guide: sea ice concentration, Southern Hemisphere

Every claim here is quoted from NSIDC's [user guide](https://nsidc.org/sites/default/files/documents/user-guide/g02202-v006-userguide.pdf)
(UG) or measured from the data; the examples run against the published files in the
weekly docs check. The [README](README.md) has the schema and the record span; the
[catalog README](../README.md#variables) decodes the variables and lists the sensors.
The access paths and the decoding rules are the same as for the Arctic; the
[north guide](../north/AGENTS.md#pick-the-access-path) explains them once.

## Recipes

February is the month of the Antarctic minimum (the 2025 series further down shows
it). The February monthly-mean
extent, 1979 to 2026, summarised: the lowest year and the means of the first and the
last ten years. Cells are weighted by true area, because the grid is polar
stereographic with true scale at 70 S (UG, table 12):

```python
import aiohttp  # noqa: F401  (the "kerchunk" engine reads https chunks through aiohttp)
import kerchunk  # noqa: F401  (provides xarray's "kerchunk" engine)
import numpy as np
import pyproj
import xarray as xr

url = "https://data.source.coop/portolan-mirrors/nsidc-sea-ice/south/references/monthly.json"
ds = xr.open_dataset(url, engine="kerchunk", storage_options={"remote_protocol": "https"})
proj = pyproj.Proj(ds.crs.attrs["proj4text"])
x, y = np.meshgrid(ds.x.values, ds.y.values)
lon, lat = proj(x, y, inverse=True)
cell_area = xr.DataArray(625.0 / proj.get_factors(lon, lat).areal_scale, dims=("y", "x"))

feb = ds.cdr_seaice_conc_monthly.sel(time=ds.time.dt.month == 2).sel(time=slice("1979", "2026"))
extent = (cell_area.where(feb >= 0.15).sum(("y", "x")) / 1e6).load()
low = extent.idxmin().dt.year.item()
print("years", extent.sizes["time"], "lowest", low, f"{extent.min().item():.2f}")
print("1979-1988 mean", f"{extent.sel(time=slice('1979', '1988')).mean().item():.2f}")
print("2017-2026 mean", f"{extent.sel(time=slice('2017', '2026')).mean().item():.2f}")
```

```text
years 48 lowest 2023 2.05
1979-1988 mean 3.38
2017-2026 mean 2.67
```

Extents are in million km2. The 2025 winter maximum, from the daily store:

```python
import aiohttp  # noqa: F401  (the "kerchunk" engine reads https chunks through aiohttp)
import kerchunk  # noqa: F401  (provides xarray's "kerchunk" engine)
import numpy as np
import pyproj
import xarray as xr

url = "https://data.source.coop/portolan-mirrors/nsidc-sea-ice/south/references/daily.json"
ds = xr.open_dataset(url, engine="kerchunk", storage_options={"remote_protocol": "https"})
proj = pyproj.Proj(ds.crs.attrs["proj4text"])
x, y = np.meshgrid(ds.x.values, ds.y.values)
lon, lat = proj(x, y, inverse=True)
cell_area = xr.DataArray(625.0 / proj.get_factors(lon, lat).areal_scale, dims=("y", "x"))

days = ds.cdr_seaice_conc.sel(time=slice("2025-08-01", "2025-10-31"))
extent = (cell_area.where(days >= 0.15).sum(("y", "x")) / 1e6).load()
print("maximum", extent.idxmax().dt.strftime("%Y-%m-%d").item(), f"{extent.max().item():.2f} million km2")
```

```text
maximum 2025-09-13 18.22 million km2
```

Both poles together: the global monthly extent of 2025, joining the two monthly
stores on `time`:

```python
import aiohttp  # noqa: F401  (the "kerchunk" engine reads https chunks through aiohttp)
import kerchunk  # noqa: F401  (provides xarray's "kerchunk" engine)
import numpy as np
import pyproj
import xarray as xr

BASE = "https://data.source.coop/portolan-mirrors/nsidc-sea-ice"


def extent(pole):
    ds = xr.open_dataset(f"{BASE}/{pole}/references/monthly.json", engine="kerchunk",
                         storage_options={"remote_protocol": "https"})
    proj = pyproj.Proj(ds.crs.attrs["proj4text"])
    x, y = np.meshgrid(ds.x.values, ds.y.values)
    lon, lat = proj(x, y, inverse=True)
    area = xr.DataArray(625.0 / proj.get_factors(lon, lat).areal_scale, dims=("y", "x"))
    conc = ds.cdr_seaice_conc_monthly.sel(time=slice("2025-01", "2025-12"))
    return (area.where(conc >= 0.15).sum(("y", "x")) / 1e6).load()


north, south = extent("north"), extent("south")
total = north + south  # aligned on time, the first day of each month
for t, n, s, g in zip(total.time.dt.strftime("%Y-%m").values, north.values, south.values, total.values):
    print(t, f"{n:.2f} + {s:.2f} = {g:.2f}")
```

```text
2025-01 13.38 + 5.57 = 18.95
2025-02 13.92 + 2.49 = 16.40
2025-03 14.33 + 3.78 = 18.11
2025-04 13.90 + 7.25 = 21.15
2025-05 12.77 + 10.16 = 22.93
2025-06 10.89 + 13.23 = 24.12
2025-07 8.35 + 15.57 = 23.92
2025-08 5.72 + 17.07 = 22.79
2025-09 4.96 + 18.28 = 23.25
2025-10 7.21 + 17.58 = 24.79
2025-11 9.15 + 15.57 = 24.72
2025-12 11.90 + 11.03 = 22.93
```

The NetCDFs behind one month, from the item index:

```sql
SELECT id, "nsidc:sensors" AS sensors, "nsidc:daily_files" AS days,
       assets."daily-01".href AS first_day_netcdf
FROM read_parquet('https://data.source.coop/portolan-mirrors/nsidc-sea-ice/south/items.parquet')
WHERE year = 2023 AND month = 2;
```

## Quirks specific to the south

- The grid is NSIDC Sea Ice Polar Stereographic South, EPSG:3412, 332 rows by 316
  columns of 25 km cells on the Hughes 1980 ellipsoid (UG, table 12; the table gives
  331 rows, the files have 332). It is not EPSG:3976.
- There is no pole hole: the South Pole is on the continent, which is fill (NaN).
- The QA flag's melt bit (128) is set only in the north; south files' QA flag runs 0
  to 127 (UG, section 1.3.4.1). The `cdr_supplementary` group of south files has no
  melt-onset variable (UG, figure 2).
- No data from 3 December 1987 to 13 January 1988; the monthly files of December 1987
  and January 1988 are fill only, and UG table 14 lists the other fill-only days (for
  example 12 to 24 August 1984). Count valid cells before using a time step.
- A read of hundreds of chunks at once can meet connection timeouts at NSIDC's server;
  rerun, or load the time steps in batches.

## Related collections

[north](../north/AGENTS.md): the Arctic record, a separate grid. The global recipe above
is the join between the two.
