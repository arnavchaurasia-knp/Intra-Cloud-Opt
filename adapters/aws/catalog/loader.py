"""AWS catalog snapshot (M2): public Price List CSV for the EC2 offer -> a pinned DuckDB snapshot -> core Catalog.

The EC2 offer file carries both service classes v1 needs: virtual machines ("Compute Instance") and block storage
("Storage", "System Operation", "Provisioned Throughput"). Source: https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonEC2/

Rules enforced here (build prompt rule 7, 12 and the M2 conditions):
  * one pinned version per snapshot; every file recorded with URL and SHA-256 (see fetch.py / manifest.json)
  * units checked per SKU (units.py); an unknown unit is a defect, never a guess
  * gp3 throughput sanity gate on EVERY region loaded (price_unit_anomaly)
  * zero rate on an in-scope SKU is a defect and the SKU is excluded; never a saving
  * overrides (overrides.json) beat the file, and are recorded; empty today
  * nothing that is not modelled is silently dropped: it lands in `excluded` with a reason and a count
No wall-clock time is stored in the snapshot, so the same files always give the same snapshot hash.
"""
from __future__ import annotations

import csv
import hashlib
import json
import re
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
from pathlib import Path

import duckdb

from adapters.aws.catalog.units import UnitError, normalise, throughput_ratio_ok
from adapters.aws.facts import provider as ec2_facts
from core.money import Money
from core.schema.offer import Catalog, Dial, Meter, Offer

LOADER_VERSION = "1"
OFFER_CODE = "AmazonEC2"
CURRENCY = "USD"
HERE = Path(__file__).resolve().parent
ALLOWANCES = HERE.parent / "facts" / "ebs_allowances.json"
EBS_CLASSES = HERE.parent / "facts" / "ebs_classes.json"
OVERRIDES = HERE / "overrides.json"

# D-BUNDLE: an instance with attached NVMe has no like-for-like twin without it. The volume type that can re-add that capacity is
# gp3 (capacity-only here: its included baseline performance is NOT claimed to match local NVMe; the report says so and the
# customer must assert the local disk can be replaced). A fact about the provider, so it lives in the adapter.
LOCAL_DISK_DIM = "local_disk.gib"
LOCAL_DISK_SUBSTITUTE = "gp3"
INCLUDED_VOLUME_TYPES = ("gp2", "gp3", "io1", "st1", "sc1")
_BLOCK_STEM = re.compile(r"^(?:[A-Z0-9]+-)?EBS:(VolumeUsage|VolumeP-IOPS|VolumeP-Throughput|VolumeConsumedUsage|VolumeIOUsage)(?:\.(.*))?$")
_OS_LICENCE = {"No License required": "none", "Bring your own license": "byol"}

_SCHEMA = """
create table meta(key varchar, value varchar);
create table offers(region varchar, offer_ref varchar, service_class varchar, os varchar, licence varchar, tenancy varchar,
                    vcpu varchar, mem_gib varchar, size_max_gib varchar, iops_max varchar, tput_max varchar);
create table rates(region varchar, offer_ref varchar, role varchar, unit_src varchar, unit_canonical varchar,
                   rate_src varchar, rate varchar, currency varchar, sku varchar, rate_code varchar,
                   usage_type varchar, override_id varchar);
create table excluded(region varchar, reason varchar, n bigint, example_usage_type varchar);
create table defects(region varchar, kind varchar, sku varchar, usage_type varchar, detail varchar);
create table overrides_applied(override_id varchar, region varchar, usage_type varchar, role varchar,
                               rate_before varchar, rate_after varchar, source_url varchar);
"""


def read_preamble(path: Path) -> dict:
    out = {}
    with open(path, newline="", encoding="utf-8") as f:
        for i, row in enumerate(csv.reader(f)):
            if i >= 5:
                break
            if len(row) >= 2:
                out[row[0]] = row[1]
    return out


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _dec(s):
    try:
        return Decimal(s)
    except (InvalidOperation, TypeError):
        return None


