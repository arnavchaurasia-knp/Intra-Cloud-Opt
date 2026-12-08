# AGENTS.md — Intra-Cloud-Opt

**Read this top to bottom before writing any code.** This is the design blueprint
for *same-cloud* (intra-cloud) cost optimization — starting with **AWS→AWS**. It is
a sibling to the existing cross-cloud project (`cur-web`, aka "cur-web-AGY", the
AWS→GCP projector). This repo reuses that project's engine and generalizes it.

This document is a **starting point, not a finished spec.** It records the decisions
taken so far and the architecture we drew. Harsh — and Prashant — are expected to
challenge it, add possibilities, and tweak. Sections marked **OPEN** are explicitly
for that.

> Status of this doc: blueprint. No code ported yet. The scaffold here is structure +
> interfaces + this blueprint. The "Reuse map" section names the exact files in
> `cur-web` to port and how to change them.

---

## 0. One-paragraph summary

The cross-cloud product answers *"what would my AWS bill cost on GCP?"* This product
answers *"what would my AWS bill cost if I moved each resource to the cheapest AWS
option that performs the same?"* — e.g. `gp2→gp3`, `m5→m7i`, `m6i→m7g` (Graviton),
older→newer RDS. It reuses almost the entire existing pipeline (ingest, pricing,
availability fallback, validation gates). The **one genuinely new component** is a
*candidate generator that emits AWS targets instead of GCP ones*, with a
performance-equivalence proof attached to every candidate.

---

## 1. Why this is feasible (and high-leverage)

The cross-cloud engine already has, and we reuse:
- **Ingestion** of CUR / PDF bills into a normalized per-line-item store.
- A **pricing engine** (`usage_hours × unit_rate`, region-keyed, catalog-backed).
- A **best-fit compute sizer** that picks the cheapest family meeting vCPU/RAM
  (`apply_static_mappings.py` / `family_mapper.py`, `cheapest_in_scope`).
- An **availability fallback** (`compute_availability_refresher.go`, region checks).
- A **validate → autofix → gate** framework with a reconciliation guarantee.
- A **decided, implemented OD-vs-OD apples-to-apples policy** (`od_basis` column —
  see §6, Decision D-PRICING). This is the single most important reuse: the hard
  part of "compare discounted like-for-like" is already solved.

The only new work is pointing the candidate generator at AWS targets and encoding
AWS twin rules. Everything downstream is shared.

---

## 2. The three-pipeline model

Each resource flows through candidate generation, then is resolved three ways. The
three are **parallel resolutions of the same candidate set**, not three codebases.

```
  CUR / bills ─▶ INGEST (shared) ─▶ canonical ResourceUsage
                                         │
                                         ▼
                              CANDIDATE GENERATOR  ◀── per-cloud adapter (aws_same_cloud)
                              emits VALID twins only   each twin carries a perf-equivalence proof
                                         │
                                         ▼
                              PRICING ENGINE (shared) — rank valid twins by $
                                         │
             ┌───────────────────────────┼───────────────────────────┐
             ▼                            ▼                           ▼
   PIPELINE 1: cheapest-optimal   PIPELINE 2: availability-aware   PIPELINE 3: discounted
   global cheapest valid twin     cheapest twin ACTUALLY offered   same as 1/2 but on the
   (ignores availability)         in region; not offered →         committed/effective basis
                                  next cheapest (shared fallback)   (SP/RI ↔ SP/RI), never crossed
                                         │
                                         ▼
                              OUTPUT / REPORT — current → recommended, $ saved,
                              perf proof, availability status, provenance (§5)
```

**Pipeline 3 note:** discounted is NOT a lookup of a market rate. An SP/RI "price"
depends on term (1yr/3yr), payment (all/partial/no upfront), and coverage. Pipeline 3
MUST stamp its assumption set on every number (e.g. "3yr no-upfront compute SP") or
"discounted" means different things on different rows. Reuse the existing `od_basis`
machinery and assumptions config.

---

## 3. The one new component — the candidate generator

Interface (language follows the ported engine — Python in `core/`):

