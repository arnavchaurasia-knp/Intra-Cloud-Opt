"""Managed-service catalog snapshot: RDS / Aurora, ElastiCache and OpenSearch instance hours from the public Price List.

Sources (D-PRICING-TRUTH): https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/{AmazonRDS,AmazonElastiCache,AmazonES}/<version>/<region>/index.csv
Same rules as the EC2 loader: one pinned version per offer, SHA-256 of every file, On-Demand rows only, a zero or unparseable
rate is a defect (never a saving), and nothing not modelled is silently dropped (it lands in `excluded` with a reason).

What is modelled: instance-hour rows only (the rows that a like-for-like instance move re-prices).
  RDS          InstanceUsage and Multi-AZUsage, licence "No license required" or "License included". Bring-your-own-licence,
               bring-your-own-media and marketplace rows are excluded: a licence the customer owns does not move with a price.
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
OFFERS = {"AmazonRDS": "managed.db", "AmazonElastiCache": "managed.cache", "AmazonES": "managed.search"}
LICENCES = {"No license required": "none", "License included": "included"}
_RDS_UT = re.compile(r"^(?:[A-Z0-9]+-)?(InstanceUsage|Multi-AZUsage):(db\.[a-z0-9-]+\.[a-z0-9]+)$")
_CACHE_UT = re.compile(r"^(?:[A-Z0-9]+-)?NodeUsage:(cache\.[a-z0-9-]+\.[a-z0-9]+)$")
_SEARCH_UT = re.compile(r"^(?:[A-Z0-9]+-)?ESInstance:([a-z0-9-]+\.[a-z0-9]+)$")

_SCHEMA = """
create table meta(key varchar, value varchar);
create table offers(region varchar, offer_ref varchar, service_class varchar, itype varchar, engine varchar, edition varchar,
                    deployment varchar, licence varchar, vcpu varchar, mem_gib varchar, rate varchar, unit_src varchar,
                    sku varchar, usage_type varchar);
create table excluded(region varchar, offer varchar, reason varchar, n bigint, example varchar);
create table defects(region varchar, offer varchar, kind varchar, sku varchar, usage_type varchar, detail varchar);
"""
_COLS = ('SKU, TermType, Unit, PricePerUnit, Currency, "Product Family" AS family, "Instance Type" AS itype, vCPU, '
         '"Region Code" AS region_code, usageType')
_RDS = ', "Memory" AS mem, "Database Engine" AS engine, "Database Edition" AS edition, "License Model" AS licence, "Deployment Option" AS deploy'
_CACHE = ', Memory AS mem, "Cache Engine" AS engine'
_SEARCH = ', "Memory (GiB)" AS mem'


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
            deployment = "multi_az" if m.group(1) == "Multi-AZUsage" else "single_az"
            if (r["deploy"] or "").replace("-", "_").lower() != deployment:
                excl["deployment_mismatch"] += 1
                continue
            itype, engine, edition = r["itype"], _slug(r["engine"] or ""), _slug(r["edition"] or "") or "none"     # the column spells the size in full; the usage type abbreviates it ("16xl")
            ref = f"{itype}/{engine}/{edition}/{deployment}/{licence}"
        elif offer == "AmazonElastiCache":
            m = _CACHE_UT.match(ut)
            if not m:
                excl["not_a_node_hour_row"] += 1
                continue
            itype, engine, edition, deployment, licence = r["itype"], _slug(r["engine"] or ""), "", "", ""
            ref = f"{itype}/{engine}"
        else:
            m = _SEARCH_UT.match(ut)
            if not m:
                excl["not_an_instance_hour_row"] += 1
                continue
            itype, engine, edition, deployment, licence = r["itype"], "opensearch", "", "", ""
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
        out.append((region, ref, cls, itype, engine, edition, deployment, licence, str(vcpu), str(mem), str(rate), r["Unit"], r["SKU"], ut))
    return out, excl, defects


def build_snapshot(raw: dict[tuple[str, str], Path], versions: dict[str, str], out_db: Path, urls: dict | None = None) -> dict:
    """raw: (offer code, region) -> price file. versions: offer code -> pinned Price List version."""
    for (offer, region), p in raw.items():
        pre = read_preamble(p)
        if pre.get("OfferCode") != offer or pre.get("Version") != versions[offer]:
            raise ValueError(f"{offer} {region}: file is {pre.get('OfferCode')} {pre.get('Version')}, expected {offer} {versions[offer]}")
    out_db.parent.mkdir(parents=True, exist_ok=True)
    if out_db.exists():
        out_db.unlink()
    con = duckdb.connect(str(out_db))
    con.execute(_SCHEMA)
    files, counts = [], {}
    for (offer, region), p in sorted(raw.items()):
        rows, excl, defects = _read(offer, region, p)
        for row in sorted(rows, key=lambda x: (x[1], x[13])):
            con.execute("insert into offers values (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", list(row))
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
    for (region, ref, cls, itype, engine, edition, deployment, licence, vcpu, mem, rate, *_rest) in \
            con.execute("select * from offers order by region, offer_ref").fetchall():
        if region not in want:
            continue
        base = re.sub(r"^(db|cache)\.", "", itype)
        base = re.sub(r"\.search$", "", base)
        caps = dict(ec2_facts.vm_caps(base))                  # same hardware family as the EC2 type of the same name
        caps.update({"cpu.logical": Decimal(vcpu), "mem.gib": Decimal(mem)})          # the Price List's own figures win
        variant = {"engine": engine} if cls == "managed.cache" else {} if cls == "managed.search" else \
            {"engine": engine, "edition": edition, "deployment": deployment, "licence": licence}
        offers.append(Offer(ref, cls, region, variant, caps, (Meter("time_hours", Money(Decimal(rate), CURRENCY)),)))
    con.close()
    pub = json.loads(meta["publication_dates"])
    snap_id = f"aws-managed-{meta['snapshot_hash'][:12]}"
    return Catalog(snap_id, min(v[:10] for v in pub.values()), CURRENCY, tuple(offers))


def load_combined(ec2_db: Path, managed_db: Path | None = None) -> Catalog:
    """The catalog a run prices against: the EC2 / EBS snapshot, plus the managed-service snapshot when one is given."""
    base = loader.load_catalog(ec2_db)
    return base if managed_db is None else Catalog.merge(base, load_catalog(managed_db))
