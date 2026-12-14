"""Generic sweep (D-SWEEP, D-GATE, D-BUNDLE): enumerate -> bind variant -> gate -> add back -> price -> rank.

Validity is a gate, not a score: an invalid candidate is never emitted, only recorded as rejected.
Nothing here knows a provider, family, region or price; it works on the ontology and the offers.
"""
from __future__ import annotations

import dataclasses
import math
from dataclasses import dataclass
from decimal import Decimal
from enum import Enum
from typing import Any, Callable, Mapping

from core.money import Money
from core.anchors import Anchor
from core.effort import EffortAttrs, derive_effort
from core.ontology.v0 import (CONFIDENCE, DIMENSIONS, ONTOLOGY_VERSION, RICHNESS_CAP, ClassProfile, Gate, Kind,
                              Op, OnUnknown, profile_for)
from core.schema.offer import Catalog, Offer
from core.schema.resource_usage import ResourceUsage


class Status(str, Enum):
    OPTIMIZED = "optimized"
    ALREADY_OPTIMAL = "already_optimal"
    PASSTHROUGH = "passthrough"


class RejectKind(str, Enum):
    FAILED = "failed"                    # below the source on a required dimension, or not offered: dropped
    UNKNOWN = "unknown"                  # a required fact is missing: dropped, shown as gated potential
    NEEDS_ASSERTION = "needs_assertion"  # would pass if the customer asserted it: gated potential


class PassthroughReason(str, Enum):
    """Closed set for core's own decisions. Adapters add namespaced reasons of their own (`<adapter>:<reason>`)."""
    ANCHOR_MISSING = "anchor_missing"
    ANCHOR_DISABLED = "anchor_disabled"
    INSUFFICIENT_DETAIL = "insufficient_detail"
    NO_CLASS_PROFILE = "no_class_profile"
    SOURCE_OFFER_NOT_IN_CATALOG = "source_offer_not_in_catalog"
    CURRENCY_MISMATCH = "currency_mismatch"
    ZERO_RATE_DEFECT = "zero_rate_defect"      # a zero rate on something billed is a defect, not a saving


class Availability(str, Enum):
    YES = "yes"
    SOME_ZONES = "some_zones"
    NO = "no"
    UNKNOWN = "unknown"       # never treated as offered


AvailabilityFn = Callable[[str, str], Availability]   # (offer_ref, region_ref) -> Availability


@dataclass(frozen=True)
class Check:
    dim: str
    result: str               # pass | lifted | unchecked | topped_up
    source: Any = None
    target: Any = None


@dataclass(frozen=True)
class AddBack:
    dim: str
    units: Decimal
    cost: Money


@dataclass(frozen=True)
class Candidate:
    offer_ref: str
    total: Money
    addbacks: tuple[AddBack, ...]
    checks: tuple[Check, ...]
    confidence_cap: str | None        # None, or "needs-review" when a CAP policy fired or a gate was lifted
    effort: str = "low"               # D-EFFORT, derived (core/effort.py)
    confidence: str = "needs-review"  # D-CONFIDENCE
    saving: Money | None = None       # billed current on-demand x (1 - candidate / catalog current)
    saving_ratio: Decimal = Decimal(0)


@dataclass(frozen=True)
class Rejected:
    offer_ref: str
    gate: str                  # a dimension id, or "variant" / "size" / "price"
    reason: str
    kind: RejectKind = RejectKind.FAILED
    potential: Money | None = None          # catalog total of the twin, set only for UNKNOWN / NEEDS_ASSERTION
    potential_saving: Money | None = None   # display-only; never added to any total


@dataclass(frozen=True)
class CandidateResult:
    resource_key: str
    status: Status
    current: Money | None
    ranked: tuple[Candidate, ...]            # cheaper valid twins, best first
    rejected: tuple[Rejected, ...]
    best: Candidate | None                   # Pipeline 1
    best_available: Candidate | None         # Pipeline 2
    passthrough_reason: str | None = None
    catalog_snapshot_id: str = ""
    priced_as_of: str = ""
    # D-PROVENANCE / D-PRICING: every number carries its basis and its source
    pricing_basis: str = "on_demand"
    current_basis: str = ""                  # bill_public_on_demand | catalog_constructed
    catalog_current: Money | None = None     # current re-priced from the snapshot, to expose drift vs the bill
    ontology_version: str = ONTOLOGY_VERSION
    display: bool = True                     # the anchor's display flag
    assumptions: tuple[str, ...] = ()        # assumption ids applied to this row (D-ASSUME)
    current_vs_catalog: Decimal | None = None   # billed current / catalog current: a drift signal, not a price