```
generate_candidates(resource: ResourceUsage) -> list[Twin]

Twin = {
    target:                 # the AWS target (instance type / volume type / ...)
    perf_equivalence_basis: # WHY this is a valid twin (same vCPU/mem; >= baseline IOPS; ARM asserted)
    arch:                   # x86 | arm  — must match source unless arch_compatible=true
    caveats:                # e.g. "local NVMe dropped — EBS re-added to match"
    migration_effort:       # none | low | medium | high  (§6, Decision D-EFFORT)
    confidence:             # automatic | safe | needs-review  (§6, Decision D-CONFIDENCE)
}
```

Implementations live under `adapters/<cloud>/candidate_generator/`:
- `aws_same_cloud` — the first and current target. Rule sets in `adapters/aws/rules/`.
- `aws_to_gcp` — the existing cross-cloud logic, refactored onto this interface LATER
  (not now; see §9 sequencing). Until then it stays in `cur-web`.

### 3.1 Validity is a GATE, not a score (Decision D-GATE)

A candidate is either a **valid** twin or it is **not emitted**. We rank only among
valid twins by price. "Cheapest" can therefore never surface something that would
break the workload.

**Filter order — architecture compatibility is checked FIRST**, before anything else.
Example: source `m5.xlarge` (x86, 4 vCPU, 16 GB); candidates `m7g.xlarge` (ARM, $100)
and `m7i.xlarge` (x86, $120). If the workload is x86-only, `m7g` is *removed before
ranking* — the honest cheapest valid answer is `m7i` at $120, not the $100 box that
won't run. Never score an invalid twin lower; drop it.

ARM is a **hard gate**: a twin is invalid and never emitted if source is x86 and
target is Graviton unless `arch_compatible=true` is explicitly set on that resource.
Default `unknown → do not recommend`. A wrong Graviton rec is the fastest way to lose
credibility.

### 3.2 Bundle-equivalence, not line-item (Decision D-BUNDLE)

Compare **total cost of the whole bundle**, not one piece. When a twin drops something
the source included (local NVMe, bundled IOPS/throughput, bundled network — *any*
attached capability, not only storage), price what you must add back to match it, and
compare full-bundle to full-bundle. Twin price = the twin + whatever re-adds true
equivalence. The migration-effort tag must reflect the re-added work (local disk →
EBS is medium/high, not low), and the perf note must say local-NVMe latency ≠ EBS
latency — flagged, not silently equated.

---

## 4. Tiering — where each service lands

**Easy / do first — compute & storage** (deterministic, well-documented):
- **EBS `gp2→gp3`** — nearly always cheaper at equal-or-better perf (gp3 decouples
  IOPS/throughput from size). Zero-downtime, `migration_effort=none`. Best first demo.
- **EC2 generation bumps** — `m5→m6i/m7i`, `c5→c6i/c7i` — same vCPU/mem, newer gen,
  usually cheaper/hr. In-place, `migration_effort=low`.
- **Graviton** — `m6i→m7g`, `c6i→c7g` where ARM-compatible. Biggest savings; real
  migration (`medium`); gated by `arch_compatible` (§3.1).

**Medium — managed services, one at a time:**
- **RDS / ElastiCache** — documented families and tiers, so twin-finding works, but
  each needs its own availability + engine/license compatibility check (§8).

**Hard / passthrough-with-reason (for now):**
- Anything where AWS doesn't cleanly document perf equivalence, or "equivalent" is
  workload-dependent (Lambda, DynamoDB capacity modes, bespoke services). Mark
  `passthrough` and surface as "not optimized" with a *reason* — never guess.

---

## 5. Provenance travels with every recommendation (Decision D-PROVENANCE)

Each recommendation carries its own story, attached **at the moment the decision is
made** and carried through to the report (retrofitting it later is lossy):
- pricing model assumed (OD, or which SP/RI basis)
- priced-as-of date
- perf-equivalence basis
- confidence tier
- migration effort

**Display (OPEN — for Harsh to refine):** per-row, with heavy detail collapsed. Each
row shows key tags inline as small sortable badges (pricing model, confidence,
migration effort); an expandable detail (hover/click) holds the full justification
(priced-as-of, perf basis, caveats). Pipeline-3 rows carry their own assumption label
("3yr no-upfront SP"). **Do NOT** bury provenance in a single asterisk at top/bottom —
that hides exactly what finance will question. Finance sorts by savings; engineering
sorts by effort; same table serves both.

---

## 6. Locked decisions

