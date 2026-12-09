# CLOUD AGENT PROMPT — Intra-Cloud-Opt research & brainstorming

**You are a research agent with NO access to any repository or local file.** Everything
you need about the project and about its sibling codebase (`cur-web`) is inside THIS
document. Do not ask to open repos; do not assume files exist beyond what is quoted
here. Your tools are web search / web fetch / your own reasoning. Your job is to do the
research tracks in Part 4 and return structured findings (Part 5) — **as your final
message in this conversation** (there is no filesystem to write to; if you do have one,
also save each track as `<track-id>.md`).

Do NOT write production code. Where something here says "see file X", the relevant part
is quoted in the appendices.

---

## PART 1 — What the project is

**Intra-Cloud-Opt** answers: *"What would my AWS bill cost if each resource moved to the
cheapest AWS option that performs the same?"* Examples: EBS `gp2→gp3`, EC2 `m5→m7i`,
`m6i→m7g` (Graviton/ARM), older→newer RDS generations. v1 is strictly **like-for-like**
(no rightsizing; no CloudWatch/utilization data — CUR/bill data only).

It is the **same-cloud sibling** of an existing internal product, **cur-web**
(a.k.a. "cur-web-AGY"), which answers *"what would my AWS bill cost on GCP?"*. The
long-term goal is ONE cloud-agnostic engine with per-cloud adapters (AWS→AWS and
AWS→GCP are configs of one engine, not forks). Company: Facets. Engineers: Harsh and
Prashant. Today is 2026-12-09.

Current repo state: a scaffold + blueprint only (directories, an interface stub, a draft
ingest record, an anchor-registry example). No engine code yet. The authoritative design
doc is `AGENTS.md`, reproduced in **Appendix A**.

## PART 2 — What the cur-web engine is (you cannot see it; this is the digest)

cur-web is a working product that projects an AWS bill onto GCP, line item by line item.
Facts established by a code skim:

**Shape**
- A Python "skill" (`skill/aws-gcp-cost-projection/`) orchestrated by an LLM with
  sub-agents, running a six-phase pipeline: **1 Ingestion → 2 Mapping (4–5 parallel
  mappers: compute / managed-db / networking / storage-analytics / misc) → 3 Review
  (fresh sub-agent challenges picks) → 4 Rate-fill → 5 Outlier triage → 6 Report
  (MD + HTML).** Deterministic Python scripts sit underneath the LLM phases. A Go shell
  (`internal/jobs/`: orchestrate.go, handler.go, admin_handlers.go, catalog and
  compute-availability refreshers, `internal/db/report_settings.go`) runs jobs and
  serves an admin panel. Data lives in DuckDB. Two checkouts exist; the clean one has
  non-pipeline files stripped.
- Report shows three GCP totals: On-Demand, 1-yr CUD, 3-yr CUD, per line item.
- Scope rule: the whole input file is in scope; never ask the user to pick a month or
  service subset.

**Input shapes (all valid; never reject the first)**
1. **Flat AWS Cost Explorer Detail Report CSV** — 6 columns:
   `Service, Region, Custom Usage Type, Description, Usage Quantity, Cost ($)`.
   **Most common.** Example row:
   `Amazon Elastic Compute Cloud,Asia Pacific (Mumbai),APS3-BoxUsage:m6g.4xlarge,"$0.616 per On Demand Linux m6g.4xlarge Instance Hour",720,"443.52"`.
   No resource IDs, no arch/vCPU columns, no per-volume sizes; EBS is aggregate GB-months.
2. **Raw AWS CUR** — 50+ columns (`lineItem/*`, `product/*`, `pricing/*`,
   `reservation/*`, `savingsPlan/*`), CSV/parquet/gzip/directory of part files.
3. **AWS console PDF bill** (converted via pdftotext).
Foreign-cloud, corrupt, or unknown-structure files fail; everything else loads.