def _cmp(dim: str, op: Op, src: Any, tgt: Any) -> bool:
    d = DIMENSIONS[dim]
    if op is Op.EQ:
        return src == tgt
    if d.kind is Kind.ORDERED:
        return d.order.index(tgt) >= d.order.index(src)
    return tgt >= src


def price(offer: Offer, usage: ResourceUsage, currency: str, topups: dict[str, Decimal] | None = None,
          basis: str = "on_demand", bundles: dict[str, tuple[Decimal, Offer]] | None = None) -> Money:
    total = Money.zero(currency)
    for m in offer.meters:
        if m.basis != basis:
            continue
        total = total + m.rate * usage.meter_quantities.get(m.kind, Decimal(0))
    for dim, units in (topups or {}).items():
        dial = next(d for d in offer.dials if d.dim == dim)
        total = total + dial.rate * units * usage.periods
    for units, provider in (bundles or {}).values():           # whole bundle against whole bundle (D-BUNDLE)
        total = total + provider.meters[0].rate * units * usage.periods
    return total


def _source_caps(src: Offer, usage: ResourceUsage) -> dict[str, Any]:
    caps = dict(src.caps)
    caps.update(usage.capabilities)
    return caps


def _soft(tgt: Offer, gate: Gate, kind: RejectKind, reason: str) -> Rejected:
    return Rejected(tgt.offer_ref, gate.dim, reason, kind)


def _run_gate(profile: ClassProfile, gate: Gate, usage: ResourceUsage, src_caps: dict, tgt: Offer,
              checks: list, topups: dict, catalog: Catalog | None = None, bundles: dict | None = None):
    """Return (rejection, cap). A rejection's kind says whether it is final (FAILED) or only gated (UNKNOWN,
    NEEDS_ASSERTION); cap is "needs-review" or None."""
    s, t = src_caps.get(gate.dim), tgt.caps.get(gate.dim)
    if s is None or t is None:
        if gate.on_unknown is OnUnknown.REJECT:
            return _soft(tgt, gate, RejectKind.UNKNOWN, "value unknown on source or target"), None
        checks.append(Check(gate.dim, "unchecked", s, t))
        return None, ("needs-review" if gate.on_unknown is OnUnknown.CAP else None)
    if _cmp(gate.dim, gate.op, s, t):
        needed = dict(profile.upgrade_evidence).get(gate.dim)
        if needed and DIMENSIONS[gate.dim].kind is Kind.NUMBER and t > s and needed not in usage.evidence_signals:
            return Rejected(tgt.offer_ref, gate.dim, "an upgrade needs evidence on the bill", RejectKind.FAILED), None
        checks.append(Check(gate.dim, "pass", s, t))
        return None, None
    if gate.bundle and catalog is not None and bundles is not None:
        providers = catalog.providers(gate.dim, usage.region_ref)
        if providers:
            provider = min(providers, key=lambda o: (o.meters[0].rate.amount, o.offer_ref))
            bundles[gate.dim] = (Decimal(math.ceil(Decimal(str(s)) - Decimal(str(t)))), provider)    # priced in either way: the
            if gate.liftable_by in usage.assertions:                                              # potential must be the honest bundle
                checks.append(Check(gate.dim, "bundled", s, t))
                return None, "needs-review"
            return _soft(tgt, gate, RejectKind.NEEDS_ASSERTION, f"needs the customer assertion {gate.liftable_by!r}"), None
    if gate.liftable_by:
        if gate.liftable_by in usage.assertions:
            checks.append(Check(gate.dim, "lifted", s, t))
            return None, "needs-review"
        return _soft(tgt, gate, RejectKind.NEEDS_ASSERTION, f"needs the customer assertion {gate.liftable_by!r}"), None
    dial = next((d for d in tgt.dials if d.dim == gate.dim), None)
    if gate.op is Op.GE and DIMENSIONS[gate.dim].purchasable and dial is not None:
        need = Decimal(str(s)) - Decimal(str(t))
        units = Decimal(math.ceil(need / dial.step)) * dial.step
        if Decimal(str(t)) + units <= dial.max_level:
            topups[gate.dim] = units
            checks.append(Check(gate.dim, "topped_up", s, t))
            return None, None
    return Rejected(tgt.offer_ref, gate.dim, "target below source and cannot be topped up", RejectKind.FAILED), None


