# RESEARCH BRIEF — Intra-Cloud-Opt (zero-context agent edition)

You know nothing about this project. This file is everything you need. Read it fully,
then do your assigned research track (§9) and write findings to `docs/research/`.
Do NOT write production code. Do NOT edit AGENTS.md or other existing docs.

---

## 1. What the project is

**Intra-Cloud-Opt** answers: *"What would my AWS bill cost if each resource moved to the
cheapest AWS option that performs the same?"* Examples: EBS `gp2→gp3`, EC2 `m5→m7i`,
`m6i→m7g` (Graviton/ARM), older→newer RDS generations. Strictly **like-for-like**
(no rightsizing; v1 has no CloudWatch/utilization data).

It is the **same-cloud sibling** of an existing product, `cur-web` ("cur-web-AGY"),
which answers *"what would my AWS bill cost on GCP?"*. The long-term goal is ONE
cloud-agnostic engine with per-cloud adapters (AWS→AWS and AWS→GCP are configs of one
engine). Company: Facets (the engineers are Harsh and Prashant).

Repo: `/Users/facets/Desktop/Intra-Cloud-Opt` (git, branch master, scaffold only — no
engine code yet). Read, in order:
1. `AGENTS.md` — the full design blueprint (architecture, 14 locked decisions D-*, edge
   cases, reuse map, OPEN questions). **Authoritative.**
2. `README.md`
3. `adapters/aws/candidate_generator/interface.py` — Twin/CandidateGenerator contract stub
4. `docs/decisions/canonical-resource-usage.md` — draft ingest→generator record
5. `config/anchors/anchors.example.json` — feature-anchor registry example

## 2. Architecture in 60 seconds

```
bill (CUR or flat CSV) → INGEST → canonical ResourceUsage
  → CANDIDATE GENERATOR (emits ONLY valid AWS twins, each with perf-equivalence proof)
  → PRICING (rank valid twins by $)
  → Pipeline 1: cheapest valid twin (ignores availability)
    Pipeline 2: cheapest twin actually offered in the region (fallback to next)
    Pipeline 3: same, on discounted basis (SP/RI vs SP/RI, never crossed with OD)
  → REPORT: current→twin, $ saved, effort, confidence, provenance, reconciles to 100% of spend
```

Non-negotiable principles (details in AGENTS.md §6):
- **Gate, not score:** invalid twins are dropped before ranking; architecture checked
  FIRST. ARM is a hard gate: x86→Graviton only if `arch_compatible=true`; unknown ⇒ no rec.
- **Bundle equivalence:** if a twin drops something (local NVMe, bundled IOPS), price the
  add-back and compare whole bundles.
- **Apples-to-apples pricing:** OD vs OD, discounted vs discounted. Never cross bases.
- **Provenance on every number:** pricing model, priced-as-of date, perf basis,
  confidence (`automatic/safe/needs-review`), effort (`none/low/medium/high`).
- **100% coverage:** each resource is `optimized` / `already-optimal` / `passthrough(reason)`.
- **Pricing truth:** verify every rate/unit/free-tier fact against the OFFICIAL AWS
  pricing page; the official page beats catalogs/code/memory; a $0 rate on something
  billed is a red flag. Pin the source URL.

## 3. The existing engine to learn from (cursory — do not deep-dive unless your track says so)

Two local copies. **Use `cur-web-fresh`** (clean). `cur-web` has uncommitted changes and
is behind origin.
- `/Users/facets/Desktop/cur-web-fresh/AGENTS.md` (pricing-truth policy, passthrough rules)
- `/Users/facets/Desktop/cur-web-fresh/skill/aws-gcp-cost-projection/` — the engine:
  `SKILL.md` (6-phase pipeline, LLM sub-agent-orchestrated), `scripts/` (deterministic
  Python), `data/`, `phases/`, `tests/`.

Key facts from a first skim:
- Pipeline = Ingest → Map → Review → Rate-fill → Outlier triage → Report. Orchestrated
  by an LLM skill with deterministic scripts beneath; Go shell in `internal/jobs/`.
