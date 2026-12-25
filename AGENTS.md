# NOAA/NSIDC Sea Ice Concentration CDR v6: git-backed Portolan mirror

Read [README.md](README.md) first: it holds the layout, the rebuild, the sync and the
publishing steps. This file lists the rules for changing the repository.

## What is tracked and what is generated

| Path | Tracked | Published | Made by |
|---|---|---|---|
| `catalog/catalog.json` | yes | yes | hand-written; `tools/assemble.py` owns `updated` |
| `catalog/README.md` | yes | yes | hand-written; `tools/assemble.py` owns the sensor table between the `sensors` markers |
| `catalog/AGENTS.md`, `catalog/<pole>/AGENTS.md` | yes | yes | hand-written |
| `catalog/<pole>/collection.json`, `catalog/<pole>/README.md`, `catalog/<pole>/styles/*.json` | yes | yes | `tools/assemble.py` (with `tools/docs.py` and `tools/meta.py`) |
| `catalog/<pole>/thumbnail.png` | yes | yes | `tools/render_thumbnail.py` (chiitiler) |
| `catalog/_assets/icon.png` | yes | yes | `tools/icon.py` |
| `catalog/<pole>/references/*.json` | no (ignored) | yes | `tools/assemble.py` via `tools/build_refs.py` |
| `catalog/<pole>/<decade>s/**` (subcatalogs, item JSON) | no (ignored) | yes | `tools/assemble.py` |
| `catalog/<pole>/items.parquet` | no | yes | `tools/assemble.py` |
| `catalog/<pole>/overviews/*.tif` | no | yes | `tools/make_overview.py` |
| `work/` | no | `sync/` copies | `tools/listing.py`, `tools/scan.py`, `tools/sync.py` |
| (bucket only) `<pole>/netcdf/**`, `ancillary/*.nc` | no | yes | `tools/publish_data.py`, copied from NSIDC |

Edit the generators, not their output. Never commit item JSON, Parquet, COG or reference
files.

## Rules

- **The publish boundary.** `catalog/` is the published catalog, and nothing outside it
  is published. `tools/publish_state.py` writes only the three sync state files under
  `sync/`, and `tools/publish_data.py` only the NetCDF copies.
- **The NetCDFs are copied, byte for byte.** NSIDC sends no CORS headers, so the catalog
  points at copies under `<pole>/netcdf/` and `ancillary/` in the bucket, never at
  noaadata.apps.nsidc.org (that URL stays only as a `via` link). `tools/publish_data.py`
  is the only path that writes them, and it runs before `tools/publish.py` so no
  reference dangles. The scan still downloads each file once to read its byte ranges and
  checksum, then deletes it; the copy step downloads it again and checks it against that
  MD5.
- **Every claim in a `catalog/**/AGENTS.md` or README is quoted from a source or measured
  from the data.** Counts and dates that change at each sync are generated
  (`tools/docs.py`) or come from a query, never typed into prose.
- **Documented examples run.** Every python and SQL block in the hand-written guides
  and the generated collection READMEs, and in the newest decade and year guide of each
  pole (all generated from one template), runs in `tests/test_doc_queries.py` (weekly, and by hand with `NSIDC_DOCS_REMOTE=1`); a block
  followed by a `text` block must print exactly that.
- **The conformance allow-list** (`ACCEPTED` in `tests/test_conformance.py`) stays empty
  unless `docs/conformance.md` has a row for the entry.
- **Gates.** Run `python3 tests/run_all.py` before each commit. CI runs it with
  `CI_LIGHT=1` after rebuilding the tree from the published scan state.
- **Publishing** is by CI (`publish.yml` on merge, `sync.yml` on change), or by hand with
  the `source-coop-proxy` profile (README). `tools/publish.py` is the only upload path for
  the catalog; do not use `portolan push`. Do not export `source-coop creds` into the
  shell before publishing: environment keys override the profile and send the upload to
  AWS instead of data.source.coop.
- Use conventional commits.
