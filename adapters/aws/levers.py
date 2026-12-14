"""AWS levers beyond an instance swap (D-LEVERS). Each detector reads bill lines only; a lever fires on what the bill shows.

Sources (D-PRICING-TRUTH), all checked 2026-12-10 / 2026-12-14 against the provider pages named here:
  idle public address   https://aws.amazon.com/vpc/pricing/  and  https://docs.aws.amazon.com/vpc/latest/userguide/vpc-billing-usage-reports.html
                        usage types PublicIPv4:InUseAddress / PublicIPv4:IdleAddress (documented). An idle address is billed; releasing it removes the line.
  Extended Support      https://aws.amazon.com/rds/aurora/pricing/ , https://aws.amazon.com/elasticache/pricing/ , https://aws.amazon.com/eks/pricing/
                        the surcharge is a separate line. Usage-type spellings VERIFIED 2026-12-14 against the public Price List files:
                        RDS "ExtendedSupport:Yr1-Yr2:PostgreSQL12" / "ExtendedSupport:Yr3:MySQL5.7", ElastiCache
                        "ExtendedSupportYr1_Yr2-NodeUsage:cache.m5.large", OpenSearch "EnhancedOSExtendedSupport:r5.large". EKS has no Price
                        List file here, so its spelling is matched by the words "Extended Support" in the line text (seen on real bills).
                        The detector matches those words in the usage type or description.
  cache engine switch   https://aws.amazon.com/elasticache/pricing/  Valkey node-based price is 20% below Redis OSS (verified 2026-12-10).
  Aurora I/O mode       https://aws.amazon.com/rds/aurora/pricing/  The page says I/O-Optimized helps when I/O exceeds 25% of total Aurora
                        spend. The factors are read per region from the public RDS Price List (instance InstanceUsage vs InstanceUsageIOOptimized,
                        Aurora:StorageUsage vs Aurora:IO-OptimizedStorageUsage, ServerlessV2Usage vs ServerlessV2IOOptimizedUsage); e.g.
                        Mumbai 2026-12-11: db.r6g.large 0.295 -> 0.384, storage 0.11 -> 0.248, capacity unit 0.18 -> 0.24 (the ratios differ,
                        so no single x1.3 / x2.25 is used). Without a catalog the page's US East worked example (x1.3, x2.25) is the fallback
                        and counts only for us-east-1; anything a rate cannot be found for is shown, never counted.
"""
from __future__ import annotations

import re
from decimal import Decimal

from adapters.aws import bill_flat, managed
from adapters.aws.normalizer import canonical_service
from adapters.aws.region import region_from_usage_type, strip_region_prefix
from core.effort import EffortAttrs, derive_effort
from core.levers.registry import Finding, Lever, LeverKind
from core.money import Money

D = Decimal
VALKEY_DISCOUNT = D("0.20")                       # node-based, elasticache pricing page, verified 2026-12-10
AURORA_INSTANCE_FACTOR = D("1.3")                 # 0.377 / 0.29, US East worked example
AURORA_STORAGE_FACTOR = D("2.25")                 # 0.225 / 0.10
AURORA_VERIFIED_REGIONS = frozenset({"us-east-1"})

def _valkey_cut(catalog, itype: str, region: str) -> tuple[Decimal, str]:
    """Fraction by which Valkey undercuts Redis OSS for this node type: from the catalog when both are listed in the region,
    else the pricing page's node-based 20%."""
    if catalog is not None:
        r, v = catalog.get(f"{itype}/redis", region), catalog.get(f"{itype}/valkey", region)
        if r is not None and v is not None:
            return D(1) - v.meters[0].rate.amount / r.meters[0].rate.amount, "from the Price List rates for this node type and region"
    return VALKEY_DISCOUNT, "the pricing page's node-based figure"


_IDLE = re.compile(r"PublicIPv4:IdleAddress|idle\s+(public\s+)?IPv4|IPv4[^,;]*\bidle\b", re.I)
_EXT = re.compile(r"Extended\s?Support", re.I)
_REDIS = re.compile(r"\bredis\b", re.I)
_NOT_REDIS = re.compile(r"valkey|memcached|serverless", re.I)
_CACHE_NODE = re.compile(r"NodeUsage|per\s+cache\.[a-z0-9]+\.[a-z0-9]+\s+instance\s+hour", re.I)
_AURORA = re.compile(r"aurora", re.I)
_AURORA_OPT = re.compile(r"I/?O-?\s?Optimi[sz]ed", re.I)
_AURORA_IO = re.compile(r"StorageIO|Storage\s+IOs?\b|I/O\s+requests|million\s+(Aurora\s+)?\w*\s*(Storage\s+)?(I/?Os|requests)", re.I)
_AURORA_STORAGE = re.compile(r"StorageUsage|consumed\s+storage|storage\s+rate|GB-month\s+of\s+(Aurora\s+)?storage", re.I)
_AURORA_INSTANCE = re.compile(r"InstanceUsage|instance\s+hour|Capacity\s+Unit\s+hour|db\.[a-z0-9]+\.[a-z0-9]+", re.I)