**Key scripts and what they really are (sizes approximate)**
| Script | Reality |
|---|---|
| `ingest.py` (3.4k lines) | Loaders (CSV/Excel/PDF/CUR), `parse_money`, region-name resolution, currency detection, faithfulness checks (sum reconciles to input), unit-price outlier detection, and **`apply_od_basis`** (below). Partly separable. |
| `aws_normalizer.py` (239) | Canonical AWS service-name normalization: longest-alias-first, word-boundary matching for short aliases. Small, clean, reusable. |
| `apply_static_mappings.py` (11.8k lines, ~115 funcs) | The GCP-coupled mapper/sizer: family selection (`cheapest_in_scope`, `parse_instance`, spec backfill from EC2 type table), mappers for compute/ARM/burstable/Windows/GPU/DB. **NOT a clean library.** |
| `family_mapper.py` (73) | Just a re-export shim over the above. |
| `candidate_pool.py` (~770) / `candidate_tier.py` (~160) | Candidate pool from a families YAML; hard-constraint filter; **tiering PERFECT / EQUIVALENT / COMPROMISE / UNSUPPORTED** where the engine always prefers the best tier even if a lower tier is cheaper (prevents "Compromise beats Perfect because cheaper"). |
| `spec_match.py` (~90) | `meets_or_exceeds(aws_spec, target_spec)` — canonical "is the target at least as capable on every field both provide": numeric keys vcpu, ram_gb, iops, throughput_mbps; exact-match keys arch, burstable, storage_tier, ha_topology; keys missing on target are reported `unchecked`, not failed. |
| `validate_fix.py` (2.5k) + gates | validate → autofix → gate framework with a reconciliation guarantee and a `capacity_reconciliation` gate. Known caveat: for passthrough rows the gate compares AWS to itself (fine for AWS→AWS but must stay honest about what it verified). |
| `passthrough_reasons.py` + `data/passthrough_reasons.json` | Closed enum of passthrough reasons, each `kind ∈ {intentional, defect}`; fallback `unclassified`. |
| `ec2-instance-types.json` | 1,315 EC2 types → vcpus, ram_gb, arch, chip; generated from the AWS Price List by a refresh script. |
| `instance-specs.json` | Spec tables (ElastiCache RAM, Redshift slot map), maintained by editing JSON, no Python changes. |
| `assumptions.py`, `config_loader.py`, `assumption_domains.py` | Portfolio assumption sets (RI/SP/spot discount %, etc.). |
| `projection_view.py`, `render_report.py` (2.6k), `export_report.py` | Report rendering/export. |

**`apply_od_basis` (the most valuable reuse; the OD-vs-OD decision)**
Stamps `aws_od_cost`, `sp_ri_discount_pct`, `od_basis` on every line item so comparisons
are apples-to-apples. Precedence:
1. `public_od` — real `publicOnDemandCost` on the row, or genuine on-demand usage.
2. `reconstructed_resolved` — row carries rate equivalents (public_on_demand_rate vs
   effective/savings_plan_rate) or is covered by a commitment (SavingsPlanARN /
   ReservationARN) whose effective discount was derived from covered usage vs public-OD
   totals.
3. `reconstructed_default` — no public OD or resolvable commitment rate; rebuilt from
   PORTFOLIO-DEFAULT assumptions (`aws_ri_1yr_discount_pct` default 0.38,
   `aws_ri_3yr_discount_pct` 0.52, `aws_sp_discount_pct` 0.30, `aws_spot_discount_pct`
   0.70).
4. `amortized_fallback` — nothing derivable; `aws_od_cost` = billed amortized cost; no
   rate invented.
Motivation: "mixed-basis deltas were the single largest systematic error on enterprise
bills."

**cur-web operating policies we inherit**
- **Pricing truth (verbatim essence):** before trusting any rate/unit/free-tier/billing
  fact — from a catalog, SKU dump, code comment, or prior note — verify it against the
  provider's OFFICIAL pricing page (e.g. aws.amazon.com/ebs/pricing,
  aws.amazon.com/ec2/pricing). The official page wins. When pinning a rate in code, cite
  the URL in a comment. The provider's own API can publish $0 or misleading SKUs (GCP
  published inter-zone egress as $0.00 alongside a $0.01/GiB SKU; the real bill is
  $0.01/GiB). **A $0 catalog rate on something the provider demonstrably charges for is
  a red flag, not a green light.** This is a verification duty, not a refetch duty.
