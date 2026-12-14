"""A catalog offer = capability vector + priced meters (D-OFFER). Fixed-shape, or with dials."""
from __future__ import annotations

from dataclasses import dataclass, field
from functools import cached_property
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
    provides: tuple[str, ...] = ()                   # capability dimensions this offer's capacity can stand in for (bundle add-back, D-BUNDLE)


@dataclass(frozen=True)
class Catalog:
    snapshot_id: str
    priced_as_of: str
    currency: str
    offers: tuple[Offer, ...] = field(default_factory=tuple)

    @cached_property
    def _by_ref(self) -> dict:
        return {(o.offer_ref, o.region_ref): o for o in reversed(self.offers)}      # first listed wins on a duplicate

    @cached_property
    def _by_provides(self) -> dict:
        d: dict = {}
        for o in self.offers:
            for dim in o.provides:
                d.setdefault((dim, o.region_ref), []).append(o)
        return d

    def providers(self, dim: str, region_ref: str) -> list[Offer]:
        """Offers in this region whose capacity can replace a capability a target lacks (D-BUNDLE add-back)."""
        return list(self._by_provides.get((dim, region_ref), ()))

    @cached_property
    def _by_class(self) -> dict:
        d: dict = {}
        for o in self.offers:
            d.setdefault((o.service_class, o.region_ref), []).append(o)
        return d

    def get(self, offer_ref: str, region_ref: str) -> Offer | None:
        return self._by_ref.get((offer_ref, region_ref))

    def offers_for(self, service_class: str, region_ref: str) -> list[Offer]:
        return list(self._by_class.get((service_class, region_ref), ()))

    @staticmethod
    def merge(*catalogs: "Catalog") -> "Catalog":
        """One catalog over several snapshots. Every snapshot id stays in the id, so a number can be traced to its source."""
        if len({c.currency for c in catalogs}) != 1:
            raise ValueError("cannot merge catalogs priced in different currencies")
        return Catalog("+".join(c.snapshot_id for c in catalogs), min(c.priced_as_of for c in catalogs), catalogs[0].currency,
                       tuple(o for c in catalogs for o in c.offers))
