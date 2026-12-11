"""Flat 6-column bill (the PDF loader's output shape) -> BillLine. Detection is by header signature.

Header: Service, Region, Custom Usage Type, Description, Usage Quantity, Cost ($)  (column order varies; matched by name).
Cost basis of this shape is gross before EDP and credits (AGENTS.md 14.8): recorded, never overwritten.
"""
from __future__ import annotations

import csv
from decimal import Decimal
from pathlib import Path

from adapters.aws.bill import BillLine, Shape

FLAT_HEADER = {"service", "region", "custom usage type", "usage quantity", "cost ($)"}
# Locations of the regions the catalog snapshot loads. Unknown location -> the row is not priced (A-REGION: no guess).
REGION_BY_LOCATION = {"US East (N. Virginia)": "us-east-1", "Asia Pacific (Singapore)": "ap-southeast-1",
                      "Asia Pacific (Mumbai)": "ap-south-1",
                      "us-east-1": "us-east-1", "ap-southeast-1": "ap-southeast-1"}


def sniff(path: Path) -> bool:
    with open(path, newline="", encoding="utf-8-sig") as f:
        head = next(csv.reader(f), [])
    return FLAT_HEADER <= {h.strip().lower() for h in head}


def parse(path: Path) -> list[BillLine]:
    rows = []
    with open(path, newline="", encoding="utf-8-sig") as f:
        for i, r in enumerate(csv.DictReader(f), start=1):
            r = {k.strip().lower(): (v or "").strip() for k, v in r.items()}
            ut = r["custom usage type"]
            rows.append(BillLine(
                f"F{i:02d}", Shape.FLAT_6COL, r["service"], None, ut, "Usage" if ut else "", r["region"], "",
                Decimal(r["usage quantity"] or "0"), r.get("unit", ""), Decimal(r["cost ($)"] or "0"), None,
                r.get("description", "")))
    return rows
