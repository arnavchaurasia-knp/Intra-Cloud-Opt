"""Managed-service catalog snapshot: RDS / Aurora, ElastiCache and OpenSearch instance hours from the public Price List.

Sources (D-PRICING-TRUTH): https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/{AmazonRDS,AmazonElastiCache,AmazonES}/<version>/<region>/index.csv
Same rules as the EC2 loader: one pinned version per offer, SHA-256 of every file, On-Demand rows only, a zero or unparseable
rate is a defect (never a saving), and nothing not modelled is silently dropped (it lands in `excluded` with a reason).

What is modelled: instance-hour rows only (the rows that a like-for-like instance move re-prices).
  RDS          InstanceUsage, Multi-AZUsage and Multi-AZClusterUsage (readable standbys), and Aurora InstanceUsageIOOptimized, licence
               "No license required" or "License included". Bring-your-own-licence, bring-your-own-media and marketplace rows are excluded:
               a licence the customer owns does not move with a price. An I/O-Optimized instance is a different storage configuration
               ("config" variant) and twins only with other I/O-Optimized instances.
  Aurora rates Standard and I/O-Optimized storage (per GB-month) and Serverless v2 capacity (per capacity-unit hour) are loaded as
               rate offers (class managed.rate), not twinned: they let the I/O-mode lever use this region's real ratios.
  ElastiCache  NodeUsage (Redis, Valkey, Memcached). Outposts, durability and Extended Support rows are separate charges.
  OpenSearch   ESInstance. Extended Support, reserved "hourly fee" and storage rows are separate charges.
Capability facts beyond vCPU and memory come from the EC2 facts of the same hardware family (db.m6i.large = m6i.large).
vCPU and memory are the Price List's own, because a managed node reserves some memory (cache.m5.large is 6.38 GiB, not 8).
"""
from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from decimal import Decimal
from pathlib import Path

import duckdb

from adapters.aws.catalog import loader
from adapters.aws.catalog.loader import CURRENCY, _dec, _parse_gib, _parse_int, _slug, read_preamble, sha256_file
from adapters.aws.facts import provider as ec2_facts
from core.money import Money
from core.schema.offer import Catalog, Meter, Offer

LOADER_VERSION = "1"
OFFERS = {"AmazonRDS": "managed.db", "AmazonElastiCache": "managed.cache", "AmazonES": "managed.search",
          "AmazonDynamoDB": "managed.rate", "AWSLambda": "managed.rate", "AmazonS3": "managed.rate"}
RATE_OFFERS = ("AmazonDynamoDB", "AWSLambda", "AmazonS3")          # usage-priced services: only the rates the levers need, never twinned
LICENCES = {"No license required": "none", "License included": "included"}
_RDS_UT = re.compile(r"^(?:[A-Z0-9]+-)?(InstanceUsage|Multi-AZUsage|Multi-AZClusterUsage|InstanceUsageIOOptimized):(db\.[a-z0-9-]+\.[a-z0-9]+)$")
_AURORA_RATE_UT = re.compile(r"^(?:[A-Z0-9]+-)?Aurora:(StorageUsage|IO-OptimizedStorageUsage|ServerlessV2Usage|ServerlessV2IOOptimizedUsage)$")
_CACHE_UT = re.compile(r"^(?:[A-Z0-9]+-)?NodeUsage:(cache\.[a-z0-9-]+\.[a-z0-9]+)$")
_SEARCH_UT = re.compile(r"^(?:[A-Z0-9]+-)?ESInstance:([a-z0-9-]+\.[a-z0-9]+)$")

_DDB_UT = re.compile(r"^(?:[A-Z]{2,4}\d-)?(IA-)?(TimedStorage-ByteHrs|ReadRequestUnits|WriteRequestUnits|ReplWriteRequestUnits|ReadCapacityUnit-Hrs|"
                     r"WriteCapacityUnit-Hrs|ReplWriteCapacityUnit-Hrs)$")
