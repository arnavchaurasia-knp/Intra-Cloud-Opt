"""The same Report as a workbook, CSV, JSON or a printable prospect summary. Shared by the web app and the batch runner.
Every number is read from the Report object; nothing is recomputed."""
from __future__ import annotations

import csv
import dataclasses
import enum
import io
import json
from decimal import Decimal
from html import escape

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

HEAD = PatternFill("solid", fgColor="1F3864")
HFONT = Font(bold=True, color="FFFFFF")
ROW_HEAD = ["Row", "Item", "Status", "Bucket", "Current cost", "Recommended", "Saving (headline low)", "Saving (headline high)",
            "Confirmed saving", "If-you-confirm saving", "Upper bound?", "Confirm key", "New cost (headline low)",
            "Confidence", "Effort", "Reason / passthrough", "Gated note", "Options", "Caveats", "Assumptions", "Provenance"]


def _num(m):
    return None if m is None else float(m.amount)


def safe_cell(v):
    """Item names come from the uploaded bill: a text cell must never be read as a spreadsheet formula."""
    return "'" + v if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r") else v


def table(ws, header, rows, widths=None):
    ws.append(header)
    for c in ws[1]:
        c.fill, c.font, c.alignment = HEAD, HFONT, Alignment(wrap_text=True, vertical="top")
    for r in rows:
        ws.append([safe_cell(v) for v in r])
    ws.freeze_panes = "A2"
    for i, h in enumerate(header, 1):
        w = (widths or {}).get(h) or min(60, max(12, len(str(h)) + 2))
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.auto_filter.ref = ws.dimensions


def row_values(r):
    return [safe_cell(v) for v in (
        r.row_id, r.label, r.status, r.bucket.value, _num(r.amount), r.recommended,
        _num(r.saving_low) if r.status == "optimized" else None, _num(r.saving_high) if r.status == "optimized" else None,
        _num(r.confirmed_saving), _num(r.potential_saving), "yes" if r.upper_bound else "", r.confirm_key,
        (float(r.amount.amount - r.saving_low.amount) if r.status == "optimized" and r.saving_low is not None else None),
        r.confidence, r.effort, r.reason, r.gated_note, "\n".join(map(str, r.alternatives)), "\n".join(map(str, r.caveats)),
        ", ".join(map(str, r.assumptions)), r.provenance)]


def totals(rep) -> list[tuple[str, object]]:
    """Headline figures, each level of proof on its own line: they are never added together."""
    out = [("Currency", rep.coverage.input_total.currency), ("Bill total", _num(rep.coverage.input_total)),
           ("Headline saving (low)", _num(rep.headline_low)), ("Headline saving (high)", _num(rep.headline_high)),
           ("Headline share of bill", None if rep.headline_share is None else float(rep.headline_share)),
           ("Customer-confirmed (separate)", _num(rep.confirmed)), ("If you confirm (not in headline)", _num(rep.potential)),
           ("Customer-confirmed, upper bound", _num(rep.confirmed_upper)), ("If you confirm, upper bound", _num(rep.potential_upper)),
           ("Run status", rep.run_status), ("Catalog snapshot", rep.snapshot_id), ("Priced as of", rep.priced_as_of)]
    return out


def top_wins(rep, limit: int = 10):
    wins = [r for r in rep.rows if r.status == "optimized" and r.saving_low is not None]
    return sorted(wins, key=lambda r: -(r.saving_high or r.saving_low).amount)[:limit]


def to_xlsx(rep) -> bytes:
    wb = Workbook()
    s = wb.active
    s.title = "Summary"
    for k, v in totals(rep):
        s.append([k, v])
        if k == "Headline share of bill":
            s.cell(s.max_row, 2).number_format = "0.0%"
        elif isinstance(v, float):
            s.cell(s.max_row, 2).number_format = "#,##0.00"
    s.column_dimensions["A"].width, s.column_dimensions["B"].width = 34, 48
    table(wb.create_sheet("Rows"), ROW_HEAD, [row_values(r) for r in rep.rows], {"Item": 48, "Provenance": 60})
    table(wb.create_sheet("Assumptions"), ["Id", "Missing fact", "Default", "Bias", "Rows", "Billed amount"],
          [[u.assumption.id, u.assumption.missing_fact, str(u.assumption.default), u.assumption.bias.value, u.rows, float(u.amount)]
           for u in rep.assumptions_used], {"Missing fact": 60, "Default": 40})
    table(wb.create_sheet("Notes"), ["Note"], [[n] for n in rep.notes], {"Note": 120})
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def to_csv(rep) -> str:
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(ROW_HEAD)
    w.writerows(row_values(r) for r in rep.rows)
    return out.getvalue()


