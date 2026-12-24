"""Hand-made and console-copied AWS bill tables (csv or xlsx) -> BillLine. Detection is by header signature (adapters/aws/signatures.py).

These exports carry a description, a quantity and an amount per line, and little else: no usage type, no resource id, and often no
service or region column. The layouts seen so far:

  A  Description, [Region], Usage Quantity ("5,322.68 GB" in one cell), Amount in USD
  B  Description, Usage ("744 Hrs"), Quantity (empty), Amount in USD
  C  Service, Description, Quantity, Unit, Cost (USD)
  D  line_item_line_item_description, Blended Cost, Unblended Cost, Usage   (a pivot of a CUR)
  E  Category, Service, Sub Service / Instance, Region, Usage, Rate USD, Amount USD

Rules (D-ASSUME, D-PRICING-TRUTH):
  * The billed amount is never changed. Unblended cost wins over blended where both exist.
  * A description is REWRITTEN only where the same fact is already in it in another spelling, into the console wording the decoders read
    ("Linux/UNIX - t3a.small" -> "On Demand Linux t3a.small Instance Hour"). The original text is kept after it. Spot, reserved and
    discounted-rate lines are never rewritten into On-Demand ones: the pipeline's own purchase-option checks see the original words.
  * A missing service is inferred from the description only for unambiguous tokens; otherwise it stays empty and the line is reported
    as unclassified, never guessed.
  * A missing region is taken, in order, from the line's own region cell or text, then from `region_hint` (supplied by the operator, stamped in the report notes). A region named on some OTHER line is never borrowed: a stray cross-region line would mislabel the whole bill. With none of these the line stays region-less and
    the pipeline reports it as unpriced (A-REGION: no hard-coded fallback).
  * Cost basis is gross before EDP and credits, same as the other flat shapes.
"""
from __future__ import annotations

import csv
import io
import re
from decimal import Decimal, InvalidOperation
from pathlib import Path

from adapters.aws.bill import BillLine, Shape
from adapters.aws.bill_flat import REGION_BY_LOCATION
from core.route.sniff import norm_header

_DESC = ("description", "line_item_line_item_description")
_QTY = ("usage_quantity", "quantity", "usage", "usage_with_units")
_COST = ("unblended_cost", "amount_in_usd", "cost_usd", "amount_usd", "cost")
_TOTAL_ROW = re.compile(r"^\s*(grand\s+)?total\b", re.I)
_NUM_UNIT = re.compile(r"^\s*~?\s*(-?[\d,]*\.?\d+)\s*(.*?)\s*$")
_ITYPE = r"[a-z0-9-]+\.[a-z0-9]+"
_EC2_OS = re.compile(rf"^(?:EC2\s+)?(Linux/UNIX|Linux|Windows|RHEL|SUSE)\s*(?:-\s*)?({_ITYPE})\b(.*)$", re.I)
_VOLUME = re.compile(r"\b(gp2|gp3|io1)\b", re.I)
_REGION_TEXT = sorted((k for k in REGION_BY_LOCATION if " (" in k), key=len, reverse=True)

# Service from description, only for tokens that cannot mean anything else.
_SERVICE_HINTS = (
    # specific managed services first: "per RDS db.m6g.xlarge ... instance hour" must not fall into the generic EC2 "Instance Hour" hint
    (re.compile(r"Cache node|ElastiCache", re.I), "Amazon ElastiCache"),
    (re.compile(r"\bRDS\b|\bAurora\b|\bdb\.[a-z0-9-]+\.[a-z0-9]+", re.I), "Amazon Relational Database Service"),
    (re.compile(r"OpenSearch|Elasticsearch", re.I), "Amazon OpenSearch Service"),
    (re.compile(r"\bDMS\b|Database Migration", re.I), "AWS Database Migration Service"),
    (re.compile(r"Redshift", re.I), "Amazon Redshift"),
    (re.compile(r"Instance Hour|NAT ?Gateway|CPU Credits|^EBS\b|provisioned (storage|IOPS|throughput)|^EC2\b", re.I), "Amazon Elastic Compute Cloud"),
)


