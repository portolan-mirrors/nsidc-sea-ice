#!/usr/bin/env python3
"""Run every documented example against the published catalog and check its stated output.

Reads the fenced ```python and ```sql blocks of catalog/AGENTS.md,
catalog/*/AGENTS.md and catalog/*/README.md (the documents a reader copies
from). Each block runs as written: Python in a fresh interpreter, SQL in
DuckDB with httpfs. A block followed by a ```text block must print exactly
that text. A SQL block must return at least one row.

Claim checks: an HTML comment `<!-- claim-check: SELECT ... -->` beside a
claim holds a query that returns the rows contradicting it; any row fails.

Put `<!-- no-run -->` on the line before a fence that is a fragment.

Off by default in the gates, because it reads the published stores and NSIDC's
files over the network: set NSIDC_DOCS_REMOTE=1 (the scheduled docs-check
workflow does).

Run: NSIDC_DOCS_REMOTE=1 python3 tests/test_doc_queries.py
"""
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CATALOG = ROOT / "catalog"
FENCE = re.compile(r"(<!-- no-run -->\n)?```(python|sql)\n(.*?)```\n(?:\s*```text\n(.*?)```)?", re.S)
CLAIM = re.compile(r"<!-- claim-check: (.*?)-->", re.S)


def docs() -> list[Path]:
    """The hand-written guides, the generated collection READMEs, and a sample
    of the generated subcatalog guides: every decade and year guide comes from
    one template (tools/docs.py), so the newest decade and year of each pole
    cover it without a hundred near-identical remote queries."""
    sample = []
    for coll in sorted(p.parent for p in CATALOG.glob("*/collection.json")):
        decades = sorted(coll.glob("[12][0-9][0-9]0s/AGENTS.md"))
        years = sorted(coll.glob("[12][0-9][0-9]0s/[12][0-9][0-9][0-9]/AGENTS.md"))
        if not decades or not years:
            raise SystemExit(f"{coll.name}: no generated subcatalog guides; run tools/assemble.py")
        sample += [decades[-1], years[-1]]
    return [CATALOG / "AGENTS.md", *sorted(CATALOG.glob("*/AGENTS.md")),
            *sorted(CATALOG.glob("*/README.md")), *sample]


def run_python(code: str) -> tuple[int, str, str]:
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "example.py"
        p.write_text(code)
        r = subprocess.run([sys.executable, "-I", str(p)], capture_output=True, text=True,
                           cwd=d, timeout=1800)
    return r.returncode, r.stdout, r.stderr


def run_sql(sql: str) -> list[tuple]:
    import duckdb
    con = duckdb.connect()
    con.execute("INSTALL httpfs; LOAD httpfs;")
    statements = [s for s in sql.split(";") if s.strip()]
    rows = []
    for s in statements:
        rows = con.execute(s).fetchall()
    return rows


def main() -> int:
    if os.environ.get("NSIDC_DOCS_REMOTE") != "1":
        print("skipped: set NSIDC_DOCS_REMOTE=1 to run the documented examples against the "
              "published catalog")
        return 0
    failures, ran = [], 0
    for doc in docs():
        text = doc.read_text()
        rel = doc.relative_to(ROOT)
        for m in FENCE.finditer(text):
            skip, lang, code, expected = m.groups()
            if skip:
                continue
            ran += 1
            where = f"{rel}:{text[:m.start()].count(chr(10)) + 1}"
            try:
                if lang == "python":
                    rc, out, err = run_python(code)
                    if rc != 0:
                        failures.append(f"{where}: exit {rc}\n{err[-2000:]}")
                    elif expected is not None and out != expected:
                        failures.append(f"{where}: printed\n{out}\nexpected\n{expected}")
                else:
                    if not run_sql(code):
                        failures.append(f"{where}: no rows")
            except Exception as e:
                failures.append(f"{where}: {e}")
            print(f"ran {where} ({lang})", flush=True)
        for m in CLAIM.finditer(text):
            ran += 1
            where = f"{rel}:{text[:m.start()].count(chr(10)) + 1}"
            try:
                rows = run_sql(m.group(1))
                if rows:
                    failures.append(f"{where}: claim check returned {rows[:3]}")
            except Exception as e:
                failures.append(f"{where}: claim check failed to run: {e}")
            print(f"ran {where} (claim check)", flush=True)
    for f in failures:
        print(f"FAIL {f}")
    print(f"{ran} examples and checks, {len(failures)} failures")
    return 1 if failures or not ran else 0


if __name__ == "__main__":
    raise SystemExit(main())
