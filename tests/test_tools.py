#!/usr/bin/env python3
"""Unit tests of the build tools on synthetic inputs (no network).

Covers: the scan state's change detection and merge, the sync diff, the
reference store builder's checks and layout, the item grouping, the md5
multihash and the overview classes.

Run: python3 tests/test_tools.py
"""
import base64
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import assemble  # noqa: E402
import build_refs  # noqa: E402
import common  # noqa: E402
import make_overview  # noqa: E402
import publish_data  # noqa: E402
import scan  # noqa: E402
import sync  # noqa: E402

T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
ZA = {"shape": [1, 2, 3], "chunks": [1, 2, 3], "dtype": "|u1", "fill_value": 255, "order": "C",
      "filters": [{"id": "zlib", "level": 4}], "compressor": None, "zarr_format": 2,
      "dimension_separator": "."}


def row(day: int, name: str | None = None, size: int = 100, **kw) -> dict:
    d = assemble.day(day)
    name = name or f"sic_psn25_{d:%Y%m%d}_am2_v06r00.nc"
    r = {"pole": "north", "freq": "daily", "name": name,
         "url": f"{common.UPSTREAM}/north/daily/{d.year}/{name}", "size": size, "mtime": T0,
         "md5": "0" * 32, "time": day, "platform": "", "sensor": "", "date_created": "",
         "source": "", "software": "", "has_mnf": True, "date": f"{d:%Y%m%d}",
         "chunks": json.dumps({"cdr_seaice_conc": [10 + day, 5]}),
         "meta": json.dumps({"cdr_seaice_conc": {"zarray": ZA, "zattrs": {"units": "1"}},
                             "crs": {"zattrs": {}}, "x": {"zattrs": {}}, "y": {"zattrs": {}},
                             "time": {"zattrs": {"units": "days since 1970-01-01"}},
                             "": {"zattrs": {"title": "t"}}}),
         "coords": json.dumps({"x": [0.0, 1.0, 2.0], "y": [1.0, 0.0]})}
    r.update(kw)
    return r


def test_pending_and_merge():
    a, b = row(20454), row(20455)
    assert scan.pending([a, b], [a]) == [b]
    b2 = dict(b, size=101)
    assert scan.pending([a, b2], [a, b]) == [b2], "a resized file is rescanned"
    merged = scan.merge([a, b2], [a, b], [b2])
    assert [r["size"] for r in merged] == [100, 101]
    assert scan.merge([a], [a, b], []) == [a], "a file gone upstream leaves the state"


def test_diff():
    a, b, c = row(20454), row(20455), row(20456)
    d = sync.diff([a, dict(b, size=7)], [a, b, c])
    assert (d["added"], d["changed"], d["removed"]) == (0, 1, 1)
    assert sync.diff([a, b], [a, b])["added"] == 0


def test_defer_unverified():
    known = {"pole": "north", "freq": "daily", "name": "a.nc", "has_mnf": False}
    new_ok = dict(known, name="b.nc", has_mnf=True)
    new_bare = dict(known, name="c.nc")
    keep, deferred = sync.defer_unverified([known, new_ok, new_bare], [known])
    assert [r["name"] for r in keep] == ["a.nc", "b.nc"], keep
    assert deferred == ["c.nc"], deferred


def test_overviews_to_render():
    plan = {"latest": {"label": "2026-11", "row": {"name": "x.nc"}},
            "min": {"label": "2026-09", "row": {"name": "y.nc"}}}
    have = lambda o: True  # noqa: E731
    assert sync.overviews_to_render(plan, set(), have, False) == []
    assert [o["label"] for o in sync.overviews_to_render(plan, {"y.nc"}, have, False)] == ["2026-09"]
    assert len(sync.overviews_to_render(plan, set(), have, True)) == 2
    assert len(sync.overviews_to_render(plan, set(), lambda o: False, False)) == 2
    plan["change"] = {"label": "change-1979-09-2026-09", "row": {"name": "y.nc"},
                      "base": {"name": "z.nc"}}
    assert [o["label"] for o in sync.overviews_to_render(plan, {"z.nc"}, have, False)] == \
        ["change-1979-09-2026-09"], "a rescanned base month re-renders the change map"