- **Passthrough-reason pipeline is ISOLATED:** one source of truth for reasons (the
  enum), stamped at mapping time by the mapper that knows why, forced ones by an
  enforcer, validated at merge (an LLM-authored row may never self-declare an
  intentional passthrough). Do NOT add a parallel reason-stamping mechanism. The
  customer-facing note text is output-only and must never be read to make decisions —
  decisions use structured fields.
- Customer bill fixtures exist in its test corpus; they are customer data and are
  **never** to be copied or quoted.

**What this implies for Intra-Cloud-Opt (conclusions already drawn — build on them)**
- AGENTS.md §10 says "swap GCP family tables for AWS target tables". That understates
  the work: the sizer is an 11.8k-line GCP-coupled file. The plan is a **small new
  deterministic candidate generator**, borrowing leaf pieces/ideas (normalizer,
  `apply_od_basis`, EC2 spec table, tiering concept, `meets_or_exceeds` concept,
  passthrough-reason enum), not porting the sizer.
- v1 is deterministic: no LLM in the loop for the generator, pricing or gates.
- Flat-CSV input limits what can be recommended with confidence (see Part 3 #1).

## PART 3 — Tensions already identified (don't re-derive; build on them)

1. EBS on a flat bill = aggregate GB-months, no per-volume size. gp3 needs extra
   provisioned IOPS/throughput only for large gp2 volumes → `gp2→gp3` cannot be
   `automatic` on flat input. Working position: `safe` + caveat on flat input;
   `automatic` only with CUR resource IDs/volume sizes.
2. Local-NVMe families (`i3/i4i/d3/r5d`) and burstable T-family are traps (App. A §8).
3. RDS/ElastiCache need engine + license compatibility checks.
4. SP/RI "discounted" is not a lookup; depends on term/payment/coverage.
5. Planned build order: finalize `ResourceUsage` → AWS Price List catalog in local
   DuckDB (priced-as-of stamped) → vertical slice EBS gp2→gp3 through all 3 pipelines +
   report + 100% coverage reconciliation → EC2 gen bumps → Graviton behind ARM gate →
   RDS, ElastiCache → refactor GCP path onto the adapter interface. Stack leaning:
   Python 3 + DuckDB core; Go shell later.

## PART 4 — Research tracks (the launcher tells you which to run; default: all, in order)

### Track A — `A-cur-schema-and-ir` (resolves OPEN-IR)
- Study the AWS CUR (legacy CUR and CUR 2.0 / Data Exports) schema and the flat Cost
  Explorer CSV. For each draft field in Appendix C, give the exact source column(s) in
  BOTH shapes, nullability, and how to derive it when absent.
- How to reliably identify from usage_type/operation/description strings: EC2 instance
  type, OS/tenancy/license, EBS volume type (gp2/gp3/io1/io2/st1/sc1), RDS
  engine/edition/deployment, ElastiCache engine. Give parse rules + gotchas (regional
  prefixes like `APS3-`, `EBS:VolumeUsage.gp2`, `BoxUsage` vs `SpotUsage`, `HeavyUsage`,
  `DedicatedUsage`, …).
- How SP/RI/Spot/credits/refunds/EDP discounts appear in line items; how to get a
  correct public-OD basis and amortized cost (feeds D-PRICING / `od_basis` above).
- Propose a final `ResourceUsage` field list with a `data_richness` concept (flat vs
  CUR) and which twins each richness level can support.
- Brainstorm what in CUR breaks naive per-resource aggregation (tags, line-item types,
  month-boundary usage, multi-account, currency, discounts).

### Track B — `B-ebs-ec2-equivalence` (easy tier + OPEN-DOCS-MINING for it)
- **EBS gp2→gp3:** official pricing model (per GB, IOPS above baseline, MB/s above
  baseline), baselines for both, gp2 burst-credit and size-based IOPS rules, when gp3 is
  NOT cheaper or NOT equal-perf, size limits, regional differences, migration mechanics
  (Elastic Volumes) and risks. Also io1→io2 / io2 Block Express, st1/sc1, snapshots —
  which are safe twins, which not.
- **EC2:** authoritative AWS source for cross-generation performance equivalence;
  current generation map (m/c/r/t/… across Intel/AMD/Graviton **as of 2026-12** —
  check for m8*/c8*/r8* etc.); how to detect "newer gen is cheaper" from the Price List
  rather than assume; AMD vs Intel twins; network/EBS-bandwidth differences;
  ENA/NVMe/AMI/Nitro compatibility gotchas; local-NVMe families and what a bundle
  add-back (EBS to replace local disk) would really cost; T-family credit billing in CUR.
- **Graviton:** AWS's compatibility/migration guidance; whether `arch_compatible` can
  be inferred (AMI arch, OS, software) or must always be customer-asserted; OS/licence
  limits (Windows, RHEL, SQL Server etc.).
- **AWS Price List API:** exact bulk-download endpoints/format (EC2, EBS, RDS),
  per-region offer files, how to read per-region instance availability, file sizes,
  update cadence, how to detect new SKUs. Quote real field names.
- Produce a **rule table** draft: source → valid targets, conditions, effort,
  confidence, caveats, each with its official URL.

### Track C — `C-managed-db-and-commitments`
- RDS by engine (MySQL, MariaDB, PostgreSQL, Aurora MySQL/PG, Oracle, SQL Server):
  instance-class generation paths, Graviton availability per engine/version,
  license-included vs BYOL, Multi-AZ variants, storage types (RDS gp2→gp3 thresholds
  differ), **Extended Support charges** for old engine versions, Aurora I/O-Optimized
  vs Standard. Which twin rules are valid; what must stay passthrough.
- ElastiCache: Redis/Valkey/Memcached, node generations, Graviton nodes, Valkey vs
  Redis pricing, reserved nodes, Serverless vs node-based.
- Pipeline 3: how SP (Compute / EC2 Instance), RI (standard/convertible, term, payment,
  regional/zonal) and Spot appear in CUR; how to compare twin vs current on a
  discounted basis without inventing rates; what assumption set must be stamped;
  whether "discounted twin" should be per-row or portfolio-level (recommend). Include
  the trap that moving a covered m5→m7g can strand an EC2-Instance SP — how to flag.
- OPEN-COMMITMENT-MODELING: a minimum-viable "flag strong RI/SP candidate" heuristic
  using CUR-only data.

### Track D — `D-competitive-and-product`
- What do AWS Compute Optimizer, Cost Explorer rightsizing, Trusted Advisor, Vantage,
  CloudHealth, nOps, ProsperOps, Cast AI, Spot/NetApp, Cloudability etc. recommend for
  gp2→gp3, gen bumps, Graviton, RDS? How do they handle arch gating, bundles,
  confidence, effort, provenance? Common complaints (wrong recs, trust)? Public
  docs/blogs/reviews only.
- Where is our differentiator real (gated twins + 100% reconciliation + cross-cloud in
  one engine) vs overclaimed? Be blunt. (OPEN-COMPETITIVE)
- Which AWS services resist clean `optimized / already-optimal / passthrough` bucketing
  (data transfer, support, tax, marketplace, Lambda, DynamoDB, S3 tiers, NAT,
  CloudWatch …)? Propose a bucket taxonomy for 100% coverage including a
  "not-a-resource" bucket. (OPEN-COVERAGE-GAPS)
- 2–3 concrete UX options for the per-row provenance/confidence/effort display
  (finance sorts by $, engineering by effort), with trade-offs. (OPEN-PROVENANCE-DISPLAY)
- Brainstorm other like-for-like same-cloud wins the blueprint omits (NAT gateway vs
  endpoints, S3 storage class, CloudWatch log retention, idle EIPs/unattached EBS,
  RDS Extended Support, RDS gp3, Aurora I/O-Optimized, Graviton Lambda …). Rank by
  savings × safety × detectability-from-CUR-only.

### Track E — `E-design-critique` (replaces a code audit you can't do)
Critique the blueprint (Appendix A) and the cur-web digest (Part 2) as a skeptical
staff engineer. Find: internal contradictions, decisions that will not survive flat-CSV
input, places where "deterministic v1, no LLM" breaks, risks in the D-* decisions,
missing decisions, and the 5 riskiest assumptions with how to test each cheaply. Also
propose the smallest end-to-end demo that would convince finance and engineering.

## PART 5 — Rules and output format

**Rules**
- **Pricing truth:** every number you cite (rates, IOPS/throughput limits, free tiers,
  discount %) must come from an official AWS page or the AWS Price List API, with URL
  and retrieval date. Unverifiable → label `UNVERIFIED`. Never present memory as fact.
- Tag every finding: `[VERIFIED url, date]`, `[INFERENCE]`, or `[OPINION]`.
- Check recency (it is 2026-12-09; AWS changes constantly). State which generations,
  features and prices you confirmed as current.
- **Privacy:** web searches/requests must contain only public AWS/competitor concepts.
  Never include company names, people, internal project names (cur-web, Intra-Cloud-Opt),
  or any text from this document's internal sections in a search query or request.
- Don't invent facts about cur-web beyond Part 2; if you need one, list it under
  "Open questions".
- Be concise and structured: tables, bullets, cited URLs, no padding.

**Per-track output**
1. **Summary** (≤10 lines)
2. **Findings** (each tagged as above)
3. **Impact on the plan** — which AGENTS.md section / decision ID / OPEN item this
   confirms, contradicts or refines
4. **Brainstorm** — missed ideas/edge cases ranked by credibility risk
5. **Open questions for Harsh/Prashant**
6. **Sources**
End with a ≤15-line cross-track digest: the 5 most important findings.

## PART 6 — Glossary
CUR = AWS Cost & Usage Report. OD = On-Demand. SP = Savings Plan. RI = Reserved
Instance. Twin = valid same-cloud replacement target. Gate = hard validity filter.
Passthrough = row left unchanged with a stated reason. IR = intermediate record
(`ResourceUsage`). Anchor = admin-panel feature toggle per optimization dimension.
EDP = enterprise discount program.

---

# APPENDIX A — AGENTS.md (authoritative blueprint, verbatim)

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

---

# APPENDIX B — Candidate generator interface stub (adapters/aws/candidate_generator/interface.py, verbatim)

```python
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
```

---

# APPENDIX C — Draft canonical ResourceUsage (docs/decisions/canonical-resource-usage.md, verbatim)

# Canonical `ResourceUsage` — draft (D-IR / OPEN-IR)

The contract between ingestion and every candidate generator. **This is a draft.**
Per D-IR, finalize the shape *after* studying the AWS CUR schema — do not freeze it
from this draft alone. Fields below are the minimum the three-pipeline model and the
candidate generator need.

> Study first: AWS CUR columns (`lineItem/*`, `product/*`, `pricing/*`,
> `reservation/*`, `savingsPlan/*`). Map each field below to its CUR source before
> locking.

## Draft fields

| Field | Meaning | Likely CUR source |
|-------|---------|-------------------|
| `line_item_id` | Stable key for the resource/line | `identity/LineItemId` |
| `service` | Canonical service (post-normalizer) | `product/ProductName` + normalizer |
| `resource_type` | e.g. `ec2-instance`, `ebs-volume`, `rds-instance` | derived from product/usage_type |
| `instance_type` | e.g. `m5.xlarge`, `gp2` | `product/instanceType`, usage_type |
| `region` | AWS region | `product/region` / `lineItem/AvailabilityZone` |
| `usage_hours` | Billable usage quantity | `lineItem/UsageAmount` |
| `current_effective_cost` | What they actually pay (amortized if SP/RI) | `lineItem/UnblendedCost` / amortized |
| `public_on_demand_cost` | List OD cost when present (basis anchor) | `pricing/publicOnDemandCost` |
| `pricing_model` | `on_demand` / `savings_plan` / `reserved` / `spot` | `lineItem/LineItemType`, `pricing/term` |
| `od_basis` | `public_od` / `reconstructed` / `reconstructed_default` / `amortized_fallback` | computed (reuse cur-web `apply_od_basis`) |
| `sp_ri_discount_pct` | Per-SP/RI granularity, NOT bill-wide avg | joined from SP/RI rows |
| `arch` | `x86` / `arm` | `product/processorArchitecture` / instance family |
| `arch_compatible` | Workload runs on ARM? default `unknown` | external/assumption; gates Graviton (§3.1) |
| `vcpus`, `memory_gb` | For spec comparison / sizing | `product/vcpu`, `product/memory` |
| `attached_storage` | Local NVMe / bundled capability descriptor | product attrs; drives D-BUNDLE |
| `baseline_iops`, `baseline_throughput` | For EBS/volume equivalence | product attrs |
| `engine` | RDS/ElastiCache engine (Postgres, Redis, …) | `product/databaseEngine` |
| `license` | License model (BYOL, included, SQL Server, …) | `product/licenseModel` |
| `is_workload` | Excludes taxes, support, marketplace | classifier |

## Why these specific fields

- `od_basis` + `sp_ri_discount_pct` + `public_on_demand_cost` → enables **D-PRICING**
  apples-to-apples (reuses cur-web's decided policy).
- `arch` + `arch_compatible` → enables the **ARM hard gate** (§3.1).
- `attached_storage` + `baseline_iops`/`throughput` → enables **D-BUNDLE** equivalence.
- `engine` + `license` → enables RDS/ElastiCache validity checks (§8).
- `is_workload` → enables **D-COVERAGE** reconciliation.

## Open

- Exact CUR→field mapping (OPEN-IR) — needs the schema study.
- Whether `attached_storage` is one descriptor or a sub-record (multiple local disks).
- How PDF/aggregated bills (no per-row CUR columns) populate `od_basis` — cur-web
  already handles this via `amortized_fallback`; inherit it.

---

# APPENDIX D — Feature-anchor registry example (config/anchors/anchors.example.json, verbatim)

```json
{
  "_comment": "Feature-anchor registry (D-ANCHORS). Each optimization dimension declares an anchor controlling COMPUTE (does the pipeline run this analysis) and DISPLAY (does it show in the report) INDEPENDENTLY. Lives in the admin panel; per-customer overrides allowed without code changes. This is an EXAMPLE shape — wire it to internal/db/report_settings.go on port.",
  "anchors": [
    {
      "id": "ebs_gp2_to_gp3",
      "label": "EBS gp2 to gp3",
      "compute": true,
      "display": true,
      "default_confidence": "automatic",
      "default_migration_effort": "none"
    },
    {
      "id": "ec2_generation_bump",
      "label": "EC2 generation upgrade (m5 to m7i, etc.)",
      "compute": true,
      "display": true,
      "default_confidence": "safe",
      "default_migration_effort": "low"
    },
    {
      "id": "ec2_graviton",
      "label": "EC2 Graviton (x86 to ARM)",
      "compute": true,
      "display": true,
      "default_confidence": "needs-review",
      "default_migration_effort": "medium",
      "_note": "Hard-gated by arch_compatible on the resource (AGENTS.md §3.1)."
    },
    {
      "id": "cheapest_by_region",
      "label": "Cheapest-by-region (advisory)",
      "compute": false,
      "display": false,
      "_note": "ADVISORY only — region move carries data-transfer/latency/residency constraints. Off by default; enable per-customer."
    },
    {
      "id": "rds_optimize",
      "label": "RDS instance optimization",
      "compute": false,
      "display": false,
      "_note": "Needs engine/license compatibility check before enabling (AGENTS.md §8)."
    },
    {
      "id": "elasticache_optimize",
      "label": "ElastiCache node optimization",
      "compute": false,
      "display": false
    },
    {
      "id": "ri_sp_candidate_flag",
      "label": "Flag strong RI/SP candidates (Pipeline 3)",
      "compute": true,
      "display": true,
      "_note": "v1 flags candidates; full commitment-math modeling is OPEN-COMMITMENT-MODELING."
    }
  ],
  "savings_noise_threshold": {
    "_comment": "D-NOISE: suppress rows below this. Either absolute monthly $ or percent of current cost.",
    "absolute_usd_per_month": 1.0,
    "percent_of_current": 0.5
  }
}
```
