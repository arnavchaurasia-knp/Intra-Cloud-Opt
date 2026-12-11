"""A catalog offer = capability vector + priced meters (D-OFFER). Fixed-shape, or with dials."""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Mapping

from core.money import Money


@dataclass(frozen=True)
class Meter:
    kind: str          # canonical meter kind, e.g. "time_hours", "capacity_gib_month"
    rate: Money        # price per one canonical unit of that kind
    basis: str = "on_demand"      # hook for the later discounted-basis pipeline: prices are keyed by basis ...
    term: str | None = None       # ... and by a price-term axis (none in v1)


@dataclass(frozen=True)
class Dial:
    """A purchasable top-up of one capability dimension, priced per unit per billing period."""
    dim: str
    max_level: Decimal         # highest total level the offer can be set to
    step: Decimal              # purchase granularity
    rate: Money                # price per unit, per billing period


@dataclass(frozen=True)
class Offer:
    offer_ref: str                                   # opaque to core
    service_class: str
    region_ref: str                                  # opaque to core
    variant: Mapping[str, str]                       # software / licence / tenancy values
    caps: Mapping[str, Any]                          # dimension id -> value (missing = unknown)
    meters: tuple[Meter, ...]
    dials: tuple[Dial, ...] = ()
    capacity_range: tuple[Decimal, Decimal] | None = None   # supported sizes, if parametric in size


@dataclass(frozen=True)
class Catalog:
    snapshot_id: str
    priced_as_of: str
    currency: str
    offers: tuple[Offer, ...] = field(default_factory=tuple)

    def get(self, offer_ref: str, region_ref: str) -> Offer | None:
        for o in self.offers:
            if o.offer_ref == offer_ref and o.region_ref == region_ref:
                return o
        return None

    def offers_for(self, service_class: str, region_ref: str) -> list[Offer]:
        return [o for o in self.offers if o.service_class == service_class and o.region_ref == region_ref]
