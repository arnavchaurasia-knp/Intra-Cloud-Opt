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
  DynamoDB table class  https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/WorkingWithTables.tableclasses.html (fetched 2026-12-14):
                        Standard-IA has the same performance, durability and availability, needs no code change, and is cheaper when storage
                        exceeds 50% of a Standard table's throughput cost; at most two class updates per table in 30 days; AWS points to the CUR
                        as the way to decide. The rates (storage, on-demand and provisioned requests, replicated writes) are read per region from
                        the public DynamoDB Price List (Mumbai 2026-12-10: storage 0.285 -> 0.114, write units 0.71 -> 0.89 per million). Both
                        directions are computed from the bill, so a table that is on Standard-IA with heavy traffic is told to move back.
  S3 Reduced Redundancy https://aws.amazon.com/s3/pricing/ and the public S3 Price List (2026-12-10): AWS has deprecated the class and, in some regions,
                        prices it ABOVE Standard (us-east-1 0.024 vs 0.023, Tokyo 0.0264 vs 0.025), while Mumbai and Singapore price it below (0.024
                        vs 0.025): the lever reads the region's own rates and claims nothing where Standard is dearer. Standard has strictly higher
                        durability, so moving up is not a downgrade.
  S3 infrequent access  Standard-IA (0.0125 + 0.01 per GB retrieved) and Glacier Instant Retrieval (0.004 + 0.03 per GB retrieved) against Standard
                        (0.023, no retrieval fee), us-east-1 rates; per bucket from the bill's own storage and retrieval lines (CUR resource id),
                        so a bucket retrieved heavily enough is cheaper on Standard. Requests, minimum-duration and 128 KB minimum-size charges are not
                        modelled (the first two usually favour moving to Standard; a one-time early-delete fee can apply when objects leave early).
  S3 cold-data tiering  AN UPPER BOUND, not an estimate (owner decision 2026-12-14). Standard storage (0.023 per GB-month) against Standard-IA (0.0125): the
                        ceiling is the whole storage line moved to IA at the region's own rate ratio. How often the data is read is not on a bill, so
                        the figure assumes the most favourable fact (all of it infrequently accessed); retrieval (0.01 per GB), the 128 KB minimum
                        object size and the 30-day minimum duration can make IA dearer for data that is read. Customer-confirmed
                        (s3_data_infrequently_accessed), reported on its own "upper bound" line, never in the headline or the "plus if you confirm" line.
  NAT gateway endpoints https://docs.aws.amazon.com/vpc/latest/privatelink/gateway-endpoints.html (fetched 2026-12-14): "There is no additional charge for using
                        gateway endpoints"; traffic to S3 or DynamoDB in the SAME Region follows the endpoint route, cross-Region traffic does not. The
                        bill measures the bytes a NAT gateway processed but not where they went, so the saving exists only when a share is supplied
                        (parameter nat_gateway_endpoint_share, no default): saving = the NAT data-processing charge x that share, counted in the
                        customer-confirmed subtotal and stamped with who supplied the value.
  NAT gateway idle      a NAT gateway (CUR resource id) whose hours are billed while the bytes it processed are at most 1 GB: the hourly charge is
                        the saving. It may be a deliberate standby for another zone: confirm the routes first. Per gateway needs CUR input.
  Lambda on Arm         https://aws.amazon.com/lambda/pricing/ ; the duration rate (on-demand and provisioned concurrency) is read per region from the
                        public Lambda Price List (Arm is 20% below x86 in every region loaded, requests are priced alike). Whether the code and its
                        layers run on arm64 is not on a bill, so the saving waits for the customer's assertion (K3: Lambda stays gated).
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
from core.assume.parameters import stamp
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


# S3 Standard storage lines, from a usage type or from console / flat wording ("... / month of storage used", "GB-Mo of Storage in Standard")
_S3_STD = re.compile(r"TimedStorage-ByteHrs(?!-)|first \d+ TB / month of storage used|next \d+ TB / month of storage used|over \d+ TB|"
                     r"storage used / month over|of Storage in Standard(?!-)", re.I)
_S3_NOT_STD = re.compile(r"Infrequent|Glacier|Intelligent|Reduced|One Zone|Express|Instant|Archive|RRS|SIA|ZIA|GIR|GDA|INT-|Tag|Inventory|Retriev|"
                         r"EarlyDelete|Request|Replication|Egress|Select|Monitoring|Analytics|small objects", re.I)