def test_ancillary_check():
    from meta import ANCILLARY
    ok = {a["name"]: (a["mtime"], a["size"]) for a in ANCILLARY.values()}
    assert sync.ancillary_changes(ok) == []
    name = ANCILLARY["north"]["name"]
    assert sync.ancillary_changes(dict(ok, **{name: (ok[name][0], 1)})), "a new size is caught"
    assert sync.ancillary_changes({}), "a vanished file is caught"


def test_build_refs():
    rows = [row(20455), row(20454)]
    doc, s = build_refs.build(rows, "north", "daily")
    refs = doc["refs"]
    assert s["files"] == 2 and s["first"] == "20260101"
    assert json.loads(refs["cdr_seaice_conc/.zarray"])["shape"] == [2, 2, 3]
    assert refs["cdr_seaice_conc/0.0.0"][1:] == [10 + 20454, 5], "sorted by time"
    assert refs["cdr_seaice_conc/1.0.0"][0].startswith("{{u}}north/netcdf/daily/2026/")
    assert doc["templates"]["u"] == common.PUBLIC_BASE + "/", "chunks are read from the copies"
    t = np.frombuffer(base64.b64decode(refs["time/0"].removeprefix("base64:")), dtype="<i8")
    assert t.tolist() == [20454, 20455]
    sensors = np.frombuffer(base64.b64decode(refs["sensor/0"].removeprefix("base64:")), dtype="<U3")
    assert sensors.tolist() == ["am2", "am2"]
    # one unwritten chunk: no reference, so Zarr returns the fill value
    doc, s = build_refs.build([row(20454), row(20455, chunks=json.dumps({"cdr_seaice_conc": None}))],
                              "north", "daily")
    assert "cdr_seaice_conc/1.0.0" not in doc["refs"] and s["unallocated_chunks"] == {"cdr_seaice_conc": 1}


def must_fail(rows, why):
    try:
        build_refs.build(rows, "north", "daily")
    except SystemExit:
        return
    raise AssertionError(why)


def test_build_refs_rejects():
    must_fail([row(20454), row(20454, name="other.nc")], "two files for one day")
    other = json.loads(row(1)["meta"])
    other["cdr_seaice_conc"]["zarray"] = dict(ZA, dtype="<f4")
    must_fail([row(20454), row(20455, meta=json.dumps(other))], "an encoding change")
    must_fail([row(20454), row(20455, coords=json.dumps({"x": [0.0], "y": [0.0]}))], "a grid change")


def test_items():
    m = row(20454, name="sic_psn25_202601_am2_v06r00.nc", freq="monthly")
    rows = [row(20454), row(20455), row(20485), m]
    assemble.POLE["north"]["bbox"] = [-180.0, 31.0, 180.0, 90.0]
    items = assemble.build_items(rows, "north")
    assert [i["id"] for i in items] == ["north-2026-01", "north-2026-02"]
    jan = items[0]
    assert sorted(jan["assets"]) == ["daily-01", "daily-02", "monthly"]
    assert jan["properties"]["end_datetime"] == "2026-01-31T23:59:59Z"
    assert jan["assets"]["monthly"]["file:checksum"] == "d50110" + "0" * 32
    assert items[1]["properties"]["nsidc:has_monthly"] is False
    d1 = jan["assets"]["daily-01"]
    assert d1["href"] == common.hosted_url(rows[0]["url"])
    assert d1["href"].startswith(common.PUBLIC_BASE + "/north/netcdf/daily/2026/")
    via = [lk["href"] for lk in jan["links"] if lk["rel"] == "via"]
    assert rows[0]["url"] in via and m["url"] in via, "every NSIDC original stays a via link"


def test_hosted_rel():
    up = common.UPSTREAM
    assert common.hosted_rel(f"{up}/south/monthly/x.nc") == "south/netcdf/monthly/x.nc"
    assert common.hosted_rel(f"{up}/north/daily/1990/x.nc") == "north/netcdf/daily/1990/x.nc"
    assert common.hosted_rel(f"{up}/ancillary/a.nc") == "ancillary/a.nc"
    for bad in ("https://example.org/x.nc", f"{up}/north/checksums/x.mnf", f"{up}/east/daily/x.nc"):
        try:
            common.hosted_rel(bad)
        except ValueError:
            continue
        raise AssertionError(f"{bad} was accepted")


