"""Batch runner: every bill under a folder -> router -> pipeline -> ONE multi-sheet .xlsx. No LLM anywhere.

    .venv/bin/python scripts/run_bills_to_xlsx.py BILLS_DIR OUT.xlsx [--db SNAP.duckdb] [--managed-db SNAP.duckdb]
                                                                      [--assertions FILE] [--parameters FILE]

Per-bill outputs in several formats, as in cur-web (export_report.py xlsx/csv/json, render_report.py md/html):
OUT_DIR/<bill>/report.{html,md,csv,json,xlsx}, written from the same Report object (default OUT_DIR = OUT.xlsx minus suffix + "_reports").

Combined workbook sheets: Summary (one row per file), Skipped (files the router stopped, with its reason), then one sheet per run bill
(every report row), plus Assumptions and Notes. Every number is read from the Report object the pipeline returns;
nothing is recomputed or typed by hand. Identical files (same SHA-256) are run once. Customer data: write OUT.xlsx
outside the repo.
"""
from __future__ import annotations

import argparse
import hashlib
import re
import sys
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from openpyxl import Workbook                                   # noqa: E402
from openpyxl.styles import Font, PatternFill, Alignment         # noqa: E402
from openpyxl.utils import get_column_letter                     # noqa: E402

from adapters.aws import pipeline                                # noqa: E402
from adapters.aws.catalog import managed as mcatalog             # noqa: E402
from adapters.registry import ROUTES, SIGNATURES                 # noqa: E402
from core.anchors import load_anchors                            # noqa: E402
from core.paths import safe_path                                 # noqa: E402
from core.assertions import store as assertion_store             # noqa: E402
from core.assume import parameters as parameter_store            # noqa: E402
from core.route.gate import route                                # noqa: E402
from core.schema.route_record import GateOutcome                 # noqa: E402

SNAP = ROOT / "data" / "snapshots"
HEAD = PatternFill("solid", fgColor="1F3864")
HFONT = Font(bold=True, color="FFFFFF")


def num(m):
    return None if m is None else float(m.amount)


def pct(x):
    return None if x is None else float(x)


def sheet_name(base: str, used: set) -> str:
    s = re.sub(r"[\[\]\*\?/\\:]", "_", base)[:28] or "bill"
    n, i = s, 2
    while n.lower() in used:
        n = f"{s[:25]}_{i}"
        i += 1
    used.add(n.lower())
    return n


def table(ws, header, rows, widths=None):
    ws.append(header)
    for c in ws[1]:
        c.fill, c.font, c.alignment = HEAD, HFONT, Alignment(wrap_text=True, vertical="top")
    for r in rows:
        ws.append(r)
    ws.freeze_panes = "A2"
    for i, h in enumerate(header, 1):
        w = (widths or {}).get(h) or min(60, max(12, len(str(h)) + 2))
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.auto_filter.ref = ws.dimensions


ROW_HEAD = ["Row", "Item", "Status", "Bucket", "Current cost", "Recommended", "Saving (headline low)", "Saving (headline high)",
            "Confirmed saving", "If-you-confirm saving", "Upper bound?", "Confirm key", "New cost (headline low)",
            "Confidence", "Effort", "Reason / passthrough", "Gated note", "Options", "Caveats", "Assumptions", "Provenance"]


def row_values(r):
    return [r.row_id, r.label, r.status, r.bucket.value, num(r.amount), r.recommended,
            num(r.saving_low) if r.status == "optimized" else None, num(r.saving_high) if r.status == "optimized" else None,
            num(r.confirmed_saving), num(r.potential_saving), "yes" if r.upper_bound else "", r.confirm_key,
            (float(r.amount.amount - r.saving_low.amount) if r.status == "optimized" and r.saving_low is not None else None),
            r.confidence, r.effort, r.reason, r.gated_note, "\n".join(map(str, r.alternatives)), "\n".join(map(str, r.caveats)),
            ", ".join(map(str, r.assumptions)), r.provenance]


def _json_default(o):
    import dataclasses, enum
    if hasattr(o, "amount") and hasattr(o, "currency"):
        return {"amount": str(o.amount), "currency": o.currency}
    if isinstance(o, Decimal):
        return str(o)
    if isinstance(o, enum.Enum):
        return o.value
    if dataclasses.is_dataclass(o):
        return dataclasses.asdict(o)
    return str(o)