NAT_IDLE_GB = D(1)                                # at most this many GB processed in the whole period counts as no traffic
_NAT = re.compile(r"^NatGateway-(Hours|Bytes)$")
_NAT_BYTES = re.compile(r"NatGateway-Bytes|GB Data Processed by NAT Gateways", re.I)
_S3_LINE = re.compile(r"^(TimedStorage-SIA-ByteHrs|TimedStorage-GIR-ByteHrs|Retrieval-SIA|Retrieval-GIR)$")


def _strip_any_prefix(usage_type: str) -> str:
    """Usage type without its region prefix: APS3- and the like, and S3's EU- for Ireland."""
    return re.sub(r"^(EU-|[A-Z]{2,4}\d-)", "", usage_type or "")


_DDB_LINE = re.compile(r"^(IA-)?(TimedStorage-ByteHrs|ReadRequestUnits|WriteRequestUnits|ReplWriteRequestUnits|ReadCapacityUnit-Hrs|"
                       r"WriteCapacityUnit-Hrs|ReplWriteCapacityUnit-Hrs)$")
_DDB_KIND = {"TimedStorage-ByteHrs": "storage", "ReadRequestUnits": "read", "WriteRequestUnits": "write", "ReplWriteRequestUnits": "replwrite",
             "ReadCapacityUnit-Hrs": "rcu", "WriteCapacityUnit-Hrs": "wcu", "ReplWriteCapacityUnit-Hrs": "replwcu"}
_LAMBDA_OD = re.compile(r"(?<![A-Za-z-])Lambda-GB-Second(?!-)|AWS Lambda - Total Compute - (?!.*(ARM|Edge|Provisioned))", re.I)
_LAMBDA_PROV = re.compile(r"(?<![A-Za-z-])Lambda-Provisioned-GB-Second(?!-ARM)|Total Compute \(Provisioned\)(?!.*ARM)", re.I)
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
    Lever("nat_gateway_endpoint", "Add S3 / DynamoDB gateway endpoints so this NAT traffic is not processed", LeverKind.CUSTOMER_CONFIRMATION,
          "lever.nat_gateway_endpoint", derive_effort(EffortAttrs()), provided_input=True),
    Lever("s3_cold_estimate", "Move the cold part of Standard data to Standard-IA (cold fraction supplied)", LeverKind.CUSTOMER_CONFIRMATION,
          "lever.s3_cold_tiering", derive_effort(EffortAttrs(data_copy=True)), provided_input=True),
    Lever("s3_cold_tiering", "Move cold Standard data to Standard-IA (a ceiling: assumes all of it is infrequently accessed)",
          LeverKind.CUSTOMER_CONFIRMATION, "lever.s3_cold_tiering", derive_effort(EffortAttrs(data_copy=True)),
          confirm_key="s3_data_infrequently_accessed", upper_bound=True),
    Lever("s3_rrs_to_standard", "Move Reduced Redundancy objects to Standard", LeverKind.BILL_EVIDENCE, "lever.s3_rrs_to_standard",
          derive_effort(EffortAttrs(data_copy=True))),
    Lever("s3_ia_retrieval_heavy", "Move this bucket's infrequent-access data back to Standard", LeverKind.BILL_EVIDENCE,
          "lever.s3_ia_retrieval_heavy", derive_effort(EffortAttrs(data_copy=True))),
    Lever("nat_gateway_idle", "Delete (or review) a NAT gateway that processed no traffic", LeverKind.BILL_EVIDENCE, "lever.nat_gateway_idle",
          derive_effort(EffortAttrs(rollback="redeploy"))),
    Lever("dynamodb_table_class", "Change the DynamoDB table class", LeverKind.BILL_EVIDENCE, "lever.dynamodb_table_class",
          derive_effort(EffortAttrs())),
    Lever("lambda_arm", "Run this Lambda function on Arm", LeverKind.CUSTOMER_CONFIRMATION, "lever.lambda_arm",
          derive_effort(EffortAttrs(customer_rebuild="compat_declared", rollback="redeploy")), confirm_key="isa_compatible"),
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