def _lineage_gate(profile: ClassProfile, src_caps: dict, tgt: Offer, checks: list, usage: ResourceUsage | None = None) -> Rejected | None:
    """No step down within a lineage. Lineage and its ordering are adapter facts; core never reads a name."""
    if profile.lineage is None:
        return None
    id_dim, rank_dim = profile.lineage
    s_id, t_id = src_caps.get(id_dim), tgt.caps.get(id_dim)
    s_rk, t_rk = src_caps.get(rank_dim), tgt.caps.get(rank_dim)
    if s_id is None or t_id is None:
        return Rejected(tgt.offer_ref, id_dim, "lineage unknown on source or target", RejectKind.UNKNOWN)
    if s_id != t_id:
        # different lineages are not ordered by generation; the target must not fall below the source on the profile's
        # cross-lineage dimensions (per-core era, frequency class), both adapter facts. An unknown value rejects (gated potential).
        held = usage.assertions if usage is not None else frozenset()
        for dim, code, key in profile.cross_lineage:
            s_v, t_v = src_caps.get(dim), tgt.caps.get(dim)
            if s_v is None or t_v is None:
                return Rejected(tgt.offer_ref, dim, "ERA_UNKNOWN", RejectKind.UNKNOWN)
            if not _cmp(dim, Op.GE, s_v, t_v):
                if key is None:
                    return Rejected(tgt.offer_ref, dim, code, RejectKind.FAILED)
                if key not in held:
                    return Rejected(tgt.offer_ref, dim, f"{code}: needs the customer assertion {key!r}", RejectKind.NEEDS_ASSERTION)
                checks.append(Check(dim, "lifted", s_v, t_v))
                continue
            checks.append(Check(dim, "pass", s_v, t_v))
        checks.append(Check(id_dim, "pass", s_id, t_id))
        return None
    if s_rk is None or t_rk is None:
        return Rejected(tgt.offer_ref, rank_dim, "lineage rank unknown", RejectKind.UNKNOWN)
    if t_rk < s_rk:
        return Rejected(tgt.offer_ref, rank_dim, "step down within the lineage", RejectKind.FAILED)
    checks.append(Check(rank_dim, "pass", s_rk, t_rk))
    return None


def _worst(order, *levels):
    present = [x for x in levels if x is not None]
    return min(present, key=order.index) if present else None


def _differs(src_caps: dict, tgt: Offer, dim: str) -> bool:
    s, t = src_caps.get(dim), tgt.caps.get(dim)
    return s is not None and t is not None and s != t


def _effort(profile: ClassProfile, usage: ResourceUsage, src_caps: dict, tgt: Offer, bundled: bool = False) -> str:
    rebuild = any(_differs(src_caps, tgt, d) for d in profile.rebuild_dims)
    declared = rebuild and any(g.liftable_by in usage.assertions for g in profile.gates
                               if g.dim in profile.rebuild_dims and g.liftable_by)
    return derive_effort(EffortAttrs(
        interruption=profile.base_interruption,
        image_or_driver_change=any(_differs(src_caps, tgt, d) for d in profile.image_change_dims),
        data_copy=bundled,                                  # a re-added capability means moving the data onto it
        customer_rebuild="none" if not rebuild else ("compat_declared" if declared else "compat_unknown"),
        rollback="redeploy" if rebuild else "in_place"))


@dataclass(frozen=True)
class _Gate:
    """Everything the gates decided about ONE (source, target) pair. It depends on the source's capabilities, variant, assertions,
    evidence and capacity, and on the target, but never on a quantity, a period or a price: so it is computed once per distinct source
    and shared by every resource that looks like it (a large bill has thousands of identical instance types)."""
    state: str                        # "final" (rejected for good) | "soft" (a gated potential) | "valid"
    rejected: Rejected | None         # final: the FAILED rejection; soft: the first gated failure
    checks: tuple
    topups: Mapping[str, Decimal]
    bundles: Mapping[str, tuple[Decimal, Offer]]
    caps: tuple


