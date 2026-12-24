"""AWS console "Bills" PDF -> BillLine, with reconciliation to the PDF's own stated total.

Ported deliberately from cur-web `scripts/ingest.py::_load_pdf` : text-line parsing (these PDFs are
border-less, table detection fails), service and region sub-headers tracked and attached to each item, and the summary/detail line pairs the layout prints twice are collapsed.

A Savings Plan "... covered by ... (USD x)" line marks the usage line above it as committed: that line (or the covered share of it)
gets line_type SavingsPlanCoveredUsage, exactly as a CUR would say it, so no saving on it is ever counted as provable.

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
_COVER = re.compile(r"^(.*?covered by .*?)\s+([\d,]+(?:\.\d+)?)\s+[A-Za-z][A-Za-z0-9\-/]*\s+\(USD\s+([\d,]+(?:\.\d+)?)\)\s*$", re.I)
_COVERED_INSTANCE = re.compile(r"^(\S+\.\S+)\s+(\S+)\s+instance usage covered by", re.I)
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


def _covered_item(items, covered, text, where, amount) -> int:
    """Index of the usage line a "covered by" line negates: the nearest one above it, in the same service and region, for the same
    instance type and operating system, with that much uncovered money left. None found = stop: skipping it would price committed
    usage as On-Demand."""
    m = _COVERED_INSTANCE.match(text)
    want = f"on demand {m.group(2)} {m.group(1)} ".lower() if m else ""
    for i in range(len(items) - 1, -1, -1):
        svc, reg, desc, _, amt, _ = items[i]
        if (svc, reg) == where and want in desc.lower() and amt - covered.get(i, (0, Decimal(0)))[1] >= amount - Decimal("0.01"):
            return i
    raise PdfError(f"a covered-usage line has no matching usage line ({text!r}, USD {amount}); stop")


def parse(path: Path) -> tuple[list[BillLine], Decimal | None]:
    """-> (lines, stated total). The adjustment line, if any, is appended."""
    service = region = ""
    items: list[tuple[str, str, str, Decimal, Decimal]] = []
    stated = Decimal(0)
    grand = None
    covered: dict[int, tuple[Decimal, Decimal]] = {}             # item index -> (quantity, amount) a commitment covers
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
            c = _COVER.match(ln)
            if c:
                if _num(c.group(3)) > 0:
                    i = _covered_item(items, covered, c.group(1), (service, region), _num(c.group(3)))
                    q, a = covered.get(i, (Decimal(0), Decimal(0)))
                    covered[i] = (q + _num(c.group(2)), a + _num(c.group(3)))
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
        out.append((i, cur))
        i += 1
    split = []
    for idx, (svc, reg, desc, qty, amt, unit) in out:
        cq, ca = covered.get(idx, (Decimal(0), Decimal(0)))
        if ca <= 0:
            split.append((svc, reg, desc, qty, amt, unit, "Usage"))
            continue
        whole = amt - ca <= Decimal("0.01")
        split.append((svc, reg, desc, qty if whole else cq, amt if whole else ca, unit, "SavingsPlanCoveredUsage"))
        if not whole:
            split.append((svc, reg, desc, qty - cq, amt - ca, unit, "Usage"))
    lines_out = [BillLine(f"P{n:03d}", Shape.CONSOLE_PDF, svc, None, "", kind, reg, "", qty, unit, amt, None, desc)
                 for n, (svc, reg, desc, qty, amt, unit, kind) in enumerate(split, start=1)]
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