- `scripts/apply_static_mappings.py` (11.8k lines, 115 funcs) is the GCP-coupled sizer.
  `family_mapper.py` is a 73-line re-export shim. NOT a clean library — AGENTS.md §10's
  "swap GCP tables for AWS tables" understates the work; plan is a small NEW
  deterministic generator, borrowing leaf pieces.
- Reusable leaves: `scripts/aws_normalizer.py` (239 lines), `scripts/ingest.py`
  (`apply_od_basis`, `parse_money`, loaders; 3.4k lines), `data/ec2-instance-types.json`
  (1,315 types: vcpus, ram_gb, arch, chip — generated from AWS Price List by
  `scripts/refresh_ec2_specs.py`), `scripts/candidate_tier.py`, `scripts/spec_match.py`,
  `scripts/passthrough_reasons.py`.
- `apply_od_basis` precedence: public_od → reconstructed_resolved → reconstructed_default
  → amortized_fallback (see its docstring in `ingest.py` ~line 57).
- **Input shapes:** (a) flat 6-col AWS Cost Explorer CSV
  (`Service, Region, Custom Usage Type, Description, Usage Quantity, Cost ($)`) — MOST
  COMMON, no resource IDs/arch/vCPU/volume size; (b) raw CUR (50+ cols); (c) PDF bill.
  Example flat row: `Amazon Elastic Compute Cloud,Asia Pacific (Mumbai),APS3-BoxUsage:m6g.4xlarge,"$0.616 per On Demand Linux m6g.4xlarge Instance Hour",720,"443.52"`.
- Customer bill fixtures in cur-web's `tests/corpus` are customer-derived: **never copy
  or quote them.**

## 4. Known tensions already identified (do not re-derive; build on them)

1. Flat bills give aggregate GB-months for EBS, not per-volume size. gp3 needs extra
   provisioned IOPS/throughput only for large gp2 volumes — so `gp2→gp3` cannot be
   `automatic` on flat input without more data. Working position: `safe` + caveat on
   flat input; `automatic` only with CUR resource IDs/volume sizes.
2. Local-NVMe families (`i3/i4i/d3/r5d`) and burstable T-family are traps (AGENTS.md §8).
3. RDS/ElastiCache need engine + license compatibility checks.
4. SP/RI "discounted" is not a lookup; depends on term/payment/coverage.

## 5. Working rules for you

- **Pricing truth:** any number you cite (rates, IOPS limits, free tiers, discount %)
  must come from an official AWS page or the AWS Price List API, with URL + retrieval
  date. If you can't verify, mark `UNVERIFIED` — never state it as fact.
- Separate **verified fact** / **inference** / **opinion** explicitly in all outputs.
- Today's date is 2026-12-09; AWS offerings change — check recency (new generations,
  e.g. m8i/m8g, c8*, r8*) and say which instance generations exist as of now.
- **Privacy:** do not put any customer names, user emails, or repo-internal details into
  web searches or external requests. Search only for public AWS/competitor facts.
- Read-only on the repo except writing your own file(s) under `docs/research/`.
- Be concise and structured: tables, bullet lists, cited URLs. No padding.

## 6. Deliverable format

Write one markdown file per track to `docs/research/<track-id>.md` with:
1. **Summary** (≤10 lines): what we should do/know
2. **Findings** — each tagged `[VERIFIED url, date]`, `[INFERENCE]`, or `[OPINION]`
3. **Impact on the plan** — which AGENTS.md section/decision/OPEN item this confirms,
   contradicts, or refines (quote the ID, e.g. D-GATE, OPEN-IR)
4. **Brainstorm** — ideas/edge cases the blueprint missed, ranked by credibility risk
5. **Open questions for Harsh/Prashant**
6. **Sources** list

Final chat message: ≤15 lines — file path(s) + the 5 most important findings.

## 7. Planned build sequence (context for relevance)