def totals_csv(rep) -> str:
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["Figure", "Value"])
    w.writerows(totals(rep))
    return out.getvalue()


def _json_default(o):
    if hasattr(o, "amount") and hasattr(o, "currency"):
        return {"amount": str(o.amount), "currency": o.currency}
    if isinstance(o, Decimal):
        return str(o)
    if isinstance(o, enum.Enum):
        return o.value
    if dataclasses.is_dataclass(o):
        return dataclasses.asdict(o)
    return str(o)


def to_json(rep) -> str:
    return json.dumps(rep, default=_json_default, indent=2)


def to_summary_html(rep, title: str) -> str:
    """One page for the prospect. Print it from the browser to get a PDF."""
    e, cur = escape, rep.coverage.input_total.currency

    def m(x):
        return f"{x.amount:,.2f} {cur}"

    lo, hi = rep.headline_low, rep.headline_high
    head = m(lo) if lo == hi else f"{lo.amount:,.2f} to {m(hi)}"
    share = "" if rep.headline_share is None else f" ({rep.headline_share:.1%} of billed spend)"
    extra = [(label, x) for label, x in (
        ("Already confirmed by you", rep.confirmed), ("Further, if you confirm what a bill cannot show", rep.potential),
        ("Confirmed, upper bound (a ceiling, not an estimate)", rep.confirmed_upper),
        ("If you confirm, upper bound (a ceiling, not an estimate)", rep.potential_upper)) if x is not None and x.amount]
    wins = "".join(
        f"<tr><td>{e(r.label)}</td><td>{e(r.recommended or r.reason)}</td><td class='n'>{m(r.saving_low)}"
        f"{'' if r.saving_high in (None, r.saving_low) else ' to ' + m(r.saving_high)}</td><td>{e(r.effort)}</td></tr>"
        for r in top_wins(rep))
    wins = (f"<table><tr><th>Today</th><th>Change to</th><th class='n'>Saving</th><th>Effort</th></tr>{wins}</table>"
            if wins else "<p>No line on this bill has a provable like-for-like saving.</p>")
    partial = ("<p><strong>Partial result:</strong> part of this bill could not be priced, so these figures do not cover all of it.</p>"
               if rep.run_status != "complete" else "")
    return f"""<!doctype html><meta charset="utf-8"><title>{e(title)}</title>
<style>body{{font:14px system-ui;max-width:760px;margin:32px auto;padding:0 16px;color:#1b1f24}}h1{{font-size:22px}}h2{{font-size:16px;margin-top:28px}}
.big{{font-size:30px;font-weight:700}}table{{border-collapse:collapse;width:100%}}th,td{{text-align:left;padding:6px 8px;border-bottom:1px solid #e3e6ea;vertical-align:top}}
.n{{text-align:right;white-space:nowrap}}li{{margin:4px 0}}@media print{{body{{margin:0 auto}}tr{{break-inside:avoid}}}}</style>
<h1>{e(title)}</h1>
<p>Provable saving at On-Demand prices{e(share)}</p><p class="big">{head}</p>
<p>Billed: {m(rep.coverage.input_total)}</p>{partial}
{''.join(f'<p>{e(label)}: <strong>{m(x)}</strong></p>' for label, x in extra)}
<h2>Largest changes</h2>{wins}
<h2>How to read this</h2><ul>{''.join(f'<li>{e(n)}</li>' for n in rep.notes)}</ul>
<p>Priced as of {e(rep.priced_as_of)}, AWS price list snapshot {e(rep.snapshot_id)}.</p>"""
