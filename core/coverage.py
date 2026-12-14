"""Coverage (D-COVERAGE): every input row lands in exactly one bucket, and the buckets reconcile to the input
total to the cent. Amounts are signed and never passed through abs(); credits are never netted into resource rows.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import Enum
from typing import Iterable

from core.money import Money


class Bucket(str, Enum):
    TWINNABLE = "twinnable"                  # a class the engine can evaluate (optimized / already-optimal / gated)
    NO_TWIN_YET = "no_twin_yet"              # a resource, but no rule set for its class yet
    USAGE_PRICED = "usage_priced"            # priced by usage, no like-for-like twin concept
    NETWORK_TRANSFER = "network_transfer"
    COMMITMENT_LEDGER = "commitment_ledger"  # fees, negations; covered usage itself is resource usage
    NOT_A_RESOURCE = "not_a_resource"        # tax, support, marketplace
    ADJUSTMENTS = "adjustments"              # credits, refunds, discounts
    UNCLASSIFIED = "unclassified"            # a defect, surfaced loudly


CENT = Decimal("0.01")


class ReconciliationError(ValueError):
    pass


@dataclass(frozen=True)
class CoverageRow:
    row_id: str
    amount: Money
    bucket: Bucket
    actionable: bool = False                 # twinnable AND ended in a status that can drive an action


@dataclass(frozen=True)
class Coverage:
    input_total: Money
    by_bucket: dict
    classified_share: Decimal | None         # share of gross positive spend that is not UNCLASSIFIED
    actionable_share: Decimal | None         # share of gross positive spend that is actionable


def reconcile(rows: Iterable[CoverageRow], input_total: Money) -> Coverage:
    rows = list(rows)
    ids = [r.row_id for r in rows]
    if len(ids) != len(set(ids)):
        raise ReconciliationError("a row appears in more than one bucket (duplicate row id)")
    cur = input_total.currency
    totals = {b: Money.zero(cur) for b in Bucket}
    gross = unclassified = actionable = Decimal(0)
    for r in rows:
        if r.amount.currency != cur:
            raise ReconciliationError(f"currency mismatch on {r.row_id}")
        totals[r.bucket] = totals[r.bucket] + r.amount
        if r.amount.amount > 0:
            gross += r.amount.amount
            if r.bucket is Bucket.UNCLASSIFIED:
                unclassified += r.amount.amount
            if r.actionable:
                actionable += r.amount.amount
    summed = sum((m.amount for m in totals.values()), Decimal(0))
    if abs(summed - input_total.amount) >= CENT / 2:       # "to the cent": float-sourced inputs differ far below it
        raise ReconciliationError(f"buckets sum to {summed}, input total is {input_total.amount}")
    return Coverage(
        input_total, totals,
        None if gross == 0 else (gross - unclassified) / gross,
        None if gross == 0 else actionable / gross)