class TableError(Exception):
    pass


_SECTION = re.compile(r"^\s*===\s*(.*?)\s*===\s*$")
_SHEET_HEAD = ["service", "description", "quantity", "unit", "cost_usd", "region"]


def _sheet_rows(ws) -> list[dict]:
    it = ws.iter_rows(values_only=True)
    head = [norm_header(h) if h is not None else "" for h in next(it, ())]
    return [{h: ("" if c is None else str(c).strip()) for h, c in zip(head, r) if h}
            for r in it if any(c is not None for c in r)]


def _workbook_cells(wb):
    """A workbook of itemised sheets (EC2 On Demand, EC2 Spot, EBS, RDS, one sheet per other service) -> description / quantity / amount rows.
    The summary sheets repeat the same money at service level, so they are not read as lines; the region is taken from them only when
    the file names exactly one."""
    sheets = {ws.title.strip().lower(): ws for ws in wb.worksheets}
    spend = _sheet_rows(sheets["spend by service"]) if "spend by service" in sheets else []
    regions = {_region_code(r.get("region", "")) or r.get("region", "") for r in spend if r.get("region")}
    region = next(iter(regions)) if len(regions) == 1 else ""
    rows, itemised = [], Decimal(0)

    def add(service, desc, qty, unit, cost):
        nonlocal itemised
        rows.append([service, desc, qty, unit, cost, region])
        itemised += _dec(cost) or Decimal(0)

    for name, ws in sheets.items():
        if name in ("billing summary", "spend by service"):
            continue
        for r in _sheet_rows(ws):
            amount = r.get("amount_usd", "")
            if _dec(amount) is None:
                continue
            if name == "ec2 on demand":
                add("Elastic Compute Cloud", f"Linux/UNIX - {r.get('instance_type', '')}", r.get("hours", ""), "Hrs", amount)
            elif name == "ec2 spot":
                kind = r.get("instance_type", "")
                add("Elastic Compute Cloud", f"Spot - {kind}" if re.fullmatch(_ITYPE, kind, re.I) else kind, r.get("hours", ""), "Hrs", amount)
            elif name == "ebs":
                kind = r.get("storage_type", "")
                q, u = _qty(r.get("usage", ""))
                add("Elastic Compute Cloud", f"EBS - {'Snapshot' if kind.lower().startswith('snap') else kind} Storage", str(q), u, amount)
            elif "component" in r:
                q, u = _qty(r.get("usage", ""))
                add(ws.title.strip(), r["component"], str(q), u, amount)
    stated = sum((_dec(r.get("amount_usd", "")) or Decimal(0) for r in spend), Decimal(0))
    notes = [f"Workbook input: only the itemised sheets are read as lines (they sum to {itemised:,.2f}); the summary sheets are not counted twice."
             + (f" The file's per-service summary totals {stated:,.2f}, so about {stated - itemised:,.2f} is not itemised in this file and is not in this report."
                if stated and stated > itemised else "")]
    return _SHEET_HEAD, rows, notes


def _sectioned_cells(rows: list[list[str]]):
    """A csv made of '=== NAME ===' sections: the lines are in the DETAILED CHARGES section, up to the next marker."""
    start = next((i for i, r in enumerate(rows) if r and (m := _SECTION.match(r[0])) and "detail" in m.group(1).lower()), None)
    if start is None or start + 1 >= len(rows):
        raise TableError("sectioned export with no detailed-charges section")
    body = []
    for r in rows[start + 2:]:
        if r and _SECTION.match(r[0]):
            break
        body.append([c.strip() for c in r])
    head = [norm_header(h) for h in rows[start + 1]]
    return head, [r for r in body if any(r)], ["Sectioned export: only the DETAILED CHARGES section is read as lines; the summary and account sections repeat the same money."]


