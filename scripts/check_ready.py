"""Readiness check: run this before pointing the tool at real bills. Exit code 0 means every check passed.

    .venv/bin/python scripts/check_ready.py [--db data/snapshots/aws-ec2.duckdb] [--managed-db data/snapshots/aws-managed.duckdb]

Checks: Python and libraries, both snapshots present and identical to the manifests, bill data stays out of git, the router refuses a file it cannot
identify (with a reason), and the two synthetic bills run end to end, reconcile to the cent and render. Only synthetic data is used here.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

results: list[tuple[bool, str]] = []


def check(name: str, fn):
    try:
        detail = fn()
        results.append((True, f"{name}" + (f": {detail}" if detail else "")))
    except Exception as e:                                          # a failed check is a line in the report, never a crash
        results.append((False, f"{name}: {type(e).__name__}: {e}"))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(ROOT / "data" / "snapshots" / "aws-ec2.duckdb"))
    ap.add_argument("--managed-db", default=str(ROOT / "data" / "snapshots" / "aws-managed.duckdb"))
    a = ap.parse_args(argv)

    def python():
        assert sys.version_info >= (3, 12), f"Python 3.12 or newer is expected, found {sys.version.split()[0]}"
        return sys.version.split()[0]

    def libs():
        import duckdb, openpyxl, pdfplumber, yaml                    # noqa: F401
        return f"duckdb {duckdb.__version__}, openpyxl {openpyxl.__version__}"

    def snapshot_hashes():
        import duckdb
        out = []
        for label, db, manifest in (("EC2/EBS", a.db, "manifest.json"), ("managed", a.managed_db, "managed_manifest.json")):
            assert Path(db).exists(), f"{label} snapshot missing: {db} (run scripts/setup_snapshots.py)"
            want = json.loads((ROOT / "adapters" / "aws" / "catalog" / manifest).read_text())["snapshot_hash"]
            con = duckdb.connect(db, read_only=True)
            got = dict(con.execute("select key, value from meta").fetchall())["snapshot_hash"]
            con.close()
            assert got == want, f"{label} snapshot {got[:12]} differs from the manifest {want[:12]}: rebuild with scripts/setup_snapshots.py"
            out.append(f"{label} {got[:12]}")
        return ", ".join(out)

    def data_is_ignored():
        for p in ("data/jobs/x/input", "data/raw/x", "data/snapshots/x.duckdb", "data/assertions.json", "data/parameters.json"):
            r = subprocess.run(["git", "check-ignore", "-q", p], cwd=ROOT)
            assert r.returncode == 0, f"{p} is NOT git-ignored: customer data could be committed"
        return "uploads, price files, snapshots, assertions and parameters are all git-ignored"

    from adapters.aws import pipeline
    from adapters.aws.catalog import managed
    from core.anchors import load_anchors
    from core.report import report as rpt

    def run(bill: str, expect_total: str):
        cat = managed.load_combined(Path(a.db), Path(a.managed_db))
        rep = pipeline.run(ROOT / "tests" / "corpus" / "synthetic_month" / bill, cat, load_anchors(pipeline.ANCHORS))
        assert rep.coverage.input_total.amount == Decimal(expect_total), f"total {rep.coverage.input_total.amount} != {expect_total}"
        assert rep.run_status == "complete" and rep.rows
        assert "Headline saving" in rpt.render_text(rep) and "<table" in rpt.render_html(rep)
        return f"{len(rep.rows)} rows, reconciles to {rep.coverage.input_total.amount}, headline {rep.headline_low.amount:.2f}"

    def refuses_unknown():
        with tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False) as f:
            f.write("a,b\n1,2\n")
        try:
            pipeline.run(Path(f.name), managed.load_combined(Path(a.db), Path(a.managed_db)), load_anchors(pipeline.ANCHORS))
        except pipeline.InputError as e:
            return f"stops with: {e}"
        finally:
            Path(f.name).unlink(missing_ok=True)
        raise AssertionError("an unidentifiable file was not refused")

    check("python", python)
    check("libraries", libs)
    check("snapshots match the manifests", snapshot_hashes)
    check("customer data is kept out of git", data_is_ignored)
    check("refuses a file it cannot identify", refuses_unknown)
    check("synthetic flat bill, end to end", lambda: run("fixture_flat.csv", "1947.06"))
    check("synthetic CUR 2.0 bill, end to end", lambda: run("fixture_cur2.csv", "1947.06"))
    for ok, line in results:
        print(("PASS  " if ok else "FAIL  ") + line)
    bad = [line for ok, line in results if not ok]
    print("\nREADY to run on bills." if not bad else f"\nNOT READY: {len(bad)} check(s) failed.")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