| ID | Decision | Rationale |
|----|----------|-----------|
| **D-ENGINE** | One cloud-agnostic core + per-cloud adapters, committed from the start. AWS→AWS and AWS→GCP are configs of one engine, not forks. | If built standalone and "unified later", unification never happens cleanly. |
| **D-IR** | A canonical `ResourceUsage` record is the contract between ingest and every candidate generator. Finalize its shape after studying the AWS CUR schema (see OPEN-IR). | Everything hangs off it; retrofitting fields is painful. |
| **D-GATE** | Twin validity is a gate, not a score. Filter invalid twins (arch first) before ranking. | "Cheapest" must never mean "cheapest but wrong". |
| **D-BUNDLE** | Compare whole-bundle total cost; re-add dropped capabilities (any, not just storage) to the twin price. | Apples-to-apples at the bundle level. |
| **D-PRICING** | Apples-to-apples only: OD-current vs OD-twin, effective/discounted-current vs effective-twin. Never cross bases. Reuse existing `od_basis` policy (§ cur-web `WORKORDER_od_vs_od_sp_ri.md`). | Mixed-basis deltas were the single largest systematic error on enterprise bills. |
| **D-EFFORT** | Migration effort is a small fixed sortable scale: `none` / `low` / `medium` / `high`. | Finance sorts savings; engineering sorts effort; one table, both. |
| **D-CONFIDENCE** | Each rec is tiered `automatic` / `safe` / `needs-review`. | Lets consumers act on the easy 80% now and triage the rest. |
| **D-PROVENANCE** | Provenance attached at decision time, carried to report (§5). | Lossy if retrofitted. |
| **D-ANCHORS** | Every optimization dimension has a feature anchor in an admin-panel registry, controlling **compute** (does the pipeline run this analysis) and **display** (does it show in the report) *independently*. | Compute-for-validation before exposing; per-customer configs without code changes. |
| **D-COVERAGE** | The report always reconciles to 100% of spend. Each resource is `optimized` / `already-optimal` / `passthrough-with-reason`. Nothing silently vanishes. Some services can't be cleanly bucketed — that's an OPEN problem, surfaced, not hidden. | If input is $100k and the report explains $70k, finance can't tell "fine" from "missed". |
| **D-IDEMPOTENT** | If a resource is already on the optimal target (already gp3, already m7g), the generator no-ops and the row shows "already optimal — no action". | Next month's run must not re-nag; "already optimal" must be a real output state, not a vanished row. |
| **D-FRESHNESS** | Every run stamps a "priced-as-of" date; rates sourced from the AWS Price List API, not a hand-maintained table. A plan exists to notice new generations (m8i etc.) so twin tables don't rot. | Stale rates mean every number is quietly wrong. |
| **D-NOISE** | A configurable minimum-savings threshold (absolute or %) filters noise rows. | A $0.40/mo row clutters and hides real wins. |
| **D-PRICING-TRUTH** | Inherit cur-web's law: verify any rate/unit/free-tier fact against the provider's OFFICIAL pricing page; the official page wins over catalog/code/notes; a $0 catalog rate on something billed is a red flag, not a green light. Pin rates with the source URL in a comment. | The provider's own API publishes misleading $0/parity SKUs. |

---

## 7. The column set (report output)

Per resource, reconciling to 100% of spend (D-COVERAGE):
- current service / instance / region / usage-hours / **current effective cost**
- **recommended twin** (Pipeline 1: cheapest-optimal)
- **available twin** (Pipeline 2: cheapest actually offered in-region)
- **cheapest-by-region** (advisory — see below; anchor-gated per D-ANCHORS)
- **discounted twin + basis label** (Pipeline 3)
- **$ saved** (OD basis) and **$ saved (discounted basis)** — never cross bases
- **migration effort** badge (D-EFFORT)
- **confidence** badge (D-CONFIDENCE)
- **status**: optimized / already-optimal / passthrough(reason)
- expandable **provenance** (D-PROVENANCE)

**cheapest-by-region is ADVISORY** (anchor-gated): a region move is NOT a free swap
like gp2→gp3 — it carries data-transfer cost, latency, and sometimes
compliance/data-residency constraints. Label it "theoretical floor if region were
movable", not a recommendation.

---

## 8. Edge cases that prevent WRONG or INVALID recommendations

These are credibility-critical. Ranked by the failure they prevent.