1. Finalize `ResourceUsage` (needs CUR schema study) → 2. AWS Price List catalog into
local DuckDB (priced-as-of stamped) → 3. Vertical slice: EBS gp2→gp3 through all three
pipelines + report + coverage reconciliation → 4. EC2 gen bumps → 5. Graviton behind
ARM gate → 6. RDS, ElastiCache → 7. Refactor GCP path onto the adapter interface.
Stack leaning: Python 3 + DuckDB for core/adapters; Go shell later; v1 fully
deterministic (no LLM).

## 8. Glossary

CUR = AWS Cost & Usage Report. OD = On-Demand. SP = Savings Plan. RI = Reserved Instance.
Twin = a valid same-cloud replacement target. Gate = hard validity filter.
Passthrough = row left unchanged with a stated reason. IR = intermediate record
(`ResourceUsage`). Anchor = admin-panel feature toggle per optimization dimension.

## 9. Research tracks (each agent takes ONE; the launcher tells you which)

### Track A — `A-cur-schema-and-ir`  (resolves OPEN-IR)
- Study the AWS CUR (legacy CUR and CUR 2.0 / Data Exports) schema and the flat Cost
  Explorer CSV. For each draft field in `canonical-resource-usage.md`, give the exact
  source column(s) in BOTH shapes, nullability, and how to derive it when absent.
- How do you reliably identify, from usage_type/operation/description strings: EC2
  instance type, OS/tenancy/license, EBS volume type (gp2/gp3/io1/io2/st1/sc1), RDS
  engine/edition/deployment, ElastiCache engine? Give the regex/parse rules + gotchas
  (regional prefixes like `APS3-`, `EBS:VolumeUsage.gp2`, `BoxUsage` vs `SpotUsage`,
  `HeavyUsage`, DedicatedUsage, etc.).
- How do SP/RI/Spot/credits/refunds/EDP-discount appear in line items, and how to get a
  correct public-OD basis and amortized cost? (feeds D-PRICING / `od_basis`)
- Propose a final `ResourceUsage` field list with a `data_richness` concept
  (flat vs CUR) and which twins each richness level can support.
- Brainstorm: what in CUR breaks naive per-resource aggregation (tags, line-item types,
  usage across month boundaries, multi-account, currency, discounts)?

### Track B — `B-ebs-ec2-equivalence`  (resolves the easy tier + OPEN-DOCS-MINING for it)
- **EBS gp2→gp3:** exact official pricing model (per GB, IOPS above baseline, MB/s above
  baseline), baseline IOPS/throughput for both, gp2 burst-credit and size-based IOPS
  rules, when gp3 is NOT cheaper or NOT equal-perf, size limits, region differences,
  migration mechanics (Elastic Volumes) and risks. Also io1→io2 / io2 Block Express,
  st1/sc1, snapshots — which are safe twins, which are not.
- **EC2:** authoritative AWS source for performance equivalence between generations;
  current generation map (m/c/r/t/… families across x86 Intel/AMD and Graviton, as of
  2026-12); how to detect "newer gen is cheaper" in the Price List rather than assume;
  AMD (`m6a`/`m7a`) vs Intel twins; network/EBS-bandwidth differences; ENA/NVMe/AMI/
  virtualization (Nitro) compatibility gotchas; local-NVMe families and what a D-BUNDLE
  add-back would really cost; burstable T-family credit billing in CUR.
