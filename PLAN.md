# PLAN — Intra-Cloud-Opt

> **One line:** take an AWS bill, and for every resource find the cheapest *AWS* option
> that performs the same (e.g. `gp2→gp3`, older→cheaper EC2 family, Graviton) —
> never recommending something that could break the workload, and always accounting for
> 100% of the bill.

This plan merges three things: the blueprint ([AGENTS.md](AGENTS.md)), a skim of the
sibling `cur-web` engine, and the research round (CUR schema, EBS/EC2 equivalence,
managed DBs and commitments, competitors, design critique). Diagrams are Mermaid
(renders on GitHub and in VS Code with a Mermaid preview extension); each has a short
text explanation so it also reads without rendering.

**Status:** planning. No engine code exists yet. Repo has a scaffold plus **draft design
artifacts** from two research rounds (see §16): a schema draft, an EC2 equivalence table
and a synthetic test fixture. None of it is wired to code.

**Scope right now:** AWS→AWS only. The long-term design is cloud-agnostic (D-ENGINE), but
no GCP adapter is built and `cur-web` is not touched until Step 8.

**How to trust the numbers in here:** prices and limits quoted below came from the
research round, which cross-checked them against AWS pages. Before any figure is pinned
in code it must be re-verified against the official AWS pricing page or Price List
(rule D-PRICING-TRUTH). Treat figures here as *planning values*, not constants.

---

## 1. The problem in plain words

| Product | Question it answers | Status |
|---|---|---|
| `cur-web` (existing) | "What would my AWS bill cost on **GCP**?" | Working |
| **Intra-Cloud-Opt** (this repo) | "What would my AWS bill cost if each resource moved to the cheapest **AWS** option that performs the same?" | Planning |

Strictly **like-for-like**: we do not rightsize (no CPU/memory utilisation data in v1).
`m5.xlarge` stays 4 vCPU / 16 GB; we only find a cheaper equivalent target. The report
must say so, so nobody assumes it was rightsized.

Long-term: one cloud-agnostic engine, with AWS→AWS and AWS→GCP as two configurations of it.
For now it is "cloud-agnostic by design, AWS-only in practice": we build the AWS adapter,
keep the core free of AWS-only assumptions where that costs nothing, and find out what
leaked in when `cur-web` is refactored onto the interface (Step 8).

---

## 2. The big picture

```mermaid
flowchart LR
    A["Bill input<br/>CUR / flat CSV / PDF"] --> R0["ROUTE DETECT<br/>source cloud, services,<br/>target + mode, supported?"]
    R0 --> B["INGEST<br/>parse + normalize"]
    B --> C["ResourceUsage<br/>canonical record"]
    C --> D["CANDIDATE GENERATOR<br/>emits only VALID twins<br/>(the new component)"]
    D --> E["PRICING<br/>AWS Price List, region-keyed"]
    E --> F1["Pipeline 1<br/>cheapest valid twin"]
    E --> F2["Pipeline 2<br/>cheapest twin actually<br/>offered in the region"]
    E --> F3["Pipeline 3<br/>discounted basis<br/>SP/RI vs SP/RI"]
    F1 --> G["REPORT<br/>current → twin, $ saved,<br/>effort, confidence, provenance,<br/>reconciles to 100% of spend"]
    F2 --> G
    F3 --> G
```

**Read it as:** bill in → one standard record per resource → generator proposes only
valid replacements → price them → resolve three ways → one report where every dollar of
the bill has a status.

What is **new** vs `cur-web`: only the candidate generator (it emits AWS targets instead
of GCP ones, each with a proof of equivalence). Ingest, pricing, validation gates and
report plumbing are reused or adapted.

---

## 3. The core rules (the non-negotiables)

```mermaid
flowchart TD
    R["Resource"] --> Q1{"Architecture<br/>compatible?<br/>x86 to ARM needs<br/>arch_compatible=true"}
    Q1 -- "no / unknown" --> X["DROP twin<br/>(never scored lower, never shown as saving)"]
    Q1 -- yes --> Q2{"Engine / licence<br/>compatible?<br/>RDS, ElastiCache"}
    Q2 -- no --> X
    Q2 -- yes --> Q3{"Capacity equivalent?<br/>vCPU, memory, IOPS,<br/>network at least equal"}
    Q3 -- no --> X
    Q3 -- yes --> Q4{"Twin drops something?<br/>local NVMe, IOPS,<br/>licence"}
    Q4 -- yes --> B["Price the add-back<br/>compare whole bundle"]
    Q4 -- no --> V["VALID twin"]
    B --> V
    V --> RANK["Rank valid twins by price"]
```

| Rule | Meaning |
|---|---|
| **Gate, not score** | A twin is valid or it is not emitted. "Cheapest" can never mean "cheapest but wrong". |
| **Arch first** | x86→Graviton only if the customer asserts `arch_compatible=true`. Unknown means no recommendation. |
| **Bundle equivalence** | If a twin loses a capability (local disk, bundled IOPS, licence), price what replaces it and compare full bundles. |
| **Apples to apples** | On-Demand vs On-Demand; discounted vs discounted. Never cross bases. |
| **Provenance on every number** | pricing basis, priced-as-of date, perf basis, confidence, effort. |
| **100% coverage** | Every dollar lands in a bucket with a status. Nothing silently disappears. |
| **Pricing truth** | Verify rates on the official AWS page; pin with a URL; a $0 rate on something billed is a red flag. |

---

## 4. What the research changed (read this — it differs from AGENTS.md)

