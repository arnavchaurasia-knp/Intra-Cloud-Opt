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

from adapters.aws import bill_flat, ebs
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


def _block_usage(row, ref, region, cur, public_list, capacity=None, caps=None, qty=None, assumptions=()):
    q = row.quantity if qty is None else qty
    return ResourceUsage(
        source_row_id=row.row_id, resource_key=f"{row.row_id}:{ref}", service_class="storage.block", region_ref=region,
        offer_ref=ref, variant={}, meter_quantities={"capacity_gib_month": q},
        cost=CostSplit(unblended=Money(row.cost, cur), public_list=public_list), data_richness=DataRichness.L1_LINE,
        capacity=capacity, capabilities=caps or {}, source_shape="flat_6col", cost_basis_of_input="gross_pre_edp",
        od_basis=OdBasis.PUBLIC_OD if public_list else OdBasis.RECONSTRUCTED, assumptions=tuple(assumptions))


def gp2_volume(catalog, region, size, policy, anchors=None):
    """One gp2 volume of a KNOWN size through the sweep (used by the range, and by CUR rows when they land)."""
    cur = catalog.currency
    iops, tput = ebs.gp2_perf(Decimal(size), policy)
    caps = {"blk.iops": iops, "blk.throughput_mibps": tput}
    row = bill_flat.FlatRow("-", "", region, "EBS:VolumeUsage.gp2", "", Decimal(size), Decimal(0))
    u = _block_usage(row, "gp2", region, cur, None, capacity=Decimal(size), caps=caps)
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


def run(path: Path, catalog, anchors=None) -> rpt.Report:
    if not bill_flat.sniff(path):
        raise InputError("input is not a recognised flat bill; stop (no guessing the source or shape)")
    cur = catalog.currency
    rows = bill_flat.parse(path)
    total = Money(sum((r.cost for r in rows), Decimal(0)), cur)
    avail = catalog_availability(catalog)
    ranges: dict[str, tuple[Decimal, Decimal]] = {}
    out: list[rpt.ReportRow] = []
    for r in rows:
        bucket, reason = bill_flat.bucket_for(r)
        label = f"{r.service} {r.usage_type}".strip()
        amt = Money(r.cost, cur)
        if bucket is not Bucket.TWINNABLE:
            out.append(rpt.ReportRow(r.row_id, label, amt, bucket, "passthrough", reason))
            continue
        ref, why = ebs.decode_volume_usage(r.usage_type)
        if ref is None:
            out.append(rpt.ReportRow(r.row_id, label, amt, Bucket.NO_TWIN_YET if why.startswith("aws:") else Bucket.UNCLASSIFIED,
                                     "passthrough", why))
            continue
        region = bill_flat.REGION_BY_LOCATION.get(r.region_raw)
        if region is None:
            out.append(rpt.ReportRow(r.row_id, label, amt, bucket, "passthrough", "region_unknown"))
            continue
        offer = catalog.get(ref, region)
        if offer is None:
            out.append(rpt.ReportRow(r.row_id, label, amt, bucket, "passthrough", "source_offer_not_in_catalog"))
            continue
        list_cost = offer.meters[0].rate.amount * r.quantity
        ratio = r.cost / list_cost if list_cost else Decimal(0)
        prov = f"basis=on_demand list; snapshot={catalog.snapshot_id}; as_of={catalog.priced_as_of}; input=flat gross_pre_edp"
        if ratio < Decimal("0.9"):
            out.append(rpt.ReportRow(r.row_id, label, amt, bucket, "passthrough", "likely_covered_or_discounted(A-BASIS)",
                                     provenance=prov))
            continue
        public = amt if abs(ratio - 1) <= Decimal("0.02") else None
        assumptions = ("A-BASIS",) if public is None else ()
        if ref == "gp3":
            res = sweep(_block_usage(r, ref, region, cur, public, assumptions=assumptions), catalog, avail, anchors=anchors)
            out.append(_row(r, label, amt, bucket, res, prov))
        else:   # gp2: aggregate GB-months only -> range
            if region not in ranges:
                ranges[region] = gp2_range(catalog, region, anchors)
            lo, hi = ranges[region]
            base = amt if public is None else public
            out.append(rpt.ReportRow(
                r.row_id, label, amt, bucket, "optimized" if hi > 0 else "already_optimal",
                recommended="gp3 with explicit IOPS and throughput (modify-volume --volume-type gp3 --iops I --throughput T)",
                saving_low=base * lo, saving_high=base * hi, confidence="safe", effort="low",
                provenance=prov + "; A-SIZE: range over all volume sizes, low=SUSTAINED matching, high=gp3 baseline"))
    return rpt.build(out, total, catalog.snapshot_id, catalog.priced_as_of)


def _row(r, label, amt, bucket, res: CandidateResult, prov) -> rpt.ReportRow:
    if res.status is Status.PASSTHROUGH:
        return rpt.ReportRow(r.row_id, label, amt, bucket, "passthrough", str(res.passthrough_reason), provenance=prov)
    gated = "; ".join(f"{x.offer_ref} ({x.reason})" for x in res.rejected if x.potential_saving is not None)
    if res.status is Status.ALREADY_OPTIMAL:
        return rpt.ReportRow(r.row_id, label, amt, bucket, "already_optimal", provenance=prov, gated_note=gated,
                             confidence="safe")
    b = res.best
    return rpt.ReportRow(r.row_id, label, amt, bucket, "optimized", recommended=b.offer_ref, saving_low=b.saving,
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