_DDB_KIND = {"TimedStorage-ByteHrs": "storage", "ReadRequestUnits": "read", "WriteRequestUnits": "write", "ReplWriteRequestUnits": "replwrite",
             "ReadCapacityUnit-Hrs": "rcu", "WriteCapacityUnit-Hrs": "wcu", "ReplWriteCapacityUnit-Hrs": "replwcu"}
_LAMBDA_UT = re.compile(r"^(?:[A-Z]{2,4}\d-)?Lambda-(Provisioned-)?GB-Second(-ARM)?$")
# S3: storage (Standard, Reduced Redundancy, Standard-IA, Glacier Instant Retrieval) and the per-GB retrieval fees of the two infrequent classes.
# Usage types carry a region prefix such as APS3- or, for Ireland, EU-.
_S3_UT = re.compile(r"^(?:EU-|[A-Z]{2,4}\d-)?(TimedStorage-ByteHrs|TimedStorage-RRS-ByteHrs|TimedStorage-SIA-ByteHrs|TimedStorage-GIR-ByteHrs|"
                    r"Retrieval-SIA|Retrieval-GIR)$")
_S3_REF = {"TimedStorage-ByteHrs": "s3_storage/standard", "TimedStorage-RRS-ByteHrs": "s3_storage/rrs", "TimedStorage-SIA-ByteHrs": "s3_storage/sia",
           "TimedStorage-GIR-ByteHrs": "s3_storage/gir", "Retrieval-SIA": "s3_retrieval/sia", "Retrieval-GIR": "s3_retrieval/gir"}

_SCHEMA = """
create table meta(key varchar, value varchar);
create table offers(region varchar, offer_ref varchar, service_class varchar, itype varchar, engine varchar, edition varchar,
                    deployment varchar, licence varchar, vcpu varchar, mem_gib varchar, rate varchar, unit_src varchar,
                    sku varchar, usage_type varchar, config varchar);
create table excluded(region varchar, offer varchar, reason varchar, n bigint, example varchar);
create table defects(region varchar, offer varchar, kind varchar, sku varchar, usage_type varchar, detail varchar);
"""
_COLS = ('SKU, TermType, Unit, PricePerUnit, Currency, "Product Family" AS family, "Instance Type" AS itype, vCPU, '
         '"Region Code" AS region_code, usageType')
_RDS = ', "Memory" AS mem, "Database Engine" AS engine, "Database Edition" AS edition, "License Model" AS licence, "Deployment Option" AS deploy'
_CACHE = ', Memory AS mem, "Cache Engine" AS engine'
_SEARCH = ', "Memory (GiB)" AS mem'


def _aurora_rate_rows(path: Path, region: str):
    """Aurora storage and Serverless v2 capacity rates, per engine: (ref, engine, rate). Engine-neutral rows ('Any') are skipped."""
    con = duckdb.connect()
    con.execute(f"create view p as select * from read_csv('{path.as_posix()}', skip=5, header=true, all_varchar=true, ignore_errors=true)")
    out = []
    for ut, price, engine, rc, term in con.execute(
            'select usageType, PricePerUnit, "Database Engine", "Region Code", TermType from p '
            "where \"Product Family\" in ('Database Storage','ServerlessV2')").fetchall():
        m = _AURORA_RATE_UT.match(ut or "")
        eng = _slug(engine or "")
        if not m or term != "OnDemand" or rc != region or eng not in ("aurora_mysql", "aurora_postgresql"):
            continue
        kind, mode = {"StorageUsage": ("aurora_storage", "standard"), "IO-OptimizedStorageUsage": ("aurora_storage", "io_optimized"),
                      "ServerlessV2Usage": ("aurora_acu", "standard"), "ServerlessV2IOOptimizedUsage": ("aurora_acu", "io_optimized")}[m.group(1)]
        rate = _dec(price)
        if rate is not None and rate > 0:
            out.append((f"{kind}/{eng}/{mode}", eng, rate))
    return out


