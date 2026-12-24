"""AWS thin slice, block storage only: flat bill -> sweep -> report. python -m adapters.aws.pipeline BILL.csv --db SNAPSHOT.duckdb

Assumptions applied here are labelled on every row they touch (D-ASSUME):
  A-BASIS    flat input is gross before EDP and credits; a line whose implied rate matches the list rate within 2%
             is treated as On-Demand; a line 10% or more below list is "likely covered" and left out of the headline.
  A-SIZE     the flat file has no per-volume size, so gp2 savings are a RANGE over every possible volume size
             (low: PEAK matching at the worst size, the only part that counts in the headline; high: gp3 baseline at
             the best size, shown as "up to"). Never a point.
Matching policy for a known gp2 volume is PEAK (burst included, owner decision 2026-12-14). The report also shows what
SUSTAINED (baseline only) matching would add, as a second figure that stays out of the headline.
"""
from __future__ import annotations

import argparse
import dataclasses
import json
import re
import sys
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from adapters.registry import ROUTES, SIGNATURES
from core.route.gate import route
from core.schema.route_record import GateOutcome
from adapters.aws import bill_cur, bill_flat, bill_pdf, bill_table, compute, ebs, levers, managed
from adapters.aws.normalizer import canonical_service
from adapters.aws.assumptions import REGISTRY as ASSUMPTIONS
from adapters.aws.bill import Shape
from adapters.aws.classify import classify
from adapters.aws.region import region_from_usage_type
from adapters.aws.catalog import loader
from adapters.aws.catalog import managed as mcatalog
from adapters.aws.parameters import REGISTRY as PARAMETER_REGISTRY
from core.anchors import load_anchors
from core.assertions import store as assertion_store
from core.assume import parameters as parameter_store
from core.coverage import Bucket
from core.levers import registry as lever_registry
from core.paths import safe_path
from core.money import Money
from core.report import report as rpt
from core.schema.resource_usage import CostSplit, DataRichness, OdBasis, ResourceUsage
from core.sweep.sweep import Availability, CandidateResult, Status, sweep

ROOT = Path(__file__).resolve().parents[2]
ANCHORS = ROOT / "config" / "anchors" / "core_classes.json"
SCOPE = ROOT / "config" / "scope.json"
LEVER_ANCHORS = ROOT / "adapters" / "aws" / "anchors.json"
# reasons that mean "the line is a resource we could not price", counted toward the partial / stop bars (WP4)
UNRESOLVED = frozenset({"instance_type_unresolved", "region_unknown", "source_offer_not_in_catalog", "os_unresolved(A-OS)"})
# gp2 sizes, GiB: every size up to 1,100 (all band edges live there), then every 16th up to the 16,384 maximum plus the maximum
SIZES = tuple(range(1, 1101)) + tuple(range(1104, 16385, 16)) + (16384,)


class InputError(Exception):
    pass


def catalog_availability(catalog):
    """Offered = listed in the region's Price List file (WP2d will replace this with the offerings API)."""
    return lambda ref, region: Availability.YES if catalog.get(ref, region) is not None else Availability.NO


def _block_usage(key, ref, region, cur, cost, public_list, capacity=None, caps=None, qty=None, assumptions=()):
    richness = DataRichness.L3_RESOURCES if capacity is not None else DataRichness.L1_LINE
    return ResourceUsage(
        source_row_id=key, resource_key=f"{key}:{ref}", service_class="storage.block", region_ref=region,
        offer_ref=ref, variant={}, meter_quantities={"capacity_gib_month": qty},
        cost=CostSplit(unblended=Money(cost, cur), public_list=public_list), data_richness=richness,
        capacity=capacity, capabilities=caps or {}, source_shape="bill", cost_basis_of_input="unblended_or_gross",
        od_basis=OdBasis.PUBLIC_OD if public_list else OdBasis.RECONSTRUCTED, assumptions=tuple(assumptions))


def gp2_volume(catalog, region, size, policy, anchors=None, key="vol", cost=None, public_list=None):
    """One gp2 volume of a KNOWN size through the sweep (the range's building block, and CUR volumes)."""
    cur = catalog.currency
    iops, tput = ebs.gp2_perf(Decimal(size), policy)
    caps = {"blk.iops": iops, "blk.throughput_mibps": tput}
    u = _block_usage(key, "gp2", region, cur, cost or Decimal(0), public_list, capacity=Decimal(size), caps=caps, qty=Decimal(size))
    return sweep(u, catalog, catalog_availability(catalog), anchors=anchors)


def gp2_range(catalog, region, anchors=None) -> tuple[Decimal, Decimal]:
    """(low ratio, high ratio) of saving over every volume size (A-SIZE). Low = PEAK-safe floor over all sizes."""
    lo, hi = Decimal(1), Decimal(0)
    for s in SIZES:
        r_lo = gp2_volume(catalog, region, s, ebs.Policy.PEAK, anchors)
        r_hi = gp2_volume(catalog, region, s, ebs.Policy.BASELINE, anchors)
        lo = min(lo, r_lo.best.saving_ratio if r_lo.best else Decimal(0))
        hi = max(hi, r_hi.best.saving_ratio if r_hi.best else Decimal(0))
    return lo, hi


