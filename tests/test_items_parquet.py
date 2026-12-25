#!/usr/bin/env python3
"""Every collection with items has an items.parquet that mirrors them (PORTO-FMT-040..042).

A collection has items when any item JSON sits below it (here: under its
decade and year subcatalogs). A single-file collection, which carries its data
as a collection-level asset and has no items (PORTO-CORE-017, rashid
PTL-COL-001), is exempt. For every other collection the test requires:

- a collection asset with role collection-mirror pointing at items.parquet;
- the file, with the stac-geoparquet columns stac_version, assets, bbox and
  geometry;
- exactly one row per item JSON, with the same ids.

Run: python3 tests/test_items_parquet.py
"""
import json
import sys
from pathlib import Path

import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parent.parent
CATALOG = ROOT / "catalog"
REQUIRED = {"stac_version", "assets", "bbox", "geometry", "id"}


def item_ids(coll_dir: Path) -> set[str]:
    ids = set()
    for p in coll_dir.rglob("*.json"):
        if "references" in p.relative_to(coll_dir).parts or "styles" in p.relative_to(coll_dir).parts:
            continue
        doc = json.loads(p.read_text())
        if doc.get("type") == "Feature":
            ids.add(doc["id"])
    return ids


def check(coll_path: Path) -> list[str]:
    errors = []
    coll = json.loads(coll_path.read_text())
    ids = item_ids(coll_path.parent)
    if not ids:
        return []  # single-file collection: exempt
    mirrors = [a for a in coll.get("assets", {}).values() if "collection-mirror" in a.get("roles", [])]
    if len(mirrors) != 1:
        return [f"{coll['id']}: {len(ids)} items but {len(mirrors)} collection-mirror assets"]
    path = coll_path.parent / mirrors[0]["href"]
    if mirrors[0].get("type") != "application/vnd.apache.parquet":
        errors.append(f"{coll['id']}: the mirror's type is {mirrors[0].get('type')}")
    if not path.exists():
        return errors + [f"{coll['id']}: {path} is missing (run tools/assemble.py)"]
    table = pq.read_table(path)
    missing = REQUIRED - set(table.column_names)
    if missing:
        errors.append(f"{coll['id']}: items.parquet lacks {sorted(missing)}")
    rows = table.column("id").to_pylist()
    if len(rows) != len(set(rows)):
        errors.append(f"{coll['id']}: duplicate ids in items.parquet")
    if set(rows) != ids:
        errors.append(f"{coll['id']}: {len(set(rows) - ids)} rows without item JSON, "
                      f"{len(ids - set(rows))} items without a row")
    return errors


def self_test() -> None:
    """The exemption and the failure, on synthetic trees."""
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        c = Path(d) / "c"
        c.mkdir()
        (c / "collection.json").write_text(json.dumps({"id": "c", "assets": {}}))
        assert check(c / "collection.json") == [], "a collection without items is exempt"
        (c / "i").mkdir()
        (c / "i" / "i.json").write_text(json.dumps({"type": "Feature", "id": "i"}))
        assert check(c / "collection.json"), "items without a mirror must fail"


def main() -> int:
    self_test()
    errors, n = [], 0
    for coll_path in sorted(CATALOG.glob("*/collection.json")):
        n += 1
        errors += check(coll_path)
    for e in errors:
        print(f"error  {e}")
    if n == 0:
        print("error  no collections found")
        return 1
    print(f"{n} collections checked, {len(errors)} errors")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
