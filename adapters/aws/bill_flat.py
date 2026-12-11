"""Flat 6-column bill (the PDF loader's output shape) -> BillLine. Detection is by header signature.

Header: Service, Region, Custom Usage Type, Description, Usage Quantity, Cost ($)  (column order varies; matched by name).
Cost basis of this shape is gross before EDP and credits (AGENTS.md 14.8): recorded, never overwritten.
"""
from __future__ import annotations

import csv
import re
from decimal import Decimal
from pathlib import Path

from adapters.aws.bill import BillLine, Shape

# Locations of the regions the catalog snapshot loads. Unknown location -> the row is not priced (A-REGION: no guess).
REGION_BY_LOCATION = {"US East (N. Virginia)": "us-east-1", "Asia Pacific (Singapore)": "ap-southeast-1",
                      "Asia Pacific (Mumbai)": "ap-south-1",
                      "us-east-1": "us-east-1", "ap-southeast-1": "ap-southeast-1"}


def _rows(path: Path):
    """Dict rows from a flat file, by content (csv or xlsx), never by extension."""
    with open(path, "rb") as fh:
        if fh.read(4) == b"PK\x03\x04":
            import openpyxl
            fh.seek(0)
            ws = openpyxl.load_workbook(fh, read_only=True, data_only=True).worksheets[0]
            it = ws.iter_rows(values_only=True)
            head = [str(h).strip().lower() if h is not None else "" for h in next(it)]
            for row in it:
                if any(c is not None for c in row):
                    yield {h: ("" if c is None else str(c)) for h, c in zip(head, row)}
            return
    with open(path, newline="", encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            yield {k.strip().lower(): (v or "") for k, v in r.items()}


_TOTAL_ROW = re.compile(r"^\s*(grand\s+)?total\b", re.I)


def parse(path: Path) -> list[BillLine]:
    """Rows of the flat file. Subtotal rows some exports append ("Total ($)" with no usage type) are NOT usage: counting
    them would double the bill, so they are dropped here (the pipeline notes how many)."""
    rows = []
    for i, r in enumerate(_rows(path), start=1):
        r = {k: v.strip() for k, v in r.items()}
        ut = r["custom usage type"]
        if not ut and _TOTAL_ROW.match(r["service"]):
            continue
        rows.append(BillLine(
            f"F{i:02d}", Shape.FLAT_6COL, r["service"], None, ut, "Usage" if ut else "", r["region"], "",
            Decimal(r["usage quantity"] or "0"), r.get("unit", ""), Decimal(r["cost ($)"] or "0"), None,
            r.get("description", "")))
    return rows