**Prevent WRONG recs (credibility killers):**
1. **ARM as hard gate** (§3.1). x86→Graviton only when `arch_compatible=true`.
   Default unknown → don't recommend.
2. **Instance-store / local-NVMe families have no clean twin.** `i3/i4i/d3/r5d` carry
   physically attached local storage. A "newer gen" twin may drop/change it, silently
   breaking workloads. Passthrough-with-reason, OR apply D-BUNDLE (price the twin +
   equivalent EBS re-added, with latency caveat). Never a bare gen-bump.

**Prevent INVALID recs:**
3. **RDS/ElastiCache engine & license constraints.** RDS twins stay within the same
   engine (Postgres→Postgres). License-bound editions (SQL Server, Oracle BYOL) aren't
   eligible for an arbitrary "cheaper" instance. ElastiCache pins Redis vs Memcached.
   The managed-service generators need an engine/license compatibility check or they
   emit invalid twins.
4. **Burstable (T-family) is a trap.** `t3/t4g` bill CPU credits; effective cost
   includes credit overages that don't show cleanly as instance-hours. Naive twinning
   mis-estimates both current and target cost. Treat carefully or mark advisory.

**Usability polish:**
5. **"Already optimal" is a real output state** (D-IDEMPOTENT).
6. **Savings floor / noise threshold** (D-NOISE).

---

## 9. Suggested sequencing

1. **Finalize canonical `ResourceUsage`** after studying the AWS CUR schema
   (OPEN-IR). Small, unblocks everything.
2. **`aws_same_cloud` generator for EBS `gp2→gp3` only** — ship end-to-end through all
   three pipelines. Fast win, proves the architecture.
3. Add **EC2 gen-bumps + Graviton** (Graviton behind the ARM hard gate).
4. Extend to **RDS**, then **ElastiCache**, each with its own availability + engine/
   license check.
5. **Refactor the existing GCP path onto the adapter interface** — now AWS→AWS and
   AWS→GCP are two configs of one engine; codebases unify. (Harsh's end-state from the
   Slack thread.)

---

## 10. Reuse map — what to port from `cur-web` (aka cur-web-AGY)

Paths are under `cur-web/skill/aws-gcp-cost-projection/` unless noted. Port
deliberately; do not bulk-copy (the GCP coupling will drift).

| What | Source in cur-web | How it changes for AWS→AWS |
|------|-------------------|----------------------------|
| **Ingestion** | `scripts/ingest.py`, `scripts/aws_normalizer.py` | Reuse as-is; emit the canonical `ResourceUsage` IR. Phase 1 is "largely similar". |
| **Canonical normalization** | `aws_normalizer.py` (longest-alias-first, word-boundary short aliases) | Reuse as-is. |
| **Classification** | `scripts/classify_mechanics.py`, `scripts/service_classifier.py` | Reuse to bucket line items (compute/storage/db/...). |
| **Best-fit compute sizer** | `scripts/apply_static_mappings.py`, `family_mapper.py` (`cheapest_in_scope`, `get_gcp_family`, `parse_instance`, spec backfill) | This IS the twin-finder core. Swap GCP family tables for AWS target tables; emit AWS twins. |
| **Spec comparison / never-under-provision** | `spec_match.py`, `capacity_reconciliation` gate in `validate_fix.py` | Reuse the capacity guarantee; note cur-web's own caveat that passthrough rows compare AWS-to-itself (`WORKORDER_capacity_gate_compares_aws_to_itself.md`) — for AWS→AWS this is actually the correct comparison, but keep the gate honest about what it verified. |
| **Candidate pool / tiering** | `scripts/candidate_pool.py`, `candidate_tier.py` | Generalize into the validity-gated candidate generator (§3). |
| **Pricing / rate fill** | `scripts/apply_rates.py`, `resolve_sku.py`, `prefetch_skus.py`, `incremental_rerate.py` | Reuse; point SKU resolution at AWS target catalog. |
| **OD-vs-OD / discounted basis** | `scripts/ingest.py apply_od_basis()`, `projection_view.py`, `WORKORDER_od_vs_od_sp_ri.md` | Reuse the `od_basis` policy wholesale for Pipeline 3 (§2, D-PRICING). Already decided + implemented. |
| **Availability fallback** | `internal/jobs/compute_availability_refresher.go`, `catalog_refresher.go` | Reuse; check AWS in-region offering instead of GCP. |
| **Validate → autofix → gate** | `scripts/validate_fix.py`, `outlier_gate.py`, `passthrough_enforcer.py`, `detect_outliers.py` | Reuse the framework; gates run on post-autofix state. |
| **Passthrough-with-reason** | `scripts/passthrough_reasons.py`, `passthrough_enforcer.py` | Reuse for D-COVERAGE. |
| **Assumptions / config** | `scripts/assumptions.py`, `config_loader.py`, `assumption_domains.py` | Reuse for Pipeline-3 assumption sets and anchors. |
| **Feature anchors / admin** | `internal/jobs/admin_handlers.go`, `internal/db/report_settings.go` | Extend into the anchor registry (D-ANCHORS): per-dimension compute + display toggles. |
| **Report / export** | `scripts/render_report.py`, `export_report.py`, `projection_view.py` | Reuse; add the column set (§7) and per-row provenance badges (§5). |
| **Orchestration / API** | `internal/jobs/orchestrate.go`, `handler.go`; `cmd/` | Reuse the Go shell; the skill is the engine. |
| **Pricing-truth policy** | cur-web `AGENTS.md` §"pricing truth" | Inherit verbatim (D-PRICING-TRUTH). |

