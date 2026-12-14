"""Levers (D-LEVERS, appendix J1/J3): every bill-moving factor beyond an instance swap is a registered lever.

Three classes (utilisation-dependent levers are rightsizing and are out of scope, AGENTS.md 15.4):
  CATALOG_FACT          (i)   provable from catalog facts
  BILL_EVIDENCE         (ii)  proven by a line on the bill itself
  CUSTOMER_CONFIRMATION (iii) the saving exists only if the customer confirms something the bill cannot show
A lever with a `confirm_key` never counts in the headline until that assertion is made, and even then it goes in its own
subtotal. One winner per cost component: findings that claim the same component compete, the largest wins, the rest are
shown as alternatives and are not additive.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Iterable, Mapping

from core.money import Money


class LeverKind(str, Enum):
    CATALOG_FACT = "catalog_fact"
    BILL_EVIDENCE = "bill_evidence"
    CUSTOMER_CONFIRMATION = "customer_confirmation"


class Placement(str, Enum):
    HEADLINE = "headline"            # provable now
    CONFIRMED = "confirmed"          # rests on an assertion already made: separate subtotal
    POTENTIAL = "potential"          # appears only if the customer confirms: shown, never summed into the headline
    ALTERNATIVE = "alternative"      # lost to a bigger finding on the same component: not additive


@dataclass(frozen=True)
class Lever:
    id: str
    label: str
    kind: LeverKind
    anchor: str                      # feature anchor id (D-ANCHORS): compute and display toggles
    effort: str                      # derived by the adapter through core.effort, never hand-typed
    confirm_key: str = ""            # assertion that unlocks it; empty = counts without confirmation
    composes_with: tuple[str, ...] = ()   # lever ids that may claim a different component of the same resource
    provided_input: bool = False     # the finding exists only because someone supplied a numeric parameter: counted in the confirmed subtotal, stamped
    upper_bound: bool = False        # the figure is a CEILING (it assumes the most favourable facts), never an estimate: reported on its own line


@dataclass(frozen=True)
class Finding:
    lever_id: str
    anchor_row: str                  # the report row that carries this finding (one row per input line stays intact)
    component: str                   # the cost component it claims; same component = same money
    saving: Money
    note: str = ""
    evidence: str = ""
    caveats: tuple[str, ...] = ()
    verified: bool = True            # False = a rate or ratio not yet checked in this region; never in the headline
    assumptions: tuple[str, ...] = ()   # assumption ids (D-ASSUME) this finding rests on, carried to the report row


@dataclass(frozen=True)
class Placed:
    finding: Finding
    lever: Lever
    placement: Placement


def place(findings: Iterable[Finding], levers: Mapping[str, Lever], asserted: Mapping[str, frozenset[str]] | None = None
          ) -> tuple[Placed, ...]:
    """asserted maps an anchor row to the assertion keys that hold for it."""
    asserted = asserted or {}
    by_component: dict[str, list[Finding]] = {}
    for f in findings:
        by_component.setdefault(f.component, []).append(f)
    out: list[Placed] = []
    for comp, fs in by_component.items():
        fs = sorted(fs, key=lambda f: -f.saving.amount)
        for i, f in enumerate(fs):
            lv = levers[f.lever_id]
            if i > 0:
                out.append(Placed(f, lv, Placement.ALTERNATIVE))
            elif lv.provided_input:
                out.append(Placed(f, lv, Placement.CONFIRMED if f.verified else Placement.POTENTIAL))
            elif lv.confirm_key:
                held = lv.confirm_key in asserted.get(f.anchor_row, frozenset())
                out.append(Placed(f, lv, Placement.CONFIRMED if (held and f.verified) else Placement.POTENTIAL))
            else:
                out.append(Placed(f, lv, Placement.HEADLINE if f.verified else Placement.POTENTIAL))
    return tuple(out)
