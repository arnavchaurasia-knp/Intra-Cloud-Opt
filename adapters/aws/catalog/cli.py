"""python -m adapters.aws.catalog.cli {build|accept|slice} ..."""
from __future__ import annotations

import argparse
import csv
import json
import sys
from decimal import Decimal
from pathlib import Path

from core.paths import safe_path
from adapters.aws.catalog import loader

ROOT = Path(__file__).resolve().parents[3]
MANIFEST = Path(__file__).with_name("manifest.json")
MANAGED_MANIFEST = Path(__file__).with_name("managed_manifest.json")
BASE = "https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonEC2"

# Yesterday's verified us-east-1 Linux On-Demand values (M2 acceptance check). A mismatch means the loader is wrong
# OR a price changed since; the check says which only by showing both numbers.
ACCEPT = [
    ("gp2 storage, per GB-month", "gp2", "capacity_gib_month", "0.10"),
    ("gp3 storage, per GB-month", "gp3", "capacity_gib_month", "0.08"),
    ("gp3 IOPS above 3,000, per IOPS-month", "gp3", "blk.iops", "0.005"),
    ("gp3 throughput above 125, per MiB/s-month", "gp3", "blk.throughput_mibps", "0.04"),
    ("m5.xlarge per hour", "m5.xlarge/linux/none", "time_hours", "0.192"),
    ("m6i.xlarge per hour", "m6i.xlarge/linux/none", "time_hours", "0.192"),
    ("m7i.xlarge per hour", "m7i.xlarge/linux/none", "time_hours", "0.2016"),
    ("m6a.xlarge per hour", "m6a.xlarge/linux/none", "time_hours", "0.1728"),
    ("m6g.xlarge per hour", "m6g.xlarge/linux/none", "time_hours", "0.154"),
]


def acceptance(db: Path, region: str = "us-east-1") -> int:
    import duckdb
    con = duckdb.connect(str(db), read_only=True)
    bad = 0
    print(f"{'item':46s} {'expected':>9s} {'snapshot':>11s}  sku / source unit")
    for label, ref, role, expected in ACCEPT:
        row = con.execute("select rate, sku, unit_src from rates where region=? and offer_ref=? and role=?",
                          [region, ref, role]).fetchone()
        got = Decimal(row[0]) if row else None
        ok = got is not None and got.normalize() == Decimal(expected).normalize()
        bad += 0 if ok else 1
        print(f"{label:46s} {expected:>9s} {str(got.normalize()) if got is not None else 'MISSING':>11s}  "
              f"{'OK ' if ok else 'MISMATCH '}{row[1] if row else ''} {row[2] if row else ''}")
    con.close()
    return bad


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build"); b.add_argument("--version", required=True); b.add_argument("--regions", nargs="+", required=True)
    b.add_argument("--raw-root", default=str(ROOT / "data" / "raw")); b.add_argument("--out", required=True)
    m = sub.add_parser("build-managed", help="RDS, ElastiCache and OpenSearch instance hours")
    m.add_argument("--rds", required=True); m.add_argument("--elasticache", required=True); m.add_argument("--opensearch", required=True)
    m.add_argument("--dynamodb", help="AmazonDynamoDB version (table-class rates for the DynamoDB lever)")
    m.add_argument("--lambda-version", help="AWSLambda version (Arm and x86 duration rates for the Lambda lever)")
    m.add_argument("--s3", help="AmazonS3 version (storage-class and retrieval rates for the S3 levers)")
    m.add_argument("--regions", nargs="+", required=True); m.add_argument("--raw-root", default=str(ROOT / "data" / "raw"))
    m.add_argument("--out", required=True)
    a = sub.add_parser("accept"); a.add_argument("--db", required=True); a.add_argument("--region", default="us-east-1")
    s = sub.add_parser("slice"); s.add_argument("--src", required=True); s.add_argument("--dest", required=True)
    args = ap.parse_args(argv)
    for name in ("raw_root", "out", "db", "src", "dest"):
        if getattr(args, name, None):
            setattr(args, name, safe_path(getattr(args, name)))
    if args.cmd == "build":
        raw = {r: safe_path(Path(args.raw_root) / "AmazonEC2" / args.version / r / "index.csv") for r in args.regions}
        urls = {r: f"{BASE}/{args.version}/{r}/index.csv" for r in args.regions}
        entry = loader.build_snapshot(raw, Path(args.out), args.version, urls)
        MANIFEST.write_text(json.dumps(entry, indent=2, sort_keys=True) + "\n")
        print(json.dumps({k: entry[k] for k in ("price_list_version", "publication_date", "regions", "snapshot_hash", "counts")}, indent=2))
        return 0
    if args.cmd == "build-managed":
        from adapters.aws.catalog import managed
        versions = {"AmazonRDS": args.rds, "AmazonElastiCache": args.elasticache, "AmazonES": args.opensearch}
        if args.dynamodb:
            versions["AmazonDynamoDB"] = args.dynamodb
        if args.lambda_version:
            versions["AWSLambda"] = args.lambda_version
        if args.s3:
            versions["AmazonS3"] = args.s3
        raw = {(o, r): safe_path(Path(args.raw_root) / o / v / r / "index.csv") for o, v in versions.items() for r in args.regions}
        urls = {(o, r): f"https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/{o}/{versions[o]}/{r}/index.csv" for o, r in raw}
        entry = managed.build_snapshot(raw, versions, Path(args.out), urls)
        entry["files"] = [dict(f, url=urls[(f["offer"], f["region"])]) for f in entry["files"]]
        MANAGED_MANIFEST.write_text(json.dumps(entry, indent=2, sort_keys=True) + "\n")
        print(json.dumps({k: entry[k] for k in ("versions", "regions", "snapshot_hash")}, indent=2))
        return 0
    if args.cmd == "accept":
        return 1 if acceptance(Path(args.db), args.region) else 0
    if args.cmd == "slice":
        return make_slice(Path(args.src), Path(args.dest))
    return 2