| # | AGENTS.md said | Research found | What we do |
|---|---|---|---|
| 1 | Newer EC2 generations are "usually cheaper per hour" | Not true in 2026 for same-size instances: m5 = m6i < m7i < m8i; Graviton also rises each generation. AWS's gain is price-*performance*, which needs rightsizing (out of scope). | **Rank by Price List price, never by generation.** Real like-for-like wins: previous-gen exits (m4/c4/r4/t2), Intel→AMD 6th gen, t3→t3a, Graviton (gated). Expect many "already optimal". |
| 2 | `gp2→gp3` always cheaper, `automatic` | Never more expensive at *equal sustained performance* in us-east-1, but savings are about 5–20% by volume size, not a flat 20%. gp3 throughput is $0.04/MiB/s-month in us-east-1 (the $0.06 on the pricing page is an unnamed-region example); the Price List publishes it per GiBps-month, so divide by 1024. | Flat bill: `safe` + a savings **range**. CUR with per-volume IDs: `automatic`. |
| 3 | Pipeline 3 reuses `od_basis` wholesale | EC2 Instance SPs, Standard RIs and RDS/ElastiCache RIs are tied to a family, so the discount does **not** follow a twin. Compute SP and Convertible RI do. Database SP covers Gen 7+ only. | Pipeline 3 is redesigned (§7). Deferred out of the first slice. |
| 4 | Input is per-resource CUR | The most common flat CSV has no date, account, unit, resource ID, or known cost basis. | Add `data_richness` levels; confidence is **capped** by richness (§6). |
| 5 | Generator returns `list[Twin]` | An empty list can't say *why* (already optimal? no rule? gated?). | Return a typed `CandidateResult` with a reason and the rejected candidates (§8). |
| 6 | "gp3 / m7g = already optimal" | gp3a/io2a (adaptive volumes, GA 2026-11-30) and m8*/m9g exist. | "Already optimal" means "no cheaper valid twin under rule-set version X". |
| 7 | Sizer is "the twin-finder core, swap tables" | cur-web's sizer is an 11.8k-line GCP-coupled file, and parts of the pipeline are LLM-driven. | Write a **small new deterministic generator**; borrow leaf pieces only. v1 uses no LLM. |
| 8 | Differentiator: better recommendations | AWS Cost Optimization Hub and Compute Optimizer already do these for free, utilisation-aware and discount-aware. | Position as: bill-only (no IAM access), every dollar accounted for, fair AWS baseline for the GCP comparison. |

**Follow-up round (2026-12-09) added:**