GATE_MEMO_SIZE = 128                  # distinct sources kept per catalog; a source's outcomes list every target, so this bounds memory


def _gate_phase(profile: ClassProfile, usage: ResourceUsage, src_caps: dict, tgt: Offer, catalog: Catalog | None = None) -> _Gate:
    """Execution compatibility (architecture) is checked FIRST. Gated failures (unknown fact, missing assertion) keep evaluating so the
    twin can be shown as a gated potential; a final failure stops at once. The first failure in gate order names the rejection."""
    checks: list[Check] = []
    topups: dict[str, Decimal] = {}
    bundles: dict[str, tuple[Decimal, Offer]] = {}
    caps: list[str | None] = []
    fails: list[Rejected] = []

    def run(gate: Gate) -> bool:           # True = continue
        rej, cap = _run_gate(profile, gate, usage, src_caps, tgt, checks, topups, catalog, bundles)
        caps.append(cap)
        if rej is not None:
            fails.append(rej)
            return rej.kind is not RejectKind.FAILED
        return True

    def final() -> _Gate:
        first = fails[0]
        return _Gate("final", Rejected(first.offer_ref, first.gate, first.reason, RejectKind.FAILED), (), {}, {}, ())

    for gate in [g for g in profile.gates if g.dim in profile.execution_dims]:
        if not run(gate):
            return final()
    for dim in profile.variant_dims:
        if tgt.variant.get(dim) != usage.variant.get(dim):
            fails.append(Rejected(tgt.offer_ref, "variant", f"{dim} differs or is not offered"))
            return final()
    if tgt.capacity_range is not None and usage.capacity is not None:
        lo, hi = tgt.capacity_range
        if not (lo <= usage.capacity <= hi):
            fails.append(Rejected(tgt.offer_ref, "size", "target does not support this capacity"))
            return final()
    for gate in [g for g in profile.gates if g.dim not in profile.execution_dims]:
        if not run(gate):
            return final()
    lin = _lineage_gate(profile, src_caps, tgt, checks, usage)
    if any(c.result == "lifted" and c.dim in {d for d, _, _ in profile.cross_lineage} for c in checks):
        caps.append("needs-review")                       # a customer-accepted per-core downgrade is never better than needs-review
    if lin is not None:
        fails.append(lin)
        if lin.kind is RejectKind.FAILED:
            return final()
    if fails:                                           # only gated failures: a gated potential
        return _Gate("soft", fails[0], tuple(checks), topups, bundles, tuple(caps))
    return _Gate("valid", None, tuple(checks), topups, bundles, tuple(caps))


def _price_phase(g: _Gate, profile: ClassProfile, usage: ResourceUsage, src_caps: dict, tgt: Offer, currency: str):
    """Return (Candidate, None) or (None, Rejected): the part that depends on quantities and prices."""
    if g.state == "final":
        return None, g.rejected
    total = price(tgt, usage, currency, g.topups, bundles=g.bundles)
    if g.state == "soft":
        first = g.rejected
        return None, Rejected(first.offer_ref, first.gate, first.reason, first.kind, potential=total)
    addbacks = tuple(
        AddBack(dim, units, next(d for d in tgt.dials if d.dim == dim).rate * units * usage.periods)
        for dim, units in g.topups.items()) + tuple(
        AddBack(dim, units, provider.meters[0].rate * units * usage.periods) for dim, (units, provider) in g.bundles.items())
    cap = _worst(CONFIDENCE, *g.caps)
    confidence = _worst(CONFIDENCE, profile.confidence_base, RICHNESS_CAP.get(usage.data_richness.value), cap,
                        "safe" if addbacks else None)
    return Candidate(tgt.offer_ref, total, addbacks, g.checks, cap,
                     _effort(profile, usage, src_caps, tgt, bool(g.bundles)), confidence), None


def _evaluate(profile: ClassProfile, usage: ResourceUsage, src_caps: dict, tgt: Offer, currency: str, catalog: Catalog | None = None):
    return _price_phase(_gate_phase(profile, usage, src_caps, tgt, catalog), profile, usage, src_caps, tgt, currency)