def write_formats(rep, folder: Path, title: str, fmts: set) -> None:
    """The same Report in html, md, csv, json and xlsx. Nothing is recomputed."""
    import csv, json
    from core.report import report as rpt
    folder.mkdir(parents=True, exist_ok=True)
    if "html" in fmts:
        (folder / "report.html").write_text(rpt.render_html(rep, title), encoding="utf-8")
    if "md" in fmts:
        (folder / "report.md").write_text(rpt.render_text(rep), encoding="utf-8")
    if "csv" in fmts:
        with open(folder / "report.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f); w.writerow(ROW_HEAD); w.writerows(row_values(r) for r in rep.rows)
    if "json" in fmts:
        (folder / "report.json").write_text(json.dumps(rep, default=_json_default, indent=2), encoding="utf-8")
    if "xlsx" in fmts:
        wb = Workbook(); w = wb.active; w.title = "Rows"
        table(w, ROW_HEAD, [row_values(r) for r in rep.rows], {"Item": 48, "Provenance": 60})
        t = wb.create_sheet("Totals")
        for k, v in [("Bill total", num(rep.coverage.input_total)), ("Headline low", num(rep.headline_low)),
                     ("Headline high", num(rep.headline_high)), ("Customer-confirmed", num(rep.confirmed)),
                     ("If you confirm", num(rep.potential)), ("Run status", rep.run_status),
                     ("Snapshot", rep.snapshot_id), ("Priced as of", rep.priced_as_of)]:
            t.append([k, v])
        t.column_dimensions["A"].width = 24
        wb.save(folder / "report.xlsx")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("bills_dir"); ap.add_argument("out")
    ap.add_argument("--db", default=str(next(iter(sorted(SNAP.glob("aws-2*.duckdb"))), "")))
    ap.add_argument("--managed-db", default=str(next(iter(sorted(SNAP.glob("aws-managed-*.duckdb"))), "")) or None)
    ap.add_argument("--assertions"); ap.add_argument("--parameters")
    ap.add_argument("--region-hints", help='JSON {"path substring": "region-code"} for bills whose file names no region (stamped in the report notes)')
    ap.add_argument("--out-dir", help="folder for the per-bill html/md/csv/json/xlsx files")
    ap.add_argument("--formats", default="html,md,csv,json,xlsx")
    a = ap.parse_args(argv)
    a.bills_dir, a.out, a.out_dir = safe_path(a.bills_dir), safe_path(a.out), safe_path(a.out_dir)
    a.db, a.managed_db, a.region_hints = safe_path(a.db), safe_path(a.managed_db), safe_path(a.region_hints)
    a.assertions, a.parameters = safe_path(a.assertions), safe_path(a.parameters)

    cat = mcatalog.load_combined(Path(a.db), Path(a.managed_db) if a.managed_db else None)
    anchors = load_anchors(pipeline.ANCHORS)
    asserts = assertion_store.load(Path(a.assertions) if a.assertions else None)
    params = parameter_store.load(Path(a.parameters) if a.parameters else None)

    import json as _json
    hints = _json.loads(Path(a.region_hints).read_text()) if a.region_hints else {}
    root = Path(a.bills_dir)
    files = sorted(p for p in root.rglob("*") if p.is_file() and not p.name.startswith("."))
    seen: dict[str, str] = {}
    summary, skipped, bills, assum = [], [], [], []
    for p in files:
        rel = str(p.relative_to(root))
        h = hashlib.sha256(p.read_bytes()).hexdigest()
        if h in seen:
            skipped.append([rel, "duplicate", f"identical bytes to {seen[h]}", "", ""])
            continue
        seen[h] = rel
        try:
            rec = route(p, SIGNATURES, ROUTES)
        except Exception as e:
            skipped.append([rel, "router_error", f"{type(e).__name__}: {e}", "", ""])
            continue
        s = rec.sniff
        route_txt = f"{s.source_cloud}/{s.shape}/{s.input_format.value}"
        if rec.gate.outcome is not GateOutcome.PROCEED:
            skipped.append([rel, rec.gate.outcome.value, rec.gate.reason, route_txt, ", ".join(s.evidence)])
            continue
        try:
            hint = next((v for k, v in hints.items() if k in rel), None)
            rep = pipeline.run(p, cat, anchors, assertions=asserts, parameters=params, region_hint=hint)
        except pipeline.InputError as e:
            skipped.append([rel, "stopped", str(e), route_txt, ""])
            continue
        except Exception as e:
            skipped.append([rel, "crashed", f"{type(e).__name__}: {e}", route_txt, ""])
            continue
        bills.append((rel, route_txt, rep))

    out_dir = Path(a.out_dir) if a.out_dir else Path(a.out).with_suffix("").parent / (Path(a.out).stem + "_reports")
    fmts = {f.strip() for f in a.formats.split(",") if f.strip()}
    used_dirs: set = set()
    for rel, route_txt, rep in bills:
        write_formats(rep, out_dir / sheet_name(Path(rel).stem, used_dirs), Path(rel).stem, fmts)

    wb = Workbook()
    ws = wb.active; ws.title = "Summary"
    used = {"summary", "skipped", "assumptions", "notes"}
    sheets = []
    for rel, route_txt, rep in bills:
        sn = sheet_name(Path(rel).stem, used)
        sheets.append(sn)
        rows = rep.rows
        n_opt = sum(r.status == "optimized" for r in rows)
        n_ok = sum(r.status == "already_optimal" for r in rows)
        n_pt = sum(r.status == "passthrough" for r in rows)
        n_gt = sum(r.status == "gated" for r in rows)
        total = rep.coverage.input_total.amount
        lo, hi = rep.headline_low.amount, rep.headline_high.amount
        after = total - lo
        gross = sum((r.amount.amount for r in rows if r.amount.amount > 0), Decimal(0))
        summary.append([rel, sn, route_txt, rep.run_status, rep.coverage.input_total.currency, float(total), float(gross),
                        float(lo), float(hi), pct(rep.headline_share), float(after),
                        num(rep.confirmed), num(rep.potential), num(rep.confirmed_upper), num(rep.potential_upper),
                        pct(rep.unpriced_share), pct(rep.coverage.classified_share), pct(rep.coverage.actionable_share),
                        len(rows), n_opt, n_ok, n_pt, n_gt, rep.snapshot_id, rep.priced_as_of])
        w = wb.create_sheet(sn)
        table(w, ROW_HEAD, [row_values(r) for r in rows],
              {"Item": 48, "Recommended": 30, "Provenance": 60, "Options": 50, "Caveats": 50, "Reason / passthrough": 36})
        for u in rep.assumptions_used:
            x = u.assumption
            assum.append([rel, x.id, x.missing_fact, str(x.default), x.bias.value, u.rows, float(u.amount)])

    table(ws, ["File", "Sheet", "Route", "Run status", "Currency", "Bill total (net)", "Gross charges (positive rows)", "Headline saving (low)", "Headline saving (high)",
               "Headline % of bill", "Bill after headline", "Customer-confirmed", "If you confirm", "Confirmed (upper bound)",
               "If-you-confirm (upper bound)", "Unpriced share", "Classified share", "Actionable share", "Rows", "Optimized",
               "Already optimal", "Passthrough", "Gated", "Catalog snapshot", "Priced as of"], summary,
          {"File": 50})
    for r in range(2, ws.max_row + 1):
        for c in ("J", "P", "Q", "R"):
            ws[f"{c}{r}"].number_format = "0.0%"
        for c in ("F", "G", "H", "I", "K", "L", "M", "N", "O"):
            ws[f"{c}{r}"].number_format = "#,##0.00"
    if summary:
        t = ws.max_row + 2
        ws[f"A{t}"] = "TOTAL (bills in the same currency only; headline, confirmed and if-you-confirm are different levels of proof, never added)"
        ws[f"A{t}"].font = Font(bold=True)
        for c in ("F", "G", "H", "I"):
            ws[f"{c}{t}"] = f"=SUM({c}2:{c}{t-2})"
        ws[f"J{t}"] = f"=IF(G{t}=0,\"\",H{t}/G{t})"; ws[f"J{t}"].number_format = "0.0%"
        for c in ("F", "G", "H", "I"):
            ws[f"{c}{t}"].number_format = "#,##0.00"

    table(wb.create_sheet("Skipped"), ["File", "Outcome", "Reason", "Route", "Router evidence"], skipped, {"File": 50, "Reason": 70})
    table(wb.create_sheet("Assumptions"), ["File", "Id", "Missing fact", "Default", "Bias", "Rows", "Billed amount"], assum, {"File": 50})
    notes = wb.create_sheet("Notes")
    notes.column_dimensions["A"].width = 140
    lines = [f"Generated by scripts/run_bills_to_xlsx.py (no LLM). Catalog snapshot: {cat.snapshot_id}.",
             f"Files seen: {len(files)}; run: {len(bills)}; skipped/stopped/duplicate: {len(skipped)}.",
             "No savings floor or significance verdict is applied; every change is reported."]
    for rel, route_txt, rep in bills[:1]:
        lines += [f"* {n}" for n in rep.notes]
    for ln in lines:
        notes.append([ln])
    wb.save(a.out)
    print(f"wrote {a.out}: {len(bills)} bills, {len(skipped)} skipped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