| # | Finding | What we do |
|---|---|---|
| 9 | **RDS gp3 is price-neutral on storage** in us-east-1 ($0.115/GB-mo Single-AZ and $0.23 Multi-AZ for both gp2 and gp3). The 20% EBS discount does not carry over, and gp3 adds charges when IOPS or throughput is provisioned above baseline. | RDS gp2→gp3 is **not** a saving rule. Price per region from the catalog; never assume parity or a discount. |
| 10 | EBS gp3 throughput: us-east-1 is $0.04/MiB/s-month (confirmed from AWS's pricing JSON). Exactly $0.06 exists only in US Local Zones. Some Local Zones publish throughput already per MiB/s under the same "per GiBps" key. | Normalise by ÷1024 **with a sanity gate** (result must be about 0.3–0.7 × the gp3 $/GB); otherwise flag `price_unit_anomaly`. Never fall back from a Local Zone to its parent region. |
| 11 | **Same-size EC2 reversals** exist: c6a < c5a, r8i-flex < r7i, c7i-flex < c5. | The equivalence table says which families may be compared; **price decides at run time**. Nothing in the table encodes "cheaper". |
| 12 | **Generation downgrades are never twins** (e.g. m7i→m6a), because per-core speed is not a checked dimension. | Reject with `GENERATION_DOWNGRADE`. This is why most m7/m8/Graviton rows end up already-optimal on x86. |
| 13 | **Physical cores is a required dimension.** AMD 7th/8th gen and Graviton count 1 vCPU = 1 core; Intel and AMD up to 6th gen count 1 vCPU = 1 thread. | Thread→core is valid; core→thread is rejected (m7a→m7i would halve real cores). One exception, t2, at `needs-review`. |
| 14 | **`-flex` is never an automatic twin** of a non-flex source: 95% sustained CPU and roughly half the EBS/network baseline. It would otherwise win on price. | Opt-in anchor `ec2_flex_variant`, off by default, capped at `needs-review`. |
| 15 | **m5a fails the EBS gate for m5** (1,085 vs 1,150 Mbps baseline) although it is cheaper. c5a/r5a may too. | Baselines are capped checks at run time; the open check is listed in the table. |
| 16 | **Network-enhanced sources (m5n/c5n/r5n)** hard-gate on network baseline. | Only n-variants (m6in etc.) or gated c6gn/c7gn qualify. |
| 17 | **Effort scale:** AWS's COH rates Nitro→Nitro EC2 upgrades Medium, Xen→Nitro High, Graviton High (Very high if workload unknown). AGENTS.md says `low` for generation bumps. | Draft table follows COH and carries the COH label for display. **Needs a decision (Step 0).** |
| 18 | **AWS tools show Graviton recommendations even when the workload is unknown**, just at higher effort. | Our hard ARM gate is deliberately stricter than both AWS tools. A documented position, not an error. |
| 19 | **Pipeline 3, worked by hand** on three commitment-covered m5.xlarge rows: the true saving depends on whether *other* usage can absorb the freed commitment (see §7). | Per-row P3 numbers are rate-level only; no dollar figure until the portfolio pass runs. |
| 20 | **CUR 2.0 `product` map keys** (`database_engine`, `cache_engine`, `operating_system`, `license_model`, `engine_major_version`, `extended_support_pricing_year`, ...) are known from AWS sample code (Cloud Intelligence Dashboards), not from the dictionary page. | Use them, but confirm against one real CUR 2.0 file. |
| 21 | Public IPv4 tokens `PublicIPv4:InUseAddress` / `IdleAddress` are official. Savings Plans codes: Compute SP `AWSComputeSavingsPlan`, Database SP `AWSDatabaseSavingsPlans` (plural, existence-probed only). | Pin in code with source URLs. Treat unknown SP offering types as generic and log them. |

---

## 5. Where each AWS service lands

```mermaid
flowchart LR
    subgraph easy["Do first"]
      E1["EBS gp2 to gp3"]
      E2["EC2 twins ranked by price"]
      E3["Graviton, behind ARM gate"]
    end
    subgraph flags["Bill-only flags, cheap and safe"]
      F1["RDS / ElastiCache<br/>Extended Support"]
      F2["Aurora I/O-Optimized<br/>break-even"]
      F3["Public IPv4 / idle EIP"]
      F4["Redis OSS to Valkey<br/>needs-review"]
    end
    subgraph medium["Later, one at a time"]
      M1["RDS twins<br/>engine + version + licence gates"]
      M2["ElastiCache twins"]
    end
    subgraph pass["Passthrough with a reason"]
      P1["Lambda, DynamoDB, S3 tiers"]
      P2["Local-NVMe families, T-family"]
      P3["Spot, Marketplace, data transfer"]
    end
```

- **Do first:** deterministic and well documented.
- **Bill-only flags:** not twins; they are detectable from line items and carry real money.
- **Medium:** need an engine *version* gate, and CUR has no version column, so most are `needs-review`.
- **Passthrough:** stated reason, never a guess.

---

## 6. Input quality sets how confident we can be

```mermaid
flowchart TD
    L0["L0 aggregate<br/>PDF / service totals"] --> L1["L1 flat CSV<br/>usage type, region, qty, cost"]
    L1 --> L2["L2 CUR, no resource IDs<br/>+ operation, product attrs, SP/RI columns"]
    L2 --> L3["L3 CUR with resource IDs<br/>+ per-volume size, per-instance hours"]
```

| Level | What twins it can support |
|---|---|
| **L0** | None. Coverage-only rows with reason `insufficient_detail`. |
| **L1** | `gp2→gp3` as `safe` with a savings *range*. EC2 same-arch twins `safe` only for plain Linux; else `needs-review`. No Pipeline 3 per row. |
| **L2** | EC2 twins `safe` (OS/licence from the operation code). RDS/ElastiCache `safe` only if engine columns present. `gp2→gp3` still `safe`. |
| **L3** | `gp2→gp3` `automatic` per volume. Bundle priced per resource. Stranded-commitment checks per ARN. |

Rule: `confidence = min(rule confidence, richness cap)`.

### 6.1 Input formats and the ingest ladder

"CUR" is a report type, not a file format, and it has several versions. Expect all of these
(AWS details below are from memory or from the research; confirm against current AWS docs):

| Input | Variants to handle |
|---|---|
| Legacy CUR | CSV (gzip or plain), Parquet; CSV headers like `lineItem/UsageType`, Athena names like `line_item_usage_type` |
| CUR 2.0 (Data Exports) | CSV or Parquet; snake_case names; `product`, `discount` and similar as map columns |
| FOCUS export | AWS Data Exports can also emit a FOCUS-format export (a vendor-neutral schema); version to confirm |
| Cost Explorer or console CSV | Different shape (for example columns are costs, rows are time) |
| Flat or custom CSV | The 6-column file, reseller or internal tool exports, anything else |
| PDF invoices | L0 only (coverage rows, no twins) |

```mermaid
flowchart TD
    F["Input file"] --> D1{"Detect format<br/>csv / csv.gz / parquet / pdf"}
    D1 --> D2{"Known schema?<br/>legacy CUR, CUR 2.0,<br/>FOCUS, flat 6-column"}
    D2 -- yes --> M1["Deterministic mapper<br/>to ResourceUsage"]
    D2 -- no --> LLM["LLM mapping fallback<br/>proposes column mapping only"]
    LLM --> V{"Deterministic checks pass?<br/>sums reconcile, units sane,<br/>required fields present"}
    V -- yes --> M2["Apply mapping<br/>stamp mapping_source=llm<br/>cap confidence, ask for review"]
    V -- no --> FAIL["Reject with a reason<br/>say what is missing<br/>never guess"]
    M1 --> RU["ResourceUsage + data_richness"]
    M2 --> RU
```

**LLM fallback rules** (this narrows the earlier "no LLM in v1" to: no LLM in
recommendations, pricing or gates):
- The LLM only **proposes a column mapping** (which column is cost, usage type, region,
  quantity, and so on). It never produces numbers, twins or savings.
- Every proposed mapping is **checked deterministically**: summed cost equals the file's
  own total, quantities and units are plausible, required fields are present. A mapping
  that fails is rejected, not repaired.
- A mapped file is stamped `mapping_source=llm` and its `data_richness` is capped (at most
  L1 until a human confirms the mapping). A confirmed mapping is saved per source and
  reused without the LLM.
- Send only the **header and a few sample rows**, redacted of account IDs and resource
  IDs where possible. Customer bills must not leave the environment unredacted; decide
  the policy with Prashant before wiring any external model.
- Record the model, prompt version and the mapping in the run's provenance so a run can be
  reproduced.

**What cur-web already has** (read in `cur-web-fresh`, branch `agy-new`; code read only,
not run; confirm the `AGY` branch separately):
- `scripts/schema_mapper.py` is a **prototype, not wired into cur-web's pipeline**. It
  matches columns with a deterministic alias table first, sends only the unresolved
  columns (names, a profile, 3 samples) to the model in one call, then verifies each
  proposed mapping against the column's real values and rejects failures. This is the
  design above; **borrow its approach and code** instead of starting from scratch.
- `ingest.py` (`_try_llm_normalization`) plus `prepare_ingest_fallback.py` is the fallback
  that **is** wired. When every parser fails it sends about 12k characters of a raw-file
  preview to the `agy` CLI and has the model **rewrite the whole file** into the 6-column
  CSV. **We deliberately do not reuse this path**: the model would produce the numbers,
  and in the code I read nothing reconciles the rewrite against the original totals.
- Non-AWS files (GCP, Azure and so on) are rejected up front with a structural-failure
  exit and no LLM attempt. Keep that behaviour: the fallback must not turn the wrong
  kind of file into a bill.

---

## 7. The three pipelines, and why Pipeline 3 is the hard one

```mermaid
flowchart TD
    T["Valid twins, priced"] --> P1["P1: cheapest valid twin<br/>(source region)"]
    T --> P2["P2: cheapest twin offered<br/>in region, else next cheapest"]
    T --> P3{"P3: is the row covered<br/>by a commitment?"}
    P3 -- "Compute SP /<br/>Convertible RI" --> FOLLOW["Discount follows the twin<br/>price twin at SP rate"]
    P3 -- "EC2 Instance SP /<br/>Standard RI /<br/>RDS or ElastiCache RI" --> STRAND["Commitment STRANDS<br/>twin priced at OD<br/>+ unused commitment shown<br/>as negative line"]
    P3 -- "Database SP" --> GEN["Follows only to Gen 7+<br/>twin may newly qualify"]
    FOLLOW --> POOL["Portfolio pass:<br/>re-run coverage per commitment<br/>before any discounted total"]
    STRAND --> POOL
    GEN --> POOL
```

Rules for Pipeline 3:
- Stamp an assumption label on every number (term, payment, plan type, source).
- Each row carries `commitment_follows ∈ {follows, follows_if_gen7plus, strands, exchangeable}`.
- Never show a discounted total without the portfolio pass.
- P1/P2/P3 savings are **alternatives, never added together**. One chosen action per row.

**Worked example (follow-up round, §H1 of the research doc).** One m5.xlarge covered by
each commitment type, moved to m6a (On-Demand saving +$14.02/mo). Commitment rates in the
example are illustrative placeholders, not AWS prices.

| Commitment | Realised saving now, no other usage to absorb | With other usage to absorb | After the commitment ends |
|---|---|---|---|
| Compute SP | **$0** (freed commitment sits unused) | $14.02 | about $9.81 |
| EC2 Instance SP | **−$126** (plan keeps billing, twin billed at OD) | $14.02 | about $9.11 |
| Standard RI | **−$126** | $14.02 | about $8.69 |

Consequences:
- A row-local engine **cannot** produce a correct P3 number. The portfolio pass is mandatory
  and the report must say which absorption state it assumed.
- For family-locked commitments the honest output is a **date** ("move at or after
  `arn_end`") plus the re-commit figure, not a present-month saving.
- Flat CSV input cannot see coverage at all, so `commitment_follows` is unknowable there.
- Member-account CUR cannot decide absorption; label it `payer_view_missing`.
- Run any "buy a commitment" flag *after* the portfolio pass, or the same freed
  commitment is counted twice.

**Plan:** the first vertical slice runs P1 and P2 on On-Demand only. P3 comes after this redesign.

---

## 8. The generator contract (what the code will look like)

```mermaid
flowchart LR
    RU["ResourceUsage<br/>+ context: catalog, region,<br/>anchors, assumptions"] --> GEN["generate_candidates"]
    GEN --> CR["CandidateResult<br/>status<br/>passthrough_reason (enum)<br/>twins[]<br/>rejected[] with potential $"]
    CR --> PR["Pricing engine<br/>adds price, provenance"]
    PR --> PT["PricedTwin<br/>unit price, quantity, total,<br/>rule_id + version,<br/>catalog version, priced_as_of"]
```

- `status` ∈ `optimized`, `already-optimal`, `passthrough`, `gated`, `not-a-resource`.
- `rejected[]` records "considered m7g, rejected: arch unknown, potential $X" — shown
  separately, **never** added to savings. This is both an audit trail and the pitch for
  supplying `arch_compatible`.
- Perf proofs are structured (`{rule_id, compared fields, unchecked fields}`), not free text.
- The generator is price-free; pricing attaches prices afterwards.
- Gates return pass / fail / **unknown**; unknown means not emitted, but recorded.

---

## 9. Coverage: every dollar gets a bucket

```mermaid
flowchart TD
    BILL["Whole bill, signed amounts"] --> B1["B1 resource-twinnable<br/>optimized / already-optimal / gated"]
    BILL --> B2["B2 resource, no rule yet<br/>passthrough: no-rule-yet"]
    BILL --> B3["B3 usage-priced service<br/>passthrough: usage-priced"]
    BILL --> B4["B4 network / data transfer<br/>passthrough: architecture-dependent"]
    BILL --> B5["B5 commitment ledger<br/>RI/SP fees, negation, covered usage"]
    BILL --> B6["B6 not a resource<br/>tax, support, marketplace"]
    BILL --> B7["B7 adjustments<br/>credits, refunds, discounts, EDP"]
    BILL --> B8["B8 unclassified<br/>defect, surfaced loudly"]
```

Invariant: `sum(all buckets, signed) == input total`, to the cent. Report two coverage
numbers: "classified at all" and "actionable" (B1 with a status). A report that says
100% while B2–B4 hold 60% of spend is reconciled but nearly empty, so show both.

---

## 10. The build plan

```mermaid
flowchart TD
    S0["Step 0<br/>Lock decisions<br/>about 1 day"] --> S0b["Step 0b<br/>Route detection<br/>about 2 days"]
    S0b --> S1["Step 1<br/>ResourceUsage + ingest<br/>about 3 days"]
    S1 --> S2["Step 2<br/>AWS Price List catalog<br/>about 2 days"]
    S2 --> S3["Step 3<br/>Vertical slice: gp2 to gp3<br/>P1 + P2, OD basis<br/>+ coverage report<br/>about 1 week"]
    S3 --> S4["Step 4<br/>Bill-only flags<br/>Extended Support, IPv4, Aurora I/O<br/>about 1 week"]
    S4 --> S5["Step 5<br/>EC2 twins ranked by price<br/>then Graviton behind the gate<br/>about 1 week"]
    S5 --> S6["Step 6<br/>Pipeline 3 redesign<br/>commitment follows + portfolio pass"]
    S6 --> S7["Step 7<br/>RDS, then ElastiCache twins"]
    S7 --> S8["Step 8<br/>Move the GCP path onto<br/>the adapter interface"]
```

Time estimates are rough guesses, not commitments.

### Step 0 — Lock decisions

| Decision | Recommended default |
|---|---|
| Input support in v1 | Flat CSV and CUR, both into `ResourceUsage` with a `data_richness` flag |
| How to reuse cur-web | Copy named leaf files with a header comment recording the source commit; no submodule |
| LLM in v1? | Only as an **input-mapping fallback** for files that don't match a known schema (§6.1). Generator, pricing, gates and every number stay deterministic. Needs a data-handling policy first |
| Stack | Python 3 + DuckDB for core and adapters; Go shell later |
| `arch_compatible` input path | Decide: customer sheet, tags, or per account. Until decided, Graviton rows are "gated, not counted" |
| Effort labels | **Recommended:** follow COH (EC2 upgrade Medium, Xen→Nitro High, Graviton High, EBS gp2→gp3 Low), carrying the COH label for display. This overrides AGENTS.md's `low` for generation bumps. The EC2 draft table already assumes it |
| Intel→AMD at `needs-review` | Accept: it carries most x86 savings, but ISA extensions and ISV licensing are invisible on a bill |
| t2 core→thread exception | Keep at `needs-review`, or send t2 to passthrough |
| Tie tolerance | 1% of the cheapest twin (draft). Interacts with D-NOISE: c5a→c6a saves 0.6% and falls below any sensible threshold |
| Vendor-switch anchor | Intel↔AMD under `ec2_generation_bump`, or a new `ec2_vendor_switch` anchor; and add `ec2_flex_variant` (off) |
| Flat-bill cost basis | Find out whether `Cost ($)` is unblended, amortized or net; refuse to compare across bases |
| Currency | USD only in v1, or add an FX stamp |

### Step 0b — Route detection: which cloud, which services, from where to where

Today cur-web only half does this: `_reject_non_aws` in `ingest.py` recognises Azure, GCP,
OCI and VMware files by column names, but only to reject them. There is no positive "this
is an AWS bill" step and no notion of a target (GCP is hard-coded). The engine needs one,
because the same bill can mean different jobs.

**Route detection is two stages with a gate between them, because not every field can be
known before ingest.** Source cloud can be read from the file header. Services need the
normalizer, which is ingest-side.

```mermaid
flowchart LR
    F["File"] --> S1["Stage 1: SNIFF<br/>header / first KB only<br/>no parsing"]
    U["User input<br/>mode, target_cloud"] --> G
    S1 --> G["GATE<br/>(source, mode, target)<br/>in supported-routes table?"]
    G -->|no| X["Stop with reason"]
    G -->|yes| I["INGEST<br/>+ normalize"]
    I --> S2["Stage 2: RESOLVE<br/>services, spend share,<br/>per-service supported"]
    S2 --> RR["RouteRecord<br/>stamped on the run"]
```

| Field | Stage | Meaning | Where it comes from |
|---|---|---|---|
| `source_cloud` | sniff | aws, gcp, azure, oci, unknown | Column names, header preamble, first-column markers, PDF text. Carries the **evidence** and a confidence, not just a label. |
| `input_format` | sniff | csv, gzip-csv, parquet, pdf, unknown | Magic bytes and extension. Feeds the §6.1 ingest ladder. |
| `cost_basis_hint` | sniff | unblended / amortized / net / unknown | Column names only (for example `lineItem/UnblendedCost`). The flat CSV stays `unknown` until the owner says. Every spend figure in stage 2 carries it (D-PRICING). |
| `mode` | gate | `optimize` (same cloud) or `migrate` (to another cloud) | **User input.** A bill only shows where you are today, never where you want to go. Default `optimize`. |
| `target_cloud` | gate | For `optimize` it equals the source. For `migrate`, the chosen cloud. | User input, validated against what the engine supports. Never inferred. |
| `supported` | gate, then resolve | Route-level yes/no with a reason (gate); per-service yes/no with a reason (resolve) | A supported-routes table. This engine: AWS to AWS only. AWS to GCP stays in cur-web until Step 8, so the gate reports it as unsupported here. |
| `services` | resolve | Which services appear, with spend, basis and share of the bill | Existing normalisation: `aws_normalizer.py`, `service_classifier.py`, product-code tables. Same coverage buckets as §9. |

Rules:
- Sniff reads bytes, not rows. It must be cheap enough to run on a multi-GB CUR before
  deciding to ingest it. It is fully deterministic: **no LLM in route detection**.
- An unsupported or ambiguous route **stops at the gate with a clear reason**, not a
  failure halfway. Example: "GCP bill with mode optimize: not supported yet."
- **Unknown or non-AWS source stops with no LLM attempt**, keeping cur-web's behaviour
  (§6.1): the fallback must not turn the wrong kind of file into a bill. The §6.1 mapping
  fallback only applies after sniff says AWS (or a human confirms it), and only to map
  columns, never to pick a route.
- Stage 2 never changes `source_cloud`, `mode` or `target_cloud`. If the data contradicts
  the sniff (an "AWS" file full of GCP SKUs), stop and report the conflict.
- The route record decides which adapter runs (D-ENGINE): rules, catalog, availability
  and the report wording all follow `target_cloud`.
- Per-service `supported` feeds D-COVERAGE: an unsupported service becomes
  `passthrough(reason)`, not a dropped row. Reasons are enums for decisions; text is
  display-only. Service shares sum to 100% of spend.
- **Not in scope: choosing the best target cloud.** "Give us what you have, we pick the
  best cloud" is a placement recommender. It needs a cross-cloud parity definition and
  more than one target adapter. It can later sit on top: run `migrate` against each
  supported target and rank the results. The route record does not need to change for it.
- **Schema:** [core/schema/route_record.py](core/schema/route_record.py).
- **Fixtures:** `tests/fixtures/route_sniff/`. Synthetic, header-only, invented IDs. No
  customer data (AGENTS.md §10 "never port" list).
- **Done when:** fixtures for an AWS CUR, the flat CSV, a PDF, and one each of GCP, Azure
  and OCI exports all produce the correct sniff result, and the gate returns the correct
  route record or a clear unsupported message.

### Step 1 — `ResourceUsage` and ingest
- Finalize the record as a dataclass in `core/schema/`, starting from
  [canonical-resource-usage.md](docs/decisions/canonical-resource-usage.md).
- Fields to add beyond the draft: `data_richness`, `grain`, `resource_key` (CUR's
  `identity_line_item_id` is not stable across reports), `usage_unit`, `period`,
  `account_id`, `currency`, `tenancy`, `commitment_*`, and **split cost** into
  unblended / amortized / net plus `cost_basis_of_input`.
- Build the ingest ladder from §6.1: format detection (csv, gzip, parquet), schema
  detection (legacy CUR, CUR 2.0, FOCUS, flat), a deterministic mapper per known schema,
  and the validated LLM mapping fallback for the rest. Ship the deterministic mappers
  first; the fallback can follow once there are real sample files to test it on.
- `arch` comes from an instance-type table, not `processorArchitecture` (which only says
  32-bit/64-bit).
- Parse usage types with the official region-prefix table (`EU` has no digit, data
  transfer carries two prefixes, us-east-1 may have none), not a generic regex.
- Port leaf pieces from `cur-web-fresh`: `aws_normalizer.py`, `parse_money`,
  `apply_od_basis`, and the EC2 type table `ec2-instance-types.json`.
- Start from the draft types in
  [schemas_draft.py](adapters/aws/candidate_generator/schemas_draft.py) (enums for
  richness, confidence, effort, passthrough reasons, rejection gates, caveat codes).
  It supersedes the `list[Twin]` stub in `interface.py` once reviewed.
- Test against [tests/corpus/synthetic_month/](tests/corpus/synthetic_month/): a flat and a
  CUR 2.0 version of the same month, with expected statuses per row.
- **Done when:** fixtures load and the sum of cost equals the input total
  ($1,947.06 for the synthetic month, both shapes).

### Step 2 — AWS Price List catalog
- Pull bulk Price List JSON for EC2, EBS and RDS into local DuckDB.
- Stamp `priced_as_of` and the catalog version on every row.
- Normalize units (gp3 throughput: GiBps-month → MiB/s-month).
- Filter to one SKU per price: `capacitystatus=Used`, `tenancy=Shared`,
  `preInstalledSw=NA`, plus OS and licence.
- Add a check that fails on a $0 rate for anything billed.
- **Done when:** a rate lookup returns one price with a source URL and date.

### Step 3 — Vertical slice: `gp2→gp3`
- Generator, pricing, ranking, report, and the 8-bucket coverage reconciliation.
- Flat input shows a savings **range**; L3 shows a point figure per volume.
- Idempotence: an already-gp3 row reads `already-optimal`.
- **Done when:**
  1. totals reconcile to the cent;
  2. savings match a hand calculation from the official pricing page;
  3. a re-run on a "post-migration" bill produces no new recommendations;
  4. two runs with the same catalog and rule version are byte-identical.

### Step 4 — Bill-only flags
RDS Extended Support (MySQL 8.0 entered it 2026-08-01), Aurora I/O-Optimized break-even,
public IPv4 / idle EIP. These are flags and advisories, not twins.

### Step 5 — EC2
- Rules as versioned data tables: allowed twin families, SMT/core semantics,
  `-flex` handling (half the EBS/network baseline), explicit tie-break policy. A draft
  exists: [ec2_equivalence_table.draft.yaml](adapters/aws/rules/ec2_equivalence_table.draft.yaml)
  (M, C, R, T and local-disk families, xlarge evidence, rows marked verified or partial).
  Tie-break order: gates first, price second, then same vendor, nearest generation, lowest
  effort, highest confidence, lexical.
- Exclusions: local-NVMe families, T-family credits, Spot, Marketplace, Dedicated Hosts → passthrough.
- Graviton only after `arch_compatible` has an input path.

### Steps 6–8
Pipeline 3 after the redesign; RDS and ElastiCache each with engine, version and
licence gates; then refactor the GCP path onto the same interface.

---

## 11. Decisions and rules from AGENTS.md that stay locked

D-ENGINE, D-IR, D-GATE, D-BUNDLE, D-PRICING, D-EFFORT, D-CONFIDENCE, D-PROVENANCE,
D-ANCHORS, D-COVERAGE, D-IDEMPOTENT, D-FRESHNESS, D-NOISE, D-PRICING-TRUTH. Full text in
[AGENTS.md](AGENTS.md) §6. The research suggests small amendments:

| Decision | Amendment |
|---|---|
| D-IDEMPOTENT | "Already optimal" = no valid twin saves more than the threshold under rule-set version X; re-nag only when the version changes, and say why. |
| D-CONFIDENCE | Function of (rule, data richness), not a constant per anchor. |
| D-COVERAGE | Status per pipeline, plus `optimized_below_threshold`, `dimension_disabled`, `gated_potential` (display-only). |
| D-ANCHORS | Anchor off → status `dimension_disabled`; totals always cover the computed set. |
| D-FRESHNESS vs D-PRICING-TRUTH | Define precedence: runtime reads the catalog; a pinned override table (URL + date) wins; a weekly diff flags disagreements. |
| D-ENGINE | Commit to the *interface* now with a contract test a toy GCP adapter can satisfy. |

---

## 12. Biggest risks

| Risk | Why it matters | Cheap test |
|---|---|---|
| Flat-bill cost basis unknown | D-PRICING can't be verified if one side's basis is unknown | Export the same month as a flat CSV and a CUR from a sandbox account; compare |
| Phantom savings from price drift | Bill-period prices vs today's catalog on a file with no date | Show "price drift" as its own line |
| Summing alternatives | P1 + P3 or gen-bump + Graviton added into one headline | One chosen action per row; alternatives displayed, not summed |
| Recommending a move off a family-locked commitment | Gross saving shown while the commitment keeps billing | Pipeline 3 redesign |
| `arch_compatible` has no input path | Graviton ships at $0 | Mock the report with a "gated potential" column and show it to users |
| LLM mapping a column wrongly | A wrong mapping (say, amortized read as unblended) silently corrupts every number | Mapping only; deterministic reconciliation before use; confidence capped; human confirmation saved per source |
| Customer data sent to an external model | Bills are sensitive | Headers and redacted samples only; decide the policy before any external call |
| Description-text parsing drift | AWS warns text changes; rows silently fall to passthrough | Track the optimized share as a KPI |
| Price List unit traps | gp3 throughput published per GiBps (÷1024), some Local Zones already per MiBps, per-IO vs per-million, duplicate keys, unlabelled SKUs that collide on value | Sanity gate after normalising; dedupe on SKU/rateCode; resolve SKUs by attribute, never by price |
| Pinned numbers from an undocumented endpoint | The EC2 reference prices and EBS rates came from AWS's static pricing JSON, not the documented Price List API | Pin from the Price List before use; treat the JSON as a cross-check only |
| Gated potential mistaken for savings | Graviton and Valkey rows show a potential ($95.95 in the fixture) | Display-only column, excluded from every total; assert it in tests |

---

## 13. How to enter the project

### Repo map

```text
Intra-Cloud-Opt/
├── AGENTS.md                      design blueprint (authoritative rules)
├── PLAN.md                        this file
├── README.md
├── adapters/
│   ├── aws/
│   │   ├── candidate_generator/   interface.py (stub), schemas_draft.py (draft types)
│   │   ├── rules/                 ec2_equivalence_table.draft.yaml (draft rule data)
│   │   └── availability/          in-region offering checks
│   └── gcp/                       later
├── core/
│   ├── schema/                    ResourceUsage
│   ├── ingest/                    CUR / CSV / PDF loaders
│   ├── pricing/                   Price List catalog
│   ├── resolution/                three pipelines + ranking
│   └── report/                    table + coverage reconciliation
├── config/anchors/                feature anchors (compute vs display toggles)
├── docs/
│   ├── decisions/                 canonical-resource-usage.md (draft)
│   ├── workorders/                RESEARCH_BRIEF.md, CLOUD_AGENT_PROMPT.md
│   └── research/                  all-tracks research + follow-up (Q1–Q8, price values,
│                                  schema/EC2 notes, Pipeline 3 worked example, coverage)
└── tests/corpus/
    └── synthetic_month/           flat + CUR 2.0 fixture and expected output (synthetic only)
```

### First day
1. Read [AGENTS.md](AGENTS.md) top to bottom, then this file's §4 (what changed).
2. Read the follow-up research in `docs/research/Intra-Cloud-Opt-followup-Q1-13.md`, at
   least sections H1 (Pipeline 3), H2 (fixture) and H3 (coverage), then skim the draft
   schema and EC2 table.
3. Skim `cur-web-fresh` (not `cur-web`, which has uncommitted changes and is behind
   origin): `skill/aws-gcp-cost-projection/SKILL.md`, then `scripts/ingest.py`
   (`apply_od_basis`), `scripts/aws_normalizer.py`, `data/ec2-instance-types.json`.
4. Settle the Step 0 decisions with Prashant.
5. Start Step 1 with the smallest first change: the `ResourceUsage` dataclass plus a
   usage-type parser with tests, using **synthetic** rows.

### Ground rules while building
- Verify every rate against the official AWS page and pin it with a URL comment.
- No number without its basis and provenance.
- Every new optimization dimension ships with a feature anchor.
- Never copy customer bills or `.env`/`*.db`/SKU dumps from cur-web.
- Port a named file deliberately; strip GCP coupling; record the source commit.
- Don't add a second mechanism for passthrough reasons; extend the existing closed-enum approach.

---

## 14. Open items still unresolved

- **Where the flat CSV comes from and which cost basis it uses.** The follow-up checked
  every AWS export it could find: none has these six columns, and "Custom Usage Type"
  appears in no AWS page. Origin is probably a third-party tool or a hand-built export.
  Ask the data owner; treat it as L1 with unknown basis until told.
- How the user states the route (`mode` and `target_cloud`): a UI choice, an API field, or
  inferred from the account setup? Lean: explicit field, default `optimize`, never inferred.
  And which routes are supported on day one (Step 0b).
- One-page list of every open question, split by who can answer, and what cur-web already
  answers: [docs/workorders/OPEN_QUESTIONS.md](docs/workorders/OPEN_QUESTIONS.md).
- **Where did the 6-column file come from, and is its cost unblended, amortized or net?**
  The note was written by Arnav (all cur-web commits are his). cur-web's SKILL.md calls it the "flat AWS Cost Explorer Detail Report" and says it is
  the most common input. That is the project's own name; the research found no AWS
  export with these exact columns. The author can tell us the source and the cost basis.
- Which non-standard inputs to expect and which CUR versions customers have. Ask for a
  few real samples of each; they size the mapper and test the LLM fallback.
- Data-handling policy for the LLM mapping fallback (which model, what may be sent).
- How `arch_compatible` is supplied (still open).
- Whether Extended Support / IPv4 / Aurora I/O flags belong in v1 (the fixture assumes
  Extended Support is in; the Extended Support per-vCPU rates were not found, so the
  bill's own line is the price).
- Effort-scale alignment: draft follows AWS COH; needs a decision (Step 0).
- A local audit of the cur-web code (the research could not read the repo).
- Still `UNVERIFIED`, confirm against one real CUR 2.0 file: `database_edition` key
  spelling, value sets for `deployment_option`, whether `engine_major_version` is
  populated on Extended Support rows, the full RDS Extended Support usage-type string,
  ElastiCache Extended Support token (no lead at all), RDS `Multi-AZUsage` and
  `Multi-AZClusterUsage` (third-party only; note abbreviated sizes like `db.r5.xl`),
  Aurora I/O-Optimized tokens, ElastiCache `NodeUsage`, EC2/RDS `CPUCredits`, gp3a/io2a
  tokens and rates (nothing found anywhere), exact Lambda ARM tokens, Database SP CUR
  offering-type string, RDS gp3 throughput unit.
- Still unverified in the EC2 draft table: SMT for m4/c4/r4, t2 credit mode, t3a credit
  price, instance-store sizes for most `*d` families, c5a/r5a EBS baselines, the
  n-variant twins (c6in, r6in, r8in, c8ine), tag keys for managed fleets.
- Real Support line-item type and whether Marketplace always has billing entity
  "AWS Marketplace" (coverage taxonomy, H3).
- Should RDS/ElastiCache Extended Support get its own "avoidable fees" bucket instead of
  sitting in the twinnable bucket?
- Competitive positioning versus Compute Optimizer, and whether anyone besides Facets wants same-cloud and cross-cloud in one report.

---

## 15. Glossary

**CUR** AWS Cost & Usage Report · **OD** On-Demand · **SP / RI** Savings Plan / Reserved
Instance · **Twin** a valid same-cloud replacement target · **Gate** hard validity filter
· **Passthrough** row left unchanged with a stated reason · **IR** the canonical
`ResourceUsage` record · **Anchor** admin toggle per optimization dimension ·
**Bundle** the whole set of capabilities a resource includes · **Richness** how much
detail the input has (L0–L3).

---

## 16. Files added from the research rounds

| File | What it is | Status |
|---|---|---|
| [docs/research/Intra-Cloud-Opt-research-all-tracks.md](docs/research/Intra-Cloud-Opt-research-all-tracks.md) | Tracks A–E: CUR schema, EBS/EC2, managed DBs and commitments, competitors, design critique | Research; verify before pinning |
| [docs/research/Intra-Cloud-Opt-followup-Q1-13.md](docs/research/Intra-Cloud-Opt-followup-Q1-13.md) | F1 tokens, F2 price values, G1/G2 drafts, H1 Pipeline 3 by hand, H2 fixture, H3 coverage taxonomy | Research |
| [adapters/aws/candidate_generator/schemas_draft.py](adapters/aws/candidate_generator/schemas_draft.py) | Types and enums for `CandidateResult`, `Twin`, `PricedTwin`, rules | Draft; types only, no logic |
| [adapters/aws/rules/ec2_equivalence_table.draft.yaml](adapters/aws/rules/ec2_equivalence_table.draft.yaml) | Which EC2 families may be compared, with exclusions and policies | Draft; not loaded by any code |
| [tests/corpus/synthetic_month/](tests/corpus/synthetic_month/) | Flat and CUR 2.0 versions of one synthetic month, plus expected output | Synthetic; some rates illustrative |

The figures in these files carry VERIFIED / INFERENCE / UNVERIFIED tags. The ILLUSTRATIVE
commitment and RDS/network rates in the fixture are not AWS prices.

---

## 17. What cur-web already gives us

Audit of `cur-web-fresh` (branch `agy-new`), 2026-12-09. Code read only, not run. GCP-term
counts are rough greps. cur-web's six phases are Ingestion, Mapping, Review, Rate-card
fill, Outlier triage and Report.

| Phase or piece | State in cur-web | Verdict for us |
|---|---|---|
| 1 Ingestion (`ingest.py`, `currency_utils.py`, `aws_normalizer.py`, `usage_type_parser.py`, `classify_mechanics.py`) | Deterministic. Handles CSV/TSV, gzip, zstd, Parquet, JSON, Excel, PDF, ZIP; legacy and Parquet-style CUR headers; currency and FX; reconciliation | **Reuse almost as is.** Rename the `aws_*` tables to neutral names |
| 2 Mapping (`apply_static_mappings.py` 11.8k lines, `phases/02-mapping*`) | LLM sub-agents plus a huge static mapper, about 2,100 GCP mentions | **Replace** with our generator. This is the target-cloud core |
| 3 Review (`auto_review.py`) | LLM reviewer of the picks | Keep the idea of an independent check. Ours is deterministic gates |
| 4 Rate fill (`apply_rates.py`, `resolve_sku.py`, `prefetch_skus.py`) | Looks up GCP SKU dumps | **Reuse the shape**, point at the AWS Price List |
| 5 Outlier triage (`detect_outliers.py`, `outlier_gate.py`, `validate_fix.py`, `passthrough_enforcer.py`) | Detector plus an LLM agent | **Reuse** the detector and gate framework. No LLM agent in the recommendation path |
| 6 Report (`render_report.py`, `export_report.py`, `projection_view.py`) | Reports, with GCP wording | **Reuse**, add our columns (§7 of AGENTS.md) |
| Go shell (`orchestrate.go`, `handler.go`, admin handlers, refreshers) | Drives the phases and the admin panel | **Reuse.** Swap the GCP-specific refreshers |
| Schema contract (`schema_contract.py`, `schema_mapper.py`) | Contract works. Mapper is an unwired prototype | Borrow the mapper for §6.1 |

What makes it cloud-agnostic:
- **Neutral table names.** `aws_li_to_gcp_li`, `gcp_projection` and `gcp_sku_rates` appear
  about 509 times in the scripts. Rename to source line item, target line item and target
  rates. Mechanical, but wide, so do it behind tests.
- **Adapter boundary.** `data/skus/`, the GCP family maps and CUD files move behind the
  GCP adapter. The AWS adapter brings the Price List, instance table and rules.
- **Route record** (Step 0b) selects the adapter.
- **Not agnostic and stays that way:** the LLM mapping agents. They belong to the GCP
  adapter. The AWS adapter is deterministic.

This refines the earlier advice to "write a small new generator and borrow leaf pieces
only": the pipeline skeleton and the Go shell are reusable. The generator is still new.