def _gates_for(profile: ClassProfile, equivalence: str, usage: ResourceUsage, src: Offer, src_caps: dict, catalog: Catalog) -> tuple:
    """(rejected for good, live) for every target in the source's class and region, remembered per distinct source on the catalog object.
    `live` is the (target, _Gate) pairs that still need pricing (valid or gated); the permanent rejections are shared as they are."""
    key = (profile.service_class, equivalence, src.offer_ref, usage.region_ref, tuple(sorted(usage.variant.items())), usage.assertions,
           usage.evidence_signals, usage.capacity, tuple(sorted(usage.capabilities.items())))
    memo = catalog.__dict__.setdefault("_gate_memo", {})
    hit = memo.get(key)
    if hit is not None:
        memo[key] = memo.pop(key)                           # most recently used last
        return hit
    pairs = [(tgt, _gate_phase(profile, usage, src_caps, tgt, catalog))
             for tgt in sorted(catalog.offers_for(usage.service_class, usage.region_ref), key=lambda o: o.offer_ref)
             if tgt.offer_ref != src.offer_ref]             # region scope: only this region's offers are listed
    out = (tuple(g.rejected for _t, g in pairs if g.state == "final"), tuple((t, g) for t, g in pairs if g.state != "final"))
    memo[key] = out
    while len(memo) > GATE_MEMO_SIZE:
        memo.pop(next(iter(memo)))
    return out


def _tiebreak_key(profile: ClassProfile, src_caps: dict, cand: Candidate, tgt: Offer):
    changed = sum(1 for d in profile.category_dims
                  if src_caps.get(d) is not None and tgt.caps.get(d) != src_caps.get(d))
    delta = Decimal(0)
    if profile.lineage:
        id_dim, rank_dim = profile.lineage
        if src_caps.get(id_dim) == tgt.caps.get(id_dim) and None not in (src_caps.get(rank_dim), tgt.caps.get(rank_dim)):
            delta = abs(Decimal(str(tgt.caps[rank_dim])) - Decimal(str(src_caps[rank_dim])))
    excess = Decimal(0)
    for d in profile.capacity_dims:
        if src_caps.get(d) is not None and tgt.caps.get(d) is not None:
            excess += Decimal(str(tgt.caps[d])) - Decimal(str(src_caps[d]))
    return (changed, delta, excess, cand.offer_ref)


def _saving(current: Money, catalog_current: Money, total: Money) -> tuple[Money, Decimal]:
    """AGENTS.md rule: saving = billed on-demand cost x (1 - candidate / current), both priced from ONE snapshot."""
    ratio = Decimal(1) - total.amount / catalog_current.amount
    return current * ratio, ratio