def _usage_rate_rows(path: Path, offer: str, region: str):
    """DynamoDB table-class rates (Standard and Standard-IA: storage, on-demand and provisioned requests, replicated writes) and Lambda
    duration rates (x86 and Arm, on-demand and provisioned concurrency). Where a usage type has several priced rows (free-tier row at 0,
    volume tiers) the first PRICED tier is used (lowest starting range); the ratio between classes is what the levers read."""
    con = duckdb.connect()
    con.execute(f"create view p as select * from read_csv('{path.as_posix()}', skip=5, header=true, all_varchar=true, ignore_errors=true)")
    best: dict[str, tuple] = {}
    for ut, price, start, rc, term, unit, sku in con.execute(
            'select usageType, PricePerUnit, StartingRange, "Region Code", TermType, Unit, SKU from p').fetchall():
        if term != "OnDemand" or rc != region:
            continue
        rate = _dec(price)
        if rate is None or rate <= 0:
            continue
        if offer == "AmazonDynamoDB":
            m = _DDB_UT.match(ut or "")
            ref = f"ddb_{_DDB_KIND[m.group(2)]}/{'ia' if m.group(1) else 'standard'}" if m else None
        elif offer == "AmazonS3":
            m = _S3_UT.match(ut or "")
            ref = _S3_REF[m.group(1)] if m else None
        else:
            m = _LAMBDA_UT.match(ut or "")
            ref = f"lambda_{'provisioned' if m.group(1) else 'duration'}/{'arm' if m.group(2) else 'x86'}" if m else None
        if ref is None:
            continue
        order = Decimal(start) if start and re.fullmatch(r"\d+(\.\d+)?", start) else Decimal(0)
        if ref not in best or order < best[ref][0]:
            best[ref] = (order, rate, unit, sku, ut)
    return [(ref, rate, unit, sku, ut) for ref, (_o, rate, unit, sku, ut) in best.items()]