class FakeBucket:
    def __init__(self, etag=None):
        self.puts, self.etag = [], etag

    def put_object(self, **kw):
        self.puts.append(kw)
        import hashlib
        return {"ETag": '"%s"' % (self.etag or hashlib.md5(kw["Body"]).hexdigest())}


def test_copy_one():
    import hashlib
    body = b"netcdf bytes"
    good = {"url": "u", "rel": "north/netcdf/daily/2026/x.nc", "size": len(body),
            "md5": hashlib.md5(body).hexdigest()}
    real = publish_data.fetch
    try:
        publish_data.fetch = lambda url, rate=0: body
        for bad, why in ((dict(good, size=len(body) + 1), "a wrong size"),
                         (dict(good, md5="0" * 32), "a wrong MD5")):
            b = FakeBucket()
            try:
                publish_data.copy_one(b, "bk", "k", bad)
                raise AssertionError(f"{why} was uploaded")
            except ValueError:
                pass
            assert b.puts == [], f"{why} reached put_object"
        b = FakeBucket()
        publish_data.copy_one(b, "bk", "p/north/netcdf/daily/2026/x.nc", good)
        assert [(x["Bucket"], x["Key"], x["Body"]) for x in b.puts] == [
            ("bk", "p/north/netcdf/daily/2026/x.nc", body)], "one upload, to the key asked"
        try:
            publish_data.copy_one(FakeBucket(etag="f" * 32), "bk", "k", good)
            raise AssertionError("a wrong returned ETag was accepted")
        except ValueError:
            pass
    finally:
        publish_data.fetch = real


def test_copy_todo():
    want = [{"rel": r, "size": 5, "md5": "m"} for r in ("a", "b", "c", "d")]
    index = {"p/a": (5, "m"), "p/b": (6, "m"), "p/c": (5, "x")}
    assert [w["rel"] for w in publish_data.todo(want, index, "p")] == ["b", "c", "d"]


def test_overview_classes():
    conc = np.array([[0, 14, 15, 100, 255, 50]], dtype=np.uint8)
    mask = np.array([[50, 50, 50, 100, 250, 75]], dtype=np.uint8)
    rgba = make_overview.classify(conc, mask, "north")
    assert rgba[3].tolist() == [[255, 255, 255, 255, 0, 0]], "land, lakes and fill are transparent"
    pal = make_overview.PALETTES["north"]
    assert tuple(rgba[:3, 0, 1]) == make_overview.rgb(pal[0]), "14 % is open water"
    assert tuple(rgba[:3, 0, 2]) == make_overview.rgb(pal[1]), "15 % is the first ice class"
    assert tuple(rgba[:3, 0, 3]) == make_overview.rgb(pal[-1])


def test_change_classes():
    before = np.array([[50, 0, 50, 0, 15, 14, 50, 255, 50]], dtype=np.uint8)
    after = np.array([[0, 50, 50, 0, 14, 15, 255, 50, 50]], dtype=np.uint8)
    mask = np.array([[50, 50, 50, 50, 50, 50, 50, 50, 250]], dtype=np.uint8)
    rgba = make_overview.classify_change(before, after, mask, "north")
    c = lambda i: tuple(rgba[:3, 0, i])  # noqa: E731
    pal = make_overview.PALETTES["north"]
    assert c(0) == make_overview.rgb(make_overview.CHANGE[1][1]), "ice then, open now: lost"
    assert c(1) == make_overview.rgb(make_overview.CHANGE[2][1]), "open then, ice now: gained"
    assert c(2) == make_overview.rgb(pal[-3]), "ice in both"
    assert c(3) == make_overview.rgb(pal[0]), "open in both"
    assert c(4) == make_overview.rgb(make_overview.CHANGE[1][1]), "15 % then, 14 % now: lost"
    assert c(5) == make_overview.rgb(make_overview.CHANGE[2][1]), "14 % then, 15 % now: gained"
    assert rgba[3].tolist() == [[255] * 6 + [0, 0, 0]], "fill in either month and land are transparent"


def main() -> int:
    tests = [v for k, v in globals().items() if k.startswith("test_")]
    for t in tests:
        t()
        print(f"ok  {t.__name__}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