- **Graviton:** what AWS says about compatibility/migration effort; how to estimate
  `arch_compatible` from available signals (AMI arch, OS, software) — or whether it
  must always be a customer-asserted input; licensing/OS cost differences (Windows,
  RHEL, SQL Server aren't on Graviton etc.).
- **AWS Price List API:** exact endpoints/format for bulk download (EC2, EBS, RDS) and
  per-region offer files, how to read per-region instance availability, size of files,
  update cadence, how to detect new SKUs (D-FRESHNESS). Quote real field names.
- Produce a **rule table** draft for `adapters/aws/rules/`: source → valid targets,
  conditions, effort, confidence, caveats, each with its official URL.

### Track C — `C-managed-db-and-commitments`  (RDS/ElastiCache + Pipeline 3)
- RDS: engine-by-engine (MySQL, MariaDB, PostgreSQL, Aurora MySQL/PG, Oracle, SQL
  Server) instance-class generation paths, Graviton (`db.m6g/m7g/r6g/r7g`) availability
  per engine/version, license-included vs BYOL constraints, Multi-AZ/deployment
  variants, storage types (gp2→gp3 for RDS has different thresholds!), Extended
  Support charges for old engine versions (a real cost trap), Aurora I/O-Optimized vs
  Standard. What are the twin rules and what must stay passthrough?
- ElastiCache: Redis/Valkey/Memcached; node-type generations; Graviton nodes; Valkey
  pricing vs Redis; reserved nodes; Serverless vs node-based.
- Pipeline 3: how SP (Compute/EC2 Instance), RI (standard/convertible, term, payment
  option, regional/zonal), and Spot actually appear in CUR; how to compare twin vs
  current on a discounted basis without inventing rates; what assumption set must be
  stamped; whether "discounted twin" should even be computed per-row or at portfolio
  level (brainstorm + recommendation). Include the SP/RI "twin loses its commitment"
  trap: moving a covered m5 to m7g can strand an EC2 Instance SP — how to flag.
- OPEN-COMMITMENT-MODELING: minimum viable "flag strong RI/SP candidate" heuristic using
  CUR-only data.

### Track D — `D-competitive-and-product`  (resolves OPEN-COMPETITIVE, OPEN-COVERAGE-GAPS,
OPEN-PROVENANCE-DISPLAY)
- What do AWS Compute Optimizer, Cost Explorer rightsizing, Trusted Advisor, and cost-
  optimization tooling (Vantage, CloudHealth, nOps, ProsperOps, Cast AI, Spot/NetApp,
  Cloudability, etc.) actually recommend for gp2→gp3, gen bumps, Graviton, RDS? How do
  they handle arch gating, bundles, confidence, effort, provenance? What do users
  complain about (wrong recs, trust)? Public docs/blogs/reviews only.
- Where is our differentiator real (gated twins + 100% reconciliation + cross-cloud in
  one engine) vs. overclaimed? Be blunt.
- Which AWS services resist clean `optimized/already-optimal/passthrough` bucketing
  (data transfer, support, tax, marketplace, Lambda, DynamoDB, S3 tiers, NAT, CloudWatch…)?
  Propose a bucket taxonomy for 100% coverage incl. a "not-a-resource" bucket.
- Provenance/confidence/effort display: 2–3 concrete UX options for the per-row table
  (finance sorts by $, engineering by effort), with trade-offs.
- Brainstorm: other like-for-like same-cloud wins the blueprint omits (e.g. NAT gateway
  vs endpoints, S3 storage class, CloudWatch log retention, idle EIPs/unattached EBS,
  old-gen RDS Extended Support, gp3 on RDS, Aurora I/O-Optimized, Graviton Lambda).
  Rank by (savings × safety × detectability-from-CUR-only).

### Track E — `E-cur-web-port-audit`  (resolves AGENTS.md §10 reuse map accuracy)
Read `/Users/facets/Desktop/cur-web-fresh/skill/aws-gcp-cost-projection/` code directly.
For each row of AGENTS.md §10, verify it against the real files: what does the file
actually do, its size/dependencies (DuckDB tables, config files, GCP imports), and give a
verdict: `port as-is` / `port with surgery (list it)` / `rewrite (reuse idea only)` /
`skip`. Pay special attention to: `ingest.py` (what is separable), `apply_od_basis`,
`aws_normalizer.py`, `candidate_tier.py`/`candidate_pool.py`/`spec_match.py`,
`validate_fix.py` gate framework, `passthrough_reasons.py` isolation rules (cur-web
AGENTS.md says do NOT add a parallel passthrough pipeline), `assumptions.py`, the Go
`admin_handlers.go`/`report_settings.go` anchor plumbing. Output a **port order** with
effort estimates and a list of hidden GCP coupling and LLM-in-the-loop dependencies.
Do not copy customer data.