**Never port:** `.env`, `*.exe`, `.git`, `node_modules`, `data/skus/*` dumps,
customer bill CSVs, `cur_web.db`. Carry a fresh `.env.example` only.

---

## 11. OPEN — for Harsh and Prashant

These are deliberately unresolved. Weigh in, add possibilities, tweak.

- **OPEN-IR — canonical `ResourceUsage` shape.** Study the AWS CUR schema first, then
  settle a standard record (service, instance, region, usage_hours, effective_cost,
  pricing_model, arch, attached-storage/bundle, …). This is D-IR; the study is the
  prerequisite. (`docs/decisions/canonical-resource-usage.md` has the draft.)
- **OPEN-COVERAGE-GAPS — services that can't reconcile cleanly.** D-COVERAGE wants
  100% accounted, but some services genuinely resist a clean optimized/already-optimal/
  passthrough bucket. Which, and how do we present them honestly? Unsolved — surfaced,
  not hidden.
- **OPEN-PROVENANCE-DISPLAY — §5.** Per-row collapsed-detail is the current lean; is
  there a better UX? Discounted basis differs per row — how best to show it.
- **OPEN-DOCS-MINING — per-service perf/tiering authority.** For each service, which
  AWS docs page is authoritative for performance equivalence and tiering? This is a
  later focused pass; it decides whether finance believes the savings. AWS's own tools
  (Compute Optimizer, Cost Explorer rightsizing) and third parties (CloudHealth,
  Vantage) document some of this — mine later.
- **OPEN-COMPETITIVE — "why us over Compute Optimizer?"** Not now, but it shapes the
  differentiator. Current lean: cross-cloud + same-cloud in ONE engine, with
  explainable gated twins and 100%-coverage reconciliation, is a real answer. For
  Prashant.
- **OPEN-RIGHTSIZING — like-for-like vs rightsizing.** v1 is strictly like-for-like
  (CUR-only, no CloudWatch needed) so it can ship without utilization data. Rightsizing
  (m5.xlarge at 15% CPU → m7i.large) needs CloudWatch and is a later phase. Decision:
  keep v1 like-for-like and SAY SO in the output so nothing is assumed rightsized.
- **OPEN-COMMITMENT-MODELING — recommend SPs/RIs?** The real cheapest answer for a
  steady instance is often a commitment on the *same* box, not a different instance.
  v1 at least *flags* strong RI/SP candidates (Pipeline 3 territory). Full commitment-
  math modeling is a later call. For Prashant.

---

## 12. Working rules for agents in this repo

- Follow **D-PRICING-TRUTH**: verify rates against the official AWS pricing page; pin
  with a source URL comment.
- Respect the **gate-not-score** principle (D-GATE) and **arch-first** filtering.
- Never emit a number without its **provenance** (D-PROVENANCE) or its **basis**
  (D-PRICING).
- Every new optimization dimension ships with a **feature anchor** (D-ANCHORS).
- The report must **reconcile to 100% of spend** (D-COVERAGE).
- When porting from cur-web, port the named file deliberately and strip GCP-target
  coupling; do not bulk-copy.
