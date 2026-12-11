"""Core ontology v0 (D-ONTOLOGY): service classes, capability dimensions, class profiles.

Versioned DATA. Gates may reference only dimensions defined here. Providers map into this
vocabulary through their adapters; nothing here names a provider, region, family or price.
v0 ships two classes only: virtual machines and block storage.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from core.effort import EFFORT  # noqa: F401  (re-exported: the neutral five-level scale, appendix K1)

ONTOLOGY_VERSION = "0.2"


class Op(str, Enum):
    EQ = "eq"
    GE = "ge"


class OnUnknown(str, Enum):
    """Unknown means no recommendation (AGENTS.md section 13). REJECT drops the candidate and records it as a
    gated potential (kind `unknown`); it is never ranked, never counted in savings. CAP and IGNORE exist for
    dimensions that are advisory only; no v0 gate uses them."""
    REJECT = "reject"
    CAP = "cap_confidence"
    IGNORE = "ignore"


class Kind(str, Enum):
    NUMBER = "number"
    ORDERED = "ordered"       # compared by position in `order`
    CATEGORY = "category"     # equality only


@dataclass(frozen=True)
class Dimension:
    id: str
    kind: Kind
    purchasable: bool = False          # a target can be topped up to clear a deficit (add-back)
    order: tuple[str, ...] = ()        # for ORDERED kinds, worst first


@dataclass(frozen=True)
class Gate:
    dim: str
    op: Op
    on_unknown: OnUnknown = OnUnknown.REJECT
    liftable_by: str | None = None     # an assertion key that lifts a failure


CONFIDENCE = ("needs-review", "safe", "automatic")          # D-CONFIDENCE, worst first
# confidence = min(rule confidence, richness cap); None = no per-resource twin at that level (coverage only)
RICHNESS_CAP = {"L0_aggregate": None, "L1_line": "safe", "L2_attributes": "safe",
                "L3_resources": "automatic", "L4_utilisation": "automatic"}


@dataclass(frozen=True)
class ClassProfile:
    service_class: str
    variant_dims: tuple[str, ...]      # must match exactly (software, licence, tenancy ...)
    gates: tuple[Gate, ...]            # evaluated in this order
    category_dims: tuple[str, ...]     # counted by the tie-break "fewest changed categories"
    lineage: tuple[str, str] | None    # (id dim, rank dim): "newer" is an upgrade only inside one lineage (adapter facts)
    capacity_dims: tuple[str, ...]     # excess is minimised by the tie-break
    tie_tolerance: str                 # fraction of the cheapest total treated as a tie
    execution_dims: tuple[str, ...]    # checked FIRST, before variant binding (architecture-first, D-GATE)
    base_interruption: str             # effort attribute: none | failover_seconds | restart | replace
    image_change_dims: tuple[str, ...]  # a target that differs on any of these implies an image or driver change
    rebuild_dims: tuple[str, ...]       # a target that differs on any of these means the customer must rebuild
    upgrade_evidence: tuple[tuple[str, str], ...]   # (dim, signal): moving UP on dim needs this bill-visible signal
    confidence_base: str


DIMENSIONS: dict[str, Dimension] = {d.id: d for d in (
    Dimension("cpu.logical", Kind.NUMBER),
    Dimension("cpu.physical_cores", Kind.NUMBER),
    Dimension("cpu.isa", Kind.CATEGORY),
    Dimension("cpu.vendor", Kind.CATEGORY),
    Dimension("cpu.sustained_fraction", Kind.NUMBER),
    Dimension("lineage.id", Kind.CATEGORY),
    Dimension("lineage.rank", Kind.NUMBER),
    Dimension("virt.platform", Kind.CATEGORY),
    Dimension("net.baseline_gbps", Kind.NUMBER),
    Dimension("io.bandwidth_mbps", Kind.NUMBER),
    Dimension("class.intent", Kind.CATEGORY),
    Dimension("mem.gib", Kind.NUMBER),
    Dimension("local_disk.gib", Kind.NUMBER),
    Dimension("io.iops_baseline", Kind.NUMBER),
    Dimension("blk.iops", Kind.NUMBER, purchasable=True),
    Dimension("blk.throughput_mibps", Kind.NUMBER, purchasable=True),
    Dimension("blk.latency_class", Kind.ORDERED, order=("high", "standard", "low")),
    Dimension("blk.durability_class", Kind.ORDERED, order=("basic", "standard", "high")),
)}


def vm_profile(equivalence: str) -> ClassProfile:
    """`strict` = exact logical CPU and memory (same-provider); `fit` = at least, minimise excess (cross-provider)."""
    size_op = Op.EQ if equivalence == "strict" else Op.GE
    return ClassProfile(
        service_class="compute.vm",
        variant_dims=("os", "licence", "tenancy"),
        gates=(
            Gate("cpu.isa", Op.EQ, OnUnknown.REJECT, liftable_by="isa_compatible"),   # symmetric, checked first
            Gate("class.intent", Op.EQ, OnUnknown.REJECT),
            Gate("cpu.logical", size_op, OnUnknown.REJECT),
            Gate("mem.gib", size_op, OnUnknown.REJECT),
            Gate("cpu.physical_cores", Op.GE, OnUnknown.REJECT),    # thread -> core is fine; core -> thread is not
            Gate("local_disk.gib", Op.GE, OnUnknown.REJECT),
            Gate("cpu.sustained_fraction", Op.GE, OnUnknown.REJECT),   # directional: burst -> always-on passes
            Gate("net.baseline_gbps", Op.GE, OnUnknown.REJECT),
            Gate("io.bandwidth_mbps", Op.GE, OnUnknown.REJECT),
            Gate("io.iops_baseline", Op.GE, OnUnknown.REJECT),
        ),
        category_dims=("cpu.isa", "cpu.vendor"),
        lineage=("lineage.id", "lineage.rank"),
        capacity_dims=("cpu.logical", "mem.gib"),
        tie_tolerance="0.01",
        execution_dims=("cpu.isa",),
        base_interruption="restart",
        image_change_dims=("virt.platform",),
        rebuild_dims=("cpu.isa",),
        # a burstable source moves to an always-on target only when the bill itself shows the sustained use
        upgrade_evidence=(("cpu.sustained_fraction", "sustained_use_evidence"),),
        confidence_base="safe",
    )


BLOCK_PROFILE = ClassProfile(
    service_class="storage.block",
    variant_dims=(),
    gates=(
        Gate("blk.latency_class", Op.GE, OnUnknown.REJECT),
        Gate("blk.durability_class", Op.GE, OnUnknown.REJECT),
        Gate("blk.iops", Op.GE, OnUnknown.REJECT),
        Gate("blk.throughput_mibps", Op.GE, OnUnknown.REJECT),
    ),
    category_dims=(),
    lineage=None,
    capacity_dims=(),
    tie_tolerance="0.01",
    execution_dims=(),
    base_interruption="none",
    image_change_dims=(),
    rebuild_dims=(),
    upgrade_evidence=(),
    confidence_base="automatic",     # any add-back lowers it to "safe" (the burst-band rule, generically)
)


def profile_for(service_class: str, equivalence: str = "strict") -> ClassProfile | None:
    if service_class == "compute.vm":
        return vm_profile(equivalence)
    if service_class == "storage.block":
        return BLOCK_PROFILE
    return None