def sweep(usage: ResourceUsage, catalog: Catalog, availability: AvailabilityFn,
          equivalence: str = "strict", noise_floor: Money | None = None,
          anchors: Mapping[str, Anchor] | None = None) -> CandidateResult:
    anchor = Anchor(True, True) if anchors is None else anchors.get(usage.service_class)

    def done(status, **kw):
        return CandidateResult(
            resource_key=usage.resource_key, status=status, current=kw.pop("current", None),
            ranked=kw.pop("ranked", ()), rejected=kw.pop("rejected", ()), best=kw.pop("best", None),
            best_available=kw.pop("best_available", None), passthrough_reason=kw.pop("passthrough_reason", None),
            catalog_snapshot_id=catalog.snapshot_id, priced_as_of=catalog.priced_as_of,
            current_basis=kw.pop("current_basis", ""), catalog_current=kw.pop("catalog_current", None),
            display=anchor.display if anchor else True, assumptions=usage.assumptions,
            current_vs_catalog=kw.pop("current_vs_catalog", None))

    if anchor is None:
        return done(Status.PASSTHROUGH, passthrough_reason=PassthroughReason.ANCHOR_MISSING)
    if not anchor.compute:
        return done(Status.PASSTHROUGH, passthrough_reason=PassthroughReason.ANCHOR_DISABLED)
    if RICHNESS_CAP.get(usage.data_richness.value) is None:
        return done(Status.PASSTHROUGH, passthrough_reason=PassthroughReason.INSUFFICIENT_DETAIL)
    profile = profile_for(usage.service_class, equivalence)
    if profile is None:
        return done(Status.PASSTHROUGH, passthrough_reason=PassthroughReason.NO_CLASS_PROFILE)
    src = catalog.get(usage.offer_ref, usage.region_ref)
    if src is None:
        return done(Status.PASSTHROUGH, passthrough_reason=PassthroughReason.SOURCE_OFFER_NOT_IN_CATALOG)

    # D-PRICING (AGENTS.md section 13): current On-Demand is the bill's own public On-Demand figure, even when
    # the customer paid a discounted rate; only when the bill lacks it is it constructed from the catalog.
    # Savings are computed as a RATIO inside one snapshot (candidate / catalog current) and applied to that
    # billed figure, so a stale or privately priced bill never mixes with catalog prices.
    catalog_current = price(src, usage, catalog.currency)
    extras = usage.source_extras
    if extras is not None:
        if extras.currency != catalog.currency:
            return done(Status.PASSTHROUGH, passthrough_reason=PassthroughReason.CURRENCY_MISMATCH)
        catalog_current = catalog_current + extras         # whole bundle against whole bundle (D-BUNDLE)
    if usage.cost.public_list is not None:
        if usage.cost.public_list.currency != catalog.currency:
            return done(Status.PASSTHROUGH, passthrough_reason=PassthroughReason.CURRENCY_MISMATCH)
        current, basis = usage.cost.public_list + (extras or Money.zero(catalog.currency)), "bill_public_on_demand"
    else:
        current, basis = catalog_current, "catalog_constructed"
    if catalog_current.amount <= 0:
        return done(Status.PASSTHROUGH, passthrough_reason=PassthroughReason.ZERO_RATE_DEFECT,
                    current=current, current_basis=basis, catalog_current=catalog_current)
    drift = current.amount / catalog_current.amount

    src_caps = _source_caps(src, usage)
    valid: list[tuple[Candidate, Offer]] = []
    final_rejections, live = _gates_for(profile, equivalence, usage, src, src_caps, catalog)
    rejected: list[Rejected] = list(final_rejections)       # permanent rejections first, then gated potentials and price defects
    for tgt, gate in live:
        cand, rej = _price_phase(gate, profile, usage, src_caps, tgt, catalog.currency)
        if cand is not None and cand.total.amount <= 0:
            cand, rej = None, Rejected(tgt.offer_ref, "price", "zero rate on a billed resource is a defect")
        if rej is not None and rej.potential is not None and rej.potential < catalog_current \
                and rej.potential.amount > 0:
            rej = dataclasses.replace(rej, potential_saving=_saving(current, catalog_current, rej.potential)[0])
        elif rej is not None and rej.potential is not None:
            rej = dataclasses.replace(rej, potential=None)     # no saving there: nothing to show
        if cand is not None:
            saving, ratio = _saving(current, catalog_current, cand.total)
            valid.append((dataclasses.replace(cand, saving=saving, saving_ratio=ratio), tgt))
        else:
            rejected.append(rej)

    meta = dict(current=current, current_basis=basis, catalog_current=catalog_current, current_vs_catalog=drift)
    cheaper = [(c, o) for c, o in valid if c.total < catalog_current]
    if noise_floor is not None:
        cheaper = [(c, o) for c, o in cheaper if noise_floor <= c.saving]
    if not cheaper:
        return done(Status.ALREADY_OPTIMAL, rejected=tuple(rejected), **meta)

    cheaper.sort(key=lambda co: (co[0].total.amount, co[0].offer_ref))
    floor = cheaper[0][0].total.amount * (Decimal(1) + Decimal(profile.tie_tolerance))
    tie = [co for co in cheaper if co[0].total.amount <= floor]
    rest = [co for co in cheaper if co[0].total.amount > floor]
    tie.sort(key=lambda co: _tiebreak_key(profile, src_caps, *co))
    ranked = tuple(c for c, _ in tie + rest)

    best_available = next(
        (c for c in ranked if availability(c.offer_ref, usage.region_ref) in (Availability.YES, Availability.SOME_ZONES)),
        None)
    return done(Status.OPTIMIZED, ranked=ranked, rejected=tuple(rejected), best=ranked[0],
                best_available=best_available, **meta)