def _read(path: Path, region_hint: str | None = None, notes: list | None = None):
    """Router first (content only), then the reader for the shape it named. A stop carries the router's own reason."""
    rec = route(path, SIGNATURES, ROUTES)
    if rec.gate.outcome is not GateOutcome.PROCEED:
        raise InputError(f"{rec.gate.outcome.value}: {rec.gate.reason}")
    shape = rec.sniff.shape
    if shape == "cur":
        try:
            return Shape.CUR, bill_cur.parse(path)
        except bill_cur.CurrencyError as e:
            raise InputError(str(e))
    if shape == "flat_6col":
        return Shape.FLAT_6COL, bill_flat.parse(path)
    if shape == "labelled_lines":
        try:
            lines, ns = bill_table.parse_with_notes(path, region_hint)
        except bill_table.TableError as e:
            raise InputError(str(e))
        if notes is not None:
            notes.extend(ns)
        return Shape.FLAT_6COL, lines
    if shape == "console_pdf":
        try:
            return Shape.CONSOLE_PDF, bill_pdf.parse(path)[0]
        except bill_pdf.PdfError as e:
            raise InputError(str(e))
    raise InputError(f"router named shape {shape!r} but no reader exists for it")


def _month_hours(lines) -> Decimal | None:
    starts = [l.start for l in lines if l.start]
    if not starts:
        return None
    d = min(starts)
    nxt = d.replace(year=d.year + (d.month == 12), month=d.month % 12 + 1, day=1, hour=0, minute=0, second=0, microsecond=0)
    return Decimal((nxt - d.replace(day=1, hour=0, minute=0, second=0, microsecond=0)).days * 24)


def _volume_size(group, month_hours):
    """GiB of a volume from its GB-month usage over the period it was billed (A-HOURS: no timestamps = whole period)."""
    qty = sum((l.quantity for l in group), Decimal(0))
    if month_hours and all(l.start and l.end for l in group):
        frac = sum((Decimal((l.end - l.start).total_seconds()) / 3600 / month_hours for l in group), Decimal(0))
        if frac > 0:
            return qty / min(frac, Decimal(1)), ()
    return qty, ("A-HOURS",)


def _group(lines):
    """One report row per resource and charge (hourly CUR lines of one volume collapse to one row)."""
    groups: dict = {}
    for l in lines:
        k = (l.line_type, l.product_code or l.service, l.usage_type, l.resource_id or l.row_id, l.region_raw)
        groups.setdefault(k, []).append(l)
    return list(groups.values())


def _vm_usage(l, key, region, itype, os_slug, hours, cost, public, evidence, assumptions):
    ref = f"{itype}/{os_slug}/none"
    return ref, ResourceUsage(
        source_row_id=key, resource_key=f"{key}:{ref}", service_class="compute.vm", region_ref=region, offer_ref=ref,
        variant={"os": os_slug, "licence": "none", "tenancy": "shared"}, meter_quantities={"time_hours": hours},
        cost=CostSplit(unblended=Money(cost, "USD"), public_list=public),
        data_richness=DataRichness.L3_RESOURCES if l.resource_id else DataRichness.L1_LINE,
        evidence_signals=frozenset(evidence), source_shape="bill", cost_basis_of_input="unblended_or_gross",
        assumptions=tuple(assumptions))


def _options(res, catalog, region, src_caps, limit=4):
    out = []
    for c in res.ranked[:limit]:
        tgt = catalog.get(c.offer_ref, region)
        pct = f"{c.saving_ratio:.1%}"
        out.append(f"{c.offer_ref.split('/')[0]}: save {c.saving.amount:,.2f} ({pct}), effort {c.effort}, {c.confidence}"
                   + (" [" + "; ".join(x.split(":")[0] for x in compute.caveats(src_caps, dict(tgt.caps))) + "]"
                      if tgt is not None and compute.caveats(src_caps, dict(tgt.caps)) else ""))
    return tuple(out)


def _gated_vm(res) -> str:
    return "; ".join(f"{x.offer_ref.split('/')[0]} ({x.reason} at {x.gate}; would save {x.potential_saving.amount:,.2f})"
                     for x in res.rejected if x.potential_saving is not None)[:400]


ASSERTION_KEYS = frozenset({"isa_compatible", "engine_supports_target_class", "engine_upgrade_ok", "engine_compat_ok",
                            "per_core_speed_lower_ok", "local_disk_replaceable", "burst_not_needed", "large_io_throughput_unused",
                            "s3_data_infrequently_accessed"})


def load_facts(assertions_path: str | None, parameters_path: str | None, now: datetime | None = None):
    """The --assertions and --parameters files, checked as a whole before any bill runs. A file the operator named must take effect:
    a wrong path, unknown key, missing scope id or out-of-range number is an InputError, never a silent no-op."""
    now = now or datetime.now(timezone.utc)
    out = []
    for flag, path, section, store in (("--assertions", assertions_path, "assertions", assertion_store),
                                       ("--parameters", parameters_path, "parameters", parameter_store)):
        if not path:
            out.append([])
            continue
        try:
            if not Path(path).is_file():
                raise ValueError("no such file")
            raw = json.loads(Path(path).read_text())
            if not isinstance(raw, dict) or set(raw) != {section} or not isinstance(raw[section], list):
                raise ValueError(f'expected {{"{section}": [...]}}')
            records = store.load(Path(path))
            for r in records:
                if section == "assertions":
                    if r.key not in ASSERTION_KEYS:
                        raise ValueError(f"unknown assertion key {r.key!r}; known: {', '.join(sorted(ASSERTION_KEYS))}")
                    since = r.asserted_at
                else:
                    parameter_store.validate(PARAMETER_REGISTRY, r.key, r.value)
                    since = r.set_at
                if r.scope_kind != "all" and r.scope_id in ("", "*"):
                    raise ValueError(f"{r.key}: scope {r.scope_kind!r} needs a scope_id")
                for stamp in (since, r.expires_at):
                    if stamp:
                        datetime.fromisoformat(stamp.replace("Z", "+00:00"))
                if since and datetime.fromisoformat(since.replace("Z", "+00:00")).replace(tzinfo=timezone.utc) > now:
                    raise ValueError(f"{r.key}: dated {since}, which is in the future")
        except (ValueError, TypeError, KeyError, ArithmeticError) as e:
            raise InputError(f"bad {flag} file {path}: {e}")
        out.append(records)
    return tuple(out)


