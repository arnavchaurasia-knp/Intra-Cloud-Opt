"""AWS thin slice, block storage only: flat bill -> sweep -> report. python -m adapters.aws.pipeline BILL.csv --db SNAPSHOT.duckdb

Assumptions applied here are labelled on every row they touch (D-ASSUME):
  A-BASIS    flat input is gross before EDP and credits; a line whose implied rate matches the list rate within 2%
             is treated as On-Demand; a line 10% or more below list is "likely covered" and left out of the headline.
  A-SIZE     the flat file has no per-volume size, so gp2 savings are a RANGE over every possible volume size
             (low: SUSTAINED matching, worst size; high: gp3 baseline, best size). Never a point.
"""
from __future__ import annotations

import argparse
import sys
from decimal import Decimal
from pathlib import Path

import csv

from adapters.aws import bill_cur, bill_flat, bill_pdf, ebs
from adapters.aws.bill import Shape
from adapters.aws.classify import classify
from adapters.aws.region import region_from_usage_type
from adapters.aws.catalog import loader
from core.anchors import load_anchors
from core.coverage import Bucket
from core.money import Money
from core.report import report as rpt
from core.schema.resource_usage import CostSplit, DataRichness, OdBasis, ResourceUsage
from core.sweep.sweep import Availability, CandidateResult, Status, sweep

ROOT = Path(__file__).resolve().parents[2]
ANCHORS = ROOT / "config" / "anchors" / "core_classes.json"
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
    """(low ratio, high ratio) of saving over every volume size (A-SIZE)."""
    lo, hi = Decimal(1), Decimal(0)
    for s in SIZES:
        r_lo = gp2_volume(catalog, region, s, ebs.Policy.SUSTAINED, anchors)
        r_hi = gp2_volume(catalog, region, s, ebs.Policy.BASELINE, anchors)
        lo = min(lo, r_lo.best.saving_ratio if r_lo.best else Decimal(0))
        hi = max(hi, r_hi.best.saving_ratio if r_hi.best else Decimal(0))
    return lo, hi


def _why_unsupported(path: Path) -> str:
    """A specific stop reason for inputs we recognise but cannot optimise (never a generic guess)."""
    if path.suffix.lower() == ".pdf":
        kind = bill_pdf.classify_document(path)
        if kind == "gst_invoice":
            return ("GST tax invoice: amounts are in INR with per-service totals only and no usage lines "
                    "(currency is ambiguous for a USD catalog and nothing is per-resource); use the console Bills PDF or a CUR")
        return "PDF is not an AWS console Bills PDF; stop"
    with open(path, newline="", encoding="utf-8-sig") as f:
        head = [h.strip() for h in next(csv.reader(f), [])]
    if head[:2] == ["Usage type", "Unit"]:
        return ("Cost Explorer usage-type export: no service, region or resource columns and cost and quantity live in "
                "separate files; not supported yet")
    if head[:1] == ["Service"] and any(h.endswith("($)") for h in head[1:]):
        return "per-service totals only (no usage lines): no per-resource recommendations are possible"
    return "input is not a recognised AWS bill shape (CUR 2.0, legacy CUR, flat 6-column, console PDF); stop, no guessing"


def _read(path: Path):
    """Input guard: detect the shape by signature; anything else stops the run with its own reason."""
    if path.suffix.lower() == ".pdf":
        if bill_pdf.sniff(path):
            try:
                return Shape.CONSOLE_PDF, bill_pdf.parse(path)[0]
            except bill_pdf.PdfError as e:
                raise InputError(str(e))
        raise InputError(_why_unsupported(path))
    if bill_cur.sniff(path):
        return Shape.CUR, bill_cur.parse(path)
    if bill_flat.sniff(path):
        return Shape.FLAT_6COL, bill_flat.parse(path)
    raise InputError(_why_unsupported(path))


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