def detect(groups: list[tuple[str, list]], currency: str, catalog=None, params=None) -> list[Finding]:
    """groups: (row_id, lines of one resource and charge). Returns findings; placement is decided by the caller."""
    out: list[Finding] = []
    aurora: dict[tuple, dict] = {}
    ddb: dict[str, list] = {}
    skip_tables: set[str] = set()
    s3_buckets: dict[str, list] = {}
    nat: dict[str, dict] = {}
    for row_id, g in groups:
        l = g[0]
        probe = _probe(l)
        cost = sum((x.cost for x in g), D(0))
        if cost <= 0 or l.line_type in ("Credit", "Refund", "Tax", "Discount", "EdpDiscount", "PrivateRateDiscount"):
            continue
        svc = canonical_service(l.service, l.product_code)
        if params is not None and _NAT_BYTES.search(probe) and l.line_type not in ("SavingsPlanCoveredUsage", "DiscountedUsage"):
            pv = params("nat_gateway_endpoint_share", l, _region(l))
            if pv is not None and pv.value > 0:
                out.append(Finding("nat_gateway_endpoint", row_id, f"line:{row_id}", Money(_base(g) * pv.value, currency),
                                   f"{pv.value:.0%} of the bytes this NAT gateway processed are assumed to go to S3 or DynamoDB in the same region; a gateway "
                                   "endpoint for them is free, so their processing charge is avoided",
                                   evidence=stamp(pv), assumptions=("P-NAT-ENDPOINT-SHARE",),
                                   caveats=("Only same-region S3 and DynamoDB traffic can use a gateway endpoint; other destinations are unaffected",
                                            "Each subnet route table must be associated with the endpoint; security groups and NACLs must allow the service")))
        nm = _NAT.match(_strip_any_prefix(l.usage_type))
        if nm and l.resource_id:                              # a NAT gateway's hours and its processed bytes share a resource id
            d = nat.setdefault(l.resource_id, {"hours": [], "gb": D(0), "region": _region(l)})
            if nm.group(1) == "Hours":
                d["hours"].append((row_id, cost))
            else:
                d["gb"] += sum((x.quantity for x in g), D(0))
            continue
        if svc == "s3":
            sm = _S3_LINE.match(_strip_any_prefix(l.usage_type))
            if re.search(r"TimedStorage-RRS-ByteHrs|Reduced Redundancy", probe, re.I) and re.search(r"storage", probe, re.I):
                f = _rrs_finding(row_id, g, _region(l), catalog, currency)
                if f is not None:
                    out.append(f)
            elif sm and l.resource_id:
                s3_buckets.setdefault(l.resource_id, []).append((row_id, sm.group(1), cost, sum((x.quantity for x in g), D(0)), _region(l)))
            elif _S3_STD.search(probe) and not _S3_NOT_STD.search(probe):
                f = _cold_finding(row_id, g, _region(l), catalog, currency,
                                  params("s3_cold_fraction", l, _region(l)) if params is not None else None)
                if f is not None:
                    out.append(f)
            continue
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
        if svc == "lambda" and l.line_type not in ("SavingsPlanCoveredUsage", "DiscountedUsage"):
            on_arm_or_edge = re.search(r"Lambda-(Provisioned-)?GB-Second-ARM|for ARM|Lambda-Edge|Lambda Edge", probe, re.I)
            fam = None if on_arm_or_edge else "lambda_provisioned" if _LAMBDA_PROV.search(probe) else \
                "lambda_duration" if _LAMBDA_OD.search(probe) else None
            if fam is not None:
                cut, ok = _lambda_cut(catalog, fam, _region(l))
                out.append(Finding("lambda_arm", row_id, f"line:{row_id}", Money(_base(g) * cut, currency),
                                   f"Arm duration is {cut:.0%} cheaper than x86 per GB-second here "
                                   f"({'this region' + chr(39) + 's Price List rate' if ok else 'the Price List figure of the regions loaded; this region is not loaded'}); "
                                   "requests and storage are priced alike",
                                   evidence=f"line is x86 {'provisioned-concurrency' if fam.endswith('provisioned') else 'on-demand'} duration",
                                   caveats=("Native extensions, layers and container images must be arm64; the bill cannot show this",),
                                   verified=ok))
            continue
        if svc == "dynamodb" and l.resource_id:
            if re.search(r"Reserved|HeavyUsage", probe, re.I):
                skip_tables.add(l.resource_id)
            else:
                m = _DDB_LINE.match(strip_region_prefix(l.usage_type))
                if m:
                    ddb.setdefault(l.resource_id, []).append((row_id, _DDB_KIND[m.group(2)], "ia" if m.group(1) else "standard", _base(g), _region(l)))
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
    for rid, d in nat.items():
        if d["hours"] and d["gb"] <= NAT_IDLE_GB:
            row_id = max(d["hours"], key=lambda t: t[1])[0]
            cost = sum((c for _r, c in d["hours"]), D(0))
            out.append(Finding("nat_gateway_idle", row_id, f"line:{row_id}", Money(cost, currency),
                               f"this NAT gateway was billed {cost:,.2f} for hours but processed {d['gb']:,.2f} GB all period",
                               evidence=f"gateway {rid.rsplit('/', 1)[-1]}",
                               caveats=("It may be a deliberate standby for another zone: confirm no route table sends traffic to it before deleting",
                                        "Its Elastic IP, if any, is billed separately and is not counted here")))
    for rid, items in s3_buckets.items():
        f = _s3_bucket_finding(rid, items, catalog, currency)
        if f is not None:
            out.append(f)
    for rid, items in ddb.items():
        f = _ddb_finding(rid, items, catalog, currency) if rid not in skip_tables else None
        if f is not None:
            out.append(f)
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