def load_scope(path: Path = SCOPE) -> dict:
    return {k: v for k, v in json.loads(path.read_text()).items() if not k.startswith("_")}


def _context(l, region, group) -> dict:
    return {"resource": l.resource_id or "", "group": group or "", "region": region or "", "account": l.usage_account or ""}


def run(path: Path, catalog, anchors=None, assertions=None, scope=None, now=None, parameters=None, region_hint=None) -> rpt.Report:
    """assertions: list of core.assertions.store.Assertion (customer confirmations). scope: run thresholds (config/scope.json)."""
    read_notes: list = []
    shape, lines = _read(path, region_hint, read_notes)
    assertions = assertions or []
    scope = load_scope() if scope is None else scope
    now = now or datetime.now(timezone.utc)
    cur = catalog.currency
    total = Money(sum((l.cost for l in lines), Decimal(0)), cur)
    avail = catalog_availability(catalog)
    month_hours = _month_hours(lines)
    ranges: dict[str, tuple[Decimal, Decimal]] = {}
    out: list[rpt.ReportRow] = []
    # D-BURSTABLE: a CPU-credit charge is bill-visible proof of sustained use of that burstable family in that region
    burst_evidence: set[tuple[str, str]] = set()
    credit_cost: dict = {}                 # (family, region) -> credit charges; ("res", resource id) -> credit charges
    for x in lines:
        fam = compute.credit_family(x.usage_type, x.description)
        if fam and x.cost > 0:
            rg = region_from_usage_type(x.usage_type) or bill_flat.REGION_BY_LOCATION.get(x.region_raw) or x.region_raw
            burst_evidence.add((fam, rg))
            credit_cost[(fam, rg)] = credit_cost.get((fam, rg), Decimal(0)) + x.cost
            if x.resource_id:
                credit_cost[("res", x.resource_id)] = credit_cost.get(("res", x.resource_id), Decimal(0)) + x.cost
    box_groups: dict = {}                  # (family, region) -> number of distinct instance groups, to attribute credits safely
    for g0 in _group(lines):
        x = g0[0]
        if compute.line_kind(f"{x.usage_type} {x.description}") == "box":
            it, _, _ = compute.decode_instance(x.usage_type, x.description)
            rg = region_from_usage_type(x.usage_type) or bill_flat.REGION_BY_LOCATION.get(x.region_raw) or x.region_raw
            if it:
                k = (it.split(".")[0], rg)
                box_groups[k] = box_groups.get(k, 0) + 1
    group_rows: list = []
    has_managed = any(c.startswith("managed.") for c in {o.service_class for o in catalog.offers})
    groups = _group(lines)
    # an io1 volume bills in two lines (capacity, provisioned IOPS) that share a resource id: the volume is judged as one bundle on the
    # capacity row, and the IOPS row says where it went. The row set and amounts never change (D-COVERAGE).
    io1_iops: dict[str, list] = {}
    io1_row: dict[str, str] = {}
    for g0 in groups:
        x0 = g0[0]
        if not x0.resource_id:
            continue
        if ebs.decode_perf_usage(x0.usage_type) == ("io1", "iops"):
            io1_iops.setdefault(x0.resource_id, []).append(g0)
        elif ebs.decode_volume_usage(x0.usage_type)[0] == "io1":
            io1_row[x0.resource_id] = x0.row_id if len(g0) == 1 else f"{x0.row_id}+{len(g0) - 1}"
    for g in groups:
        l = g[0]
        cost = sum((x.cost for x in g), Decimal(0))
        row_id = l.row_id if len(g) == 1 else f"{l.row_id}+{len(g) - 1}"
        bucket, reason = classify(l)
        label = f"{l.service} {l.usage_type}".strip()
        amt = Money(cost, cur)
        group_rows.append((row_id, g))
        msvc = canonical_service(l.service, l.product_code)
        if has_managed and bucket is Bucket.NO_TWIN_YET and msvc in ("rds", "elasticache", "opensearch"):
            out.append(_managed_row(l, g, row_id, label, amt, cost, shape, catalog, avail, anchors, assertions, now, msvc))
            continue
        if bucket is not Bucket.TWINNABLE:
            out.append(rpt.ReportRow(row_id, label, amt, bucket, "passthrough", reason))
            continue
        if compute.line_kind(f"{l.usage_type} {l.description}") == "box":
            out.append(_compute_row(l, g, row_id, label, amt, bucket, cost, shape, catalog, avail, anchors, burst_evidence,
                                    credit_cost, box_groups, assertions, now))
            continue
        perf = ebs.decode_perf_usage(l.usage_type)
        if perf is not None:                         # a provisioned IOPS or throughput line of some volume
            vt, kind = perf
            if vt == "io1" and kind == "iops" and l.resource_id in io1_row:
                out.append(rpt.ReportRow(row_id, label, amt, bucket, "passthrough", f"bundled_with_volume_row({io1_row[l.resource_id]})"))
            elif vt == "io1":
                out.append(rpt.ReportRow(row_id, label, amt, Bucket.NO_TWIN_YET, "passthrough", "aws:io1_performance_line_without_its_volume_line"))
            elif vt == "gp3":
                out.append(rpt.ReportRow(row_id, label, amt, Bucket.NO_TWIN_YET, "passthrough", "aws:gp3_provisioned_performance_line:priced_with_its_volume"))
            else:
                out.append(rpt.ReportRow(row_id, label, amt, Bucket.NO_TWIN_YET, "passthrough",
                                         ebs.NAMED_NO_TWIN.get(vt, f"aws:volume_performance_line_not_modelled:{vt}")))
            continue
        ref, why = ebs.decode_volume_usage(l.usage_type)
        if ref is None and why == "not_a_volume_usage_line" and shape is not Shape.CUR:          # category-label shapes: the description names the volume type
            ref, why = ebs.decode_volume_description(l.description)
        if ref is None:
            out.append(rpt.ReportRow(row_id, label, amt, Bucket.NO_TWIN_YET if why.startswith("aws:") else Bucket.UNCLASSIFIED,
                                     "passthrough", why))
            continue
        region = region_from_usage_type(l.usage_type) or bill_flat.REGION_BY_LOCATION.get(l.region_raw)
        if region is None:
            out.append(rpt.ReportRow(row_id, label, amt, bucket, "passthrough", "region_unknown"))
            continue
        offer = catalog.get(ref, region)
        if offer is None:
            out.append(rpt.ReportRow(row_id, label, amt, bucket, "passthrough", "source_offer_not_in_catalog"))
            continue
        if ref == "io1" and not l.resource_id:      # no per-volume detail: the IOPS of one volume cannot be told from the total
            out.append(rpt.ReportRow(row_id, label, amt, bucket, "passthrough", "aws:io1_needs_per_volume_detail(no resource id on this input)"))
            continue
        qty = sum((x.quantity for x in g), Decimal(0))
        list_cost = offer.meters[0].rate.amount * qty
        ratio = cost / list_cost if list_cost else Decimal(0)
        prov = (f"basis=on_demand list; snapshot={catalog.snapshot_id}; as_of={catalog.priced_as_of}; "
                f"input={shape.value} {'unblended' if shape is Shape.CUR else 'gross_pre_edp'}")
        if l.public_od is not None and shape is Shape.CUR:
            public, assumptions = Money(sum((x.public_od or Decimal(0) for x in g), Decimal(0)), cur), ()
        elif ratio < Decimal("0.9"):
            out.append(rpt.ReportRow(row_id, label, amt, bucket, "passthrough", "likely_covered_or_discounted(A-BASIS)",
                                     provenance=prov, assumptions=("A-PURCHASE",)))
            continue
        elif abs(ratio - 1) <= Decimal("0.02"):
            public, assumptions = amt, ()
        else:
            public, assumptions = None, ("A-BASIS",)
        if l.resource_id:                           # one known volume: exact size, exact savings
            size, size_assumptions = _volume_size(g, month_hours)
            ap = tuple(assumptions) + size_assumptions
            prov_v = prov + (f"; assumptions={','.join(ap)}" if ap else "")
            if ref == "io1":
                out.append(_io1_row(l, g, io1_iops.get(l.resource_id), row_id, label, amt, bucket, cost, public, ap, prov, catalog, region,
                                    avail, anchors, assertions, now, month_hours, shape))
                continue
            if ref == "gp2":
                res = gp2_volume(catalog, region, size, ebs.Policy.PEAK, anchors, key=l.resource_id, cost=cost, public_list=public)
                res_s = gp2_volume(catalog, region, size, ebs.Policy.SUSTAINED, anchors, key=l.resource_id, cost=cost, public_list=public)
                keys = assertion_store.asserted_keys(assertions, _context(l, region, "gp2"), now)
                row = _gp2_row(row_id, label, amt, bucket, res, res_s, prov_v, "burst_not_needed" in keys,
                               ("resource", l.resource_id))
            else:
                res = sweep(_block_usage(l.resource_id, ref, region, cur, cost, public, capacity=size, qty=size,
                                         assumptions=ap), catalog, avail, anchors=anchors)
                row = _row(row_id, label, amt, bucket, res, prov_v)
            out.append(dataclasses.replace(row, assumptions=ap))
        elif ref == "gp3":
            res = sweep(_block_usage(row_id, ref, region, cur, cost, public, qty=qty, assumptions=assumptions),
                        catalog, avail, anchors=anchors)
            out.append(dataclasses.replace(_row(row_id, label, amt, bucket, res, prov), assumptions=tuple(assumptions)))
        else:   # gp2 with no per-volume size (flat bill): a range
            if region not in ranges:
                ranges[region] = gp2_range(catalog, region, anchors)
            lo, hi = ranges[region]
            base = amt if public is None else public
            out.append(rpt.ReportRow(
                row_id, label, amt, bucket, "optimized" if hi > 0 else "already_optimal",
                recommended="gp3 with explicit IOPS and throughput (modify-volume --volume-type gp3 --iops I --throughput T)",
                saving_low=base * lo, saving_high=base * hi, confidence="safe" if lo > 0 else "needs-review", effort="low",
                assumptions=("A-SIZE",) + tuple(assumptions),
                provenance=prov + "; A-SIZE: range over all volume sizes; the low end (PEAK matching at the worst size) is the "
                                  "only part that counts in the headline, the high end (gp3 baseline at the best size) is 'up to'"))
    out = _apply_levers(out, group_rows, cur, anchors, assertions, now, catalog, parameters)
    view = "payer" if any(x.payer_account and x.usage_account and x.payer_account != x.usage_account for x in lines) else "unknown"
    rep_ = rpt.build(out, total, catalog.snapshot_id, catalog.priced_as_of,
                     (f"Input: {shape.value}, account view {view}.", *read_notes), ASSUMPTIONS, scope, UNRESOLVED)
    if rep_.unpriced_share is not None and "stop_unpriced_share" in scope and rep_.unpriced_share > Decimal(scope["stop_unpriced_share"]):
        raise InputError(f"{rep_.unpriced_share:.0%} of spend could not be priced (stop bar {Decimal(scope['stop_unpriced_share']):.0%}); "
                         "no recommendation is reliable on this input")
    return rep_