LEVERS = {l.id: l for l in (
    Lever("idle_public_address", "Release idle public IPv4 address", LeverKind.BILL_EVIDENCE, "lever.idle_public_address",
          derive_effort(EffortAttrs(touches_running=False))),
    Lever("extended_support", "Upgrade off the version that carries an Extended Support surcharge", LeverKind.CUSTOMER_CONFIRMATION,
          "lever.extended_support", derive_effort(EffortAttrs(rollback="none_for_live")), confirm_key="engine_upgrade_ok"),
    Lever("cache_engine_switch", "Switch the Redis OSS engine to Valkey", LeverKind.CUSTOMER_CONFIRMATION,
          "lever.cache_engine_switch", derive_effort(EffortAttrs(interruption="failover_seconds")), confirm_key="engine_compat_ok"),
    Lever("aurora_io_mode", "Move Aurora storage to I/O-Optimized", LeverKind.BILL_EVIDENCE, "lever.aurora_io_mode",
          derive_effort(EffortAttrs()), composes_with=("extended_support",)),
)}


def _probe(l) -> str:
    return f"{strip_region_prefix(l.usage_type)} {l.description}"


def _region(l) -> str:
    return region_from_usage_type(l.usage_type) or bill_flat.REGION_BY_LOCATION.get(l.region_raw) or l.region_raw


def _base(g) -> Decimal:
    """On-Demand cost of a group: the bill's public On-Demand figure when it has one, else the billed amount."""
    pub = [x.public_od for x in g if x.public_od is not None]
    return sum(pub, D(0)) if len(pub) == len(g) else sum((x.cost for x in g), D(0))


