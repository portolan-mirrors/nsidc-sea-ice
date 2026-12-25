# NOAA/NSIDC Sea Ice Concentration CDR, version 6

[Open in data browser](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/nsidc-sea-ice/catalog.json) · [Source repository](https://github.com/portolan-mirrors/nsidc-sea-ice) · [Report a problem](https://github.com/portolan-mirrors/nsidc-sea-ice/issues) · [Hosting repository](https://source.coop/portolan-mirrors/nsidc-sea-ice)

Satellite passive microwave records of how much of the polar oceans sea ice covers,
every day and every month since 25 October 1978, for the Arctic and the Antarctic. The
data is NOAA's Climate Data Record of sea ice concentration, produced by the
[National Snow and Ice Data Center](https://nsidc.org/data/g02202/versions/6) (NSIDC) as
data set G02202, version 6. Each 25 km grid cell holds the fraction of its ocean area
covered by ice.

This catalog is a mirror. NSIDC's NetCDF files stay on NSIDC's server; this catalog adds
virtual Zarr stores (kerchunk references) that open each pole's whole daily or monthly
record as one dataset, one STAC item per pole and month that links the files with
NSIDC's checksums, overview maps for the data browser, and the docs. Read the
[agent guide](AGENTS.md) before querying.

| Collection | Covers | Docs |
|---|---|---|
| [Northern Hemisphere](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/nsidc-sea-ice/north/collection.json) | Arctic Ocean and the seas south to about 31 N, EPSG:3411 grid | [README](north/README.md) · [AGENTS](north/AGENTS.md) |
| [Southern Hemisphere](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/nsidc-sea-ice/south/collection.json) | Southern Ocean around Antarctica, north to about 39 S, EPSG:3412 grid | [README](south/README.md) · [AGENTS](south/AGENTS.md) |

## What it is for, and what it is not

NSIDC describes the record as "designed to provide a consistent time series of sea ice
concentrations ... from November 1978 to the present" (the `summary` attribute of every
file): the long, single-method record of how much ice there is. It is not a picture of
local conditions. A cell is 25 km across, and near coasts NSIDC's land-spillover
correction sets cells to open water (the QA flag value 4, user guide table 4). The newest
days lag real time; NSIDC's [near-real-time version](https://nsidc.org/data/g10016)
fills that gap and is not mirrored here.

## License and citation

A U.S. Government work: the
[data.gov record](https://catalog.data.gov/dataset/noaa-nsidc-climate-data-record-of-passive-microwave-sea-ice-concentration-version-6)
names the [U.S. Government Works](https://www.usa.gov/government-works) license, and each
file's `license` attribute says "No constraints on data access or use". NSIDC requires
that users cite the data set, [doi:10.7265/b18j-z797](https://doi.org/10.7265/b18j-z797).
The collection READMEs give the full citation.

## How this mirror stays current

A daily job in the [source repository](https://github.com/portolan-mirrors/nsidc-sea-ice)
lists NSIDC's folders, scans only new or replaced files, and republishes the stores and
items when something changed.