def _compute_row(l, g, row_id, label, amt, bucket, cost, shape, catalog, avail, anchors, burst_evidence, credit_cost, box_groups,
                 assertions=(), now=None):
    cur = catalog.currency
    itype, os_slug, why = compute.decode_instance(l.usage_type, l.description)
    if itype is None or why:
        return rpt.ReportRow(row_id, label, amt, Bucket.NO_TWIN_YET, "passthrough", why or "instance_type_unresolved")
    region = region_from_usage_type(l.usage_type) or bill_flat.REGION_BY_LOCATION.get(l.region_raw) or \
        (l.region_raw if l.region_raw.count("-") == 2 else None)
    if region is None:
        return rpt.ReportRow(row_id, label, amt, bucket, "passthrough", "region_unknown")
    assumptions: list[str] = ["A-FACTS"]
    hours = sum((x.quantity for x in g), Decimal(0))
    covered = l.line_type in ("SavingsPlanCoveredUsage", "DiscountedUsage")
    if os_slug is None:                                  # A-OS: the bill does not say; Linux unless the implied rate says otherwise
        os_slug, _ = "linux", assumptions.append("A-OS")
    ref = f"{itype}/{os_slug}/none"
    offer = catalog.get(ref, region)
    if offer is None:
        return rpt.ReportRow(row_id, label, amt, bucket, "passthrough", "source_offer_not_in_catalog")
    list_cost = offer.meters[0].rate.amount * hours
    ratio = cost / list_cost if list_cost else Decimal(0)
    prov = (f"basis=on_demand list; snapshot={catalog.snapshot_id}; as_of={catalog.priced_as_of}; "
            f"input={shape.value} {'unblended' if shape is Shape.CUR else 'gross_pre_edp'}")
    if l.public_od is not None and shape is Shape.CUR:
        public = Money(sum((x.public_od or Decimal(0) for x in g), Decimal(0)), cur)
    elif abs(ratio - 1) <= Decimal("0.02"):
        public = amt
    elif ratio < Decimal("0.9"):
        public, covered = None, True
        assumptions.append("A-PURCHASE")
    else:
        public = None
        assumptions.append("A-BASIS")
    if "A-OS" in assumptions and not covered and not (l.public_od is not None and shape is Shape.CUR) \
            and abs(ratio - 1) > Decimal("0.02"):
        return rpt.ReportRow(row_id, label, amt, bucket, "passthrough", "os_unresolved(A-OS)", provenance=prov,
                             assumptions=tuple(assumptions))
    fam = itype.split(".")[0]
    evidence = {"sustained_use_evidence"} if (fam, region) in burst_evidence else set()
    extras = None
    if evidence:                       # credits join the bundle only when they are certainly this instance's
        c = credit_cost.get(("res", l.resource_id)) if l.resource_id else None
        if c is None and box_groups.get((fam, region)) == 1:
            c = credit_cost.get((fam, region))
        extras = Money(c, cur) if c else None
    _, u = _vm_usage(l, row_id, region, itype, os_slug, hours, cost, public if not covered else None, evidence, assumptions)
    keys = assertion_store.asserted_keys(list(assertions), _context(l, region, fam), now)
    u = dataclasses.replace(u, assertions=keys)
    if extras is not None:
        u = dataclasses.replace(u, source_extras=extras)
    res = sweep(u, catalog, avail, anchors=anchors)
    prov += f"; assumptions={','.join(assumptions)}" if assumptions else ""
    if evidence:
        prov += "; burstable to always-on allowed: the bill shows CPU-credit charges (sustained use)"
        if extras is not None:
            prov += f"; current bundle includes {extras.amount:,.2f} of CPU-credit charges"
    return _instance_row(res, row_id, label, amt, bucket, catalog, region, dict(offer.caps), prov, assumptions, covered, compute.caveats,
                         ("group", fam))


