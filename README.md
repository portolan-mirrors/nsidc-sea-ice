# NOAA/NSIDC Sea Ice Concentration CDR v6: Portolan mirror

The git-backed [Portolan](https://www.portolan-sdi.org/) catalog of NOAA/NSIDC's
Climate Data Record of Passive Microwave Sea Ice Concentration, version 6
([G02202](https://nsidc.org/data/g02202/versions/6), doi:10.7265/b18j-z797): daily and
monthly 25 km grids of both poles from 25 October 1978 to the present.

- Published catalog: <https://data.source.coop/portolan-mirrors/nsidc-sea-ice/catalog.json>
- [Open in the data browser](https://browser.portolan-sdi.org/#/external/data.source.coop/portolan-mirrors/nsidc-sea-ice/catalog.json)
- Source Cooperative product: <https://source.coop/portolan-mirrors/nsidc-sea-ice>
- What the data is and how to read it: [catalog/README.md](catalog/README.md) and
  [catalog/AGENTS.md](catalog/AGENTS.md)

**`catalog/` is the published catalog.** Everything in it is published, and nothing
outside it is. The rules for changing the repository are in [AGENTS.md](AGENTS.md).

## What the mirror holds, and what it does not copy

NSIDC's 36,000 NetCDFs (about 16 GB) on `https://noaadata.apps.nsidc.org/NOAA/G02202_V6/`
are copied byte for byte to this mirror's bucket, at `<pole>/netcdf/{daily/<year>,monthly}/`
and `ancillary/` (`tools/publish_data.py`). NSIDC's server answers range requests but
sends no CORS headers, so a browser could not read the originals; data.source.coop does.
Each copy is checked against NSIDC's MD5 (from its `.mnf` manifests) and the bucket's
ETag. The catalog points at the copies; each item keeps `via` links to NSIDC's originals.
The mirror adds, per pole:

| File | What it is |
|---|---|
| `<pole>/netcdf/**/*.nc` | the copied NetCDFs (not in git, not under `catalog/`) |
| `references/daily.json`, `references/monthly.json` | kerchunk v1 reference files: one virtual Zarr dataset over every daily or monthly file, each chunk a byte range in the copied file |
| `items.parquet` and `<decade>s/<year>/<pole>-<YYYY>-<MM>/` | one STAC item per pole and month linking its copied NetCDFs, with NSIDC's MD5 as `file:checksum` |
| `overviews/*.tif`, `styles/*.json`, `thumbnail.png` | Web Mercator COGs of three months and of the ice change between the first and newest minimum month, with their MapLibre styles, for the data browser |


## Layout

| Path | What it is |
|---|---|
| `tools/listing.py` | Lists NSIDC's daily, monthly and checksum folders (autoindex pages) |
| `tools/scan.py` | Downloads each new file once, checks size and MD5 against NSIDC's `.mnf` manifest, records the byte range of every root variable |
| `tools/build_refs.py` | Builds a reference store from the scan rows |
| `tools/make_overview.py` | Renders one monthly file to a classified RGBA COG |
| `tools/assemble.py` | Writes the stores, items, subcatalogs, `items.parquet`, collections, styles and generated READMEs |
| `tools/render_thumbnail.py` | Renders each collection's default style over a basemap with chiitiler |
| `tools/sync.py` | The daily update: list, diff, scan, rebuild |
| `tools/publish_data.py` | Copies every NetCDF in the scan state that the bucket lacks (or holds with another size or MD5) from NSIDC to `<pole>/netcdf/`, verifying size, MD5 and ETag |
| `tools/publish.py`, `tools/publish_state.py` | Upload `catalog/`, then the scan state to `sync/` |
| `tests/` | The gates (`tests/run_all.py`) |
| `docs/conformance.md` | Validator findings this catalog accepts, and why |

## Rebuild from scratch

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python tools/sync.py --local-state --force   # about 25 minutes, 16 GB downloaded and discarded
.venv/bin/python tests/run_all.py
```

Without `--local-state`, `tools/sync.py` starts from the published state in
`sync/files.parquet` and scans only the files NSIDC added or replaced since.
`python tools/assemble.py --from-published` rebuilds the generated tree from that
state with no download at all; CI uses it.

## How this mirror stays current

`.github/workflows/sync.yml` runs daily at 14:41 UTC:

1. `tools/listing.py` lists NSIDC's folders (about 110 index pages) and compares
   `(name, size, mtime)` with the published `sync/files.parquet`. No difference: the
   run ends, nothing is published.
2. New and replaced NetCDFs are downloaded, checked against NSIDC's MD5 manifest and
   scanned; removed ones are dropped. A daily file NSIDC replaces (for example when a
   provisional day is reprocessed) is picked up by its new size or date.
3. The stores, items, overviews and thumbnails are rebuilt, the gates run, and on
   `main` the new NetCDFs are copied (`publish_data.py`), then the catalog is published,
   then the scan state. A second job commits the
   tracked files the rebuild rewrote.
4. The run fails, and opens or updates a "Scheduled sync failed" issue, when NSIDC
   changes the grid or variables (`build_refs.py` refuses a store whose files
   disagree), when a checksum does not match, or when an ancillary file changes.

The job publishes with the shared Source Cooperative role through GitHub's OIDC token;
the repository holds no secrets. `publish.yml` publishes a hand edit under `catalog/`
after merge. `docs-check.yml` runs every documented example against the published
catalog weekly, and opens an issue when one prints something else.

Run it by hand from the Actions tab (`force` rebuilds with no change, `dry_run`
publishes nothing), or locally with `python tools/sync.py --dry-run`.

## Publish by hand

Through the `source-coop-proxy` AWS profile (`credential_process = source-coop creds`,
endpoint `https://data.source.coop`), named in `catalog.publish.yaml`:

```bash
python3 tools/publish_data.py --confirm   # first: copy new NetCDFs, so no reference dangles
python3 tools/publish.py            # dry run: what would change
python3 tools/publish.py --confirm
python3 tools/publish_state.py --confirm
python3 tools/publish_data.py --verify    # every copy present with NSIDC's size and MD5
```

Do not export `source-coop creds` into the shell first: environment keys override the
profile and send the upload to AWS. `publish.py` never deletes.

## Test

```bash
python3 tests/run_all.py
NSIDC_DOCS_REMOTE=1 python3 tests/test_doc_queries.py   # the documented examples, against the published catalog
```

| Gate | What it checks |
|---|---|
| `test_tools.py` | The scan merge, the diff, the store builder's refusals, item and overview logic |
| `test_links.py` | Every relative link and asset href resolves |
| `test_publish.py` | Nothing outside `catalog/` can be uploaded |
| `test_items_parquet.py` | Every collection with items has a valid `items.parquet` matching them |
| `test_stac_valid.py` | STAC 1.1.0 and extension schemas, via `stac-node-validator` |
| `test_conformance.py` | Portolan conformance, via `rashid` |
| `test_doc_queries.py` | The python and SQL examples under `catalog/` print what they claim |

## License

The tooling is Apache-2.0. The data is a U.S. Government work
([data.gov record](https://catalog.data.gov/dataset/noaa-nsidc-climate-data-record-of-passive-microwave-sea-ice-concentration-version-6));
cite doi:10.7265/b18j-z797.
