"""Assumption register (D-ASSUME, appendix J2): every default applied to a missing fact has an id, a label, a bias
direction and a line in the report's "assumptions used" block. A billed cost is never overwritten by a default.

The core defines the record and the summary; an adapter supplies its own registry (ids, wording, bias).
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import Enum
from typing import Iterable, Mapping


class Bias(str, Enum):
    OVERSTATES = "overstates"        # if the default is wrong, savings are overstated
    UNDERSTATES = "understates"
    NEUTRAL = "neutral"              # cancels in the ratio, or conservative by construction
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class Assumption:
    id: str
    missing_fact: str
    default: str
    bias: Bias
    note: str = ""


@dataclass(frozen=True)
class AssumptionUse:
    assumption: Assumption
    rows: int
    amount: Decimal                  # billed amount of the rows the default touched (a reach, not a saving)


def summarize(rows: Iterable[tuple[tuple[str, ...], Decimal]], registry: Mapping[str, Assumption]) -> tuple[AssumptionUse, ...]:
    """rows: (assumption ids, billed amount) per report row. An unregistered id is a defect and raises."""
    counts: dict[str, list] = {}
    for ids, amount in rows:
        for i in ids:
            if i not in registry:
                raise KeyError(f"assumption id {i!r} is not in the registry")
            c = counts.setdefault(i, [0, Decimal(0)])
            c[0] += 1
            c[1] += amount
    return tuple(AssumptionUse(registry[i], n, a) for i, (n, a) in sorted(counts.items()))
