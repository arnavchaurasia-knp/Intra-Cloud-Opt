"""Unit handling for Price List rows (D-PRICING-TRUTH). Units are CHECKED per SKU, never assumed:
a row whose unit is not in the accepted table is a defect, not a guess.

Canonical units are the core's meter kinds: time_hours, capacity_gib_month, and the dial dimensions
blk.iops (per IOPS-month) and blk.throughput_mibps (per MiB/s-month).
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

# Source: https://aws.amazon.com/ebs/pricing/ : "on this page, GB = 1024^3 bytes" (so the GB-month price is per GiB-month).
# Source: the Price List publishes gp3 throughput as GiBps-month (40.96 in us-east-1 = $0.04 per MiB/s-month).


@dataclass(frozen=True)
class UnitRule:
    canonical: str          # canonical unit name
    divisor: Decimal        # rate_canonical = rate_source / divisor


ACCEPTED: dict[str, dict[str, UnitRule]] = {
    "time_hours": {"Hrs": UnitRule("hour", Decimal(1))},
    "capacity_gib_month": {"GB-Mo": UnitRule("GiB-month", Decimal(1)), "GB-month": UnitRule("GiB-month", Decimal(1))},
    "blk.iops": {"IOPS-Mo": UnitRule("IOPS-month", Decimal(1))},
    # per GiB/s -> per MiB/s: divide by 1024, ONLY when the unit says GiBps. Some zones already publish per MiB/s.
    "blk.throughput_mibps": {"GiBps-mo": UnitRule("MiBps-month", Decimal(1024)),
                             "MiBps-mo": UnitRule("MiBps-month", Decimal(1))},
}


class UnitError(ValueError):
    pass


def normalise(role: str, unit: str, rate: Decimal) -> tuple[Decimal, str]:
    """Return (rate per canonical unit, canonical unit name) or raise UnitError."""
    rule = ACCEPTED.get(role, {}).get(unit)
    if rule is None:
        raise UnitError(f"unit {unit!r} is not accepted for {role}")
    return rate / rule.divisor, rule.canonical


# gp3 throughput sanity gate: per MiB/s-month must be about half the per-GiB price (0.3 to 0.7 x). Otherwise the
# unit is probably wrong in that region (a per-MiB/s value published under a per-GiBps label, or the reverse).
THROUGHPUT_RATIO_BAND = (Decimal("0.3"), Decimal("0.7"))


def throughput_ratio_ok(throughput_per_mibps: Decimal, storage_per_gib: Decimal) -> bool:
    if storage_per_gib <= 0:
        return False
    r = throughput_per_mibps / storage_per_gib
    return THROUGHPUT_RATIO_BAND[0] <= r <= THROUGHPUT_RATIO_BAND[1]
