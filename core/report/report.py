"""Minimal report (WP6 slice): one row per input line, reconciled to 100% of the input total (D-COVERAGE).

Every number carries its basis and snapshot (D-PROVENANCE). Neutral: no provider words; adapters supply the labels.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from core.assume.register import Assumption, AssumptionUse, summarize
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
    assumptions: tuple = ()               # assumption ids applied to this row (D-ASSUME)
    confirmed_saving: Money | None = None  # extra saving that rests on a customer assertion already made: separate subtotal
    potential_saving: Money | None = None  # extra saving that appears only if the customer confirms: never in the headline
    confirm_key: str = ""                 # the assertion that unlocks `potential_saving`
    confirm_scope: tuple = ("all", "*")   # (scope kind, scope id) the assertion would apply to, narrowest that identifies this row
    lever: str = ""                       # lever id when the row is a lever finding rather than an option sweep
    upper_bound: bool = False             # the potential / confirmed saving is a ceiling, not an estimate: summed apart from the others


@dataclass(frozen=True)
class Report:
    rows: tuple[ReportRow, ...]
    coverage: Coverage
    headline_low: Money                   # sum of point/low savings of headline-eligible rows
    headline_high: Money
    snapshot_id: str
    priced_as_of: str
    notes: tuple[str, ...] = field(default_factory=tuple)
    confirmed: Money | None = None        # subtotal resting on customer assertions already made (not in the headline)
    potential: Money | None = None        # subtotal that appears only if the customer confirms (not in the headline)
    headline_share: Decimal | None = None  # headline_low / gross positive spend
    significant: bool | None = None       # headline_share >= the go/no-go bar (None when no bar or no spend)
    significance_bar: Decimal | None = None
    assumptions_used: tuple[AssumptionUse, ...] = ()
    run_status: str = "complete"          # complete | partial (unpriced spend above the partial bar)
    unpriced_share: Decimal | None = None
    confirmed_upper: Money | None = None  # ceiling figures whose assertion is already made (own line; never added to `confirmed`)
    potential_upper: Money | None = None  # ceiling figures that appear only if the customer confirms (own line; never added to `potential`)


STANDING_NOTES = (
    "Like-for-like only: nothing here is a right-sizing. A bill proves a floor of use, never a ceiling.",
    "Optimization stays inside each resource's own region. No region is ever moved.",
    "Savings are On-Demand basis. No commitment (SP/RI) advice or discounted-basis numbers in this version.",
)


def build(rows: list[ReportRow], input_total: Money, snapshot_id: str, priced_as_of: str,
          notes: tuple[str, ...] = (), registry: dict[str, Assumption] | None = None,
          scope: dict | None = None, unresolved_reasons: frozenset = frozenset()) -> Report:
    cur = input_total.currency
    cov = reconcile([CoverageRow(r.row_id, r.amount, r.bucket,
                                 actionable=(r.status in ("optimized", "already_optimal") and r.bucket is Bucket.TWINNABLE)
                                            or (bool(r.lever) and r.status in ("optimized", "gated")))
                     for r in rows], input_total)
    lo = hi = Money.zero(cur)
    for r in rows:
        if r.status == "optimized" and r.saving_low is not None:
            lo, hi = lo + r.saving_low, hi + (r.saving_high or r.saving_low)
    conf = pot = conf_up = pot_up = Money.zero(cur)
    for r in rows:
        if r.confirmed_saving is not None:
            conf, conf_up = (conf, conf_up + r.confirmed_saving) if r.upper_bound else (conf + r.confirmed_saving, conf_up)
        if r.potential_saving is not None:
            pot, pot_up = (pot, pot_up + r.potential_saving) if r.upper_bound else (pot + r.potential_saving, pot_up)
    gross = sum((r.amount.amount for r in rows if r.amount.amount > 0), Decimal(0))
    share = lo.amount / input_total.amount if input_total.amount > 0 else None      # of what the customer is billed (the reconciled total)
    sc = scope or {}
    bar = Decimal(sc["significant_saving_share"]) if "significant_saving_share" in sc else None
    unpriced = sum((r.amount.amount for r in rows if r.status == "passthrough" and r.reason in unresolved_reasons
                    and r.amount.amount > 0), Decimal(0))
    ushare = unpriced / gross if gross > 0 else None
    status = "partial" if (ushare is not None and "partial_unpriced_share" in sc
                           and ushare > Decimal(sc["partial_unpriced_share"])) else "complete"
    used = summarize(((r.assumptions, r.amount.amount) for r in rows if r.assumptions), registry or {}) if registry is not None else ()
    return Report(tuple(rows), cov, lo, hi, snapshot_id, priced_as_of, STANDING_NOTES + notes, conf, pot, share,
                  None if (bar is None or share is None) else share >= bar, bar, used, status, ushare, conf_up, pot_up)


def _m(x: Money | None) -> str:
    return "" if x is None else f"{x.amount:,.2f}"


def _sav(r: ReportRow) -> tuple[str, str]:
    """(saving cell, sort key). Headline saving first; separate subtotals are tagged so none is mistaken for the headline."""
    parts = []
    if r.status == "optimized" and r.saving_low is not None:
        lo, hi = _m(r.saving_low), _m(r.saving_high or r.saving_low)
        parts.append(lo if lo == hi else f"{lo}-{hi}")
    if r.confirmed_saving is not None and r.confirmed_saving.amount:
        parts.append(f"+{'up to ' if r.upper_bound else ''}{_m(r.confirmed_saving)} confirmed")
    if r.potential_saving is not None and r.potential_saving.amount:
        parts.append(f"+{'up to ' if r.upper_bound else ''}{_m(r.potential_saving)} if you confirm {r.confirm_key}")
    return " ".join(parts), ""


def render_text(rep: Report) -> str:
    cur = rep.coverage.input_total.currency
    out = [f"Catalog snapshot {rep.snapshot_id}, priced as of {rep.priced_as_of} ({cur})", ""]
    out.append(f"{'row':5s} {'status':16s} {'cost':>10s} {'saving':<34s} {'conf':12s} {'effort':9s} item -> recommendation")
    for r in rep.rows:
        sav = _sav(r)[0]
        tail = r.recommended or r.reason
        out.append(f"{r.row_id:5s} {r.status:16s} {_m(r.amount):>10s} {sav:<34s} {r.confidence:12s} {r.effort:9s} {r.label} -> {tail}")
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
    out += ["", f"Headline saving (On-Demand basis, provable now): {_m(lo)}" + ("" if lo == hi else f"  (up to {_m(hi)} if every size-dependent range lands at its best)")]
    if rep.headline_share is not None:
        verdict = "" if rep.significant is None else (f"  -> at or above the {rep.significance_bar:.0%} bar" if rep.significant
                                                        else f"  -> below the {rep.significance_bar:.0%} bar")
        out.append(f"Headline share of billed spend: {rep.headline_share:.1%}{verdict}")
    if rep.confirmed is not None and rep.confirmed.amount:
        out.append(f"Customer-confirmed saving (separate subtotal, assertion already made): {_m(rep.confirmed)}")
    if rep.potential is not None and rep.potential.amount:
        out.append(f"Plus if you confirm (not in the headline): {_m(rep.potential)}")
    if rep.confirmed_upper is not None and rep.confirmed_upper.amount:
        out.append(f"Customer-confirmed, UPPER BOUND (assumes the most favourable facts; not an estimate): up to {_m(rep.confirmed_upper)}")
    if rep.potential_upper is not None and rep.potential_upper.amount:
        out.append(f"UPPER BOUND if you confirm (a ceiling, not an estimate; not in the headline): up to {_m(rep.potential_upper)}")
    if rep.run_status != "complete":
        out.append(f"RUN IS {rep.run_status.upper()}: {rep.unpriced_share:.1%} of spend could not be priced.")
    if rep.assumptions_used:
        out += ["", "Assumptions used:"]
        for u in rep.assumptions_used:
            a = u.assumption
            out.append(f"  {a.id}: {a.missing_fact} -> {a.default} (bias: {a.bias.value}); {u.rows} row(s), {u.amount:,.2f} billed")
    out += [""] + [f"* {n}" for n in rep.notes]
    return "\n".join(out)


def _extra_cards(rep: Report) -> str:
    out = []
    if rep.headline_share is not None:
        v = "" if rep.significant is None else (f" (at or above the {rep.significance_bar:.0%} bar)" if rep.significant
                                                else f" (below the {rep.significance_bar:.0%} bar)")
        out.append(f'<p class="card"><span>Headline share of billed spend</span><br><b>{rep.headline_share:.1%}</b>{v}</p>')
    if rep.confirmed is not None and rep.confirmed.amount:
        out.append(f'<p class="card"><span>Customer-confirmed (separate)</span><br><b>{_m(rep.confirmed)}</b></p>')
    if rep.potential is not None and rep.potential.amount:
        out.append(f'<p class="card"><span>Plus if you confirm</span><br><b>{_m(rep.potential)}</b></p>')
    if rep.confirmed_upper is not None and rep.confirmed_upper.amount:
        out.append(f'<p class="card"><span>Confirmed, upper bound (a ceiling)</span><br><b>up to {_m(rep.confirmed_upper)}</b></p>')
    if rep.potential_upper is not None and rep.potential_upper.amount:
        out.append(f'<p class="card"><span>Upper bound if you confirm (a ceiling, not an estimate)</span><br><b>up to {_m(rep.potential_upper)}</b></p>')
    if rep.run_status != "complete":
        out.append(f'<p class="card"><b>Run is {rep.run_status}: {rep.unpriced_share:.1%} of spend could not be priced</b></p>')
    return "".join(out)


def _confirm_script(assert_url: str, retry_url: str) -> str:
    if not assert_url:
        return ""
    from html import escape as e
    from json import dumps
    return ("<style>.ask{margin-top:4px;font:12px system-ui;cursor:pointer}</style><script>"
            f"const ASSERT={dumps(assert_url)},RETRY={dumps(retry_url)};"
            "document.querySelectorAll('.ask').forEach(b=>b.onclick=async()=>{"
            "b.disabled=true;b.textContent='recording...';"
            "const r=await fetch(ASSERT,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify("
            "{key:b.dataset.key,value:true,scope_kind:b.dataset.kind,scope_id:b.dataset.id,evidence:'confirmed from the report'})});"
            "if(!r.ok){b.textContent='failed';return}"
            "if(RETRY){await fetch(RETRY,{method:'POST'});b.textContent='re-running...';"
            "const job=RETRY.replace(/\\/retry$/,'');setTimeout(function poll(){fetch(job).then(x=>x.json()).then(j=>"
            "j.status==='done'||j.status==='failed'?location.reload():setTimeout(poll,1000))},1500)}else{b.textContent='recorded; re-run to apply'}});"
            "</script>")


def _assumptions_html(rep: Report) -> str:
    from html import escape as e
    if not rep.assumptions_used:
        return ""
    rows = "".join(f"<tr><td>{e(u.assumption.id)}</td><td>{e(u.assumption.missing_fact)}</td><td>{e(u.assumption.default)}</td>"
                   f"<td>{e(u.assumption.bias.value)}</td><td class='n'>{u.rows}</td><td class='n'>{u.amount:,.2f}</td></tr>"
                   for u in rep.assumptions_used)
    return ("<h3>Assumptions used</h3><table style='width:auto'><tr><th>id</th><th>missing fact</th><th>default applied</th>"
            f"<th>bias if wrong</th><th>rows</th><th>billed</th></tr>{rows}</table>")


def render_html(rep: Report, title: str = "Optimization report", assert_url: str = "", retry_url: str = "") -> str:
    """Self-contained HTML page (no external assets). Finance sorts by saving, engineering by effort: click a header.
    With assert_url (and retry_url) a row that waits on a customer confirmation gets a Confirm button: it records the assertion
    (K3) and re-runs the job, so the saving moves from "if you confirm" to the confirmed subtotal."""
    from html import escape as e
    cur = rep.coverage.input_total.currency
    body = []
    for r in rep.rows:
        lo, hi = r.saving_low, (r.saving_high or r.saving_low)
        sav = _sav(r)[0]
        key = lo.amount if lo is not None and r.status == "optimized" else Decimal(0)
        detail = "<br>".join(x for x in (
            e(r.provenance),
            "".join(f"<div>option: {e(a)}</div>" for a in r.alternatives),
            "".join(f"<div>caveat: {e(c)}</div>" for c in r.caveats),
            f"gated potential (not counted): {e(r.gated_note)}" if r.gated_note else "") if x)
        confirm = ""
        if assert_url and r.confirm_key and r.potential_saving is not None and r.potential_saving.amount:
            kind, sid = r.confirm_scope
            confirm = (f'<div><button class="ask" data-key="{e(r.confirm_key)}" data-kind="{e(kind)}" data-id="{e(sid)}" '
                       f'title="Records that {e(r.confirm_key)} holds for this {e(kind)} and re-runs the analysis">'
                       f'Confirm {e(r.confirm_key)}</button></div>')
        body.append(
            f'<tr class="{e(r.status)}"><td>{e(r.row_id)}</td><td><span class="b {e(r.status)}">{e(r.status)}</span></td>'
            f'<td>{e(r.label)}</td><td class="n" data-k="{r.amount.amount}">{_m(r.amount)}</td>'
            f'<td class="n" data-k="{key}">{sav}</td><td>{e(r.recommended or r.reason)}{confirm}</td>'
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
{_extra_cards(rep)}
<p class="card"><span>Input total</span><br><b>{_m(rep.coverage.input_total)}</b></p>
<p class="card"><span>Actionable share of spend</span><br><b>{'' if rep.coverage.actionable_share is None else f'{rep.coverage.actionable_share:.1%}'}</b></p>
<p>Catalog snapshot {e(rep.snapshot_id)}, priced as of {e(rep.priced_as_of)}.</p>
<table id="t"><thead><tr><th>row</th><th>status</th><th>item</th><th>cost</th><th>saving</th><th>recommendation / reason</th><th>confidence</th><th>effort</th><th>provenance</th></tr></thead><tbody>{''.join(body)}</tbody></table>
<h3>Coverage (reconciles to the input total)</h3><table style="width:auto">{cov}<tr><td><b>total</b></td><td class="n"><b>{_m(rep.coverage.input_total)}</b></td></tr></table>
{_assumptions_html(rep)}
<ul>{notes}</ul>
{_confirm_script(assert_url, retry_url)}
<script>document.querySelectorAll('#t th').forEach((h,i)=>h.onclick=()=>{{const b=document.querySelector('#t tbody'),r=[...b.rows],d=h.dataset.d=h.dataset.d==='1'?'-1':'1';
const v=x=>{{const c=x.cells[i];return c.dataset.k!==undefined?parseFloat(c.dataset.k):c.textContent}};r.sort((a,c)=>(v(a)>v(c)?1:-1)*d);r.forEach(x=>b.appendChild(x))}})</script>"""