def _managed_row(l, g, row_id, label, amt, cost, shape, catalog, avail, anchors, assertions, now, svc):
    """A managed instance-hour line (database, cache node, search node): decode, price against the managed catalog, sweep."""
    cur = catalog.currency
    dec = managed.decode(svc, l.usage_type, l.description, l.service)
    if isinstance(dec, str):
        return rpt.ReportRow(row_id, label, amt, Bucket.NO_TWIN_YET, "passthrough", dec)
    region = region_from_usage_type(l.usage_type) or bill_flat.REGION_BY_LOCATION.get(l.region_raw) or \
        (l.region_raw if l.region_raw.count("-") == 2 else None)
    if region is None:
        return rpt.ReportRow(row_id, label, amt, Bucket.NO_TWIN_YET, "passthrough", "region_unknown")
    offer = catalog.get(dec.offer_ref, region)
    if offer is None:
        return rpt.ReportRow(row_id, label, amt, Bucket.NO_TWIN_YET, "passthrough", "source_offer_not_in_catalog")
    hours = sum((x.quantity for x in g), Decimal(0))
    list_cost = offer.meters[0].rate.amount * hours
    ratio = cost / list_cost if list_cost else Decimal(0)
    assumptions = ["A-ENGINE"]
    covered = l.line_type in ("SavingsPlanCoveredUsage", "DiscountedUsage")
    prov = (f"basis=on_demand list; snapshot={catalog.snapshot_id}; as_of={catalog.priced_as_of}; "
            f"input={shape.value} {'unblended' if shape is Shape.CUR else 'gross_pre_edp'}")
    if l.public_od is not None and shape is Shape.CUR:
        public = Money(sum((x.public_od or Decimal(0) for x in g), Decimal(0)), cur)
    elif abs(ratio - 1) <= Decimal("0.02"):
        public = amt
    elif ratio < Decimal("0.9"):
        public, covered = None, True
        assumptions.append("A-PURCHASE")
    else:
        public = None
        assumptions.append("A-BASIS")
    fam = re.sub(r"^(db|cache)\.", "", dec.itype).split(".")[0]
    keys = assertion_store.asserted_keys(list(assertions), _context(l, region, fam), now)
    u = ResourceUsage(
        source_row_id=row_id, resource_key=f"{row_id}:{dec.offer_ref}", service_class=dec.service_class, region_ref=region,
        offer_ref=dec.offer_ref, variant=dict(offer.variant), meter_quantities={"time_hours": hours},
        cost=CostSplit(unblended=Money(cost, cur), public_list=public if not covered else None),
        data_richness=DataRichness.L3_RESOURCES if l.resource_id else DataRichness.L1_LINE, assertions=keys,
        source_shape="bill", cost_basis_of_input="unblended_or_gross", assumptions=tuple(assumptions))
    res = sweep(u, catalog, avail, anchors=anchors)
    prov += f"; assumptions={','.join(assumptions)}"
    return _instance_row(res, row_id, label, amt, Bucket.TWINNABLE, catalog, region, dict(offer.caps), prov, assumptions, covered,
                         managed.caveats, ("group", fam))


