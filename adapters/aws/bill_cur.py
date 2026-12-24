"""CUR 2.0 and legacy CUR reader. Header names are normalised to one snake_case form, so "lineItem/UsageType"
(legacy) and "line_item_usage_type" (2.0) are the same column. Money is parsed as Decimal, never float."""
from __future__ import annotations

import csv
import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from adapters.aws.bill import BillLine, Shape

_REQUIRED = {"line_item_usage_type", "line_item_unblended_cost", "line_item_product_code"}


def norm_header(h: str) -> str:
    h = h.strip().replace("/", "_")
    h = re.sub(r"(?<=[a-z0-9])([A-Z])", r"_\1", h)
    return re.sub(r"[^a-z0-9]+", "_", h.lower()).strip("_")


def _is_xlsx(path: Path) -> bool:
    with open(path, "rb") as fh:
        return fh.read(4) == b"PK\x03\x04"


def _rows(path: Path):
    """Dict rows (raw header -> text) from a csv or an xlsx, by content. Spreadsheet cells become text so one reader serves both."""
    if _is_xlsx(path):
        import openpyxl
        ws = openpyxl.load_workbook(path, read_only=True, data_only=True).worksheets[0]
        it = ws.iter_rows(values_only=True)
        head = [str(h) if h is not None else "" for h in next(it)]
        for row in it:
            if any(c is not None for c in row):
                yield {h: ("" if c is None else str(c)) for h, c in zip(head, row)}
        return
    with open(path, newline="", encoding="utf-8-sig") as f:
        yield from csv.DictReader(f)


def _headers(path: Path) -> set[str]:
    return {norm_header(h) for h in next(_rows(path), {}).keys()}


def sniff(path: Path) -> bool:
    return _REQUIRED <= _headers(path)


def _dec(s: str | None) -> Decimal | None:
    try:
        return Decimal(s) if s not in (None, "") else None
    except InvalidOperation:
        return None


def _ts(s: str | None) -> datetime | None:
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")) if s else None
    except ValueError:
        return None


class CurrencyError(ValueError):
    """The bill is not in USD: the price lists are USD and no exchange rate is assumed."""


def parse(path: Path) -> list[BillLine]:
    out = []
    for i, raw in enumerate(_rows(path), start=1):
        r = {norm_header(k): (v or "").strip() for k, v in raw.items()}
        code = r.get("line_item_currency_code", "").upper()
        if code and code != "USD":
            raise CurrencyError(f"unsupported_currency: the bill is in {code}; only USD bills can be priced")
        region = r.get("product_region_code") or r.get("product_region") or ""
        out.append(BillLine(
            row_id=r.get("identity_line_item_id") or f"C{i:03d}", shape=Shape.CUR,
            service=r.get("line_item_product_code") or r.get("product_product_name", ""), product_code=r.get("line_item_product_code") or None,
            usage_type=r.get("line_item_usage_type", ""), line_type=r.get("line_item_line_item_type", ""),
            region_raw=region, resource_id=r.get("line_item_resource_id", ""),
            quantity=_dec(r.get("line_item_usage_amount")) or Decimal(0), unit=r.get("pricing_unit", ""),
            cost=_dec(r.get("line_item_unblended_cost")) or Decimal(0),
            public_od=_dec(r.get("pricing_public_on_demand_cost")),
            description=r.get("line_item_line_item_description", ""),
            start=_ts(r.get("line_item_usage_start_date")), end=_ts(r.get("line_item_usage_end_date")),
            billing_entity=r.get("bill_billing_entity", ""), usage_account=r.get("line_item_usage_account_id", ""),
            payer_account=r.get("bill_payer_account_id", "")))
    return out
