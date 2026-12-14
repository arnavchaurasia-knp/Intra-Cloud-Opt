"""AWS console "Bills" PDF -> BillLine, with reconciliation to the PDF's own stated total.

Ported deliberately from cur-web `scripts/ingest.py::_load_pdf` : text-line parsing (these PDFs are
border-less, table detection fails), service and region sub-headers tracked and attached to each item, Savings Plan
"covered by" lines skipped, and the summary/detail line pairs the layout prints twice are collapsed.

Differences, on purpose: no job directory or DuckDB; the amount is never overwritten. When the lines do not sum to the
bill's stated total, the gap becomes ONE labelled adjustment line (never spread over resources), and the run stops when
the gap is too large to trust (constants below; thresholds are an open decision, AGENTS.md 14.9 item 8).
PDF amounts are gross: before enterprise discount and credits (cost_basis_of_input = gross_pre_edp).
"""
from __future__ import annotations

import re
from decimal import Decimal
from pathlib import Path

from adapters.aws.bill import BillLine, Shape

_ITEM = re.compile(r"^(.*?)\s+([\d,]+(?:\.\d+)?)\s+([A-Za-z][A-Za-z0-9\-/]*)\s+USD\s+([\d,]+(?:\.\d+)?)\s*$")
_HDR = re.compile(r"^(.+?)\s+USD\s+[\d,]+(?:\.\d+)?\s*$")
_REGION = re.compile(r"^(asia pacific|us east|us west|eu |europe|canada|south america|middle east|africa|global|israel|"
                     r"sa[- ]east|ap[- ]|us[- ])", re.I)
_PRETAX = re.compile(r"total\s+pre-?tax\s+USD\s+([\d,]+\.\d{2})", re.I)
_GRAND = re.compile(r"Grand total:\s*USD\s*([\d,]+\.\d{2})")
_QTY_PAREN = re.compile(r"\(\d[\d,]*\s+[A-Za-z]")

# Open decision (14.9 item 8): the bars below are proposed defaults, not yet confirmed.
WARN_GAP = Decimal("0.02")            # above this, the adjustment line is flagged in the report
STOP_OVER = Decimal("0.50")           # lines exceed the stated total by more than this: stop
STOP_UNDER = Decimal("0.05")          # lines fall short by more than this: something is missing, stop


class PdfError(Exception):
    pass


def _pages(path: Path):
    import pdfplumber
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages:
            yield (page.extract_text() or "").split("\n")


def classify_document(path: Path) -> str:
    """'console' | 'gst_invoice' | 'other', from the first page only."""
    first = "\n".join(next(_pages(path), []))
    if re.search(r"AWS (estimated )?bill summary", first) or "Charges by service" in first:
        return "console"
    if "GST Invoice" in first:
        return "gst_invoice"
    return "other"


def sniff(path: Path) -> bool:
    return path.suffix.lower() == ".pdf" and classify_document(path) == "console"


def _num(s: str) -> Decimal:
    return Decimal(s.replace(",", ""))


def parse(path: Path) -> tuple[list[BillLine], Decimal | None]:
    """-> (lines, stated total). The adjustment line, if any, is appended."""
    service = region = ""
    items: list[tuple[str, str, str, Decimal, Decimal]] = []
    stated = Decimal(0)
    grand = None
    for lines in _pages(path):
        for raw in lines:
            ln = raw.strip()
            if not ln:
                continue
            g = _GRAND.search(ln)
            if g:
                grand = _num(g.group(1))
            t = _PRETAX.search(ln)
            if t:
                stated += _num(t.group(1))
                continue
            m = _ITEM.match(ln)
            if m:
                desc, qty, unit, amt = m.groups()
                if "covered by" in desc.lower() or desc.rstrip().endswith("("):
                    continue
                items.append((service, region, desc.strip(), _num(qty), _num(amt), unit))
                continue
            h = _HDR.match(ln)
            if h:
                name = h.group(1).strip()
                if _REGION.match(name):
                    region = name
                elif len(name) > 3 and "total" not in name.lower() and not _QTY_PAREN.search(name) \
                        and re.match(r"^(amazon|aws)\s", name, re.I):
                    service = name
    out, i = [], 0
    while i < len(items):                       # collapse "summary line then rate line" pairs (same charge printed twice)
        cur = items[i]
        if i + 1 < len(items):
            nxt = items[i + 1]
            if cur[:2] == nxt[:2] and cur[4] == nxt[4] and cur[4] > 0 and " per " not in cur[2].lower() \
                    and " per " in nxt[2].lower():
                i += 1
                continue
        out.append(cur)
        i += 1
    lines_out = [BillLine(f"P{n:03d}", Shape.CONSOLE_PDF, svc, None, "", "Usage", reg, "", qty, unit, amt, None, desc)
                 for n, (svc, reg, desc, qty, amt, unit) in enumerate(out, start=1)]
    total_stated = stated if stated > 0 else grand
    if total_stated is None:
        raise PdfError("PDF states no total; cannot reconcile, stop")
    gross = sum((l.cost for l in lines_out), Decimal(0))
    gap = total_stated - gross
    if gross > 0 and (gross - total_stated) / total_stated > STOP_OVER:
        raise PdfError(f"lines sum to {gross} but the bill states {total_stated} (+{(gross - total_stated) / total_stated:.0%}); stop")
    if total_stated > 0 and gap / total_stated > STOP_UNDER:
        raise PdfError(f"lines sum to {gross}, {gap / total_stated:.0%} short of the stated {total_stated}; parsed lines are missing, stop")
    if gap != 0:
        pct = abs(gap) / total_stated if total_stated else Decimal(0)
        flag = " (above 2%: flagged)" if pct > WARN_GAP else ""
        lines_out.append(BillLine("P-ADJ", Shape.CONSOLE_PDF, "", None, "", "Discount" if gap < 0 else "Fee", "", "", Decimal(0),
                                  "", gap, None,
                                  f"reconcile line items (gross {gross}) to the bill's stated total {total_stated}: {gap:+}{flag}"))
    return lines_out, total_stated