def _instance_row(res, row_id, label, amt, bucket, catalog, region, src_caps, prov, assumptions, covered, caveat_fn, scope=("all", "*")):
    """Shared by compute and managed instances: a sweep result -> one report row (options, caveats, the assertion split)."""
    cur = catalog.currency
    ap = tuple(assumptions)
    if res.status is Status.PASSTHROUGH:
        return rpt.ReportRow(row_id, label, amt, bucket, "passthrough", str(res.passthrough_reason), provenance=prov, assumptions=ap)
    gated = _gated_vm(res)
    zero = Money.zero(cur)
    pot_row = _potential_if_confirmed(res, zero, scope)           # best Arm twin that needs the customer's word
    if res.status is Status.ALREADY_OPTIMAL:
        return rpt.ReportRow(row_id, label, amt, bucket, "already_optimal", provenance=prov, gated_note=gated, confidence="safe",
                             assumptions=ap, **({} if covered else pot_row))
    b = res.best
    opts = _options(res, catalog, region, src_caps)
    tgt = catalog.get(b.offer_ref, region)
    cav = tuple(caveat_fn(src_caps, dict(tgt.caps))) if tgt is not None else ()
    if covered:                                          # A-PURCHASE: committed usage; potential shown, never in the headline
        note = f"if this usage were not committed, {b.offer_ref.split('/')[0]} would save {b.saving.amount:,.2f} on the On-Demand basis"
        return rpt.ReportRow(row_id, label, amt, bucket, "passthrough", "likely_covered(A-PURCHASE)", provenance=prov,
                             gated_note=note, alternatives=opts, caveats=cav, assumptions=ap)
    lifted = lambda c: any(k.result in ("lifted", "bundled") for k in c.checks)       # rests on a customer assertion already made
    safe = next((c for c in res.ranked if not lifted(c)), None)
    if lifted(b):                                         # the cheapest option rests on an assertion: split the saving in two
        base_saving = safe.saving if safe is not None else zero
        extra = b.saving - base_saving
        keep = {} if safe is None else dict(recommended=safe.offer_ref.split("/")[0], saving_low=safe.saving,
                                            saving_high=safe.saving, confidence=safe.confidence, effort=safe.effort)
        arm = f"{b.offer_ref.split('/')[0]} (effort {b.effort}, {b.confidence}) rests on your assertion"
        note = (f"{arm}; {extra.amount:,.2f} of its saving is counted separately from the headline" if safe is not None else arm)
        return rpt.ReportRow(row_id, label, amt, bucket, "optimized" if safe is not None else "gated",
                             **({"recommended": b.offer_ref.split("/")[0], "confidence": b.confidence, "effort": b.effort} | keep),
                             provenance=prov + "; " + note, gated_note=gated, alternatives=opts[1:], caveats=cav, assumptions=ap,
                             confirmed_saving=extra)
    return rpt.ReportRow(row_id, label, amt, bucket, "optimized", recommended=b.offer_ref.split("/")[0],
                         saving_low=b.saving, saving_high=b.saving, confidence=b.confidence, effort=b.effort,
                         provenance=prov, gated_note=gated, alternatives=opts[1:], caveats=cav, assumptions=ap,
                         **_potential_if_confirmed(res, b.saving, scope))