def run(path: Path, catalog, anchors=None) -> rpt.Report:
    shape, lines = _read(path)
    cur = catalog.currency
    total = Money(sum((l.cost for l in lines), Decimal(0)), cur)
    avail = catalog_availability(catalog)
    month_hours = _month_hours(lines)
    ranges: dict[str, tuple[Decimal, Decimal]] = {}
    out: list[rpt.ReportRow] = []
    for g in _group(lines):
        l = g[0]
        cost = sum((x.cost for x in g), Decimal(0))
        row_id = l.row_id if len(g) == 1 else f"{l.row_id}+{len(g) - 1}"
        bucket, reason = classify(l)
        label = f"{l.service} {l.usage_type}".strip()
        amt = Money(cost, cur)
        if bucket is not Bucket.TWINNABLE:
            out.append(rpt.ReportRow(row_id, label, amt, bucket, "passthrough", reason))
            continue
        ref, why = (ebs.decode_volume_description(l.description) if shape is Shape.CONSOLE_PDF
                    else ebs.decode_volume_usage(l.usage_type))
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
        qty = sum((x.quantity for x in g), Decimal(0))
        list_cost = offer.meters[0].rate.amount * qty
        ratio = cost / list_cost if list_cost else Decimal(0)
        prov = (f"basis=on_demand list; snapshot={catalog.snapshot_id}; as_of={catalog.priced_as_of}; "
                f"input={shape.value} {'unblended' if shape is Shape.CUR else 'gross_pre_edp'}")
        if l.public_od is not None and shape is Shape.CUR:
            public, assumptions = Money(sum((x.public_od or Decimal(0) for x in g), Decimal(0)), cur), ()
        elif ratio < Decimal("0.9"):
            out.append(rpt.ReportRow(row_id, label, amt, bucket, "passthrough", "likely_covered_or_discounted(A-BASIS)",
                                     provenance=prov))
            continue
        elif abs(ratio - 1) <= Decimal("0.02"):
            public, assumptions = amt, ()
        else:
            public, assumptions = None, ("A-BASIS",)
        if l.resource_id:                           # one known volume: exact size, exact savings
            size, size_assumptions = _volume_size(g, month_hours)
            ap = tuple(assumptions) + size_assumptions
            if ref == "gp2":
                res = gp2_volume(catalog, region, size, ebs.Policy.PEAK, anchors, key=l.resource_id, cost=cost, public_list=public)
            else:
                res = sweep(_block_usage(l.resource_id, ref, region, cur, cost, public, capacity=size, qty=size,
                                         assumptions=ap), catalog, avail, anchors=anchors)
            out.append(_row(row_id, label, amt, bucket, res, prov + (f"; assumptions={','.join(ap)}" if ap else "")
                            + ("; perf basis=gp2 PEAK (burst included)" if ref == "gp2" else "")))
        elif ref == "gp3":
            res = sweep(_block_usage(row_id, ref, region, cur, cost, public, qty=qty, assumptions=assumptions),
                        catalog, avail, anchors=anchors)
            out.append(_row(row_id, label, amt, bucket, res, prov))
        else:   # gp2 with no per-volume size (flat bill): a range
            if region not in ranges:
                ranges[region] = gp2_range(catalog, region, anchors)
            lo, hi = ranges[region]
            base = amt if public is None else public
            out.append(rpt.ReportRow(
                row_id, label, amt, bucket, "optimized" if hi > 0 else "already_optimal",
                recommended="gp3 with explicit IOPS and throughput (modify-volume --volume-type gp3 --iops I --throughput T)",
                saving_low=base * lo, saving_high=base * hi, confidence="safe", effort="low",
                provenance=prov + "; A-SIZE: range over all volume sizes, low=SUSTAINED matching, high=gp3 baseline"))
    view = "payer" if any(x.payer_account and x.usage_account and x.payer_account != x.usage_account for x in lines) else "unknown"
    return rpt.build(out, total, catalog.snapshot_id, catalog.priced_as_of,
                     (f"Input: {shape.value}, account view {view}.",))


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
    a = ap.parse_args(argv)
    cat = loader.load_catalog(Path(a.db))
    try:
        print(rpt.render_text(run(Path(a.bill), cat, load_anchors(ANCHORS))))
    except InputError as e:
        print(f"STOP: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