def detect(groups: list[tuple[str, list]], currency: str, catalog=None) -> list[Finding]:
    """groups: (row_id, lines of one resource and charge). Returns findings; placement is decided by the caller."""
    out: list[Finding] = []
    aurora: dict[tuple, dict] = {}
    for row_id, g in groups:
        l = g[0]
        probe = _probe(l)
        cost = sum((x.cost for x in g), D(0))
        if cost <= 0 or l.line_type in ("Credit", "Refund", "Tax", "Discount", "EdpDiscount", "PrivateRateDiscount"):
            continue
        svc = canonical_service(l.service, l.product_code)
        if _IDLE.search(probe):
            out.append(Finding("idle_public_address", row_id, f"line:{row_id}", Money(cost, currency),
                               "the bill charges for an address that is not attached to anything",
                               evidence=("usage type " + strip_region_prefix(l.usage_type)) if ":" in l.usage_type else "price text: " + l.description[:70],
                               caveats=("Release is irreversible for that address: confirm it is not allow-listed elsewhere",)))
            continue
        if _EXT.search(probe):
            out.append(Finding("extended_support", row_id, f"line:{row_id}", Money(cost, currency),
                               "a surcharge billed because the engine or cluster version is past standard support; "
                               "upgrading to a supported version removes the whole line",
                               evidence=f"line text names Extended Support ({svc or l.service}); usage-type spelling unverified",
                               caveats=("Needs an upgrade project: application compatibility, add-ons and node versions",)))
            continue
        dec = managed.decode("elasticache", l.usage_type, l.description) if svc == "elasticache" else None
        if isinstance(dec, managed.Decoded) and dec.engine == "redis" and l.line_type not in ("SavingsPlanCoveredUsage", "DiscountedUsage"):
            base = _base(g)
            cut, source = _valkey_cut(catalog, dec.itype, _region(l))
            out.append(Finding("cache_engine_switch", row_id, f"line:{row_id}", Money(base * cut, currency),
                               f"the Valkey node price is {cut:.0%} below the Redis OSS node price for the same node type ({source})",
                               evidence="line names Redis OSS on a cache node",
                               caveats=("Client and feature compatibility: Valkey is drop-in only for Redis OSS versions it supports",)))
            continue
        if svc == "rds" and _AURORA.search(probe):
            k = (_region(l), l.usage_account)
            a = aurora.setdefault(k, {"io": [], "storage": [], "instance": [], "acu": [], "optimized": False})
            if _AURORA_OPT.search(probe):
                a["optimized"] = True
            elif _AURORA_IO.search(probe):
                a["io"].append((row_id, cost, None))
            elif _ACU.search(probe):
                if _V2.search(probe):                            # Serverless v1 has no I/O-Optimized option
                    a["acu"].append((row_id, cost, _aurora_engine(probe)))
            elif _AURORA_STORAGE.search(probe):
                a["storage"].append((row_id, cost, _aurora_engine(probe)))
            elif _AURORA_INSTANCE.search(probe):
                d = managed.decode("rds", l.usage_type, l.description)
                a["instance"].append((row_id, cost, d.offer_ref if isinstance(d, managed.Decoded) else None))
    for (region, account), a in aurora.items():
        if a["optimized"] or not a["io"] or not (a["storage"] or a["instance"] or a["acu"]):
            continue
        io = sum((c for _, c, _k in a["io"]), D(0))
        parts, verified, optimized = {}, True, io * 0
        for kind in ("storage", "instance", "acu"):
            cost = sum((c for _, c, _k in a[kind]), D(0))
            parts[kind] = cost
            for _r, c, key in a[kind]:
                f, ok = _aurora_factor(catalog, region, kind, key)
                verified = verified and ok
                optimized += c * f
        total = io + sum(parts.values(), D(0))
        saving = total - optimized
        if saving <= 0:
            continue
        anchor = max(a["io"], key=lambda t: t[1])[0]
        src = "this region's Price List rates" if verified and catalog is not None else "the pricing page's us-east-1 worked example"
        out.append(Finding("aurora_io_mode", anchor, f"aurora:{region}:{account}", Money(saving, currency),
                           f"I/O is {io / total:.0%} of this account's Aurora spend in {region}; Standard costs {total:,.2f} here and "
                           f"I/O-Optimized would cost {optimized:,.2f} (instance, storage and capacity-unit rates from {src}; I/O is free)",
                           evidence=f"I/O {io:,.2f}, storage {parts['storage']:,.2f}, instances {parts['instance']:,.2f}, "
                                    f"serverless capacity {parts['acu']:,.2f}",
                           caveats=("Switching is limited to once every 30 days",
                                    "" if verified else f"a rate ratio for {region} could not be read from the Price List: not counted"),
                           verified=verified))
    return out


_ACU = re.compile(r"Capacity\s+Unit|\bACU\b", re.I)
_V2 = re.compile(r"Serverless\s+v2|ServerlessV2", re.I)
_ENGINE = re.compile(r"Aurora\s+(MySQL|PostgreSQL)", re.I)


def _aurora_engine(text: str) -> str | None:
    m = _ENGINE.search(text)
    return f"aurora_{m.group(1).lower()}" if m else None


def _aurora_factor(catalog, region: str, kind: str, key) -> tuple[Decimal, bool]:
    """(Standard to I/O-Optimized price factor, verified). From this region's Price List rates when the catalog has them; the
    pricing page's US East worked example (instance x1.3, storage x2.25) only as a fallback, and verified only there."""
    fallback = {"instance": AURORA_INSTANCE_FACTOR, "storage": AURORA_STORAGE_FACTOR}.get(kind)
    if catalog is not None:
        if kind == "instance" and key:
            std, io = catalog.get(key, region), catalog.get(f"{key}/io_optimized", region)
            if std is not None and io is not None:
                return io.meters[0].rate.amount / std.meters[0].rate.amount, True
        elif kind in ("storage", "acu"):
            name = "aurora_storage" if kind == "storage" else "aurora_acu"
            engines = [key] if key else ["aurora_mysql", "aurora_postgresql"]
            ratios = set()
            for e in engines:
                std, io = catalog.get(f"{name}/{e}/standard", region), catalog.get(f"{name}/{e}/io_optimized", region)
                if std is not None and io is not None:
                    ratios.add(io.meters[0].rate.amount / std.meters[0].rate.amount)
            if len(ratios) == 1:                                  # no engine on the line: only when both engines agree
                return ratios.pop(), True
    if fallback is not None:
        return fallback, region in AURORA_VERIFIED_REGIONS
    return D(1), False