def _apply_levers(rows, group_rows, cur, anchors, assertions, now, catalog=None, parameters=None):
    """Run the registered levers over the bill and put each finding on the row that carries it (D-LEVERS, D-COVERAGE: the
    row set and its amounts never change, so the report still reconciles)."""
    enabled = {**load_anchors(LEVER_ANCHORS), **(anchors or {})}
    by_row = {r.row_id: r for r in rows}
    first = {rid: g[0] for rid, g in group_rows}
    values = list(parameters or [])
    params = (lambda key, l, region: parameter_store.resolve(values, key, _context(l, region, key), now)) if values else None
    found = [f for f in levers.detect(group_rows, cur, catalog, params) if enabled.get(levers.LEVERS[f.lever_id].anchor) is not None
             and enabled[levers.LEVERS[f.lever_id].anchor].compute]
    asserted = {}
    for f in found:
        l = first[f.anchor_row]
        region = region_from_usage_type(l.usage_type) or bill_flat.REGION_BY_LOCATION.get(l.region_raw) or l.region_raw
        asserted[f.anchor_row] = assertion_store.asserted_keys(list(assertions), _context(l, region, f.lever_id), now)
    for pl in lever_registry.place(found, levers.LEVERS, asserted):
        f, lv = pl.finding, pl.lever
        if not enabled[lv.anchor].display:
            continue
        base = by_row[f.anchor_row]
        why = "; ".join(x for x in (f.note, f.evidence, f"verified={'yes' if f.verified else 'no'}") if x)
        caveats = tuple(c for c in f.caveats if c)
        if pl.placement is lever_registry.Placement.ALTERNATIVE:
            by_row[f.anchor_row] = dataclasses.replace(base, alternatives=base.alternatives + (f"{lv.label}: {f.saving.amount:,.2f} (not additive)",))
            continue
        common = dict(lever=lv.id, effort=lv.effort, recommended=lv.label, upper_bound=lv.upper_bound,
                      assumptions=tuple(dict.fromkeys(tuple(base.assumptions) + f.assumptions)), provenance=(base.provenance + "; " if base.provenance else "") +
                      "basis=on_demand list; lever=" + lv.id + "; " + why, caveats=caveats, bucket=base.bucket)
        if base.status == "optimized" and base.saving_low is not None and pl.placement is not lever_registry.Placement.HEADLINE:
            by_row[f.anchor_row] = _add_over_counted(base, f, lv, pl.placement, first[f.anchor_row], why)
            continue
        if pl.placement is lever_registry.Placement.HEADLINE:
            by_row[f.anchor_row] = dataclasses.replace(base, status="optimized", reason="", saving_low=f.saving, saving_high=f.saving,
                                                       confidence="safe", **common)
        elif pl.placement is lever_registry.Placement.CONFIRMED:
            by_row[f.anchor_row] = dataclasses.replace(base, status="gated", reason=f"confirmed:{lv.confirm_key or 'supplied_parameter'}", confirmed_saving=f.saving,
                                                       confidence="needs-review", **common)
        else:
            key = lv.confirm_key or "region_rates_verified"
            l0 = first[f.anchor_row]
            scope = ("resource", l0.resource_id) if l0.resource_id else ("group", f.lever_id)       # the context _apply_levers asserted with
            by_row[f.anchor_row] = dataclasses.replace(base, status="gated", reason=f"needs_confirmation:{key}", potential_saving=f.saving,
                                                       confirm_key=key, confirm_scope=scope, confidence="needs-review", **common)
    return [by_row[r.row_id] for r in rows]


def _add_over_counted(base, f, lv, placement, line, why):
    """A locked lever on a row that already counts a saving: the counted saving stays, and only what the lever would save ON TOP of it
    goes to the confirmed or potential subtotal (the two moves claim the same money, so they are never added in full)."""
    zero = Money.zero(f.saving.currency)
    confirmed, potential = base.confirmed_saving or zero, base.potential_saving or zero
    extra = f.saving - base.saving_low
    note = f"{lv.label}: saves {f.saving.amount:,.2f} instead of {base.saving_low.amount:,.2f} (not additive)"
    changes = {"alternatives": base.alternatives + (note,), "provenance": base.provenance + "; " + note + "; " + why}
    if placement is lever_registry.Placement.CONFIRMED and confirmed < extra:
        left = confirmed + potential - extra
        changes.update(confirmed_saving=extra, potential_saving=left if zero < left else None)
        if not zero < left:
            changes.update(confirm_key="", confirm_scope=None)
    elif placement is lever_registry.Placement.POTENTIAL and confirmed + potential < extra:
        scope = ("resource", line.resource_id) if line.resource_id else ("group", f.lever_id)
        changes.update(potential_saving=extra - confirmed, confirm_key=lv.confirm_key or "region_rates_verified", confirm_scope=scope)
    return dataclasses.replace(base, **changes)


def _potential_if_confirmed(res, already: Money, scope=("all", "*")) -> dict:
    """The best twin that fails only for want of a customer assertion, as the EXTRA saving over what is already counted.
    Display only: it sits in its own subtotal and never in the headline."""
    best, key = None, ""
    for x in res.rejected:
        if x.potential_saving is not None and x.kind.value == "needs_assertion" and \
                (best is None or x.potential_saving.amount > best.potential_saving.amount):
            best, key = x, x.reason.split("'")[1] if "'" in x.reason else ""
    if best is None or best.potential_saving.amount <= already.amount:
        return {}
    return {"potential_saving": best.potential_saving - already, "confirm_key": key, "confirm_scope": scope}


def _gp2_row(row_id, label, amt, bucket, res, res_s, prov, burst_not_needed, scope=("group", "gp2")) -> rpt.ReportRow:
    """Known-size gp2 volume: PEAK is the headline; what SUSTAINED matching would add is the second figure (owner decision
    2026-12-14). A volume whose burst is not needed is the customer's word (assertion burst_not_needed), never ours."""
    row = _row(row_id, label, amt, bucket, res, prov + "; perf basis=gp2 PEAK (burst included)")
    return _second_figure(row, res, res_s, amt, "burst_not_needed", burst_not_needed, scope,
                          "if the volume's baseline performance is enough (it does not rely on burst), gp3 would save {s:,.2f} instead of {p:,.2f}; "
                          "the bill cannot show whether it relies on burst", "needs_data: gp3 only wins if burst is not relied on")


def _second_figure(row, res, res_s, amt, key, asserted, scope, note_fmt, needs_data_reason):
    """PEAK matching is the headline; what the weaker matching policy would add is a second figure outside it (owner decision
    2026-12-14). Whether the weaker policy is enough is the customer's word (assertion `key`), never ours."""
    peak = res.best.saving if res.best is not None else Money.zero(amt.currency)
    if res_s.best is None or res_s.best.saving.amount <= peak.amount:
        return row
    extra = res_s.best.saving - peak
    note = note_fmt.format(s=res_s.best.saving.amount, p=peak.amount)
    changes = {"provenance": row.provenance + "; " + note}
    if asserted:
        changes["confirmed_saving"] = extra
    else:
        changes.update(potential_saving=extra, confirm_key=key, confirm_scope=scope)
    if row.status == "already_optimal":                   # nothing provable under PEAK: needs data, out of the headline
        changes.update(status="gated", reason=needs_data_reason, confidence="needs-review",
                       recommended="gp3 with explicit IOPS and throughput")
    return dataclasses.replace(row, **changes)