def _rows(path: Path, offer: str):
    con = duckdb.connect()
    con.execute(f"create view p as select * from read_csv('{path.as_posix()}', skip=5, header=true, all_varchar=true, ignore_errors=true)")
    extra = {"AmazonRDS": _RDS, "AmazonElastiCache": _CACHE, "AmazonES": _SEARCH}[offer]
    fam = {"AmazonRDS": "Database Instance", "AmazonElastiCache": "Cache Instance", "AmazonES": "Amazon OpenSearch Service Instance"}[offer]
    cur = con.execute(f"select {_COLS}{extra} from p where \"Product Family\" = '{fam}' order by SKU")
    cols = [c[0] for c in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def _mem(s):
    return _parse_gib(s) or _dec(s)               # RDS and ElastiCache say "8 GiB"; OpenSearch says "16"


def _read(offer: str, region: str, path: Path):
    cls = OFFERS[offer]
    out, excl, defects = [], Counter(), []
    if offer in RATE_OFFERS:
        for ref, rate, unit, sku, ut in _usage_rate_rows(path, offer, region):
            out.append((region, ref, cls, ref, "", "", "", "", "0", "0", str(rate), unit, sku, ut, ""))
        return out, excl, defects
    seen: dict[str, str] = {}
    for r in _rows(path, offer):
        ut = r["usageType"] or ""
        if r["TermType"] != "OnDemand":
            excl["commitment_term_row"] += 1
            continue
        if r["region_code"] != region:
            excl["other_location_never_fallback"] += 1
            continue
        if offer == "AmazonRDS":
            m = _RDS_UT.match(ut)
            if not m:
                excl["not_an_instance_hour_row"] += 1
                continue
            licence = LICENCES.get(r["licence"])
            if licence is None:
                excl["licence_model_unmodelled"] += 1
                continue
            deployment = {"Multi-AZUsage": "multi_az", "Multi-AZClusterUsage": "multi_az_cluster"}.get(m.group(1), "single_az")
            deploy_col = (r["deploy"] or "")
            if (not deploy_col.startswith("Multi-AZ (") if deployment == "multi_az_cluster" else
                    deploy_col.replace("-", "_").lower() != deployment):
                excl["deployment_mismatch"] += 1
                continue
            config = "io_optimized" if m.group(1) == "InstanceUsageIOOptimized" else "standard"
            itype, engine, edition = r["itype"], _slug(r["engine"] or ""), _slug(r["edition"] or "") or "none"     # the column spells the size in full; the usage type abbreviates it ("16xl")
            ref = f"{itype}/{engine}/{edition}/{deployment}/{licence}" + ("/io_optimized" if config == "io_optimized" else "")
        elif offer == "AmazonElastiCache":
            m = _CACHE_UT.match(ut)
            if not m:
                excl["not_a_node_hour_row"] += 1
                continue
            itype, engine, edition, deployment, licence, config = r["itype"], _slug(r["engine"] or ""), "", "", "", ""
            ref = f"{itype}/{engine}"
        else:
            m = _SEARCH_UT.match(ut)
            if not m:
                excl["not_an_instance_hour_row"] += 1
                continue
            itype, engine, edition, deployment, licence, config = r["itype"], "opensearch", "", "", "", ""
            ref = itype
        vcpu, mem, rate = _parse_int(r["vCPU"]), _mem(r["mem"]), _dec(r["PricePerUnit"])
        if vcpu is None or mem is None:
            defects.append((region, offer, "attribute_unparseable", r["SKU"], ut, f"vcpu={r['vCPU']!r} memory={r['mem']!r}"))
            continue
        if rate is None or rate == 0 or r["Currency"] != CURRENCY:
            defects.append((region, offer, "bad_rate", r["SKU"], ut, f"{r['PricePerUnit']!r} {r['Currency']}"))
            continue
        if ref in seen:
            if seen[ref] != r["PricePerUnit"]:
                defects.append((region, offer, "duplicate_conflict", r["SKU"], ut, f"{ref} has two different rates"))
            continue
        seen[ref] = r["PricePerUnit"]
        out.append((region, ref, cls, itype, engine, edition, deployment, licence, str(vcpu), str(mem), str(rate), r["Unit"], r["SKU"], ut,
                    config))
    if offer == "AmazonRDS":                      # an I/O-Optimized line often carries no engine text; both Aurora engines are priced alike
        out += _engine_neutral(out)
        for ref, engine, rate in _aurora_rate_rows(path, region):
            out.append((region, ref, "managed.rate", ref, engine, "", "", "", "0", "0", str(rate), "", "", "", ""))
    return out, excl, defects


def _engine_neutral(rows):
    """An 'aurora_any' twin of every I/O-Optimized Aurora instance where both engines have the same rate (never where they differ)."""
    by: dict = {}
    for r in rows:
        if r[14] == "io_optimized" and r[4] in ("aurora_mysql", "aurora_postgresql"):
            by.setdefault((r[0], r[3], r[6], r[7]), {})[r[4]] = r
    out = []
    for (region, itype, deployment, licence), e in by.items():
        if len(e) == 2 and e["aurora_mysql"][10] == e["aurora_postgresql"][10]:
            r = e["aurora_postgresql"]
            out.append((region, f"{itype}/aurora_any/none/{deployment}/{licence}/io_optimized", r[2], itype, "aurora_any", "none", deployment,
                        licence, r[8], r[9], r[10], r[11], r[12], r[13], "io_optimized"))
    return out


def build_snapshot(raw: dict[tuple[str, str], Path], versions: dict[str, str], out_db: Path, urls: dict | None = None) -> dict:
    """raw: (offer code, region) -> price file. versions: offer code -> pinned Price List version."""
    for (offer, region), p in raw.items():
        pre = read_preamble(p)
        if pre.get("OfferCode") != offer or pre.get("Version") != versions[offer]:
            raise ValueError(f"{offer} {region}: file is {pre.get('OfferCode')} {pre.get('Version')}, expected {offer} {versions[offer]}")
    out_db.parent.mkdir(parents=True, exist_ok=True)
    if out_db.exists():
        out_db.unlink()  # NOSONAR: the operator names this path on the command line; using it is the point
    con = duckdb.connect(str(out_db))
    con.execute(_SCHEMA)
    files, counts = [], {}
    for (offer, region), p in sorted(raw.items()):
        rows, excl, defects = _read(offer, region, p)
        for row in sorted(rows, key=lambda x: (x[1], x[13])):
            con.execute("insert into offers values (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", list(row))
        for reason, n in sorted(excl.items()):
            con.execute("insert into excluded values (?,?,?,?,?)", [region, offer, reason, n, ""])
        for d in defects:
            con.execute("insert into defects values (?,?,?,?,?,?)", list(d))
        files.append(dict(offer=offer, region=region, url=(urls or {}).get((offer, region), ""), sha256=sha256_file(p),
                          bytes=p.stat().st_size))
        counts[f"{offer}/{region}"] = dict(offers=len(rows), defects=len(defects), excluded=sum(excl.values()))
    h = hashlib.sha256()
    for table, order in (("offers", "1,2,14"), ("excluded", "1,2,3"), ("defects", "1,2,3,4")):
        for row in con.execute(f"select * from {table} order by {order}").fetchall():
            h.update(repr(row).encode())
    snap_hash = h.hexdigest()
    pub = {o: read_preamble(next(p for (oo, _), p in raw.items() if oo == o))["Publication Date"] for o in versions}
    meta = dict(loader_version=LOADER_VERSION, snapshot_hash=snap_hash, currency=CURRENCY, versions=json.dumps(versions, sort_keys=True),
                publication_dates=json.dumps(pub, sort_keys=True), regions=",".join(sorted({r for _, r in raw})))
    for k, v in meta.items():
        con.execute("insert into meta values (?,?)", [k, v])
    con.close()
    return dict(versions=versions, publication_dates=pub, regions=sorted({r for _, r in raw}), loader_version=LOADER_VERSION,
                snapshot_hash=snap_hash, files=files, counts=counts)


def load_catalog(db: Path, regions: list[str] | None = None) -> Catalog:
    con = duckdb.connect(str(db), read_only=True)
    meta = dict(con.execute("select key, value from meta").fetchall())
    want = regions or meta["regions"].split(",")
    offers = []
    for (region, ref, cls, itype, engine, edition, deployment, licence, vcpu, mem, rate, _unit, _sku, _ut, config) in \
            con.execute("select * from offers order by region, offer_ref").fetchall():
        if region not in want:
            continue
        if cls == "managed.rate":                     # Aurora storage / capacity-unit rates: looked up by the lever, never twinned
            offers.append(Offer(ref, cls, region, {}, {}, (Meter("rate_per_unit", Money(Decimal(rate), CURRENCY)),)))
            continue
        base = re.sub(r"^(db|cache)\.", "", itype)
        base = re.sub(r"\.search$", "", base)
        caps = dict(ec2_facts.vm_caps(base))                  # same hardware family as the EC2 type of the same name
        caps.update({"cpu.logical": Decimal(vcpu), "mem.gib": Decimal(mem)})          # the Price List's own figures win
        variant = {"engine": engine} if cls == "managed.cache" else {} if cls == "managed.search" else \
            {"engine": engine, "edition": edition, "deployment": deployment, "licence": licence, "config": config}
        offers.append(Offer(ref, cls, region, variant, caps, (Meter("time_hours", Money(Decimal(rate), CURRENCY)),)))
    con.close()
    pub = json.loads(meta["publication_dates"])
    snap_id = f"aws-managed-{meta['snapshot_hash'][:12]}"
    return Catalog(snap_id, min(v[:10] for v in pub.values()), CURRENCY, tuple(offers))


def load_combined(ec2_db: Path, managed_db: Path | None = None) -> Catalog:
    """The catalog a run prices against: the EC2 / EBS snapshot, plus the managed-service snapshot when one is given."""
    base = loader.load_catalog(ec2_db)
    return base if managed_db is None else Catalog.merge(base, load_catalog(managed_db))
