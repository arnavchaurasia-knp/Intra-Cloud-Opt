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
# The provider's own Location names (as printed on the Price List and on console bills) -> region code. A location is a name
# of a place, not a prefix, so there is no ambiguity in this table; a location not listed stays unknown (A-REGION).
REGION_BY_LOCATION = {
    "US East (N. Virginia)": "us-east-1", "US East (Ohio)": "us-east-2", "US West (N. California)": "us-west-1",
    "US West (Oregon)": "us-west-2", "Canada (Central)": "ca-central-1", "South America (Sao Paulo)": "sa-east-1",
    "Europe (Ireland)": "eu-west-1", "Europe (London)": "eu-west-2", "Europe (Paris)": "eu-west-3",
    "Europe (Frankfurt)": "eu-central-1", "Europe (Zurich)": "eu-central-2", "Europe (Stockholm)": "eu-north-1",
    "Europe (Milan)": "eu-south-1", "Europe (Spain)": "eu-south-2",
    "Asia Pacific (Mumbai)": "ap-south-1", "Asia Pacific (Hyderabad)": "ap-south-2",
    "Asia Pacific (Singapore)": "ap-southeast-1", "Asia Pacific (Sydney)": "ap-southeast-2",
    "Asia Pacific (Jakarta)": "ap-southeast-3", "Asia Pacific (Melbourne)": "ap-southeast-4",
    "Asia Pacific (Tokyo)": "ap-northeast-1", "Asia Pacific (Seoul)": "ap-northeast-2", "Asia Pacific (Osaka)": "ap-northeast-3",
    "Asia Pacific (Hong Kong)": "ap-east-1", "Middle East (Bahrain)": "me-south-1", "Middle East (UAE)": "me-central-1",
    "Africa (Cape Town)": "af-south-1", "Israel (Tel Aviv)": "il-central-1",
    "us-east-1": "us-east-1", "ap-southeast-1": "ap-southeast-1"}
REGION_BY_LOCATION.update({code: code for code in list(REGION_BY_LOCATION.values())})     # a region code as the location cell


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