def _io1_row(l, g, iops_groups, row_id, label, amt, bucket, cost, public, ap, prov, catalog, region, avail, anchors, assertions, now,
             month_hours, shape) -> rpt.ReportRow:
    """One io1 volume of KNOWN size: capacity line plus its provisioned-IOPS line judged as one bundle against gp3 with explicit IOPS and
    throughput add-backs (D-BUNDLE). PEAK (AWS's published io1 throughput ceiling) is the headline; the 16 KiB-I/O throughput is a second figure."""
    cur = catalog.currency
    if not iops_groups:
        return rpt.ReportRow(row_id, label, amt, bucket, "passthrough", "aws:io1_iops_not_on_bill", assumptions=tuple(ap), provenance=prov)
    iops_lines = [x for gg in iops_groups for x in gg]
    size, sa = _volume_size(g, month_hours)
    iops, ia = _volume_size(iops_lines, month_hours)
    ap = tuple(dict.fromkeys(tuple(ap) + sa + ia))
    iops_cost = Money(sum(((x.public_od if (x.public_od is not None and shape is Shape.CUR) else x.cost) for x in iops_lines), Decimal(0)), cur)
    keys = assertion_store.asserted_keys(list(assertions), _context(l, region, "io1"), now)

    def usage(policy):
        i, t = ebs.io1_perf(iops, policy)
        u = _block_usage(l.resource_id, "io1", region, cur, cost, public, capacity=size, caps={"blk.iops": i, "blk.throughput_mibps": t},
                         qty=size, assumptions=ap)
        return dataclasses.replace(u, source_extras=iops_cost, assertions=keys)

    res = sweep(usage(ebs.Policy.PEAK), catalog, avail, anchors=anchors)
    res_s = sweep(usage(ebs.Policy.SUSTAINED), catalog, avail, anchors=anchors)
    i_pk, t_pk = ebs.io1_perf(iops, ebs.Policy.PEAK)
    src_caps = {**dict(catalog.get("io1", region).caps), "blk.iops": i_pk, "blk.throughput_mibps": t_pk}
    prov_v = (prov + (f"; assumptions={','.join(ap)}" if ap else "") +
              f"; perf basis=io1 PEAK: {i_pk:,.0f} provisioned IOPS from the bill, throughput up to {t_pk:,.0f} MiB/s (AWS io1 ceiling); "
              f"bundle = capacity line + {iops_cost.amount:,.2f} of IOPS charges")
    if res.status is Status.PASSTHROUGH:
        return rpt.ReportRow(row_id, label, amt, bucket, "passthrough", str(res.passthrough_reason), provenance=prov_v, assumptions=ap)
    row = _instance_row(res, row_id, label, amt, bucket, catalog, region, src_caps, prov_v, ap, False, ebs.caveats, ("resource", l.resource_id))
    if res.best is not None and res.best.addbacks:
        row = dataclasses.replace(row, provenance=row.provenance + "; gp3 settings: " + ", ".join(
            f"{a.dim.split('.')[-1]} +{a.units:,.0f} above the baseline" for a in res.best.addbacks))
    return _second_figure(row, res, res_s, amt, "large_io_throughput_unused", "large_io_throughput_unused" in keys, ("resource", l.resource_id),
                          "if the volume does not do large sequential I/O (throughput at 16 KiB I/O is enough), gp3 would save {s:,.2f} instead of "
                          "{p:,.2f}; the bill cannot show the I/O size", "needs_data: gp3 only wins if large-I/O throughput is not needed")


def _row(row_id, label, amt, bucket, res: CandidateResult, prov) -> rpt.ReportRow:
    if res.status is Status.PASSTHROUGH:
        return rpt.ReportRow(row_id, label, amt, bucket, "passthrough", str(res.passthrough_reason), provenance=prov)
    gated = "; ".join(f"{x.offer_ref} ({x.reason})" for x in res.rejected if x.potential_saving is not None)
    if res.status is Status.ALREADY_OPTIMAL:
        return rpt.ReportRow(row_id, label, amt, bucket, "already_optimal", provenance=prov, gated_note=gated,
                             confidence="safe")
    b = res.best
    return rpt.ReportRow(row_id, label, amt, bucket, "optimized", recommended=b.offer_ref, saving_low=b.saving,
                         saving_high=b.saving, confidence=b.confidence, effort=b.effort, provenance=prov, gated_note=gated)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("bill"); ap.add_argument("--db", required=True)
    ap.add_argument("--managed-db", help="managed-service snapshot (RDS, ElastiCache, OpenSearch)")
    ap.add_argument("--assertions", help="JSON file of customer assertions (core/assertions/store.py format)")
    ap.add_argument("--parameters", help="JSON file of numeric assumption values (core/assume/parameters.py format; no defaults exist)")
    a = ap.parse_args(argv)
    bill, db, managed_db = safe_path(a.bill), safe_path(a.db), safe_path(a.managed_db)
    cat = mcatalog.load_combined(Path(db), Path(managed_db) if managed_db else None)
    try:
        assertions, parameters = load_facts(safe_path(a.assertions), safe_path(a.parameters))
        print(rpt.render_text(run(Path(bill), cat, load_anchors(ANCHORS), assertions=assertions, parameters=parameters)))
    except InputError as e:
        print(f"STOP: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
