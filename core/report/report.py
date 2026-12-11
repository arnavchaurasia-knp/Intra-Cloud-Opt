"""Minimal report (WP6 slice): one row per input line, reconciled to 100% of the input total (D-COVERAGE).

Every number carries its basis and snapshot (D-PROVENANCE). Neutral: no provider words; adapters supply the labels.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from core.coverage import Bucket, Coverage, CoverageRow, reconcile
from core.money import Money


@dataclass(frozen=True)
class ReportRow:
    row_id: str
    label: str
    amount: Money
    bucket: Bucket
    status: str                           # optimized | already_optimal | passthrough | gated
    reason: str = ""
    recommended: str = ""
    saving_low: Money | None = None       # point saving: low == high
    saving_high: Money | None = None
    confidence: str = ""
    effort: str = ""
    provenance: str = ""                  # pricing basis, snapshot, perf basis, assumptions
    gated_note: str = ""                  # display-only; never summed


@dataclass(frozen=True)
class Report:
    rows: tuple[ReportRow, ...]
    coverage: Coverage
    headline_low: Money                   # sum of point/low savings of headline-eligible rows
    headline_high: Money
    snapshot_id: str
    priced_as_of: str
    notes: tuple[str, ...] = field(default_factory=tuple)


STANDING_NOTES = (
    "Like-for-like only: nothing here is a right-sizing. A bill proves a floor of use, never a ceiling.",
    "Optimization stays inside each resource's own region. No region is ever moved.",
    "Savings are On-Demand basis. No commitment (SP/RI) advice or discounted-basis numbers in this version.",
)


def build(rows: list[ReportRow], input_total: Money, snapshot_id: str, priced_as_of: str,
          notes: tuple[str, ...] = ()) -> Report:
    cur = input_total.currency
    cov = reconcile([CoverageRow(r.row_id, r.amount, r.bucket,
                                 actionable=r.status in ("optimized", "already_optimal") and r.bucket is Bucket.TWINNABLE)
                     for r in rows], input_total)
    lo = hi = Money.zero(cur)
    for r in rows:
        if r.status == "optimized" and r.saving_low is not None:
            lo, hi = lo + r.saving_low, hi + (r.saving_high or r.saving_low)
    return Report(tuple(rows), cov, lo, hi, snapshot_id, priced_as_of, STANDING_NOTES + notes)


def _m(x: Money | None) -> str:
    return "" if x is None else f"{x.amount:,.2f}"


def render_text(rep: Report) -> str:
    cur = rep.coverage.input_total.currency
    out = [f"Catalog snapshot {rep.snapshot_id}, priced as of {rep.priced_as_of} ({cur})", ""]
    out.append(f"{'row':5s} {'status':16s} {'cost':>10s} {'saving':>16s}  {'conf':12s} {'effort':9s} item -> recommendation")
    for r in rep.rows:
        sav = ""
        if r.status == "optimized" and r.saving_low is not None:
            lo, hi = _m(r.saving_low), _m(r.saving_high or r.saving_low)
            sav = lo if lo == hi else f"{lo}-{hi}"
        tail = r.recommended or r.reason
        out.append(f"{r.row_id:5s} {r.status:16s} {_m(r.amount):>10s} {sav:>16s}  {r.confidence:12s} {r.effort:9s} {r.label} -> {tail}")
        if r.gated_note:
            out.append(f"{'':5s} gated potential (not counted): {r.gated_note}")
    out += ["", "Coverage (reconciles to the input total):"]
    for b, m in rep.coverage.by_bucket.items():
        if m.amount != 0:
            out.append(f"  {b.value:20s} {_m(m):>12s}")
    out.append(f"  {'TOTAL':20s} {_m(rep.coverage.input_total):>12s}")
    cs, ac = rep.coverage.classified_share, rep.coverage.actionable_share
    out.append(f"  classified share {cs:.1%}, actionable share {ac:.1%}" if cs is not None else "  no positive spend")
    lo, hi = rep.headline_low, rep.headline_high
    out += ["", f"Headline saving (On-Demand basis): {_m(lo)}" + ("" if lo == hi else f" to {_m(hi)}"), ""]
    out += [f"* {n}" for n in rep.notes]
    return "\n".join(out)