def _parse_gib(s):
    m = re.fullmatch(r"\s*([\d,]*\.?\d+)\s*GiB\s*", s or "")
    return Decimal(m.group(1).replace(",", "")) if m else None


def _parse_tib_as_gib(s):
    m = re.fullmatch(r"\s*([\d,]*\.?\d+)\s*TiB\s*", s or "")
    return Decimal(m.group(1).replace(",", "")) * 1024 if m else None


def _parse_mibps(s):
    m = re.fullmatch(r"\s*(\d+)\s*MiB/s\s*", s or "")
    return Decimal(m.group(1)) if m else None


def _parse_int(s):
    return Decimal(s) if s and re.fullmatch(r"\d+", s) else None


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")


def _load_overrides(path: Path) -> list[dict]:
    data = json.loads(path.read_text())
    required = {"id", "region", "usage_type", "role", "rate", "source_url", "source_quote", "checked", "reason"}
    for o in data.get("overrides", []):
        missing = required - set(o)
        if missing:
            raise ValueError(f"override {o.get('id')!r} is missing {sorted(missing)}")
    return data.get("overrides", [])


class _Region:
    """Collects one region's rows, defects and exclusions."""

    def __init__(self, region: str, overrides: list[dict]):
        self.region = region
        self.offers: dict[str, dict] = {}
        self.rates: list[dict] = []
        self.defects: list[tuple] = []
        self.excluded: Counter = Counter()
        self.excluded_example: dict[str, str] = {}
        self.overrides = [o for o in overrides if o["region"] == region]
        self.applied: list[tuple] = []

    def exclude(self, reason: str, usage_type: str = "", n: int = 1):
        self.excluded[reason] += n
        self.excluded_example.setdefault(reason, usage_type)

    def defect(self, kind: str, sku: str, usage_type: str, detail: str):
        self.defects.append((self.region, kind, sku, usage_type, detail))

    def add_rate(self, offer_ref: str, role: str, row: dict):
        usage_type = row["usageType"] or ""
        src = _dec(row["PricePerUnit"])
        if src is None:
            return self.defect("rate_unparseable", row["SKU"], usage_type, repr(row["PricePerUnit"]))
        if row["Currency"] != CURRENCY:
            return self.defect("currency_unexpected", row["SKU"], usage_type, row["Currency"])
        try:
            rate, canonical = normalise(role, row["Unit"], src)
        except UnitError as e:
            return self.defect("unit_unknown", row["SKU"], usage_type, str(e))
        if src == 0:
            return self.defect("zero_rate", row["SKU"], usage_type, f"{role} priced at zero")
        override_id = ""
        for o in self.overrides:
            if o["usage_type"] == usage_type and o["role"] == role:
                before, rate, override_id = rate, Decimal(str(o["rate"])), o["id"]
                self.applied.append((o["id"], self.region, usage_type, role, str(before), str(rate), o["source_url"]))
        self.rates.append(dict(region=self.region, offer_ref=offer_ref, role=role, unit_src=row["Unit"],
                               unit_canonical=canonical, rate_src=str(src), rate=str(rate), currency=CURRENCY,
                               sku=row["SKU"], rate_code=row["RateCode"], usage_type=usage_type, override_id=override_id))