def _lambda_cut(catalog, family: str, region: str) -> tuple[Decimal, bool]:
    """Arm's discount on duration for this region: 1 - arm / x86 from the catalog (verified), else the loaded regions' figure (not verified)."""
    if catalog is not None:
        x86, arm = catalog.get(f"{family}/x86", region), catalog.get(f"{family}/arm", region)
        if x86 is not None and arm is not None:
            return D(1) - arm.meters[0].rate.amount / x86.meters[0].rate.amount, True
    return D("0.2"), False


def _ddb_finding(rid: str, items: list, catalog, currency: str) -> Finding | None:
    """One table's class-dependent charges (storage, requests or provisioned capacity, replicated writes) priced on both classes from the
    catalog's rate ratios; the cheaper class wins, in either direction. Needs the catalog: no rates, no finding."""
    if catalog is None:
        return None
    region = items[0][4]
    on_std = on_ia = current = D(0)
    for _row, kind, cls, cost, _rg in items:
        std, ia = catalog.get(f"ddb_{kind}/standard", region), catalog.get(f"ddb_{kind}/ia", region)
        if std is None or ia is None:
            return None                                          # a rate missing for this region: nothing is claimed
        ratio = ia.meters[0].rate.amount / std.meters[0].rate.amount          # cost on IA = cost on Standard x ratio
        current += cost
        on_std += cost if cls == "standard" else cost / ratio
        on_ia += cost if cls == "ia" else cost * ratio
    now_cls = "Standard" if sum((c for _r, _k, cl, c, _g in items if cl == "standard"), D(0)) >= \
        sum((c for _r, _k, cl, c, _g in items if cl == "ia"), D(0)) else "Standard-IA"
    target, new = ("Standard-IA", on_ia) if now_cls == "Standard" else ("Standard", on_std)
    saving = current - new
    if saving <= 0:
        return None
    anchor = max(items, key=lambda t: t[3])[0]
    storage = sum((c for _r, k, _cl, c, _g in items if k == "storage"), D(0))
    return Finding("dynamodb_table_class", anchor, f"ddb:{rid}", Money(saving, currency),
                   f"this table's class-dependent charges are {current:,.2f} (storage {storage:,.2f}, requests or capacity {current - storage:,.2f}) on "
                   f"{now_cls}; the same usage on {target} would cost {new:,.2f}",
                   evidence=f"table {rid.rsplit('/', 1)[-1]}",
                   caveats=("Based on this billing period: if the access pattern changes the cheaper class can change",
                            "AWS allows at most two table class updates per table in 30 days; same performance, durability and availability, no code change",
                            "The free tier and reserved capacity are not modelled"))


