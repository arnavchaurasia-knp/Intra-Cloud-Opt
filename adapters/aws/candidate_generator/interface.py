#!/usr/bin/env python3
"""Candidate generator interface — the ONE new component (AGENTS.md §3).

This is a STUB defining the contract, not an implementation. It encodes the
non-negotiable rules so no implementation can drift from them:

  - Validity is a GATE, not a score (D-GATE): invalid twins are never emitted.
  - Architecture compatibility is checked FIRST (§3.1).
  - ARM is a hard gate: x86 -> Graviton only when arch_compatible is True.
  - Every emitted Twin carries a perf-equivalence proof + provenance (D-PROVENANCE).
  - Bundle-equivalence (D-BUNDLE): a twin that drops a capability prices the add-back.

Port the sizing/cheapest-finder brains from cur-web
(apply_static_mappings.py / family_mapper.py: cheapest_in_scope, parse_instance,
spec backfill) behind this interface — see AGENTS.md §10 reuse map.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Protocol


class MigrationEffort(str, Enum):
    NONE = "none"        # e.g. gp2 -> gp3, zero-downtime
    LOW = "low"          # in-place gen bump
    MEDIUM = "medium"    # Graviton rebuild / RDS version jump / local-disk -> EBS
    HIGH = "high"        # region move, cross-engine


class Confidence(str, Enum):
    AUTOMATIC = "automatic"    # just do it (gp2 -> gp3)
    SAFE = "safe"              # gen bump
    NEEDS_REVIEW = "needs-review"  # Graviton, anything workload-dependent


class Arch(str, Enum):
    X86 = "x86"
    ARM = "arm"


@dataclass
class Twin:
    """A VALID candidate target. Only valid twins are ever constructed/emitted."""
    target: str                      # AWS target (instance type / volume type / ...)
    arch: Arch
    perf_equivalence_basis: str      # WHY this is valid: same vCPU/mem; >= baseline IOPS; ARM asserted
    migration_effort: MigrationEffort
    confidence: Confidence
    caveats: list[str] = field(default_factory=list)   # e.g. "local NVMe dropped — EBS re-added"
    # D-BUNDLE: twin price must include any re-added capability to match the source bundle.
    addback_components: list[str] = field(default_factory=list)
    # D-PROVENANCE: stamped at decision time, carried to report.
    pricing_basis: str = ""          # "on_demand" | "sp_3yr_no_upfront" | ...
    priced_as_of: str = ""           # ISO date
    source_pricing_url: str = ""     # D-PRICING-TRUTH: official AWS pricing page


class CandidateGenerator(Protocol):
    """Per-cloud adapter interface. aws_same_cloud implements this first."""

    def generate_candidates(self, resource) -> list[Twin]:
        """Return ONLY valid twins (D-GATE). Ranking by price happens downstream.

        Required filter order (enforced by implementations):
          1. ARCHITECTURE first (§3.1) — drop x86->ARM unless resource.arch_compatible.
          2. Engine/license compatibility for managed services (§8).
          3. Capability equivalence (vCPU/mem, baseline IOPS/throughput).
          4. Bundle re-add (D-BUNDLE) for any dropped capability.
        A candidate failing any check is NOT emitted (never scored lower).

        If the resource is already on the optimal target, return [] and let the
        caller mark it 'already-optimal' (D-IDEMPOTENT) — do not emit a self-twin.
        """
        ...


# --- Guard helpers the implementation MUST route through -----------------------

def arch_gate_ok(source_arch: Arch, target_arch: Arch, arch_compatible: bool | None) -> bool:
    """ARM hard gate (§3.1). Default unknown (None) -> reject the ARM twin."""
    if source_arch == target_arch:
        return True
    if target_arch == Arch.ARM:  # x86 -> Graviton
        return arch_compatible is True   # unknown/None/False all reject
    return True  # ARM -> x86 is not gated here (rare; handle in impl if needed)
