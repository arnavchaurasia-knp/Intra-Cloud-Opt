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
    alternatives: tuple = ()              # further valid options, cheapest first (best is `recommended`)
    caveats: tuple = ()                   # advisory flags for the recommended option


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
        for a in r.alternatives:
            out.append(f"{'':5s} option: {a}")
        for c in r.caveats:
            out.append(f"{'':5s} caveat: {c}")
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


def render_html(rep: Report, title: str = "Optimization report") -> str:
    """Self-contained HTML page (no external assets). Finance sorts by saving, engineering by effort: click a header."""
    from html import escape as e
    cur = rep.coverage.input_total.currency
    body = []
    for r in rep.rows:
        lo, hi = r.saving_low, (r.saving_high or r.saving_low)
        sav = "" if lo is None or r.status != "optimized" else (_m(lo) if lo == hi else f"{_m(lo)} - {_m(hi)}")
        key = lo.amount if lo is not None and r.status == "optimized" else Decimal(0)
        detail = "<br>".join(x for x in (
            e(r.provenance),
            "".join(f"<div>option: {e(a)}</div>" for a in r.alternatives),
            "".join(f"<div>caveat: {e(c)}</div>" for c in r.caveats),
            f"gated potential (not counted): {e(r.gated_note)}" if r.gated_note else "") if x)
        body.append(
            f'<tr class="{e(r.status)}"><td>{e(r.row_id)}</td><td><span class="b {e(r.status)}">{e(r.status)}</span></td>'
            f'<td>{e(r.label)}</td><td class="n" data-k="{r.amount.amount}">{_m(r.amount)}</td>'
            f'<td class="n" data-k="{key}">{sav}</td><td>{e(r.recommended or r.reason)}</td>'
            f'<td><span class="b">{e(r.confidence)}</span></td><td><span class="b">{e(r.effort)}</span></td>'
            f'<td><details><summary>why</summary>{detail}</details></td></tr>')
    cov = "".join(f"<tr><td>{b.value}</td><td class='n'>{_m(m)}</td></tr>" for b, m in rep.coverage.by_bucket.items() if m.amount != 0)
    lo, hi = rep.headline_low, rep.headline_high
    head = _m(lo) + ("" if lo == hi else f" to {_m(hi)}")
    notes = "".join(f"<li>{e(n)}</li>" for n in rep.notes)
    return f"""<!doctype html><meta charset="utf-8"><title>{e(title)}</title>
<style>body{{font:14px system-ui;margin:24px;color:#1b1f24}}table{{border-collapse:collapse;width:100%}}th,td{{padding:5px 8px;border-bottom:1px solid #e3e6ea;text-align:left;vertical-align:top}}
th{{cursor:pointer;background:#f6f8fa;position:sticky;top:0}}.n{{text-align:right;font-variant-numeric:tabular-nums}}.b{{padding:1px 7px;border-radius:9px;background:#eef1f4;font-size:12px}}
.b.optimized{{background:#d8f3dc}}.b.already_optimal{{background:#e3f0ff}}.b.passthrough{{background:#f1f1f1}}h1{{font-size:20px}}.card{{display:inline-block;margin-right:32px}}.card b{{font-size:22px}}</style>
<h1>{e(title)}</h1>
<p class="card"><span>Headline saving, On-Demand basis ({e(cur)})</span><br><b>{head}</b></p>
<p class="card"><span>Input total</span><br><b>{_m(rep.coverage.input_total)}</b></p>
<p class="card"><span>Actionable share of spend</span><br><b>{'' if rep.coverage.actionable_share is None else f'{rep.coverage.actionable_share:.1%}'}</b></p>
<p>Catalog snapshot {e(rep.snapshot_id)}, priced as of {e(rep.priced_as_of)}.</p>
<table id="t"><thead><tr><th>row</th><th>status</th><th>item</th><th>cost</th><th>saving</th><th>recommendation / reason</th><th>confidence</th><th>effort</th><th>provenance</th></tr></thead><tbody>{''.join(body)}</tbody></table>
<h3>Coverage (reconciles to the input total)</h3><table style="width:auto">{cov}<tr><td><b>total</b></td><td class="n"><b>{_m(rep.coverage.input_total)}</b></td></tr></table>
<ul>{notes}</ul>
<script>document.querySelectorAll('#t th').forEach((h,i)=>h.onclick=()=>{{const b=document.querySelector('#t tbody'),r=[...b.rows],d=h.dataset.d=h.dataset.d==='1'?'-1':'1';
const v=x=>{{const c=x.cells[i];return c.dataset.k!==undefined?parseFloat(c.dataset.k):c.textContent}};r.sort((a,c)=>(v(a)>v(c)?1:-1)*d);r.forEach(x=>b.appendChild(x))}})</script>"""
