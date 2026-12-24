"""One normalised bill line for every AWS input shape, plus shape detection (the input guard for AWS bills)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import Enum
from pathlib import Path


class Shape(str, Enum):
    FLAT_6COL = "flat_6col"
    CONSOLE_PDF = "console_pdf"
    CUR = "cur"            # CUR 2.0 and legacy CUR share one reader (header names are normalised)
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class BillLine:
    row_id: str
    shape: Shape
    service: str                       # product name (flat) or product code (CUR)
    product_code: str | None
    usage_type: str
    line_type: str                     # CUR lineItem type; "Usage" for flat lines with a usage type, else ""
    region_raw: str                    # location name, region code or ""
    resource_id: str
    quantity: Decimal
    unit: str
    cost: Decimal
    public_od: Decimal | None          # the bill's own public On-Demand cost, when it carries one
    description: str
    start: datetime | None = None
    end: datetime | None = None
    billing_entity: str = ""
    usage_account: str = ""
    payer_account: str = ""
