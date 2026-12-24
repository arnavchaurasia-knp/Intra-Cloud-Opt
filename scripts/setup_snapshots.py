"""One command from a clean clone to runnable: fetch the pinned public price files, verify them, build both catalog snapshots, and prove they
are the SAME snapshots the repo was developed against.

    .venv/bin/python scripts/setup_snapshots.py            # download what is missing (about 3.5 GB, public AWS price lists), verify, build
    .venv/bin/python scripts/setup_snapshots.py --check    # download nothing; verify raw files and snapshots against the manifests

Source of truth: adapters/aws/catalog/manifest.json (EC2 / EBS) and managed_manifest.json (RDS, ElastiCache, OpenSearch, DynamoDB, Lambda, S3).
Each lists every file's URL and SHA-256, and the hash of the snapshot built from them. A downloaded file whose SHA-256 differs is refused (a
published price-list version is immutable, so a difference means a bad download); a snapshot whose hash differs from the manifest is reported
(the loader changed since the manifest was written). Nothing here sends any customer data anywhere: it only downloads public price lists.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from adapters.aws.catalog import loader, managed                    # noqa: E402
from core.paths import safe_path                                   # noqa: E402

CATALOG = ROOT / "adapters" / "aws" / "catalog"
EC2_DB, MANAGED_DB = "aws-ec2.duckdb", "aws-managed.duckdb"          # stable names the runbook and the check use


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _fetch(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".part")
    print(f"  downloading {url}", flush=True)
    with urllib.request.urlopen(url, timeout=600) as r, open(tmp, "wb") as out:
        while chunk := r.read(1 << 20):
            out.write(chunk)
    tmp.replace(dest)


def _ensure(path: Path, url: str, sha: str, download: bool) -> str | None:
    """None = file is present and verified; otherwise the problem."""
    if not path.exists():
        if not download:
            return f"missing {path}"
        _fetch(url, path)
    if _sha(path) != sha:
        return f"SHA-256 mismatch for {path} (expected {sha[:12]}...): refusing to use it"
    return None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="verify only; download nothing and build nothing")
    ap.add_argument("--raw-root", default=str(ROOT / "data" / "raw"))
    ap.add_argument("--out", default=str(ROOT / "data" / "snapshots"))
    a = ap.parse_args(argv)
    raw_root, out, download = Path(safe_path(a.raw_root)), Path(safe_path(a.out)), not a.check
    ec2 = json.loads((CATALOG / "manifest.json").read_text())
    mng = json.loads((CATALOG / "managed_manifest.json").read_text())
    problems: list[str] = []

    ec2_raw = {f["region"]: raw_root / "AmazonEC2" / ec2["price_list_version"] / f["region"] / "index.csv" for f in ec2["files"]}
    mng_raw = {(f["offer"], f["region"]): raw_root / f["offer"] / mng["versions"][f["offer"]] / f["region"] / "index.csv" for f in mng["files"]}
    for f in ec2["files"]:
        if (p := _ensure(ec2_raw[f["region"]], f["url"], f["sha256"], download)):
            problems.append(p)
    for f in mng["files"]:
        if (p := _ensure(mng_raw[(f["offer"], f["region"])], f["url"], f["sha256"], download)):
            problems.append(p)
    if problems:
        print("\n".join(["PROBLEMS:"] + [f"  - {p}" for p in problems]))
        return 1
    print(f"price files verified: {len(ec2['files'])} EC2 + {len(mng['files'])} managed-service files (SHA-256 against the manifests)")

    ec2_db, mng_db = out / EC2_DB, out / MANAGED_DB
    if not a.check:
        print("building the EC2 / EBS snapshot ...", flush=True)
        e = loader.build_snapshot(ec2_raw, ec2_db, ec2["price_list_version"], {f["region"]: f["url"] for f in ec2["files"]}, CATALOG / "overrides.json")
        print("building the managed-service snapshot ...", flush=True)
        m = managed.build_snapshot(mng_raw, mng["versions"], mng_db)
        for name, got, want in (("EC2 / EBS", e["snapshot_hash"], ec2["snapshot_hash"]), ("managed", m["snapshot_hash"], mng["snapshot_hash"])):
            if got != want:
                problems.append(f"{name} snapshot hash {got[:12]} differs from the manifest {want[:12]}: the loader changed since the manifest was written")
    else:
        import duckdb
        for name, db, want in (("EC2 / EBS", ec2_db, ec2["snapshot_hash"]), ("managed", mng_db, mng["snapshot_hash"])):
            if not db.exists():
                problems.append(f"{name} snapshot not built: {db}")
                continue
            con = duckdb.connect(str(db), read_only=True)
            got = dict(con.execute("select key, value from meta").fetchall())["snapshot_hash"]
            con.close()
            if got != want:
                problems.append(f"{name} snapshot hash {got[:12]} differs from the manifest {want[:12]}")
    if problems:
        print("\n".join(["PROBLEMS:"] + [f"  - {p}" for p in problems]))
        return 1
    print(f"snapshots OK (hashes match the manifests): {ec2_db}  {mng_db}")
    print(f"\nrun a bill:\n  .venv/bin/python -m adapters.aws.pipeline BILL --db {ec2_db} --managed-db {mng_db}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
