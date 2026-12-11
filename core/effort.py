"""Effort derivation (D-EFFORT, appendix K1). Levels are never assigned by hand: the level is the highest
floor that fires, computed from observable attributes of the change.

Neutral words only. A provider's own label, where one exists, is display text supplied by its adapter.
`very_low` is reserved for the later purchase-type recommendations; v1 never produces it.
"""
from __future__ import annotations

from dataclasses import dataclass

EFFORT = ("very_low", "low", "medium", "high", "very_high")     # low to high


@dataclass(frozen=True)
class EffortAttrs:
    touches_running: bool = True
    interruption: str = "none"          # none | failover_seconds | restart | replace
    image_or_driver_change: bool = False
    customer_rebuild: str = "none"      # none | compat_declared | compat_unknown
    data_copy: bool = False
    client_change: bool = False
    rollback: str = "in_place"          # in_place | redeploy | none_for_live


def derive_effort(a: EffortAttrs) -> str:
    if not a.touches_running:
        return "very_low"
    if a.customer_rebuild == "compat_unknown" and a.rollback == "redeploy":
        return "very_high"
    if (a.image_or_driver_change or a.data_copy or a.client_change
            or a.rollback == "none_for_live" or a.customer_rebuild == "compat_declared"):
        return "high"
    if a.interruption != "none":
        return "medium"
    return "low"