def _rrs_finding(row_id: str, g: list, region: str, catalog, currency: str) -> Finding | None:
    """Reduced Redundancy storage billed above what the same GB would cost on Standard in this region (catalog rates, first tier of each)."""
    if catalog is None:
        return None
    std, rrs = catalog.get("s3_storage/standard", region), catalog.get("s3_storage/rrs", region)
    if std is None or rrs is None or rrs.meters[0].rate.amount <= std.meters[0].rate.amount:
        return None                                              # Standard is not cheaper here: nothing is claimed
    cut = D(1) - std.meters[0].rate.amount / rrs.meters[0].rate.amount
    return Finding("s3_rrs_to_standard", row_id, f"line:{row_id}", Money(_base(g) * cut, currency),
                   f"Reduced Redundancy is a class AWS has deprecated and here it is priced above Standard ({rrs.meters[0].rate.amount} against "
                   f"{std.meters[0].rate.amount} per GB-month); Standard also has far higher durability",
                   evidence="line is Reduced Redundancy storage",
                   caveats=("Objects are moved by copying them in place or with a lifecycle rule; Standard has no minimum duration, so no early-delete fee",))


def _s3_bucket_finding(rid: str, items: list, catalog, currency: str) -> Finding | None:
    """One bucket's Standard-IA and Glacier Instant Retrieval storage and retrieval charges against the same GB on Standard."""
    if catalog is None:
        return None
    region = items[0][4]
    std = catalog.get("s3_storage/standard", region)
    if std is None or not any(k.startswith("TimedStorage") for _r, k, *_ in items):
        return None
    current, on_std, storage_gb = D(0), D(0), D(0)
    for _row, kind, cost, qty, _rg in items:
        current += cost
        if kind.startswith("TimedStorage"):
            on_std += qty * std.meters[0].rate.amount
            storage_gb += qty
    saving = current - on_std
    if saving <= 0:
        return None
    anchor = max((t for t in items if t[1].startswith("TimedStorage")), key=lambda t: t[2])[0]
    retr = sum((c for _r, k, c, _q, _g in items if k.startswith("Retrieval")), D(0))
    return Finding("s3_ia_retrieval_heavy", anchor, f"s3:{rid}", Money(saving, currency),
                   f"this bucket's infrequent-access storage and retrieval fees are {current:,.2f} (retrieval {retr:,.2f}) for {storage_gb:,.0f} GB; "
                   f"the same GB on Standard would cost {on_std:,.2f} at the first-tier rate, with no retrieval fee",
                   evidence=f"bucket {rid.rsplit(':', 1)[-1]}",
                   caveats=("Request prices, minimum-duration and 128 KB minimum-size charges are not modelled",
                            "Objects leaving the class early can incur a one-time early-delete fee"))


def _cold_finding(row_id: str, g: list, region: str, catalog, currency: str, pv=None) -> Finding | None:
    """The CEILING for moving a Standard storage line to Standard-IA: the line's cost times the region's own (1 - IA / Standard) rate ratio."""
    if catalog is None:
        return None
    std, ia = catalog.get("s3_storage/standard", region), catalog.get("s3_storage/sia", region)
    if std is None or ia is None or ia.meters[0].rate.amount >= std.meters[0].rate.amount:
        return None
    cut = D(1) - ia.meters[0].rate.amount / std.meters[0].rate.amount
    base = _base(g)
    if pv is not None:                                           # a cold fraction was supplied: an estimate replaces the ceiling (one winner per component)
        return Finding("s3_cold_estimate", row_id, f"line:{row_id}", Money(base * cut * pv.value, currency),
                       f"{pv.value:.0%} of this Standard storage is assumed infrequently accessed; moving it to Standard-IA costs {cut:.0%} less per GB-month here "
                       f"({ia.meters[0].rate.amount} against {std.meters[0].rate.amount})",
                       evidence=stamp(pv), assumptions=("P-S3-COLD-FRACTION",),
                       caveats=("Retrieval (0.01 per GB), the 128 KB minimum object size and the 30-day minimum duration are not modelled",))
    return Finding("s3_cold_tiering", row_id, f"line:{row_id}", Money(base * cut, currency),
                   f"UPPER BOUND: if all of this storage were infrequently accessed, Standard-IA would cost {cut:.0%} less per GB-month here "
                   f"({ia.meters[0].rate.amount} against {std.meters[0].rate.amount}); how often it is read is not on a bill",
                   evidence="line is S3 Standard storage",
                   caveats=("A ceiling, not an estimate: retrieval (0.01 per GB), the 128 KB minimum object size and the 30-day minimum duration can make "
                            "Standard-IA dearer for data that is read", "Intelligent-Tiering moves data automatically with no retrieval fee, for a per-object monitoring fee"))