def _cells(path: Path):
    """(header names normalised, rows as lists of str, notes) from the first sheet or the csv, by content."""
    with open(path, "rb") as fh:
        is_xlsx = fh.read(4) == b"PK\x03\x04"
    if is_xlsx:
        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(Path(path).read_bytes()), read_only=True, data_only=True)   # a stream: no extension needed
        if len(wb.worksheets) > 1 and {"service", "region", "amount_usd"} <= {norm_header(c) for c in
                                                                              next(wb.worksheets[1].iter_rows(max_row=1, values_only=True), ()) if c}:
            return _workbook_cells(wb)
        ws = wb.worksheets[0]
        it = ws.iter_rows(values_only=True)
        head = [norm_header(h) if h is not None else "" for h in next(it)]
        rows = [["" if c is None else str(c).strip() for c in r] for r in it if any(c is not None for c in r)]
        return head, rows, []
    with open(path, newline="", encoding="utf-8-sig") as f:
        allrows = list(csv.reader(f))
    if allrows and allrows[0] and _SECTION.match(allrows[0][0]):
        return _sectioned_cells(allrows)
    head = [norm_header(h) for h in allrows[0]]
    return head, [[c.strip() for c in r] for r in allrows[1:] if any(c.strip() for c in r)], []


_FOREIGN = re.compile(r"(?:^|_)(inr|eur|gbp|jpy|aud|cad|sgd|cny|brl)(?:_|$)", re.I)


def _require_usd(head: list[str], rows: list[list[str]]) -> None:
    """Refuse a table that says it is in another currency: an amount column named for it, or a currency column holding it."""
    codes = {m.group(1).upper() for h in head if re.search(r"cost|amount|total", h) and (m := _FOREIGN.search(h))}
    for i, h in enumerate(head):
        if h in ("currency", "currency_code"):
            codes |= {r[i].upper() for r in rows if i < len(r) and r[i]} - {"USD"}
    codes |= {name for i, h in enumerate(head) if h in _COST for r in rows if i < len(r)
              for sign, name in (("₹", "INR"), ("€", "EUR"), ("£", "GBP")) if sign in r[i]}
    if codes:
        raise TableError(f"unsupported_currency: the bill is in {', '.join(sorted(codes))}; only USD bills can be priced")


def _dec(s: str) -> Decimal | None:
    s = (s or "").replace(",", "").replace("$", "").strip()
    if s in ("", "None", "-"):
        return None
    try:
        return Decimal(s)
    except InvalidOperation:
        return None


def _qty(cell: str) -> tuple[Decimal, str]:
    m = _NUM_UNIT.match(cell or "")
    if not m:
        return Decimal(0), ""
    return (_dec(m.group(1)) or Decimal(0)), m.group(2)


def _region_code(text: str) -> str | None:
    return REGION_BY_LOCATION.get((text or "").strip())


def _region_in_text(text: str) -> str | None:
    for k in _REGION_TEXT:
        if k in text:
            return REGION_BY_LOCATION[k]
    return None


def _rewrite(service: str, desc: str, unit: str) -> str:
    """Console wording for the same fact; see the module docstring for the limits."""
    if re.search(r"\bspot\b|reserved|upfront|savings plan|discount", desc, re.I) and not _EC2_OS.match(desc):
        return desc
    m = _EC2_OS.match(desc)
    if m and (service == "" or re.search(r"elastic compute|ec2", service, re.I) or desc.upper().startswith("EC2")):
        if re.search(r"\bhrs?\b|hour", unit or "hrs", re.I):
            os_name = {"linux/unix": "Linux"}.get(m.group(1).lower(), m.group(1))
            return f"On Demand {os_name} {m.group(2).lower()} Instance Hour ({desc})"
    vm = _VOLUME.search(desc)
    if vm and re.search(r"GB-?\s*Mo", unit or "", re.I) and not re.search(r"rds|relational|aurora|backup|snapshot|multi-?az", f"{service} {desc}", re.I) \
            and (re.search(r"elastic compute|ec2|ebs", service, re.I) or desc.upper().startswith("EBS")) \
            and re.search(r"storage", desc, re.I):
        return f"EBS General Purpose ({vm.group(1).lower()}) provisioned storage ({desc})"
    return desc