SLICE_TYPES = ("m5.xlarge", "m6i.xlarge", "m7i.xlarge", "m6a.xlarge", "m6g.xlarge", "p5.4xlarge")


def make_slice(src: Path, dest: Path, types=SLICE_TYPES, oses=("Linux", "Windows")) -> int:
    """A small frozen slice of a real price file for offline tests: the preamble, the header, and a handful of SKUs
    (the acceptance items plus one example of each excluded category)."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    with open(src, newline="", encoding="utf-8") as f, open(dest, "w", newline="", encoding="utf-8") as out:
        rd, wr = csv.reader(f), csv.writer(out, lineterminator="\n")
        for _ in range(5):
            wr.writerow(next(rd))
        header = next(rd); wr.writerow(header)
        ix = {h: i for i, h in enumerate(header)}
        keep = 0
        for row in rd:
            fam, term = row[ix["Product Family"]], row[ix["TermType"]]
            ut, it = row[ix["usageType"]], row[ix["Instance Type"]]
            if term == "OnDemand" and fam in ("Storage", "System Operation", "Provisioned Throughput") \
                    and row[ix["Volume API Name"]] in ("gp2", "gp3", "gp3a", "io1", "io2", "st1", "standard"):
                wr.writerow(row); keep += 1
            elif term == "OnDemand" and fam == "Compute Instance" and it in types and \
                    row[ix["Operating System"]] in oses and row[ix["Pre Installed S/W"]] in ("NA", "SQL Std"):
                wr.writerow(row); keep += 1
            elif term == "OnDemand" and fam == "Compute Instance (bare metal)" and it == "m5.metal":
                wr.writerow(row); keep += 1
            elif term == "Reserved" and it == "m5.xlarge" and row[ix["Operating System"]] == "Linux" and keep < 400 and \
                    row[ix["Tenancy"]] == "Shared" and row[ix["Pre Installed S/W"]] == "NA" and row[ix["LeaseContractLength"]] == "1yr":
                wr.writerow(row); keep += 1
    print(f"slice rows kept: {keep}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
