"""RETIRED — superseded by schemas_draft.py (AGENTS.md §13, D-IR-LOCK).

The original `list[Twin]` stub lived here. It is removed because:
  - its `Twin` lacked perf proof, provenance, and the CandidateResult envelope
    (rejected / gated-potential / passthrough states, D-COVERAGE);
  - its `arch_gate_ok` was non-symmetric (ARM->x86 was never gated); the arch
    gate is symmetric: any cross-arch move needs `arch_compatible`;
  - it said gp2->gp3 effort = `none`; the effort scale is still being aligned
    to AWS COH labels (see AGENTS.md §13 open items).

Use `schemas_draft.py` for all types. Contract rules (D-GATE, arch-first,
D-BUNDLE, D-IDEMPOTENT) are unchanged and documented in AGENTS.md §3.
"""