def _infer_service(desc: str) -> str:
    for rx, name in _SERVICE_HINTS:
        if rx.search(desc):
            return name
    return ""


def parse(path: Path, region_hint: str | None = None) -> list[BillLine]:
    return parse_with_notes(path, region_hint)[0]


def parse_with_notes(path: Path, region_hint: str | None = None) -> tuple[list[BillLine], list[str]]:
    head, rows, read_notes = _cells(path)
    _require_usd(head, rows)
    col = {h: i for i, h in enumerate(head) if h}

    def pick(names):
        return next((col[n] for n in names if n in col), None)

    i_desc, i_cost = pick(_DESC), pick(_COST)
    i_svc, i_reg, i_unit = col.get("service"), col.get("region"), col.get("unit")
    i_sub, i_cat = col.get("sub_service_instance"), col.get("category")
    qty_cols = [col[n] for n in _QTY if n in col]
    if i_cost is None or (i_desc is None and i_sub is None):
        raise TableError("no description and amount columns")

    def cell(r, i):
        return r[i] if i is not None and i < len(r) else ""

    out, used_hint, dropped = [], 0, 0
    for n, r in enumerate(rows, start=1):
        cost = _dec(cell(r, i_cost))
        if cost is None:
            continue
        if i_sub is not None:                                         # layout E: build one description from the parts
            cat, svc_cell, sub = cell(r, i_cat), cell(r, i_svc), cell(r, i_sub)
            if cat.lower() == "summary":
                dropped += 1
                continue
            desc, service = f"{svc_cell} {sub}".strip(), ""
            if cat.lower() == "ec2" and svc_cell.lower().startswith("on demand") and re.fullmatch(_ITYPE, sub, re.I):
                os_name = svc_cell[len("on demand"):].strip() or "Linux"
                desc = f"On Demand {os_name} {sub.lower()} Instance Hour ({svc_cell} {sub})"
            elif cat.lower() == "ec2" and svc_cell.lower() == "windows" and re.fullmatch(_ITYPE, sub, re.I):
                desc = f"On Demand Windows {sub.lower()} Instance Hour ({svc_cell} {sub})"
            elif cat.lower() == "storage" and svc_cell.upper() == "EBS" and sub.lower() in ("gp2", "gp3", "io1"):
                desc = f"EBS General Purpose ({sub.lower()}) provisioned storage ({svc_cell} {sub})"
            elif cat.lower() == "ec2":
                desc = f"EC2 {svc_cell} {sub}".strip()
            elif cat.lower() == "database":
                desc = f"{svc_cell} {sub}".strip()
            service = _infer_service(desc) or ""
        else:
            desc = cell(r, i_desc)
            if _TOTAL_ROW.match(desc) or _TOTAL_ROW.match(cell(r, i_svc)):
                dropped += 1
                continue
            service = cell(r, i_svc)
        q, unit = Decimal(0), cell(r, i_unit)
        for qc in qty_cols:
            if cell(r, qc):
                q, u = _qty(cell(r, qc))
                unit = unit or u
                break
        if i_sub is None:
            desc = _rewrite(service, desc, unit)
            service = service or _infer_service(desc)
        reg_raw = cell(r, i_reg)
        reg = _region_code(reg_raw) or _region_in_text(f"{reg_raw} {desc}")
        if reg is None and region_hint:
            reg, used_hint = region_hint, used_hint + 1
        out.append(BillLine(f"T{n:03d}", Shape.FLAT_6COL, service, None, "", "Usage", reg or reg_raw, "", q, unit, cost, None, desc))
    notes = list(read_notes)
    if used_hint:
        notes.append(f"Region: {used_hint} line(s) carry no region and the file names none; the operator-supplied region {region_hint} was used (A-REGION).")
    if dropped:
        notes.append(f"{dropped} summary or total row(s) were dropped so they are not counted twice.")
    return out, notes