def _query(con, sql: str) -> list[dict]:
    cur = con.execute(sql)
    cols = [c[0] for c in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


_COLS = ('SKU, RateCode, TermType, Unit, PricePerUnit, Currency, "Product Family" AS family, "Instance Type" AS itype, '
         'vCPU, Memory, "Operating System" AS os, "License Model" AS licence, "Pre Installed S/W" AS sw, Tenancy, '
         'CapacityStatus, usageType, "Region Code" AS region_code, "Volume API Name" AS vtype, '
         '"EBS AZ Configuration" AS az, "Max Volume Size" AS maxsize, "Max IOPS/volume" AS maxiops, '
         '"Max throughput/volume" AS maxtput, MarketOption AS market')


def _read_region(csv_path: Path, region: str, overrides: list[dict]) -> _Region:
    con = duckdb.connect()
    con.execute(f"create view p as select * from read_csv('{csv_path.as_posix()}', skip=5, header=true, "
                f"all_varchar=true, ignore_errors=true)")
    R = _Region(region, overrides)
    rows = _query(con, f"select {_COLS} from p where \"Product Family\" in ('Compute Instance','Compute Instance (bare metal)',"
                       f"'Storage','System Operation','Provisioned Throughput') order by SKU, RateCode")
    for r in rows:
        if r["TermType"] != "OnDemand":
            R.exclude("commitment_term_row", r["usageType"] or "")
            continue
        if r["region_code"] != region:
            R.exclude("other_location_never_fallback", r["usageType"] or "")   # never fall back to another location
            continue
        if r["family"] == "Compute Instance (bare metal)":
            R.exclude("bare_metal_unmodelled", r["usageType"] or "")
        elif r["family"] == "Compute Instance":
            _vm_row(R, r)
        else:
            _block_row(R, r)
    _block_sanity(R)
    return R


def _vm_row(R: _Region, r: dict) -> None:
    ut = r["usageType"] or ""
    if r["os"] in (None, "NA"):
        return R.exclude("no_operating_system", ut)
    if r["Tenancy"] != "Shared":
        return R.exclude("tenancy_not_shared", ut)
    if r["sw"] != "NA":
        return R.exclude("licensed_software_bundle", ut)
    if r["CapacityStatus"] != "Used":
        return R.exclude("capacity_reservation_row", ut)
    if r["market"] == "CapacityBlock":          # a different purchase option; its rows carry a $0.00 placeholder rate
        return R.exclude("capacity_block_purchase_option", ut)
    if r["market"] != "OnDemand":
        return R.exclude("market_option_unmodelled", ut)
    licence = _OS_LICENCE.get(r["licence"])
    if licence is None:
        return R.exclude("licence_model_unmodelled", ut)
    vcpu, mem = _parse_int(r["vCPU"]), _parse_gib(r["Memory"])
    if vcpu is None or mem is None:
        return R.defect("attribute_unparseable", r["SKU"], ut, f"vcpu={r['vCPU']!r} memory={r['Memory']!r}")
    ref = f"{r['itype']}/{_slug(r['os'])}/{licence}"
    if ref in R.offers:
        prev = next(x for x in R.rates if x["offer_ref"] == ref and x["role"] == "time_hours")
        if prev["rate_src"] != r["PricePerUnit"]:
            R.defect("duplicate_conflict", r["SKU"], ut, f"{ref} has two different rates")
        return
    n_before = len(R.rates)
    R.add_rate(ref, "time_hours", r)
    if len(R.rates) == n_before:
        return                                   # defect recorded; no offer without a valid rate
    R.offers[ref] = dict(region=R.region, offer_ref=ref, service_class="compute.vm", os=_slug(r["os"]), licence=licence,
                         tenancy="shared", vcpu=str(vcpu), mem_gib=str(mem), size_max_gib="", iops_max="", tput_max="")


def _block_row(R: _Region, r: dict) -> None:
    ut = r["usageType"] or ""
    vtype = r["vtype"]
    m = _BLOCK_STEM.match(ut)
    if vtype is None or m is None:
        return R.exclude("not_a_volume_row", ut)
    stem, suffix = m.group(1), m.group(2) or ""
    if (r["az"] or "single-az") != "single-az":
        return R.exclude("az_config_unmodelled", ut)
    if vtype in ("gp3a", "io2a"):
        return R.exclude("consumed_billing_advisory_only", ut)       # bills on stored bytes; a bill cannot show it
    if vtype == "io2" or re.search(r"\btier\d+\b", suffix):
        return R.exclude("tiered_rate_unmodelled", ut)
    if vtype == "standard":
        return R.exclude("per_io_billing_unmodelled", ut)
    if vtype not in INCLUDED_VOLUME_TYPES:
        return R.exclude("unknown_volume_type", ut)
    role = {"VolumeUsage": "capacity_gib_month", "VolumeP-IOPS": "blk.iops", "VolumeP-Throughput": "blk.throughput_mibps"}.get(stem)
    if role is None:
        return R.exclude("not_a_volume_row", ut)
    ref = vtype
    if role == "capacity_gib_month":
        R.offers[ref] = dict(region=R.region, offer_ref=ref, service_class="storage.block", os="", licence="", tenancy="",
                             vcpu="", mem_gib="", size_max_gib=str(_parse_tib_as_gib(r["maxsize"]) or ""),
                             iops_max=str(_parse_int(r["maxiops"]) or ""), tput_max=str(_parse_mibps(r["maxtput"]) or ""))
    R.add_rate(ref, role, r)


def _block_sanity(R: _Region) -> None:
    """Drop rates of volumes whose capacity rate is missing; run the gp3 throughput unit gate."""
    have_capacity = {x["offer_ref"] for x in R.rates if x["role"] == "capacity_gib_month"}
    for ref in [k for k, v in R.offers.items() if v["service_class"] == "storage.block" and k not in have_capacity]:
        del R.offers[ref]
    R.rates = [x for x in R.rates if x["offer_ref"] in R.offers]
    gp3 = {x["role"]: x for x in R.rates if x["offer_ref"] == "gp3"}
    if "blk.throughput_mibps" in gp3 and "capacity_gib_month" in gp3:
        t, s = Decimal(gp3["blk.throughput_mibps"]["rate"]), Decimal(gp3["capacity_gib_month"]["rate"])
        if not throughput_ratio_ok(t, s):
            bad = gp3["blk.throughput_mibps"]
            R.defect("price_unit_anomaly", bad["sku"], bad["usage_type"],
                     f"gp3 throughput {t} per MiB/s-month vs {s} per GiB-month is outside 0.3-0.7x; unit={bad['unit_src']}")
            R.rates = [x for x in R.rates if x is not bad]        # quarantined: gp3 loads without a throughput dial


def build_snapshot(raw_files: dict[str, Path], out_db: Path, version: str, source_urls: dict[str, str] | None = None,
                   overrides_path: Path = OVERRIDES) -> dict:
    """raw_files: region -> price file path. Returns the snapshot's manifest entry."""
    overrides = _load_overrides(overrides_path)
    regions = sorted(raw_files)
    pubs = {r: read_preamble(raw_files[r]) for r in regions}
    for r, pre in pubs.items():
        if pre.get("Version") != version or pre.get("OfferCode") != OFFER_CODE:
            raise ValueError(f"{r}: file is {pre.get('OfferCode')} {pre.get('Version')}, expected {OFFER_CODE} {version}")
    out_db.parent.mkdir(parents=True, exist_ok=True)
    if out_db.exists():
        out_db.unlink()
    con = duckdb.connect(str(out_db))
    con.execute(_SCHEMA)
    files, counts = [], {}
    for region in regions:
        R = _read_region(raw_files[region], region, overrides)
        for o in sorted(R.offers.values(), key=lambda o: o["offer_ref"]):
            con.execute("insert into offers values (?,?,?,?,?,?,?,?,?,?,?)", list(o.values()))
        for x in sorted(R.rates, key=lambda x: (x["offer_ref"], x["role"], x["usage_type"])):
            con.execute("insert into rates values (?,?,?,?,?,?,?,?,?,?,?,?)", list(x.values()))
        for reason, n in sorted(R.excluded.items()):
            con.execute("insert into excluded values (?,?,?,?)", [region, reason, n, R.excluded_example.get(reason, "")])
        for d in R.defects:
            con.execute("insert into defects values (?,?,?,?,?)", list(d))
        for a in R.applied:
            con.execute("insert into overrides_applied values (?,?,?,?,?,?,?)", list(a))
        files.append(dict(region=region, url=(source_urls or {}).get(region, ""), sha256=sha256_file(raw_files[region]),
                          bytes=raw_files[region].stat().st_size))
        counts[region] = dict(offers=len(R.offers), rates=len(R.rates), defects=len(R.defects),
                              excluded=sum(R.excluded.values()))
    h = hashlib.sha256()
    for table, order in (("offers", "1,2"), ("rates", "1,2,3,11"), ("excluded", "1,2"), ("defects", "1,2,3,4")):
        for row in con.execute(f"select * from {table} order by {order}").fetchall():
            h.update(repr(row).encode())
    snap_hash = h.hexdigest()
    pub = pubs[regions[0]]["Publication Date"]
    for k, v in dict(offer_code=OFFER_CODE, price_list_version=version, publication_date=pub, regions=",".join(regions),
                     loader_version=LOADER_VERSION, snapshot_hash=snap_hash, currency=CURRENCY,
                     overrides_in_force=str(len(overrides))).items():
        con.execute("insert into meta values (?,?)", [k, v])
    con.close()
    return dict(offer_code=OFFER_CODE, price_list_version=version, publication_date=pub, regions=regions,
                loader_version=LOADER_VERSION, snapshot_hash=snap_hash, files=files, counts=counts)


def snapshot_meta(db: Path) -> dict:
    con = duckdb.connect(str(db), read_only=True)
    m = dict(con.execute("select key, value from meta").fetchall())
    con.close()
    return m


def defects(db: Path) -> list[tuple]:
    con = duckdb.connect(str(db), read_only=True)
    out = con.execute("select * from defects order by 1,2,3,4").fetchall()
    con.close()
    return out


def load_catalog(db: Path, regions: list[str] | None = None, allowances_path: Path = ALLOWANCES,
                 classes_path: Path = EBS_CLASSES) -> Catalog:
    """Core Catalog for the sweep. Capability facts beyond the catalog's own (CPU count, memory) arrive in M4/M5."""
    allow = json.loads(allowances_path.read_text())
    classes = json.loads(classes_path.read_text())["classes"]
    con = duckdb.connect(str(db), read_only=True)
    meta = dict(con.execute("select key, value from meta").fetchall())
    want = regions or meta["regions"].split(",")
    offers = []
    rate_rows = defaultdict(list)
    for r in con.execute("select region, offer_ref, role, rate from rates order by 1,2,3,4").fetchall():
        rate_rows[(r[0], r[1])].append((r[2], Decimal(r[3])))
    for o in con.execute("select * from offers order by region, offer_ref").fetchall():
        region, ref, cls, os_, licence, tenancy, vcpu, mem, size_max, iops_max, tput_max = o
        if region not in want:
            continue
        rates = dict(rate_rows[(region, ref)])
        meters, dials, caps, capacity_range = [], [], {}, None
        if cls == "compute.vm":
            meters.append(Meter("time_hours", Money(rates["time_hours"], CURRENCY)))
            caps = {"cpu.logical": Decimal(vcpu), "mem.gib": Decimal(mem)}
            caps.update(ec2_facts.vm_caps(ref.split("/", 1)[0]))      # facts files -> ontology dimensions (provider.py)
            variant = {"os": os_, "licence": licence, "tenancy": tenancy}
        else:
            meters.append(Meter("capacity_gib_month", Money(rates["capacity_gib_month"], CURRENCY)))
            variant = {}
            caps.update(classes.get(ref, {}))      # latency / durability class facts (adapters/aws/facts/ebs_classes.json)
            if size_max:
                capacity_range = (Decimal(1), Decimal(size_max))
            a = allow.get(ref)
            for role, inc_key, max_s in (("blk.iops", "included_iops", iops_max), ("blk.throughput_mibps", "included_throughput_mibps", tput_max)):
                if role in rates and max_s:
                    base = Decimal(a[inc_key]) if a else Decimal(0)
                    caps[role] = base
                    dials.append(Dial(role, Decimal(max_s), Decimal(1), Money(rates[role], CURRENCY)))
        provides = (LOCAL_DISK_DIM,) if (cls != "compute.vm" and ref == LOCAL_DISK_SUBSTITUTE) else ()
        offers.append(Offer(ref, cls, region, variant, caps, tuple(meters), tuple(dials), capacity_range, provides))
    con.close()
    snap_id = f"aws-pricelist-{meta['price_list_version']}-{meta['snapshot_hash'][:12]}"
    return Catalog(snap_id, meta["publication_date"][:10], CURRENCY, tuple(offers))
