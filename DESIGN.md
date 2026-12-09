# Intra-Cloud-Opt: design

One document, start to finish: what we are building, why, how, what the research found,
what is still open. Written for the team to review. [AGENTS.md](AGENTS.md) stays separate
because agents load it automatically; it is the locked-decision reference and this
document does not replace it.

**Status:** blueprint and research. No engine code ported yet. Research date 2026-12-09.
Figures are tagged VERIFIED / INFERENCE / UNVERIFIED / ILLUSTRATIVE; verify before pinning
any rate (D-PRICING-TRUTH).

## How to read this

- **Short on time:** Part 1 sections 1 to 4, then Part 5.
- **Reviewing decisions:** Part 1 sections 3, 4, 11 and 14, then Part 5.
- **Checking a number:** go to the Part 2 or Part 3 section it cites, and its sources.

## Contents

- **Part 1. Plan** (problem, architecture, rules, what research changed, service tiers,
  input quality, pipelines, generator contract, coverage, build plan, risks, open items,
  glossary, what cur-web gives us)
- **Part 2. Research tracks** (A CUR schema and IR, B EBS/EC2 equivalence, C managed DBs and
  commitments, D competitors and product, E design critique, independent verification report)
- **Part 3. Follow-up research** (F1 CUR tokens, F2 Price List values, G1 schema draft, G2 EC2
  equivalence table notes, H1 Pipeline 3 by hand, H2 synthetic fixture, H3 coverage taxonomy)
- **Part 4. Draft files that stay in the repo** (pointers)
- **Part 5. Open questions, by who can answer**

---

## Part 1. Plan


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

### 1. The problem in plain words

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

### 2. The big picture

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

### 3. The core rules (the non-negotiables)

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

### 4. What the research changed (read this — it differs from AGENTS.md)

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

### 5. Where each AWS service lands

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

### 6. Input quality sets how confident we can be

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

#### 6.1 Input formats and the ingest ladder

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

### 7. The three pipelines, and why Pipeline 3 is the hard one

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

### 8. The generator contract (what the code will look like)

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

### 9. Coverage: every dollar gets a bucket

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

### 10. The build plan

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

#### Step 0 — Lock decisions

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

#### Step 0b — Route detection: which cloud, which services, from where to where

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
- **Schema (not written yet):** a `RouteRecord` made of a sniff result, a gate result and
  a list of per-service routes. Closed enums for cloud, mode, input format, cost basis
  hint, gate outcome and service support. A non-supported service must carry a reason
  (D-COVERAGE). Spend figures carry their cost basis (D-PRICING). Supported routes live in
  one table, AWS to AWS only for now.
- **Fixtures (not written yet):** synthetic, header-only, invented IDs, one per input
  kind listed below. No customer data (AGENTS.md §10 "never port" list).
- **Done when:** fixtures for an AWS CUR, the flat CSV, a PDF, and one each of GCP, Azure
  and OCI exports all produce the correct sniff result, and the gate returns the correct
  route record or a clear unsupported message.

#### Step 1 — `ResourceUsage` and ingest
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

#### Step 2 — AWS Price List catalog
- Pull bulk Price List JSON for EC2, EBS and RDS into local DuckDB.
- Stamp `priced_as_of` and the catalog version on every row.
- Normalize units (gp3 throughput: GiBps-month → MiB/s-month).
- Filter to one SKU per price: `capacitystatus=Used`, `tenancy=Shared`,
  `preInstalledSw=NA`, plus OS and licence.
- Add a check that fails on a $0 rate for anything billed.
- **Done when:** a rate lookup returns one price with a source URL and date.

#### Step 3 — Vertical slice: `gp2→gp3`
- Generator, pricing, ranking, report, and the 8-bucket coverage reconciliation.
- Flat input shows a savings **range**; L3 shows a point figure per volume.
- Idempotence: an already-gp3 row reads `already-optimal`.
- **Done when:**
  1. totals reconcile to the cent;
  2. savings match a hand calculation from the official pricing page;
  3. a re-run on a "post-migration" bill produces no new recommendations;
  4. two runs with the same catalog and rule version are byte-identical.

#### Step 4 — Bill-only flags
RDS Extended Support (MySQL 8.0 entered it 2026-08-01), Aurora I/O-Optimized break-even,
public IPv4 / idle EIP. These are flags and advisories, not twins.

#### Step 5 — EC2
- Rules as versioned data tables: allowed twin families, SMT/core semantics,
  `-flex` handling (half the EBS/network baseline), explicit tie-break policy. A draft
  exists: [ec2_equivalence_table.draft.yaml](adapters/aws/rules/ec2_equivalence_table.draft.yaml)
  (M, C, R, T and local-disk families, xlarge evidence, rows marked verified or partial).
  Tie-break order: gates first, price second, then same vendor, nearest generation, lowest
  effort, highest confidence, lexical.
- Exclusions: local-NVMe families, T-family credits, Spot, Marketplace, Dedicated Hosts → passthrough.
- Graviton only after `arch_compatible` has an input path.

#### Steps 6–8
Pipeline 3 after the redesign; RDS and ElastiCache each with engine, version and
licence gates; then refactor the GCP path onto the same interface.

---

### 11. Decisions and rules from AGENTS.md that stay locked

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

### 12. Biggest risks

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

### 13. How to enter the project

#### Repo map

```text
Intra-Cloud-Opt/
├── AGENTS.md                      design blueprint (authoritative rules)
├── DESIGN.md                      this file (plan + research + open questions)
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
│   └── decisions/                 canonical-resource-usage.md (draft)
└── tests/corpus/
    └── synthetic_month/           flat + CUR 2.0 fixture and expected output (synthetic only)
```

#### First day
1. Read [AGENTS.md](AGENTS.md) top to bottom, then this file's §4 (what changed).
2. Read the follow-up research (Part 3 of this document), at
   least sections H1 (Pipeline 3), H2 (fixture) and H3 (coverage), then skim the draft
   schema and EC2 table.
3. Skim `cur-web-fresh` (not `cur-web`, which has uncommitted changes and is behind
   origin): `skill/aws-gcp-cost-projection/SKILL.md`, then `scripts/ingest.py`
   (`apply_od_basis`), `scripts/aws_normalizer.py`, `data/ec2-instance-types.json`.
4. Settle the Step 0 decisions with Prashant.
5. Start Step 1 with the smallest first change: the `ResourceUsage` dataclass plus a
   usage-type parser with tests, using **synthetic** rows.

#### Ground rules while building
- Verify every rate against the official AWS page and pin it with a URL comment.
- No number without its basis and provenance.
- Every new optimization dimension ships with a feature anchor.
- Never copy customer bills or `.env`/`*.db`/SKU dumps from cur-web.
- Port a named file deliberately; strip GCP coupling; record the source commit.
- Don't add a second mechanism for passthrough reasons; extend the existing closed-enum approach.

---

### 14. Open items still unresolved

- **Where the flat CSV comes from and which cost basis it uses.** The follow-up checked
  every AWS export it could find: none has these six columns, and "Custom Usage Type"
  appears in no AWS page. Origin is probably a third-party tool or a hand-built export.
  Ask the data owner; treat it as L1 with unknown basis until told.
- How the user states the route (`mode` and `target_cloud`): a UI choice, an API field, or
  inferred from the account setup? Lean: explicit field, default `optimize`, never inferred.
  And which routes are supported on day one (Step 0b).
- One-page list of every open question, split by who can answer, and what cur-web already
  answers: Part 5.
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

### 15. Glossary

**CUR** AWS Cost & Usage Report · **OD** On-Demand · **SP / RI** Savings Plan / Reserved
Instance · **Twin** a valid same-cloud replacement target · **Gate** hard validity filter
· **Passthrough** row left unchanged with a stated reason · **IR** the canonical
`ResourceUsage` record · **Anchor** admin toggle per optimization dimension ·
**Bundle** the whole set of capabilities a resource includes · **Richness** how much
detail the input has (L0–L3).

---

### 16. Where the research and drafts now live

The research rounds that used to be separate files are Parts 2 to 4 of this document. Three
drafts stay as separate files because other code will load them or type-check against them:

| File | What it is | Status |
|---|---|---|
| [adapters/aws/candidate_generator/schemas_draft.py](adapters/aws/candidate_generator/schemas_draft.py) | Types and enums for `CandidateResult`, `Twin`, `PricedTwin`, rules | Draft; types only, no logic |
| [adapters/aws/rules/ec2_equivalence_table.draft.yaml](adapters/aws/rules/ec2_equivalence_table.draft.yaml) | Which EC2 families may be compared, with exclusions and policies | Draft; not loaded by any code |
| [tests/corpus/synthetic_month/](tests/corpus/synthetic_month/) | Flat and CUR 2.0 versions of one synthetic month, plus expected output | Synthetic; some rates illustrative |

The figures in the research carry VERIFIED / INFERENCE / UNVERIFIED tags. The ILLUSTRATIVE
commitment and RDS/network rates in the fixture are not AWS prices.

### 17. What cur-web already gives us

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


---

## Part 2. Research tracks

### Track A — `A-cur-schema-and-ir` (resolves OPEN-IR)

Retrieval: all `[VERIFIED …]` pages fetched 2026-12-09 (several served from AWS-docs cached copies dated 2026-09 to 2026-12; noted in Sources). Facts reused from `_verified-so-far.md` are cited to their original URLs.

#### 1. Summary

- CUR (legacy and 2.0) holds everything the draft IR needs **except** `arch` (`product/processorArchitecture` is only "32-bit"/"64-bit"), `arch_compatible`, and (officially documented) RDS/ElastiCache engine columns. Arch must come from an instance-type spec table.
- The draft field `current_effective_cost` is not one field. It must be split into `unblended_cost`, `amortized_cost` (AWS's official per-line-item-type recipe), and `net_amortized_cost` (EDP/private rate). Otherwise D-PRICING cannot be enforced.
- `identity_line_item_id` is **not a stable key**: it is unique only within a partition and differs between reports. The IR needs a separate stable `resource_key`.
- Usage-type prefix parsing must use the **official billing-code table** (`EU` has no digit, data transfer carries two prefixes, us-east-1 may carry `USE1-` or no prefix). Do not use a generic regex.
- RI-covered usage (`DiscountedUsage`) has unblended cost 0. SP-covered usage has unblended cost equal to OD and is cancelled by `SavingsPlanNegation`, which is aggregated per hour/ARN/usage type/AZ rather than per resource. Naive per-resource sums are therefore wrong in both cases.
- Flat 6-column CSV has no operation, no resource ID and no commitment columns. OS/engine can only come from the Description text, which AWS says not to parse. The **source of this shape is unverified**: the official Cost Explorer CSV is a pivoted time series, and the Bills-page CSV download was removed on 2025-11-01.
- Proposal: add `data_richness` ∈ {`L0_aggregate`, `L1_flat`, `L2_cur`, `L3_cur_resources`}, plus external assertions as an overlay. Confidence tiers are **capped** by richness level. For example, gp2→gp3 can only be `automatic` at L3.

#### 2. Findings

##### 2.1 Schema basics
- F1 CUR 2.0 has a fixed schema (14 column groups). Legacy CUR's schema is dynamic. Optional CUR 2.0 configs: INCLUDE_RESOURCES (adds `line_item_resource_id`), split cost allocation, capacity reservation, IAM principal, standardized cost & rate, and manual discount compatibility. `[VERIFIED https://docs.aws.amazon.com/cur/latest/userguide/table-dictionary-cur2.html, 2026-12-09]`
- F2 Hundreds of sparse legacy `product/*`, `discount/*`, `resourceTags/*` and `costCategory/*` columns are folded into **4 nested map columns** (`product`, `discount`, `resource_tags`, `cost_category`) in CUR 2.0. Some common product columns stay top-level. Map keys are read with the dot operator (e.g. `product.provider`). `[VERIFIED https://docs.aws.amazon.com/cur/latest/userguide/troubleshooting-cur-2-0.html, 2026-12-09]` `[VERIFIED https://docs.aws.amazon.com/cur/latest/userguide/table-dictionary-cur2-product.html, 2026-12-09]`
- F3 Top-level CUR 2.0 product columns: `product_instance_type`, `product_instance_family`, `product_region_code`, `product_location`, `product_location_type`, `product_operation`, `product_usagetype`, `product_product_family`, `product_servicecode`, `product_sku`, `product_pricing_unit`, `product_from_/to_*`, `product_fee_code/description`, `product_comment`, `product_instanceSKU`. All other legacy product attributes (vcpu, memory, storage, operatingSystem, tenancy, licenseModel, databaseedition, deploymentoption, …) live **inside the `product` map**. The exact key spellings in the map are **not documented**: the doc gives only 4 Bedrock keys. `[VERIFIED table-dictionary-cur2-product.html, 2026-12-09]` Key-name casing in the map (e.g. `vcpu` vs `v_cpu`, `database_engine`) is **UNVERIFIED** and must be read from a real file.
- F4 Naming: legacy uses `lineItem/UsageType`; CUR 2.0 uses `line_item_usage_type`. CSV exports cannot contain `/`, so legacy names can't be reproduced exactly in CUR 2.0. Two CUR 2.0 names have doubled prefixes: `line_item_line_item_type` and `line_item_line_item_description`. Others have odd snake-casing: `savings_plan_savings_plan_a_r_n` and `reservation_reservation_a_r_n`. Tag and cost-category names are normalized in CUR 2.0 and legacy Parquet but not in legacy CSV, and normalization collisions keep only one value. `[VERIFIED troubleshooting-cur-2-0.html; dataexports-migrate.html; table-dictionary-cur2-line-item.html, 2026-12-09]`
- F5 Pro-forma (Billing Conductor) data is legacy-CUR only. Legacy CUR has no deprecation date. `[VERIFIED troubleshooting-cur-2-0.html, 2026-12-09]` → Ingest must accept both shapes indefinitely.
- F6 `identity_line_item_id` is unique only within a partition and is not consistent across reports. `identity_time_interval` is hourly or daily, depending on granularity. `[VERIFIED https://docs.aws.amazon.com/cur/latest/userguide/table-dictionary-cur2-identity.html, 2026-12-09]`
- F7 `line_item_resource_id` is blank for data transfer, API requests, discounts, credits and tax, and is present only if resource IDs were included. `line_item_usage_start/end_date` are UTC, with start inclusive and end exclusive. `line_item_unblended_rate` is 0 for RI-discounted EC2/RDS. `line_item_usage_amount` should be replaced by `reservation/TotalReservedUnits` for size-flex RIs and is 0 for some subscriptions. Example usage type: `USW2-BoxUsage:m2.2xlarge`. `[VERIFIED table-dictionary-cur2-line-item.html, 2026-12-09]`
- F8 Credits and Refunds can be added **after a report is finalized**, e.g. a credit applied in the following month. `Discount` line items have a varying name: parse the description, and expect the wording to change. BlendedCost is blank on Discount rows. `[VERIFIED https://docs.aws.amazon.com/cur/latest/userguide/Lineitem-columns.html, 2026-12-09]`

##### 2.2 Commitments, Spot, discounts
- F9 RI line items (official example): `Fee` = upfront, with `reservation/ReservationARN`. `RI fee` = monthly recurring, with usage type **`HeavyUsage: m4.large`** (the doc shows a space after the colon), normalization factor, and total reserved units / normalized units. `DiscountedUsage` keeps the **instance usage type** (`BoxUsage:m4.large`) and has resource ID, AZ, UnblendedRate 0 and UnblendedCost 0. `RIFee` still appears for All Upfront RIs at $0 so that it carries the amortization columns. `[VERIFIED https://docs.aws.amazon.com/cur/latest/userguide/regular-reserved-instances.html, 2026-12-09]` `[VERIFIED Lineitem-columns.html, 2026-12-09]`
- F10 Reservation columns (CUR 2.0, prefix `reservation_`):
  - `effective_cost` = `amortized_upfront_cost_for_usage` + `recurring_fee_for_usage`.
  - Unused cost = `unused_recurring_fee` + `unused_amortized_upfront_fee_for_billing_period`. `unused_quantity` and `unused_normalized_unit_quantity` are also available.
  - `reservation_a_r_n` is the "RI Lease ID". The `net_*` variants appear only if the account has a discount.
  - Amortized-upfront columns are not yet provided for Dedicated Host reservations.
  - `[VERIFIED https://docs.aws.amazon.com/cur/latest/userguide/table-dictionary-cur2-reservation.html, 2026-12-09]` `[VERIFIED https://docs.aws.amazon.com/cur/latest/userguide/unused-reservation-costs.html, 2026-12-09]`
- F11 Savings Plans: `SavingsPlanCoveredUsage.unblended_cost` = what OD would have charged. The SP-discounted charge is `savings_plan_savings_plan_effective_cost`. `SavingsPlanNegation` offsets covered usage and is **grouped hourly by ARN + operation + usage type + AZ, so one negation can match several covered rows**. Negation rate and effective cost are blank. Usage above the commitment is a plain `Usage` line. `SavingsPlanRecurringFee` is hourly; for All Upfront plans it shows the unused commitment. `[VERIFIED https://docs.aws.amazon.com/cur/latest/userguide/cur-sp.html, 2026-12-09]` The full set of 17 `savings_plan_*` columns includes `used_commitment`, `total_commitment_to_date`, `instance_type_family`, `region`, `purchase_term`, `offering_type` and `payment_option`. `[VERIFIED https://docs.aws.amazon.com/cur/latest/userguide/table-dictionary-cur2-savings-plan.html, 2026-12-09]`
- F12 The official amortized-cost recipe (per line item type) already appears in `_verified-so-far` (cost-and-usage dashboard page). It is reproduced as the recipe in §4.
- F13 Spot: usage type `region-SpotUsage:<type>` (Hours), with metal variant `SpotUsage:<family>.metal`. `[VERIFIED https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/ec2-billing-usage-reports.html, 2026-12-09]` The operation gets a suffix, e.g. `RunInstances:0010:SV006`. `[VERIFIED https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/billing-info-fields.html, 2026-12-09]` The Price List excludes Spot. `[VERIFIED pricing-columns.html, 2026-12-09]` The `pricing/term` doc lists only Reserved/On-Demand. **Two points are UNVERIFIED: whether `pricing_public_on_demand_cost` is populated on Spot rows, and what `pricing_term` holds on Spot rows.**
- F14 Discounts:
  - CUR 2.0 has `discount` (map), `discount_bundled_discount` and `discount_total_discount`.
  - With "manual discount compatibility" on, the map and total are removed and discounts appear as **separate line items**.
  - Since Aug 2025, bundled discounts apply owner-account-first. Examples: Shield Advanced→WAF, Network Firewall→NAT GW.
  - Legacy has `discount/BundledDiscount` and `discount/TotalDiscount`. `line_item_net_unblended_cost/rate` and `*_net_*` commitment columns exist only when the account has a discount.
  - `[VERIFIED table-dictionary-cur2-discount.html; discount-details.html; table-dictionary-cur2-line-item.html, 2026-12-09]`
  - **No official CUR page names an EDP or private-rate column or line item type.** Keys like `EdpDiscount`/`PrivateRateDiscount` appear only in third-party material → UNVERIFIED. Handle them generically: any `discount.*` key, any `Discount` row, net columns.
- F15 Standardized cost & rate (`INCLUDE_STANDARDIZED_COST_AND_RATE`) adds 14 `cost_analytics_*` columns covering billed, list, contracted, effective, public-equivalent billed, public-equivalent effective and public OD cost/rate. `[VERIFIED table-dictionary-cur2.html, 2026-12-09]` The column names and definitions are **not on any AWS page I could reach**. A third-party news item dates the launch 2026-11-20 → UNVERIFIED. **If present, these could supply a public-OD and effective basis directly. Verify them before relying on them.**

##### 2.3 Usage types, regions, product attributes
- F16 EC2 usage-type codes (official), format `region-<Code>:<type>`:
  - `BoxUsage` (OD), `HostBoxUsage` (on Dedicated Host), `SpotUsage`, `DedicatedUsage` (Dedicated Instance; the doc says hours plus a per-Region fee), `HostUsage:<host-type>`, `ReservedHostUsage:<host-type>`, `EBSOptimized`.
  - ODCR: `Reservation`, `UnusedBox`, `DedicatedRes`, `UnusedDed`.
  - Each instance code has a `.metal` variant.
  - `[VERIFIED ec2-billing-usage-reports.html, 2026-12-09]`
  - `HeavyUsage` is not on that page but is shown on RIFee rows (F9).
- F17 Region billing codes (official table): `USE1/USE2/USW1/USW2/CAN1/CAN2/MXC1/AFS1/APE1/APE2/APN1-3/APS1-APS9/EU/EUC1/EUC2/EUW2/EUW3/EUN1/EUS1/EUS2/ILC1/MEC1/MES1/SAE1`.
  - ap-south-1 = **APS3**; ap-southeast-1 = APS1; eu-west-1 = **`EU`** (no digit, no EUW1).
  - Data-transfer example `APE1-USE1-AWS-In-Bytes` carries **two** codes.
  - GovCloud and China codes are not listed.
  - `[VERIFIED https://docs.aws.amazon.com/global-infrastructure/latest/regions/aws-region-billing-codes.html, 2026-12-09]`
- F18 US East (N. Virginia) is shown as "USE1 (or no prefix)" on a service billing page. `[VERIFIED https://docs.aws.amazon.com/efs/latest/ug/billing-usage-reports-understand.html, 2026-12-09]` The official RI example uses unprefixed `BoxUsage:m4.large` for us-east-1 (F9).
- F19 Product column facts (legacy names, exact casing):
  - `product/instanceType`, `instanceTypeFamily`, `operatingSystem`, `tenancy` (Dedicated/Reserved/Shared/NA/Host), `licenseModel` (license-included / bring-your-own-license / general-public-license).
  - `physicalProcessor` (e.g. "AMD EPYC 7571"), `processorArchitecture` (**"32-bit"/"64-bit" only**), `vcpu`, `memory`, `storage` ("EBS Only", "1 x 900 NVMe SSD").
  - `volumeType` ("General Purpose" etc. — **not** gp2/gp3), `databaseedition`, `deploymentoption` (Single-AZ/Multi-AZ), `capacitystatus`.
  - `region` (**code**, e.g. us-east-1), `regioncode`, `ProductFamily`, `usagetype` (example `SAE1-InstanceUsage:db.t2.medium`), `operation`, `servicecode`.
  - **Not on the page:** `databaseEngine`, `cacheEngine`, `volumeApiName`, `currentGeneration`, `preInstalledSw`.
  - `[VERIFIED https://docs.aws.amazon.com/cur/latest/userguide/product-columns.html, 2026-12-09]`
- F20 `currentGeneration` and `preInstalledSw` are Price List **EC2** attributes, as are `processorArchitecture`, `physicalProcessor`, `storage`, `licenseModel`, `normalizationSizeFactor`, etc. `[VERIFIED https://docs.aws.amazon.com/cli/latest/reference/pricing/describe-services.html, 2026-12-09]` DatabaseEngine/DatabaseEdition/DeploymentOption/LicenseModel are official RDS reservation dimensions in the Cost Explorer API. `[VERIFIED https://docs.aws.amazon.com/aws-cost-management/latest/APIReference/API_RDSInstanceDetails.html, 2026-12-09]` `[INFERENCE]` CUR product columns are derived from Price List attributes (verified in `_verified-so-far`), so `product/databaseEngine` and `product/cacheEngine` very likely exist. They are not officially documented as CUR columns → treat as **UNVERIFIED** until seen in a real file.
- F21 RDS: the official sample is `SAE1-InstanceUsage:db.t2.medium` (F19). `Multi-AZUsage:db.*`, `RDS:GP2-Storage`, `RDS:Multi-AZ-GP2-Storage`, and the `CreateDBInstance:00NN` engine codes appear only on third-party sites → **UNVERIFIED**. ElastiCache `NodeUsage:cache.<type>` is third-party only → **UNVERIFIED**.
- F22 T-family: surplus credits are billed per vCPU-hour at a flat rate on the EC2 OD pricing page ("T2/T3/T4g Unlimited Mode Pricing"). They are charged at the end of the hour if they exceed the 24-h earnable max, or on stop/terminate/switch to standard. The CloudWatch metric is `CPUSurplusCreditsCharged`. `[VERIFIED https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/burstable-performance-instances-unlimited-mode-concepts.html, 2026-12-09]` The usage type `[region-]CPUCredits:t3` appears only on third-party sites → **UNVERIFIED**. RI/SP coverage of credits is not documented for EC2 → **UNVERIFIED**. (For RDS, `_verified-so-far` records that credits are not covered by RIs.)

##### 2.4 Flat / console exports
- F23 The official Cost Explorer CSV is the chart dataset: **costs as columns, time as rows**, grouped by one dimension (service, usage type, region, …). `[VERIFIED https://docs.aws.amazon.com/cost-management/latest/userguide/ce-download-csv.html; https://docs.aws.amazon.com/cost-management/latest/userguide/ce-table.html, 2026-12-09]` `[INFERENCE]` It is **not** the 6-column `Service, Region, Custom Usage Type, Description, Usage Quantity, Cost ($)` shape.
- F24 The Bills page "Download all to CSV" was **removed 2025-11-01**. Previously configured eCSV continues to S3; new reports go through Data Exports. `[VERIFIED https://docs.aws.amazon.com/awsaccountbilling/latest/aboutv2/getting-viewing-bill.html, 2026-12-09]` The monthly report has one line per product + usage type + operation, management account only. `[VERIFIED https://docs.aws.amazon.com/cur/latest/userguide/monthly-report.html, 2026-12-09]` `[INFERENCE]` The 6-column shape's provenance and its cost basis (unblended vs amortized vs net) are **unknown**. This is the biggest open risk for L1 inputs.

#### 3. Field-by-field mapping (the draft `ResourceUsage` draft)

Legend: CUR2 = Data Exports CUR 2.0 column. `product.X` = key in the CUR 2.0 product map, with the key spelling **UNVERIFIED** (F3). Flat = 6-column CSV.

| Draft field | Legacy CUR | CUR 2.0 | Flat 6-col derivation | Null? | Fallback / notes |
|---|---|---|---|---|---|
| `line_item_id` | `identity/LineItemId` | `identity_line_item_id` | none → synthesize `file_hash:row_no` | never (synth) | **Not stable** (F6). Rename to `source_row_id` and add `resource_key` (below). |
| `service` | `lineItem/ProductCode` (key), `product/ProductName`, `product/servicecode` | `line_item_product_code`, `product_servicecode`, product name in map `[INFERENCE]` | `Service` long name → normalizer | rare | Key on product code where present. `[INFERENCE]` EBS bills under the EC2 product, so route EBS by usage type, not by service. |
| `resource_type` | derive: `product/ProductFamily` + usage-type regex | `product_product_family` + regex | regex on `Custom Usage Type` only | unknown possible | Rules in §4. Unknown → passthrough `unrecognized_usage_type`. |
| `instance_type` | `product/instanceType`; else usage-type suffix | `product_instance_type`; else suffix | usage-type suffix after `:` | null for non-compute | Split into `instance_type` and `volume_type`. Volume type **only** from the usage-type suffix, because `product/volumeType` is "General Purpose" (F19). |
| `region` | `product/region` (code), `product/location` (name), `lineItem/AvailabilityZone` | `product_region_code`, `product_location`, `line_item_availability_zone` | `Region` long name → code table; cross-check prefix | null/"global" for global svcs | Prefix table (F17/F18). For data transfer keep `from_region`/`to_region` (`product_from_region_code`/`product_to_region_code`). |
| `usage_hours` | `lineItem/UsageAmount` + `pricing/unit` | `line_item_usage_amount` + `pricing_unit` | `Usage Quantity`; unit inferred from usage type | 0 on some subs; negative on SPNegation | Rename to `usage_quantity` + `usage_unit`. Size-flex RI hours via `reservation_total_reserved_units` (F7). |
| `current_effective_cost` | `lineItem/UnblendedCost`, `NetUnblendedCost`, reservation/SP columns | `line_item_unblended_cost`, `line_item_net_unblended_cost`, `reservation_effective_cost`, `savings_plan_savings_plan_effective_cost` | `Cost ($)` = **basis unknown** | never | Split into `unblended_cost`, `amortized_cost`, `net_amortized_cost`, `cost_basis_of_input`. Recipe in §4. |
| `public_on_demand_cost` | `pricing/publicOnDemandCost`, `publicOnDemandRate` | `pricing_public_on_demand_cost/_rate` | none; reconstruct from the `$x per On Demand …` text in Description × qty `[INFERENCE]`, or Price List | null on fees/tax/credits; Spot **UNVERIFIED** | Tiered SKUs show the highest-tier rate (verified) → overstates OD for tiered services. Use with care outside EC2/RDS/EBS. |
| `pricing_model` | `lineItem/LineItemType`, `pricing/term`, usage-type code | `line_item_line_item_type`, `pricing_term`, code | usage-type code (`SpotUsage`, `HeavyUsage`) + Description words ("On Demand", "Reserved", "Savings Plan") `[INFERENCE]` | — | Enum: `on_demand`, `reserved`, `savings_plan`, `spot`, `dedicated_host`, `capacity_reservation_unused`, `commitment_fee`, `not_usage`. |
| `od_basis` | computed | computed | computed (mostly `amortized_fallback`) | never | The draft lists `reconstructed`; the cur-web digest says cur-web uses `reconstructed_resolved`. **Align names.** |
| `sp_ri_discount_pct` | per ARN: `reservation/ReservationARN` / `savingsPlan/SavingsPlanARN` | `reservation_reservation_a_r_n` / `savings_plan_savings_plan_a_r_n` | none → portfolio default | null if not covered | Per ARN = 1 − Σeffective / Σpublic_OD over that ARN's covered rows. |
| `arch` | `product/physicalProcessor` (+ spec table) | `product.physical_processor` (+ spec table) | spec table by instance type | unknown allowed | **Not** `processorArchitecture` (F19). Spec table first; `[INFERENCE]` "Graviton" substring in physicalProcessor as a cross-check. |
| `arch_compatible` | — | — | — | default `unknown` | External assertion only (D-GATE). |
| `vcpus`, `memory_gb` | `product/vcpu`, `product/memory` | `product.vcpu`, `product.memory` | spec table | null for non-compute | `memory` format (e.g. "16 GiB") **UNVERIFIED** → parse leniently. Spec table wins on conflict. |
| `attached_storage` | `product/storage` | `product.storage` | spec table | null | Parse `^(\d+) x (\d+) (NVMe SSD\|SSD\|HDD)$`, or "EBS Only". Make it a sub-record `{count, size_gb, media}`. |
| `baseline_iops`, `baseline_throughput` | per volume: VolumeUsage GB-Mo + `VolumeP-IOPS.*` + `VolumeP-Throughput.gp3` rows joined on `lineItem/ResourceId` | same, with `line_item_resource_id` | **aggregate only** (Σ GB-Mo, Σ prov. IOPS-Mo) | null at L1 | Derive gp2 baseline from size (3 IOPS/GiB, min 100). `[INFERENCE]` `product/maxIopsvolume` is the volume-type max, not provisioned. |
| `engine` | `product/databaseEngine` (**UNVERIFIED**), `product/cacheEngine` (**UNVERIFIED**) | `product.database_engine`? (**UNVERIFIED**) | Description words `[INFERENCE]` | null → RDS passthrough | Fallback: `CreateDBInstance:00NN` map (**UNVERIFIED**). Unknown engine → no twin (§8.3). |
| `license` | `product/licenseModel`; EC2: `lineItem/Operation` code | `product.license_model`; `line_item_operation` | Description OS words | null | EC2 operation code table (verified in `_verified-so-far`) is authoritative for OS/SQL. |
| `is_workload` | line item type + product code + `lineItem/LegalEntity` | same (CUR2 names) | Service name (Tax/Support/Marketplace) | never | Not workload: Tax, Credit, Refund, Discount, BundledDiscount, Fee, RIFee (unused portion), SP fees, SPNegation, Support. `[INFERENCE]` Use a non-AWS legal entity as the marketplace signal. |

**Fields missing from the draft (add):** `resource_key`, `resource_id`, `usage_account_id`, `payer_account_id`, `billing_period`, `usage_start/end`, `line_item_type`, `usage_type_raw`, `operation_raw`, `region_code_source` (product | prefix | name), `os`, `tenancy`, `pre_installed_sw`, `volume_type`, `volume_size_gb`, `provisioned_iops`, `provisioned_throughput`, `commitment_arn`, `commitment_kind` (ri/ec2_sp/compute_sp/db_sp), `normalization_factor`, `capacity_status`, `currency`, `data_richness`, `cost_basis_of_input`, `raw_description` (display only), and `tags` (optional map).

#### 4. Parse rules (regex level) and gotchas

All parse rules below are `[INFERENCE]` patterns built on the verified code lists cited; **test them against real files**.

1. **Region prefix.** Split usage type on the first `-` **only if** the token is in the official code set (F17), plus GovCloud/China/Local Zone codes (UNVERIFIED, so log unknowns).
   - Pattern: `^(?P<rc>USE1|USE2|USW1|USW2|CAN1|CAN2|MXC1|AFS1|APE1|APE2|APN[1-3]|APS[1-9]|EU|EUC[12]|EUW[23]|EUN1|EUS[12]|ILC1|MEC1|MES1|SAE1)-(?P<body>.+)$`.
   - No match → us-east-1 **only** for regional services. Prefer `product_region_code` when present.
   - Gotchas:
     - Bodies contain `-` (`Multi-AZUsage`, `VolumeP-IOPS`), so a generic `[A-Z0-9]+-` regex mis-splits.
     - Data transfer has two codes (`APE1-USE1-…`).
     - `EU` ≠ `EUW1`.
2. **EC2 compute.**
   - Pattern: `^(?P<code>BoxUsage|SpotUsage|DedicatedUsage|HostBoxUsage|Reservation|UnusedBox|DedicatedRes|UnusedDed|EBSOptimized|HeavyUsage):\s*(?P<it>[a-z0-9-]+\.[a-z0-9-]+)$`. Note the `\s*`: the official HeavyUsage example has a space after the colon.
   - `HostUsage:`/`ReservedHostUsage:` carry a host type → passthrough `dedicated_host`.
   - `EBSOptimized` is an add-on charge: attach it to the instance's bundle (D-BUNDLE), not as its own resource.
   - Tenancy: BoxUsage/SpotUsage → shared; DedicatedUsage → dedicated; HostBoxUsage → host. Cross-check `product/tenancy`.
3. **Instance-type decomposition.**
   - Pattern: `^(?P<fam>[a-z]+\d+[a-z-]*)\.(?P<size>nano|micro|small|medium|large|\d*xlarge|metal(?:-\d+xl)?)$`.
   - Exceptions must be special-cased: `u-*tb1`, `mac*` (`mac2*` = Apple silicon), `*-flex`, `a1` (Graviton without a `g`), and `g5g` (GPU + Graviton).
   - **Arch from the spec table, not from regex letters.**
4. **EC2 OS/licence.** Operation regex `^RunInstances(?::(?P<code>[0-9a-z]{4}))?(?::SV\d+)?$`, then map the code using the verified table (`:0002` Windows, `:0010` RHEL, `:0006` Win+SQL Std, …). A missing code means Linux/UNIX. A `:SV###` suffix means Spot. **Flat input has no operation**, so match Description against `per On Demand (?P<os>.+?) (?P<it>[a-z0-9-]+\.[a-z0-9]+) Instance Hour` (from the example description). AWS warns that description text changes → if it fails to parse, confidence ≤ `needs-review`.
5. **EBS** (codes verified in `_verified-so-far`):
   - `^EBS:VolumeUsage(?:\.(?P<vt>gp2|gp3|io1|io2|piops|st1|sc1))?$`: `piops` = io1, bare = magnetic.
   - `^EBS:VolumeP-IOPS\.(gp3|io2|piops)(?:\.tier[23])?$` and `^EBS:VolumeP-Throughput\.gp3$`.
   - Snapshots: `EBS:Snapshot*`. Snapshots are not twinnable in v1.
   - **gp3a/io2a codes are undocumented**, so any unmatched `EBS:Volume*` → passthrough `unrecognized_usage_type` (never guessed).
6. **RDS.** `^(?:InstanceUsage|Multi-AZUsage):(?P<it>db\.[a-z0-9]+\.[a-z0-9]+)$`. Only `InstanceUsage` is official (F19/F21).
   - Engine, edition and deployment come from product columns: `deploymentoption` and `databaseedition` are verified; `databaseEngine` is UNVERIFIED.
   - Gotchas:
     - The usage type alone **does not carry the engine**, so the flat input's RDS engine depends on Description.
     - Aurora vs RDS also needs the engine.
     - Extended Support and CPU-credit rows are separate usage types (names UNVERIFIED).
7. **ElastiCache.** `^NodeUsage:(?P<it>cache\.[a-z0-9]+\.[a-z0-9]+)$` (UNVERIFIED). Engine: `product/cacheEngine` (UNVERIFIED). Valkey vs Redis pricing differs, so **never** infer the engine from the node type.
8. **T-family credits.** `^CPUCredits:(?P<fam>t2|t3|t3a|t4g)$` (UNVERIFIED code). The unit is vCPU-hours, not instance-hours. Join to the instance by resource ID at L3; otherwise portfolio-level. Credits stay on the current-cost side of the bundle (§8.4).
9. **Line-item-type gotchas:**
   - `DiscountedUsage` keeps `BoxUsage:` and has $0 unblended cost.
   - `SPNegation` cannot be attributed per resource (F11).
   - Spellings vary between doc pages: "RI fee" vs `RIFee`. Compare case- and space-insensitively.

##### Amortized-cost + public-OD-basis recipe (per row, then aggregate by `resource_key`)

| line_item_type | amortized_cost (official recipe) | public_od_cost | is resource usage? |
|---|---|---|---|
| Usage (OD) | unblended | `pricing_public_on_demand_cost` (≈ unblended) | yes |
| Usage + `SpotUsage` | unblended | **UNVERIFIED** if populated → else Price List rate of the `BoxUsage` twin × hours → `od_basis=reconstructed_*` | yes |
| DiscountedUsage | `reservation_effective_cost` | `pricing_public_on_demand_cost` | yes |
| SavingsPlanCoveredUsage | `savings_plan_savings_plan_effective_cost` | `pricing_public_on_demand_cost`, cross-check with unblended (= OD per F11) | yes |
| SavingsPlanNegation | 0 | n/a | no (drop when using amortized) |
| SavingsPlanUpfrontFee | 0 | n/a | no |
| SavingsPlanRecurringFee | `total_commitment_to_date − used_commitment` (= unused) | n/a | no → `commitment_unused` row |
| RIFee | `unused_amortized_upfront_fee_for_billing_period + unused_recurring_fee` | n/a | no → `commitment_unused` row |
| Fee with reservation ARN | 0 | n/a | no |
| Credit / Refund / Discount / BundledDiscount / Tax | unblended (negative or positive) | n/a | no → not-a-resource bucket |

- The amortized recipe is `[VERIFIED https://docs.aws.amazon.com/cur/latest/userguide/table-dictionary-cur-dashboard.html, 2026-12-09]` (via `_verified-so-far`). The column semantics are verified in F10/F11.
- **Net basis:** when the `net_*` columns exist, substitute them (`reservation_net_effective_cost`, `savings_plan_net_savings_plan_effective_cost`, `line_item_net_unblended_cost`). `net − gross` is the EDP/private-rate effect. Stamp it as its own basis; never mix gross and net (D-PRICING).
- **Per-commitment discount:** `sp_ri_discount_pct[arn] = 1 − Σ amortized / Σ public_od` over that ARN's covered usage rows. Unused commitment stays a separate non-resource row, so twins never "absorb" it.
- **Flat (L1):** cost basis unknown → `od_basis=amortized_fallback`, unless the Description says "On Demand" **and** the parsed rate × qty ≈ Cost within 1%. In that case use `public_od` and record `od_basis_evidence=description_rate`.

#### 5. Proposed final `ResourceUsage` + `data_richness`

**Core (always):** `source_row_id`, `resource_key`, `source_shape` (cur_legacy | cur2 | flat6 | pdf), `data_richness`, `billing_period`, `service_code`, `resource_type`, `region`, `region_code_source`, `usage_type_raw`, `usage_quantity`, `usage_unit`, `line_item_type`, `pricing_model`, `cost_basis_of_input`, `unblended_cost`, `amortized_cost`, `net_amortized_cost?`, `public_on_demand_cost?`, `od_basis`, `od_basis_evidence`, `currency`, `is_workload`, `bucket_hint` (resource | commitment_unused | not_a_resource).

**Compute/storage/db (nullable):** `instance_type`, `volume_type`, `volume_size_gb`, `provisioned_iops`, `provisioned_throughput`, `os`, `tenancy`, `license`, `pre_installed_sw`, `engine`, `engine_edition`, `deployment` (single_az | multi_az), `arch` (+ `arch_source`), `vcpus`, `memory_gb`, `attached_storage[]`, `bundle_addons[]` (EBSOptimized, CPU credits, provisioned IOPS rows).

**Commitment:** `commitment_arn`, `commitment_kind`, `sp_ri_discount_pct`, `normalization_factor`.

**Identity:** `resource_id?`, `usage_account_id?`, `payer_account_id?`, `tags?`.

**External overlay (never from the bill):** `arch_compatible` (default unknown), `customer_assertions{}`.

| Level | Input | Available | Twins supported (max confidence) |
|---|---|---|---|
| `L0_aggregate` | PDF / service totals | service, region, cost | none; coverage-only rows (passthrough `insufficient_detail`) |
| `L1_flat` | 6-col CSV | usage type, region, qty, cost, Description | gp2→gp3 **safe** (aggregate GB-Mo; per-volume IOPS/throughput unknown). EC2 gen-bump **safe** only for Linux/shared-tenancy BoxUsage with parseable Description, else needs-review. Graviton needs-review with portfolio-level assertion. RDS/ElastiCache needs-review (engine from text). No Pipeline 3 per-row (portfolio defaults only). |
| `L2_cur` | CUR without resource IDs | + operation, product attrs, public OD, RI/SP/net columns | EC2 gen-bump safe (OS/licence from operation). RDS/ElastiCache safe if engine/licence columns are present. Pipeline 3 per-ARN. gp2→gp3 still **safe** (no per-volume size). |
| `L3_cur_resources` | CUR + INCLUDE_RESOURCES | + per-resource ID, volume size, provisioned IOPS/throughput, per-instance hours, credits per instance | gp2→gp3 **automatic** per volume where gp3 baseline ≥ gp2 capability. Bundle (D-BUNDLE) priced per resource. Stranded-commitment checks per ARN. |
| overlay | customer assertions | `arch_compatible`, workload notes | lifts the Graviton gate (still needs-review per D-CONFIDENCE) |

Rule: `confidence = min(rule_confidence, richness_cap)`.

#### 6. Impact on the plan

- **D-IR / OPEN-IR:** resolved apart from the UNVERIFIED keys. Refinements: split cost fields; add `resource_key` (F6); add `data_richness` and `cost_basis_of_input`; add `volume_type`, `os`, `tenancy`, `deployment`; make `attached_storage` a sub-record.
- **D-PRICING / `od_basis`:** the official amortized recipe and per-ARN discount make `reconstructed_resolved` computable at L2+. The net (EDP) basis is a third basis and needs its own label. The draft's `reconstructed` name conflicts with cur-web's `reconstructed_resolved` → fix.
- **D-GATE §3.1:** `product/processorArchitecture` cannot drive the ARM gate (F19). The spec table is mandatory.
- **Part 3 #1 confirmed:** `automatic` gp2→gp3 needs L3.
  - `[INFERENCE]` from the verified EBS numbers: gp2 ≤170 GiB gives 128 MiB/s vs the gp3 baseline of 125 MiB/s.
  - gp2 >170 GiB reaches 250 MiB/s.
  - So "equal-or-better at baseline" is strictly true only for IOPS ≤ 3,000 (≤1,000 GiB). Throughput parity needs provisioned gp3 throughput or a stated caveat. Hand this to Track B.
- **D-COVERAGE / OPEN-COVERAGE-GAPS:** a `commitment_unused` bucket and a `not_a_resource` bucket (tax, credits, refunds, discounts, fees, negation) are required for the report to reconcile.
- **§8.4 (T-family):** credits are separate usage-type rows. At L3 attach them to the bundle; below L3 report them at portfolio level.
- **D-FRESHNESS:** new usage-type codes (gp3a/io2a) are undocumented → treat an unknown code as a passthrough reason, never a guess.

#### 7. Brainstorm — what breaks naive aggregation (ranked by credibility risk)

1. **Unknown cost basis on flat CSV.** If the flat CSV is unblended with SP rows, OD-equivalent cost is shown and "savings" are inflated. If it is amortized, the basis gets mixed. → Detect SP/RI keywords in Description and refuse cross-basis deltas.
2. **DiscountedUsage $0.** Per-resource sums show RI-covered instances as free → nonsense savings %. Always use amortized.
3. **SPNegation granularity.** Negation rows can't be joined per resource; use `effective_cost` on covered rows.
4. **Stranded commitments.** A twin outside the RI family or EC2-Instance-SP family strands the commitment. Per-ARN `normalization_factor` and `savings_plan_instance_type_family` let us flag it (Track C).
5. **`resource_key` instability.** Line item IDs change between reports (F6) → month-over-month D-IDEMPOTENT tracking needs `account + resource_id + usage_type + operation`.
6. **Description parsing drift.** AWS explicitly warns against it → L1 confidence cap.
7. **Restated months.** Mid-month CURs are partial, and credits/refunds can land after finalization (F8) → stamp `billing_period` and whether the bill is final (`bill_bill_type`/status column name **UNVERIFIED**).
8. **Region prefix mis-splits** (`EU`, two-code data transfer, unprefixed us-east-1) → wrong-region pricing.
9. **Hourly vs daily vs monthly granularity.** EBS GB-Mo per row is prorated, and volume size = GB-Mo ÷ (row hours / month hours) `[INFERENCE]`. Getting this wrong mis-sizes volumes.
10. **Currency.** `line_item_currency_code` can be non-USD while the Price List is USD → never compare across currencies without a rate stamp.
11. **ODCR `UnusedBox`/`Reservation` rows.** This is cost without a running instance. A twin must move the reservation too → passthrough.
12. **Split cost allocation (ECS/EKS).** `[INFERENCE]` Split rows may double-count against parent rows if summed naively.
13. **Tag normalization collisions** (F4) → wrong per-team attribution (cosmetic for v1).
14. **Member-account exports** contain only their own data → commitments owned by the payer are invisible. Detect this and lower confidence.
15. **Marketplace AMI software** is billed separately. A gen-bump may change licence eligibility → passthrough if a Marketplace product code accompanies the instance.
16. **Standardized cost & rate columns** (F15) may make much of §4 redundant. High upside, but unverified names.

#### 8. Open questions for Harsh/Prashant

1. Where does the 6-column flat CSV come from: a customer-built export, the legacy eCSV, or a third-party tool? Is `Cost ($)` unblended, amortized or net? (F23/F24)
2. Does cur-web's `ingest.py` already handle CUR 2.0 snake_case plus the `product` map, and which map key spellings has it seen in real files (vcpu, memory, databaseEngine, cacheEngine)?
3. Does cur-web parse Description for OS/engine on flat input today? Is there a closed list of parsed phrases?
4. What share of target customers can supply CUR with INCLUDE_RESOURCES and hourly granularity? This decides how often `automatic` is reachable.
5. Exact `od_basis` enum spelling in cur-web (`reconstructed` vs `reconstructed_resolved`), and how it treats Spot rows.
6. How does cur-web currently key a "resource" across months, given that the line item ID is unstable?
7. Are non-USD bills in scope for v1?

#### 9. Sources (all fetched 2026-12-09; cached-copy dates in brackets where the tool reported them)

- https://docs.aws.amazon.com/cur/latest/userguide/table-dictionary-cur2.html [2026-12-06]
- https://docs.aws.amazon.com/cur/latest/userguide/table-dictionary-cur2-reservation.html [2026-11-07]
- https://docs.aws.amazon.com/cur/latest/userguide/table-dictionary-cur2-discount.html [2026-10-18]
- https://docs.aws.amazon.com/cur/latest/userguide/discount-details.html [2026-12-03]
- https://docs.aws.amazon.com/cur/latest/userguide/table-dictionary-cur2-identity.html [2026-09-18]
- https://docs.aws.amazon.com/cur/latest/userguide/table-dictionary-cur2-product.html [2026-12-04]
- https://docs.aws.amazon.com/cur/latest/userguide/table-dictionary-cur2-line-item.html [2026-12-07]
- https://docs.aws.amazon.com/cur/latest/userguide/table-dictionary-cur2-savings-plan.html [2026-12-04]
- https://docs.aws.amazon.com/cur/latest/userguide/dataexports-migrate.html [2026-11-27]
- https://docs.aws.amazon.com/cur/latest/userguide/troubleshooting-cur-2-0.html [2026-11-16]
- https://docs.aws.amazon.com/cur/latest/userguide/Lineitem-columns.html [2026-12-08]
- https://docs.aws.amazon.com/cur/latest/userguide/pricing-columns.html [2026-09-14]
- https://docs.aws.amazon.com/cur/latest/userguide/product-columns.html [2026-10-09]
- https://docs.aws.amazon.com/cur/latest/userguide/cur-sp.html [2026-11-18]
- https://docs.aws.amazon.com/cur/latest/userguide/unused-reservation-costs.html
- https://docs.aws.amazon.com/cur/latest/userguide/regular-reserved-instances.html [2026-09-21]
- https://docs.aws.amazon.com/cur/latest/userguide/monthly-report.html [2026-11-19]
- https://docs.aws.amazon.com/cur/latest/userguide/table-dictionary-cur-dashboard.html (via `_verified-so-far`)
- https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/ec2-billing-usage-reports.html [2026-11-27]
- https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/billing-info-fields.html (via `_verified-so-far`)
- https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/burstable-performance-instances-unlimited-mode-concepts.html
- https://docs.aws.amazon.com/global-infrastructure/latest/regions/aws-region-billing-codes.html [2026-12-01]
- https://docs.aws.amazon.com/efs/latest/ug/billing-usage-reports-understand.html [2026-11-19]
- https://docs.aws.amazon.com/cli/latest/reference/pricing/describe-services.html [2026-10-02]
- https://docs.aws.amazon.com/aws-cost-management/latest/APIReference/API_RDSInstanceDetails.html
- https://docs.aws.amazon.com/cost-management/latest/userguide/ce-download-csv.html [2026-11-08]
- https://docs.aws.amazon.com/cost-management/latest/userguide/ce-table.html [2026-11-15]
- https://docs.aws.amazon.com/awsaccountbilling/latest/aboutv2/getting-viewing-bill.html [2026-12-02]
- https://docs.aws.amazon.com/ebs/latest/userguide/ebs-billing-usage-reports.html and https://docs.aws.amazon.com/ebs/latest/userguide/general-purpose.html (via `_verified-so-far`)
- Third-party, used only to label items UNVERIFIED (not cited as fact): cur.vantage.sh (CPUCredits, NodeUsage, RDS storage codes), aws-news.com (standardized columns launch date).

#### Cross-track digest (Track A only)

1. Split the cost fields (unblended / amortized / net). AWS's official per-line-item-type amortized recipe makes `od_basis` computable at CUR level.
2. `identity_line_item_id` is unstable, so a separate `resource_key` is needed for D-IDEMPOTENT.
3. Arch can't come from `processorArchitecture` ("64-bit"). The spec table is mandatory for the ARM gate.
4. Region-prefix parsing must use the official code table (`EU`, `APS3`, two-code data transfer, unprefixed us-east-1).
5. `data_richness` caps confidence. gp2→gp3 `automatic` needs L3 (resource IDs). The flat CSV's cost basis and origin are unknown and are the top risk.

#### Independent verification notes (2026-12-09)

Checked against AWS pages fetched 2026-12-09 (stored copies, stamps vary). No wrong claims found in this file. Verdicts:

| Claim (location) | Verdict | Correct value / URL |
|---|---|---|
| `identity_line_item_id` unique only within a partition, not consistent across reports (F6, §3, §7 item 5) | confirmed | https://docs.aws.amazon.com/cur/latest/userguide/table-dictionary-cur2-identity.html |
| Bills-page "Download all to CSV" removed 2025-11-01; configured eCSV still delivered to S3; new reports via Data Exports (F24) | confirmed | https://docs.aws.amazon.com/awsaccountbilling/latest/aboutv2/getting-viewing-bill.html |
| CUR 2.0 has 14 column groups, fixed schema, table COST_AND_USAGE_REPORT (F1) | confirmed | https://docs.aws.amazon.com/cur/latest/userguide/table-dictionary-cur2.html |
| INCLUDE_STANDARDIZED_COST_AND_RATE adds 14 `cost_analytics_` columns (F15) | confirmed (count and purpose; column names still not seen) | same URL. The 2026-11-20 launch date: could not confirm (third-party only) |
| Region codes: us-east-1 USE1, eu-west-1 `EU`, ap-south-1 APS3, ap-southeast-1 APS1, eu-central-1 EUC1 (F17) | confirmed | https://docs.aws.amazon.com/global-infrastructure/latest/regions/aws-region-billing-codes.html |
| gp2 ≤170 GiB 128 MiB/s; >170 GiB up to 250 (§6) | confirmed | https://docs.aws.amazon.com/ebs/latest/userguide/general-purpose.html |
| `od_basis` enum drift (`reconstructed` vs `reconstructed_resolved`) | not checkable against AWS; consistent with E-design-critique C17 | internal item |

Cross-file: confidence labels agree with B and E (flat/L1-L2 gp2→gp3 = safe, L3 = automatic). Use this file's L3 rule together with B's matching rule (B E1), not the bare "gp3 baseline >= gp2" wording.


---

### Track B — `B-ebs-ec2-equivalence`

Retrieved 2026-12-09 unless noted. Tags: `[VERIFIED url, date]`, `[INFERENCE]`, `[OPINION]`, `UNVERIFIED`.
Facts already in `_verified-so-far.md` are cited by URL, not re-fetched.
"us-east-1" = US East (N. Virginia). Monthly figures use 730 h/month `[INFERENCE: AWS calculator convention, not verified here]`.

---

#### 1. Summary

- **gp3 throughput price conflict: resolved with high confidence (one check still open).** us-east-1 is **$0.04 per MiB/s-month** above 125. The $0.06 on aws.amazon.com/ebs/pricing appears only in worked examples written as "in a region that charges $0.06". The same page's multi-AZ gp3 example charges $0.080, which is 2 × $0.04, consistent with every other multi-AZ rate being double. Final check: one Price List lookup. Watch the unit: per AWS Support on re:Post, the Price List publishes this SKU per **GiBps-month (40.96 USD)**, not per MiBps (§2.1).
- **gp2→gp3 at equal sustained performance is never more expensive in us-east-1.** Savings run from about 5% (around 334 GiB and around 5,334 GiB) to 20% (≤170 GiB, or when no extra provisioning is needed). gp3 costs more only when you match gp2's 250 MiB/s *burst* on 170–250 GiB volumes, and then by at most about $1.60 per month. On a flat bill this gives a **deterministic savings band of [≈5%, 20%] of gp2 GB-month cost** (§2.2).
- **AGENTS.md §4 says "usually cheaper/hr". That is wrong for same-size EC2 generation bumps in 2026.** us-east-1 Linux OD: m5 = m6i = $0.192, m7i $0.2016, m8i $0.21168. Graviton follows the same pattern: m6g $0.154 < m7g < m8g < m9g ($0.19568). AWS claims better *price-performance* for each new generation, and that only turns into savings through rightsizing, which v1 excludes. In strict like-for-like v1, the real EC2 savings come from: previous-generation Xen families (m4/c4/r4/t2), Intel→AMD 6th gen (m6a/r6a, about 10–15%), t3→t3a, Graviton (gated), and -flex variants (with caveats).
- **gp3a/io2a ("Adaptive", GA 2026-11-30)** bill on *stored* data. A bill cannot show stored data before migration, and gp3a has no free baseline. They are not twins in v1. At most they are an advisory flag (§2.3).
- **Local-NVMe families:** under D-BUNDLE, the add-back usually makes the twin *more* expensive, and it never matches local-NVMe latency or IOPS. Default for these is `already-optimal`/passthrough, not a twin (§3.6).
- **Graviton:** AWS's own Graviton OS page says Windows (all versions) does not run on Graviton. The CUR operation code reliably *rules out* ARM (Windows, SQL Server). Nothing on a bill *proves* a workload is ARM-ready, so `arch_compatible=true` must be asserted by the customer (§4).

---

#### 2. Findings — EBS

##### 2.1 gp3 rates and the $0.04 vs $0.06 conflict

| Fact | Tag |
|---|---|
| gp3 example rates: $0.08/GB-mo, $0.005/IOPS-mo above 3,000, **$0.06**/MB/s-mo above 125. Each is phrased "in a region that charges …". The page has no region rate table in its static HTML; the regional table is JS-rendered and could not be read. Page updated 2026-12-04. | [VERIFIED https://aws.amazon.com/ebs/pricing/, 2026-12-09] |
| On the same page, the **multi-AZ gp3** example uses $0.16 / $0.010 / **$0.080**. Storage and IOPS are exactly 2× single-AZ, and $0.080 = 2 × **$0.04**, not 2 × $0.06. | [VERIFIED same URL] + [INFERENCE: the $0.06 single-AZ example is hypothetical or a typo] |
| The page's Example 1 arithmetic does use $0.06 (375 MB/s × 12 h → $0.375). The example is internally consistent but hypothetical. | [VERIFIED same URL] |
| The EMR guide gives gp3 throughput in **US East (N. Virginia)** at **$0.04/provisioned MiB/s-month over 125**. The page already shows the 2025 limits (80,000 IOPS / 2,000 MiB/s), so it was revised recently. | [VERIFIED https://docs.aws.amazon.com/emr/latest/ManagementGuide/emr-plan-storage-compare-volume-types.html, 2026-12-09] |
| The AWS Storage Blog (us-east-1, modified 2023-02-16) gives $0.04. The prescriptive-guidance gp2→gp3 table only reproduces with $0.04. Example: 500 GiB at 250 MiB/s = $40 + 125 × 0.04 = $45, which matches the table's "$45.00, 10%". | [VERIFIED https://aws.amazon.com/blogs/storage/migrate-your-amazon-ebs-volumes-from-gp2-to-gp3-and-save-up-to-20-on-costs/ ; https://docs.aws.amazon.com/prescriptive-guidance/latest/optimize-costs-microsoft-workloads/ebs-migrate-gp2-gp3.html, 2026-12-09] |
| The 2025-09-26 What's New on raised gp3 limits says the pricing model is **unchanged**. There was no price change, so $0.06 is not a new us-east-1 rate. | [VERIFIED https://aws.amazon.com/about-aws/whats-new/2025/09/amazon-ebs-size-provisioned-performance-gp3-volumes, 2026-12-09] |
| **Price List unit trap:** the AmazonEC2 gp3 throughput SKU is published with `unit` = **GiBps-mo** and `pricePerUnit` **40.96 USD**. 40.96 / 1024 = $0.04 per MiBps-mo. AWS Support called this "not a bug". | [VERIFIED (AWS Support answer on re:Post, not a docs page) https://repost.aws/questions/QUcQ2CJR9dQveSwtJy-SsDDQ/bug-with-provisioned-throughput-in-pricing-api-for-amazonec2, 2026-12-09] |
| Tokyo gp3a throughput is $0.048/MiB/s-month (1.2 × us-east). This is third-party evidence that rates vary by region, which is why the $0.06 example must not be read as us-east-1. | [VERIFIED third-party https://dev.classmethod.jp/en/articles/amazon-ebs-adaptive-volumes-gp3a/, 2026-12-09] |
| AWS: where the Price List and a service pricing page disagree, the pricing page wins. Here the pricing page gives no us-east-1 figure in its static HTML, so that rule cannot settle this case. | [VERIFIED https://docs.aws.amazon.com/awsaccountbilling/latest/aboutv2/price-changes.html (in _verified-so-far)] |

**Verdict:** pin us-east-1 at **$0.04/MiB/s-month** `[VERIFIED via EMR doc + Storage blog]`. Source every other region from the Price List, and **divide the GiBps-mo price by 1024**. Stale or misleading pages:
- aws.amazon.com/ebs/pricing: its $0.06 is a hypothetical example, not stale, but it misleads anyone who treats it as us-east-1.
- The Storage blog (2021) and prescriptive guidance are correct on price but stale on limits (16,000 / 1,000).

Still open: read the regional rate table in a browser, or pull the AmazonEC2 us-east-1 offer file, filtered on `usagetype` = `EBS:VolumeP-Throughput.gp3`.

##### 2.2 gp2 → gp3 break-even at equal performance (us-east-1)

Inputs: gp2 $0.10/GiB-mo. gp3 $0.08/GiB-mo, +$0.005 per IOPS above 3,000, +$0.04 per MiB/s above 125. gp2 performance:
- IOPS: 3 IOPS/GiB (minimum 100, maximum 16,000 at 5,334 GiB); volumes under 1 TiB burst to 3,000.
- Throughput: 128 MiB/s at ≤170 GiB; burst to 250 between 170 and 334 GiB; 250 sustained at ≥334 GiB.

[VERIFIED general-purpose.html in _verified-so-far; rates per §2.1]

| gp2 size S (GiB) | Extra gp3 provisioning to match sustained gp2 performance | gp3 − gp2 ($/mo) | Savings |
|---|---|---|---|
| ≤170 | none (gp3's 3,000 IOPS ≥ gp2's burst; 125 vs 128 MiB/s is a 3 MiB/s shortfall, +$0.12 if matched strictly) | −0.02S (+0.12) | 20% (≈19% if strict) |
| 170–334 | throughput to gp2's **baseline** 0.75·S MiB/s `[INFERENCE: 3 IOPS/GiB × 256 KiB I/O]` = (0.75S − 125) × 0.04 | −(5 − 0.01S) | 3.3 → 1.7 $/mo (≈10% → 5%) |
| 170–250, if matching gp2's 250 MiB/s **burst** | +125 MiB/s = $5 | +(5 − 0.02S) | **gp3 costs MORE** by ≤ $1.60/mo |
| 334–1,000 | +125 MiB/s = $5 | 0.02S − 5 saved | 5% → 15% |
| 1,000–5,334 | IOPS 3S − 3,000 (+0.015S − 15) and $5 throughput | 0.005S + 10 saved | 15% → ≈6.9% |
| 5,334–16,384 | 13,000 IOPS ($65) + $5 | 0.02S − 70 saved | ≈6.9% → ≈15.7% |

[INFERENCE: arithmetic on the verified rates. The EMR and Storage-blog guidance confirm the sizing method: 3,000 IOPS is enough up to 1,000 GiB; above that, match 3 × GiB or the observed maximum; throughput 125 MiB/s, or up to 250 when the instance and usage need it.]
[VERIFIED https://docs.aws.amazon.com/emr/latest/ManagementGuide/emr-plan-storage-gp3-migration-selection.html, 2026-12-09]

Consequences:
- **Flat bill (no per-volume size):** savings lie in **[≈5%, 20%] of gp2 GB-month cost** for any size mix. Report the band, or the 20% upper bound labelled "if no extra IOPS/throughput needed". `[INFERENCE]`
- **CUR with resource IDs:** you get per-volume GB-months, so S is known and the exact row applies. Actual IOPS/throughput use is still unknown without CloudWatch, so provision to gp2's sustained performance as above. `[INFERENCE]`
- The ratios depend on the region's rates. Recompute per region from the Price List; do not reuse the percentages. `[INFERENCE]`

**Elastic Volumes mechanics:**
- No instance interruption. `[VERIFIED general-purpose.html, _verified-so-far]`
- States run modifying → optimizing → completed. During optimizing, performance is never below the source (or below the target, when lowering IOPS). Performance changes take minutes to hours; a full 1 TiB takes about 6 h and some cases take >24 h. `[VERIFIED https://docs.aws.amazon.com/ebs/latest/userguide/monitoring-volume-modifications.html, 2026-12-09]`
- **Cooldown changed:** since 2026-01-15, up to **4 modifications per volume in a rolling 24 h**. A new modification can start once the previous one completes. This replaced the old single 6-hour wait. `[VERIFIED https://aws.amazon.com/about-aws/whats-new/2026/01/amazon-ebs-up-to-four-volume-modifications, 2026-12-09]`
- Size cannot be reduced. Shrinking needs a new volume and a data copy. `[VERIFIED Storage blog above]`
- Elastic Volumes works on all current-generation instances plus these previous-generation families: C1, C3, C4, G2, I2, M1, M3, M4, R3, R4. Other instances need the stop/start path. `[VERIFIED https://docs.aws.amazon.com/ebs/latest/userguide/modify-volume-requirements.html, 2026-12-09]`
- Boot volumes over 2 TiB need GPT (Linux and Windows MBR limits). This only matters if a twin also grows the volume. `[VERIFIED same]`
- AWS's Cost Optimization Hub rates "Upgrade EBS volume" as **Low** effort. AGENTS.md says `none`. `[VERIFIED coh-optimization-strategies, _verified-so-far]` `[OPINION: keep `none` for performance-only modifications, but surface the in-flight optimizing window as a caveat.]`

##### 2.3 gp3a / io2a (Adaptive)

- **GA 2026-11-30.** Bills on *stored* data, measured by the CloudWatch metric `VolumeConsumedBytes`. TRIM is on by default. Same per-GB rates as gp3/io2, up to 28% lower above 500 GB stored. gp3a has **no baseline** IOPS or throughput. Elastic Volumes converts gp3→gp3a and io2→io2a without downtime. `[VERIFIED https://aws.amazon.com/about-aws/whats-new/2026/11/ebs-adaptive-volumes, 2026-12-09]`
- Regions: all commercial and GovCloud regions **except** ME (UAE), ME (Bahrain), the European Sovereign Cloud and the China regions. Not available on Outposts, Local Zones or Wavelength. No Multi-AZ. `[VERIFIED https://docs.aws.amazon.com/ebs/latest/userguide/ebs-volume-types.html, 2026-12-09]`
- AWS guidance:
  - Use gp3a when a volume has >250 GB unused space or stores >1.5 TB; otherwise gp3 (for example, boot volumes).
  - gp3a has a 1,000 IOPS minimum.
  - Use io2a for anything you would run on io2, except Multi-AZ.

  `[VERIFIED https://aws.amazon.com/ebs/adaptive-volumes/, 2026-12-09]`
- Third-party test findings:
  - Omitting `--iops` defaults gp3a to 3,000 IOPS, all of it billed.
  - Requires Nitro and a TRIM-capable OS.
  - A small, well-used volume can cost far more on gp3a.

  `[VERIFIED third-party classmethod, 2026-12-09]`
- No gp3a/io2a usage-type codes appear in the EBS billing-codes page yet. `[VERIFIED _verified-so-far]` Usage-type strings: `UNVERIFIED`.
- **Impact on the "gp3 is the cheapest twin" claim:**
  - gp3 remains the cheapest *bill-provable* twin. `[INFERENCE]`
  - gp3a can beat it, but only with stored-bytes data, which no bill shows for gp2/gp3 volumes.
  - The fixed performance cost of gp3a in us-east-1 is ≈ 1,000 IOPS × $0.005 + 125 MiB/s × $0.04 = **$10/mo per volume** before any storage saving. `[INFERENCE: assumes the gp3a throughput rate equals gp3's in us-east-1; the gp3a us-east-1 rate is UNVERIFIED]`
  - io2→io2a looks like the more natural "always" twin: same performance, durability and Multi-Attach, and storage can only drop. Savings size still needs stored bytes. `[INFERENCE]`
- **D-IDEMPOTENT trap:** "already gp3" is no longer automatically `already-optimal`. Emit `already-optimal (bill-provable)` plus an advisory "gp3a candidate if >250 GB unused". `[OPINION]`

##### 2.4 io1 → io2, magnetic, st1/sc1, snapshots

| Item | Facts | Tag |
|---|---|---|
| io1 vs io2 price | Pricing-page examples: io1 $0.125/GB-mo and $0.065/IOPS. io2 is the same up to 32k IOPS, $0.046 for 32,001–64k, and a third tier above that. So io2 ≤ io1 at equal size and IOPS. | [VERIFIED https://aws.amazon.com/ebs/pricing/, 2026-12-09]. Per-region parity: UNVERIFIED, so check the Price List. |
| io2 vs io1 performance | io2: 99.999% durability vs 99.8–99.9%; up to 256k IOPS, 1,000 IOPS/GiB, 4,000 MiB/s, 64 TiB. All io2 volumes have been Block Express since 2025-04-30. **Non-Nitro instances top out at 32k IOPS on both io1 and io2.** | [VERIFIED https://docs.aws.amazon.com/ebs/latest/userguide/provisioned-iops.html, 2026-12-09] |
| io1→io2 via Elastic Volumes | Not stated on the PIOPS page. | UNVERIFIED (verify on the modify-volume page before setting `effort=none`) |
| Magnetic (`standard`) | Previous generation; 1 GiB–1 TiB; 40–200 IOPS (about 100 average); 40–90 MiB/s. gp3 is better on every performance axis. | [VERIFIED ebs-volume-types.html, 2026-12-09]. Magnetic $/GB and $/million-I/O prices: **UNVERIFIED** (not on the current pricing page). Elastic Volumes support from `standard`: UNVERIFIED. |
| st1 / sc1 | 125 GiB–16 TiB; cannot be boot volumes; st1 $0.045 and sc1 $0.015 per GB-mo vs gp3 $0.08. | [VERIFIED ebs-volume-types.html; ebs/pricing, 2026-12-09] |
| Snapshots | Standard $0.05/GB-mo; archive $0.0125/GB-mo; **90-day minimum** (early delete or permanent restore bills the remaining days); restore $0.03/GB retrieval plus the standard rate while restored. | [VERIFIED ebs/pricing, 2026-12-09] |

Twin assessment:
- **st1/sc1:** no cheaper twin of equal performance, so `already-optimal`. `[INFERENCE]`
- **Snapshots → archive:** changes access semantics. Archive restore time is UNVERIFIED. AWS says archived snapshots are full rather than incremental, which can *raise* cost for incremental chains, but that statement is not re-verified today. Treat this as advisory or out of v1 twin scope. `[OPINION]`

---

#### 3. Findings — EC2

##### 3.1 Generation map as of 2026-12 (families relevant to v1)

| Class | Intel | AMD | Graviton | Notes |
|---|---|---|---|---|
| M | m4 (prev, Xen†), m5, m6i, m7i, **m7i-flex**, m8i, **m8i-flex** | m5a†, m6a, m7a, **m8a** (GA 2025-10-08) | m6g, m7g, m8g, **m9g** (Graviton5, GA 2026-06-10) | m9g is on Nitro v6. |
| C | c4 (prev), c5, c6i, c7i(-flex), c8i(-flex) | c6a†, c7a†, **c8a** (2025-12) | c6g†, c7g, c8g, **c9g/c9gd** (GA 2026-06-30) | |
| R | r4 (prev), r5, r6i, r7i, r8i | r6a, r7a†, **r8a** (2025-11) | r6g†, r7g, r8g, **r9g/r9gd** (GA 2026-08-31) | |
| T | t2 (prev, Xen†), t3, **t8i** (GA 2026-09-17) | t3a | t4g, **t9g** (GA 2026-11-20) | t8i and t9g default to Unlimited. |
| Local disk | m5d, m6id, m7gd, r5d, i3, i4i, i7i, i7ie, i8g, d3 | — | m7gd, i8g | §3.6 |

Sources:
- `[VERIFIED gp.html hypervisor/processor table https://docs.aws.amazon.com/ec2/latest/instancetypes/gp.html, 2026-12-09]` M5/M5d Nitro v2 Intel 8175; M6i/M6id/M6a/M7i/M7i-flex/M7a/M7g Nitro v4; M8g Nitro v5; M8i/M8i-flex/M8a/M9g Nitro v6.
- C9g: https://aws.amazon.com/about-aws/whats-new/2026/06/ec2-c9g-c9gd-instances-graviton5-processors-available/ (us-east-1/2, us-west-2, eu-central-1 at launch; Tokyo 2026-09).
- R9g: https://aws.amazon.com/about-aws/whats-new/2026/08/amazon-ec2-r9g-and-r9gd-memory-optimized-instances-are-now-available/
- T8i: https://aws.amazon.com/blogs/aws/new-low-cost-burstable-amazon-ec2-t8i-instances-are-generally-available/
- T9g: https://aws.amazon.com/about-aws/whats-new/2026/11/ec2-t9g-instances-ga/
- M8a: https://aws.amazon.com/blogs/aws/new-general-purpose-amazon-ec2-m8a-instances-are-now-available
- C8a/R8a What's New URLs were seen in search results only, so their dates are from search snippets.
- M9g and Intel 8th gen: see _verified-so-far. The instance-types landing page currently features R9g/R9gd, T9g/T8i, C9g/C9gd and U8inh `[VERIFIED https://aws.amazon.com/ec2/instance-types/, 2026-12-09]`.
- † Hypervisor or price not individually fetched today: **UNVERIFIED**. That includes "Xen" for m4/c4/r4/t2/i3, because the Nitro list page does not name Xen families.

**Official price-performance claims** (all "up to"):

| Claim | Tag |
|---|---|
| M8i vs M7i: 15% better price-performance, 20% higher performance | [VERIFIED https://aws.amazon.com/blogs/aws/new-general-purpose-amazon-ec2-m8i-and-m8i-flex-instances-are-now-available, 2026-12-09] |
| M8a vs M7a: 19% better price-performance | [VERIFIED M8a blog] |
| T8i vs T3: 30% better | [VERIFIED T8i blog] |
| T9g vs T4g: 45% better | [VERIFIED T9g What's New] |
| Graviton5 vs Graviton4 (C9g, R9g): 25% better compute performance | [VERIFIED C9g/R9g What's New] |

These are price-*performance* claims, not hourly-price claims.

##### 3.2 Same-size On-Demand prices, us-east-1 Linux ($/h)

Source: the JSON that the official On-Demand page loads, `b0.p.awsstatic.com/pricing/2.0/meteredUnitMaps/ec2/USD/current/ec2-ondemand-without-sec-sel/US%20East%20(N.%20Virginia)/Linux/index.json`, publication 2026-12-08T22:57:38Z. Values were extracted through the fetch tool's summarizer, so re-pull them from the Price List before pinning. `[VERIFIED (official AWS static pricing data), 2026-12-09]`

| xlarge (4 vCPU) | Intel | AMD | Graviton |
|---|---|---|---|
| M (16 GiB) | m4 .2000 · m5 .1920 · m6i .1920 · m7i .2016 · m7i-flex .19152 · m8i .21168 · m8i-flex .2011 | m6a .1728 · m7a .23184 · m8a .24344 | m6g .1540 · m7g .1632 · m8g .17952 · m9g .19568 |
| C (8 GiB; c4 7.5 GiB) | c4 .199 · c5 .170 · c6i .170 · c7i .1785 · c8i .18742 | (c6a/c7a not fetched) | c7g .145 · c8g .15952 · c9g .17388 |
| R (32 GiB) | r4 .266 · r5 .252 · r6i .252 · r7i .2646 · r8i .27784 | r6a .2268 | r7g .2142 · r8g .23564 · r9g .25684 |
| T (medium) | t2 .0464 · t3 .0416 · t8i .04992 | t3a .0376 | t4g .0336 · t9g .04166 |
| Local disk | m5d .226 (1×150 NVMe) · m6id .2373 (1×237 NVMe) · r5d .288 · i3 .312 (1×950 NVMe, 30.5 GiB) · i4i .343 (1×937 NVMe) · i7i .3775 · i7ie .5198 · d3 .499 (3×2000 HDD) | — | m7gd .2136 (1×237 NVMe) · i8g .3432 (1×937) |

Conclusions `[INFERENCE from the table]`:
- Within a vendor, **each newer generation costs the same or more per hour at the same size**:
  - Intel 5th → 6th gen is flat. After that: +5% (7i), +10% (8i).
  - AMD m7a is +34% over m6a, partly because m7a has no SMT.
  - Graviton rises about 6–10% per generation.
- Cheapest like-for-like x86 twins come from previous-gen exits (m4→m5/m6i −4%, c4→c5/c6i −14.6%, r4→r5/r6i −5.3%, t2→t3 −10%) and from Intel→AMD 6th gen (m5→m6a −10%, r5→r6a −10%, t3→t3a −9.6%).
- Graviton vs m5: m6g −19.8%, m7g −15%, m8g −6.5%, **m9g +1.9%**.
- **The "newest gen" rule is therefore wrong for a $-ranked like-for-like engine.** The generator must rank by Price List price, not by generation, and should expect to land on the 6th gen for x86.

##### 3.3 Equivalence axes (xlarge examples)

| Type | Cores × threads | Network baseline/burst (Gbps) | EBS baseline/burst (Mbps) | EBS IOPS baseline/burst |
|---|---|---|---|---|
| m5 | 2×2 | 1.25/10 | 1150/4750 | 6000/18750 |
| m6i, m7i | 2×2 | 1.562/12.5 | 1250/10000 | 6000/40000 |
| **m7i-flex** | 2×2 | **0.781**/12.5 | **625**/10000 | **3600**/40000 |
| m8i | 2×2 | 1.875/12.5 | 1250/10000 | 6000/40000 |
| **m8i-flex** | 2×2 | **0.937**/12.5 | **630**/10000 | **3600**/40000 |
| m6a | 2×2 | — | 1250/10000 | 6000/40000 |
| **m7a, m8a** | **4×1 (no SMT)** | 1.562/12.5 (m7a) | 1250/10000 | 6000/40000 |
| m6g | 4×1 | 1.25/10 | 1188/**4750** | 6000/20000 |
| m7g, m8g | 4×1 | 1.876, 1.875/12.5 | 1250/10000 | 6000/40000 |
| m9g | 4×1 | 2.1/15 | — | — |

`[VERIFIED gp.html, 2026-12-09; column semantics partly inferred by the fetch tool from unlabeled rows, so re-check headers]`

- **Flex caveat:** -flex reaches full CPU performance "95 percent of the time". It is priced 5% below non-flex and tops out at 16xlarge. `[VERIFIED M8i blog]`
- Flex also has **half the EBS and network baseline** of the non-flex type (table above). So flex is **not** ≥ on every axis. A flex twin of a non-flex source needs `needs-review` plus a caveat, or it is excluded. `[INFERENCE]`
- m7a/m8a give 1 vCPU = 1 physical core. At the same vCPU count they have more real cores than Intel or m6a, but cost about 20–27% more than m5. They are not a cheaper twin. `[VERIFIED M8a blog + gp.html]` + `[INFERENCE]`
- Every Nitro v4+ generation is ≥ m5 on network and EBS baselines. m6g has lower EBS burst than m6i (4750 vs 10000) but matches m5. `[INFERENCE]`

##### 3.4 Compatibility gotchas for an "in-place" bump

- **Instance type change requires the same architecture**, plus HVM vs PV, ENA and NVMe drivers, and ENA Express support. `[VERIFIED resize-limitations.html, _verified-so-far]`
- **ENA driver minimums by Nitro version:**
  - Linux ENA 2.2.9g or later is required on Nitro v5+. Earlier versions fail to attach the ENI.
  - Windows ENA ≥ 2.2.3.
  - Linux kernels for Nitro v4+: upstream 5.9, AL2 4.14.186, RHEL 8.4, Ubuntu 20.04 5.4.0-1025-aws.
  - Graviton needs a 64-bit ARM AMI and UEFI/ACPI.

  `[VERIFIED https://docs.aws.amazon.com/ec2/latest/instancetypes/ec2-nitro-instances.html, 2026-12-09]`
  - Consequence: **m5 (Nitro v2) → m8i/m8a/m9g (v6) is not driver-free** for old AMIs. AL2 kernel 4.14 is not supported on Graviton5. `[VERIFIED https://aws.github.io/graviton/os.html, 2026-12-09]`
- **Effort scale:** Cost Optimization Hub rates EC2 upgrades as **Medium** without a hypervisor change and **High** with one (Xen→Nitro). AGENTS.md defaults to `low`. `[VERIFIED coh-optimization-strategies, _verified-so-far]` `[OPINION: use low for Nitro→Nitro of the same vendor, medium for Xen→Nitro or Nitro v≤4→v5+ when the AMI age is unknown]`

##### 3.5 T-family

- Unlimited CPU-credit price per vCPU-hour:

  | Family | Linux/RHEL/SLES | Windows |
  |---|---|---|
  | T2/T3 | $0.05 | $0.096 |
  | T4g | $0.04 | — |
  | T8i | $0.06 | $0.115 |
  | T9g | $0.05 | — |

  The same rate applies across sizes, purchase options and regions. `[VERIFIED https://aws.amazon.com/ec2/pricing/on-demand/, 2026-12-09]` T3a credit price: UNVERIFIED.
- **Credit price rises in newer generations** (T8i $0.06 vs T3 $0.05; T9g $0.05 vs T4g $0.04), and so does the hourly price (t8i.medium .04992 vs t3 .0416; t9g .04166 vs t4g .0336). A T3→T8i bump costs more on both lines. `[INFERENCE]`
- T3/T3a/T4g/T8i/T9g launch in Unlimited mode by default. Surplus is charged when:
  - the 24 h average exceeds baseline;
  - surplus exceeds the 24 h earn cap;
  - the instance is stopped or terminated;
  - the mode is switched to standard.

  A T3 continuously at 100% costs about 1.5× an equivalent M5. Break-even vs M5: t3.large 42.5%, t3.xlarge/2xlarge 52.5%. `[VERIFIED https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/burstable-performance-instances-unlimited-mode-concepts.html, 2026-12-09]`
- Bill signal: a separate credit line per family. A Builder-Center post shows it as "T3CPUCredits", in vCPU-hours. The exact CUR usage-type string (`<REGION>-CPUCredits:t3` is the expected form) is **UNVERIFIED**; confirm it in Track A. CloudWatch `CPUSurplusCreditsCharged` is a metric, not a bill field.
- Twin rule `[INFERENCE]`:
  - Twin the instance-hours (t2→t3/t3a; t3→t3a).
  - Carry the credit line through **unchanged** as an add-back. It is family-priced and the twin's credit consumption is unknowable from the bill.
  - Treat any credit spend above about 50% of instance-hour cost as a signal that the workload is sustained, so flag it for an M-family review. Do not auto-twin it.

##### 3.6 Local-NVMe families and the D-BUNDLE add-back (us-east-1, 730 h)

| Source | Source $/mo | Twin + add-back | Twin $/mo | Result |
|---|---|---|---|---|
| m5d.xlarge (1×150 NVMe) | 164.98 | m6id.xlarge (1×237 NVMe, same class) | 173.23 | **+5%**, so not a saving |
| m5d.xlarge | 164.98 | m6i.xlarge 140.16 + gp3 150 GiB 12.00 (3,000 IOPS/125 MiB/s) | 152.16 | −7.8%, **but not equivalent** (latency, IOPS) |
| m5d.xlarge | 164.98 | m6i + gp3 150 GiB + 16,000 IOPS (+65.00) | 217.16 | +32% |
| i3.xlarge (1×950 NVMe) | 227.76 | i4i.xlarge | 250.39 | +10% |
| i3.xlarge | 227.76 | r6i.xlarge 183.96 + gp3 950 GiB 76.00 (plus up to 77k IOPS to approach NVMe, max 80k) | ≥259.96 | +14% before IOPS |
| d3.xlarge (3×2000 HDD) | 364.27 | r6i.xlarge 183.96 + st1 6,000 GiB 270.00 | 453.96 | +25% |

`[INFERENCE: arithmetic on the §3.2 prices and the §2 EBS rates]`

- Rule: local-disk sources default to `already-optimal (bundle)` or passthrough. A same-family-letter Graviton `d` variant (m5d→m7gd .2136 → $155.93, −5.5%, local disk kept) is the only cheap path, and it is ARM-gated. `[INFERENCE]`
- Local NVMe is ephemeral; EBS is persistent. The add-back changes durability semantics and must be stated. `[OPINION]`

---

#### 4. Findings — Graviton gating

- **Windows: all versions unsupported on Graviton.** Supported Linux (arm64):
  - AL2023; AL2 (EOL 2026-06-30)
  - Ubuntu 20.04/22.04/24.04 and Ubuntu Pro 22.04
  - SUSE 15 SP2+
  - RHEL 8.2+ (RHEL 7 only on A1)
  - Alma/Rocky 8.4+, CentOS Stream 9, Debian 10–12
  - FreeBSD 13.5/14.2/14.3, Alpine, Flatcar

  `[VERIFIED https://aws.github.io/graviton/os.html, 2026-12-09]`
- SQL Server: AWS's Graviton pages do not mention it. On EC2 it always ships with a Windows or RHEL operation code (`:0004/:0100/:0200/:0006/:0102/:0202/:0014/:0110/:0210`), so the gate is decidable from the bill. SQL-Server-on-Linux arm64 support: **UNVERIFIED**, so treat it as blocked.
- What a bill can decide `[INFERENCE]`:
  - **Hard NO:** any Windows, Windows BYOL or SQL Server operation code, so `arch_compatible=false`.
  - **Unknown:** Linux/RHEL/SUSE/Ubuntu Pro codes only show that the OS has an arm64 build. App binaries, agents, ISV licences and AMIs are invisible on the bill.
  - The bill cannot produce a **YES**. "Already on Graviton elsewhere in the account" is a weak prior, not proof.
- **Compute Optimizer** infers workload types from resource names, tags and configuration only: EMR, Cassandra, Hadoop, Memcached, NGINX, PostgreSQL, Redis, Kafka, SQL Server. It uses them to grade Graviton migration effort. `[VERIFIED https://docs.aws.amazon.com/compute-optimizer/latest/ug/inferred-workload-type.html, 2026-12-09]` Tags and names exist in CUR (`resource_tags`), so a similar *effort hint* is possible, but never an assertion of compatibility. `[INFERENCE]`
- Conclusion: `arch_compatible` must be **customer-asserted** (per account, tag or resource). The bill can only set it to `false`. This confirms D-GATE and §3.1. `[OPINION]`

---

#### 5. Findings — Price List

- **Endpoints:** see _verified-so-far (index → service index → `region_index.json` → `<region>/index.json|csv`). Savings Plans have their own tree.
- **JSON schema** `[VERIFIED https://docs.aws.amazon.com/awsaccountbilling/latest/aboutv2/reading-service-price-list-file-for-services.html, 2026-12-09]`:
  - Top level: `formatVersion, disclaimer, offerCode, version, publicationDate, products{sku:{sku, productFamily, attributes{}}}, terms`.
  - `terms.OnDemand|Reserved.<sku>.<sku.offerTermCode>`: `{offerTermCode, sku, effectiveDate, termAttributesType, termAttributes, priceDimensions.<rateCode>{rateCode, description, unit, startingRange, endingRange, pricePerUnit{USD}}}`.
  - There is also a newer `FlatRate` terms block.
  - CSV: 5 metadata rows, header on row 6.
- **Schema doc vs real data:** the CLI sample product uses **`beginRange`/`endRange`** and **`appliesTo`**, not `startingRange`/`endingRange`. Parse both. `[VERIFIED https://docs.aws.amazon.com/cli/latest/userguide/cli_pricing_code_examples.html, 2026-12-09]`
- Reserved `termAttributes` keys are `LeaseContractLength`, `PurchaseOption`, `OfferingClass`. `[VERIFIED finding-prices-in-service-price-list-files.html, 2026-12-09]`
- **AmazonEC2 attribute names** from `describe-services` include:
  - `instanceType, instanceFamily, vcpu, memory, physicalProcessor, processorArchitecture, physicalCores, clockSpeed, storage, networkPerformance, dedicatedEbsThroughput`
  - `operatingSystem, tenancy, preInstalledSw, licenseModel, capacitystatus, currentGeneration`
  - `normalizationSizeFactor, location, locationType, usagetype, operation`
  - EBS: `volumeType, storageMedia, maxIopsvolume, maxThroughputvolume, maxVolumeSize, maxIopsBurstPerformance`
  - `productFamily, termType`

  `[VERIFIED same CLI page; the example output is old (2018 data)]`
  - `regionCode` and `volumeApiName`: **UNVERIFIED** (not in that list). Run `aws pricing describe-services --service-code AmazonEC2` at build time.
  - Note the casing traps: `capacitystatus`, `maxIopsvolume`.
- **On-Demand SKU disambiguation:** `[INFERENCE: standard practice; not re-verified]`
  - Filter `capacitystatus=Used`, `tenancy=Shared`, `preInstalledSw=NA`, `licenseModel` and `operatingSystem` matching the bill's `operation` code.
  - Otherwise several SKUs match one `instanceType`/region.
  - `currentGeneration=Yes|No` is the deterministic "previous generation" flag.
- **Change detection** `[VERIFIED https://docs.aws.amazon.com/awsaccountbilling/latest/aboutv2/price-notification.html, 2026-12-09]`:
  - SNS `arn:aws:sns:us-east-1:278350005181:price-list-api` fires on every change; `…:daily-aggregated-price-list-api` sends a daily roll-up; Savings Plans use `arn:aws:sns:us-east-1:626627529009:SavingsPlanPublishNotifications`.
  - Each message carries `offerCode, version, timeStamp, url.JSON/CSV, regionIndex`.
  - Files "can change anytime".
  - Detecting new SKUs means diffing the `instanceType` set between consecutive versions from the version index (D-FRESHNESS). `[INFERENCE]`
- **Availability per region:**
  - A region offer file containing the SKU means it is priced, not necessarily launchable for an account. `[INFERENCE]`
  - `ec2 DescribeInstanceTypeOfferings` (`LocationType` = region | availability-zone | availability-zone-id | outpost; filters `instance-type`, `location`) is the launchability check, but it needs credentials. `[VERIFIED https://docs.aws.amazon.com/AWSEC2/latest/APIReference/API_DescribeInstanceTypeOfferings.html, 2026-12-09]`
- **Static pricing JSON:** the console's `b0.p.awsstatic.com/.../ec2-ondemand-without-sec-sel/<Location>/<OS>/index.json` (~718 KB for us-east-1 Linux) is a far lighter OD-only source with fields `price, vCPU, Memory, Storage, Network Performance, Instance Type, Operating System, License Model, Pre Installed S/W`. It is undocumented, though, so use it as a cross-check only. `[VERIFIED fetched 2026-12-09]` `[OPINION]`
- AmazonEC2 offer file size and update cadence: **UNVERIFIED** (no official page found).

---

#### 6. Rule table draft (`adapters/aws/rules/`)

The effort scale follows D-EFFORT. Confidence: A = automatic, S = safe, R = needs-review. "Rank" means: pick the cheapest valid target by Price List OD price in the source region, never by generation.

| # | Source | Valid targets | Conditions / gates | Effort | Conf. | Caveats | Official URL |
|---|---|---|---|---|---|---|---|
| E1 | gp2 | gp3 | Always valid. Provision IOPS = max(3000, 3·S) when S>1000 GiB; throughput = gp2 sustained (≤170: 125; 170–334: 0.75·S; ≥334: 250) | none | **A** with per-volume size (CUR + resource IDs); **S** on flat bill, reporting the [5%, 20%] band | gp2 burst to 250 MiB/s on 170–250 GiB is not matched; ≤4 mods/24 h; optimizing window; cannot shrink | https://docs.aws.amazon.com/ebs/latest/userguide/general-purpose.html ; https://aws.amazon.com/ebs/pricing/ |
| E2 | gp3 | (gp3a) advisory only | Needs stored bytes (`VolumeConsumedBytes`), which is not on the bill; region not in the exclusion list; Nitro + TRIM-capable OS | low | R (advisory, not priced) | No free baseline (~$10/mo fixed in us-east-1); not Multi-AZ | https://aws.amazon.com/ebs/adaptive-volumes/ |
| E3 | io1 (`piops`) | io2 | Valid when io2 price ≤ io1 in the region (check the Price List); keep the same IOPS | none (UNVERIFIED that it is Elastic Volumes in-place) | S | Non-Nitro capped at 32k IOPS on both; durability improves | https://docs.aws.amazon.com/ebs/latest/userguide/provisioned-iops.html |
| E4 | io2 | (io2a) advisory | Same as E2; not Multi-AZ | none | R (advisory) | Savings need stored bytes | https://aws.amazon.com/about-aws/whats-new/2026/11/ebs-adaptive-volumes |
| E5 | standard (magnetic) | gp3 (3,000 IOPS / 125 MiB/s) | Always ≥ on performance; the price comparison needs the Price List (magnetic rate UNVERIFIED); also price the I/O line | low (UNVERIFIED Elastic Volumes path) | S | Drop the `EBS:VolumeIOUsage` line into the bundle comparison | https://docs.aws.amazon.com/ebs/latest/userguide/ebs-volume-types.html |
| E6 | st1, sc1 | none | — | — | already-optimal | gp3 costs more per GB | same + ebs/pricing |
| E7 | snapshot standard | (archive) advisory | 90-day min; restore fee; access semantics change | — | not emitted in v1 | Full-vs-incremental cost effect UNVERIFIED | https://aws.amazon.com/ebs/pricing/ |
| C1 | m4 / c4 / r4 / t2 (prev-gen; Xen UNVERIFIED) | x86 Nitro same-size in M/C/R/T, ranked (typically m5/m6i/**m6a**, c5/c6i, r5/r6i/**r6a**, t3/**t3a**) | Same arch; `currentGeneration=No` on source; ENA/NVMe drivers | medium (hypervisor change) | S | AMI/driver work; COH calls this High | https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/resize-limitations.html ; https://docs.aws.amazon.com/ec2/latest/instancetypes/ec2-nitro-instances.html |
| C2 | Intel M/C/R gen5–8 (m5, m6i, m7i, m8i …) | Same-class Intel and AMD gens with same vCPU and ≥ memory, ranked; **include AMD 6th gen (SMT) as an equivalent x86 twin** | Twin must be ≥ source on network and EBS baseline (spec table); excludes -flex (see C4); Nitro v5+ target requires ENA ≥2.2.9 | low (Nitro→Nitro) / medium (target Nitro v5+, AMI age unknown) | S | Newer Intel gens are **≥ price** at the same size, so expect many `already-optimal` results; AWS price-performance claims only pay off with rightsizing (out of v1) | gp.html ; https://aws.amazon.com/ec2/pricing/on-demand/ |
| C3 | AMD m5a/m6a/m7a/r6a… | Same-class x86, ranked | m7a/m8a sources have 1 core per vCPU; a twin with SMT (Intel/m6a) has **fewer physical cores**, so it is not ≥ | low | S (SMT source→SMT target); R (non-SMT source→SMT target) | Core-count mismatch | https://aws.amazon.com/blogs/aws/new-general-purpose-amazon-ec2-m8a-instances-are-now-available |
| C4 | Any non-flex Intel M/C | m7i-flex / m8i-flex / c7i-/c8i-flex | ≤16xlarge | low | R | Full CPU only "95% of the time"; **half the EBS and network baseline** | https://aws.amazon.com/blogs/aws/new-general-purpose-amazon-ec2-m8i-and-m8i-flex-instances-are-now-available ; gp.html |
| C5 | x86 M/C/R (Linux ops only) | Graviton m6g…m9g, c7g…c9g, r7g…r9g (same vCPU, ≥ memory), ranked | **`arch_compatible is True`** (customer-asserted); operation not Windows or SQL Server; OS in the arm64 list | medium | R | Graviton5 not supported on AL2 kernel 4.14; m9g ≈ m5 price; possible EC2 Instance SP stranding (Track C) | https://aws.github.io/graviton/os.html ; https://aws.github.io/graviton/transition-guide.html |
| C6 | Graviton gen N | Older or newer Graviton of the same class, ranked | Same arch | low | S | Newer Graviton costs **more** per hour, so the usual result is `already-optimal` | price table §3.2 |
| C7 | T-family (t2, t3, t3a, t4g, t8i, t9g) | Same-size T, same arch, ranked (t2→t3/t3a; t3→t3a; x86→t4g/t9g only via C5 gate) | Twin instance-hours only; carry the CPU-credit line through as an add-back at the target family's credit rate | low | S (instance-hours); R when credits > ~50% of hours cost | Newer T gens cost more per hour and per credit; T3/T3a/T4g/T8i/T9g default to Unlimited | https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/burstable-performance-instances-unlimited-mode-concepts.html ; https://aws.amazon.com/ec2/pricing/on-demand/ |
| C8 | Local-disk (m5d, m6id, r5d, i3, i4i, i7i, i7ie, d3 …) | (a) same-arch `d`/`i` family with ≥ local capacity and count, ranked; (b) EBS-only twin + EBS add-back = D-BUNDLE | (b) is never `safe`: latency and IOPS differ, ephemeral vs persistent | medium (a); high (b) | R | Worked examples show add-back usually loses | §3.6 ; https://aws.amazon.com/ebs/pricing/ |
| C9 | Windows / SQL Server ops (`:0002/:0800/:0006/:0102/:0202/:0004/:0100/:0200`) | x86 only (C1–C4) | ARM forbidden (hard `arch_compatible=false`) | low–medium | S | Licence-included rates differ per family; price with matching `operatingSystem` + `preInstalledSw` | https://aws.github.io/graviton/os.html ; https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/billing-info-fields.html |

---

#### 7. Impact on the plan

- **AGENTS.md §4 "EC2 generation bumps… usually cheaper/hr": CONTRADICTED** for same-size Intel and Graviton generations (§3.2). Reframe it as "previous-gen exit + vendor switch (AMD 6th gen) + Graviton". Keep "newest gen" only as a tie-break among equal prices.
- **§4 "gp2→gp3 nearly always cheaper": CONFIRMED and sharpened.** Never more expensive at equal sustained performance in us-east-1. There is a lower savings bound of ≈5% for flat bills. Refines tension #1: on a flat bill, `safe` with a band; with per-volume sizes, `automatic`.
- **D-IDEMPOTENT: REFINED.** gp3 and the latest gens are no longer trivially optimal (gp3a, AMD/flex). "Already optimal" must mean "no cheaper *valid* twin by Price List".
- **D-EFFORT defaults: CONTRADICTED by AWS's own COH scale** (EBS Low, EC2 Medium/High, Graviton High/Very High). Decide whether to align with it or document why not.
- **D-PRICING-TRUTH: CONFIRMED and extended.** Two new trap classes:
  - Unit mismatch: gp3 throughput is published per GiBps-mo.
  - Pricing-page examples phrased "in a region that charges" are not a rate card.
- **D-BUNDLE / §8.2: CONFIRMED.** The add-back math mostly yields `already-optimal (bundle)`.
- **§3.1 ARM gate: CONFIRMED.** The bill can only produce `arch_compatible=false`.
- **D-FRESHNESS:**
  - Use SNS `price-list-api` + version diff + the `currentGeneration` attribute.
  - The gen map moved in 2026: Graviton5 M/C/R/T9g, T8i, AMD 8th gen.
  - Add Multi-AZ EBS and gp3a/io2a usage types to Track A's parse list once known.

#### 8. Brainstorm (ranked by credibility risk)

1. Recommending m8i/m9g "because newer". Our own numbers would show a cost *increase*. Rank purely by price.
2. Reading $0.06 off the pricing page, or reading 40.96 from the Price List per MiB/s. Either overstates gp3 extra-throughput cost by 50% to 1000×. Add a unit-normalization gate.
3. Treating -flex as equal. Half the EBS/network baseline can surface on I/O-heavy hosts.
4. m7a/m8a ↔ Intel: equal vCPU is not equal cores. Both directions mislead.
5. gp2 volumes of 170–250 GiB whose workloads rely on the 250 MiB/s burst. After migration at 125 MiB/s they throttle; surface it as a caveat.
6. Volumes recently modified (≤4/24 h limit). Rare, but applies to automation.
7. Multi-AZ gp3/io2 volumes (2× rates) parsed as single-AZ. Usage types are unknown, so they need Track A.
8. CPU-credit lines orphaned when T is twinned, breaking 100% reconciliation.
9. An old Price List ENA/AMI gate: an m5 on an ancient AL2 kernel cannot boot on Nitro v5/v6.

#### 9. Open questions for Harsh/Prashant

- Should v1 present gp2→gp3 on flat bills as a band [≈5%, 20%] or as a single "up to 20%" figure? (Finance trust vs simplicity.)
- Align D-EFFORT with Cost Optimization Hub's scale, or keep the scaled-down one and document the difference?
- Do x86 vendor switches (Intel↔AMD) belong under the `ec2_generation_bump` anchor or under a new `ec2_vendor_switch` anchor (D-ANCHORS)?
- -flex: exclude in v1, or emit as `needs-review`?
- gp3a/io2a: is an advisory-only anchor acceptable for v1, or should it wait until stored bytes can be ingested (CloudWatch is out of v1)?
- Is the undocumented awsstatic OD JSON acceptable as a cross-check source alongside the Price List?

#### 10. Sources (all retrieved 2026-12-09)

- EBS pricing — https://aws.amazon.com/ebs/pricing/ (also /jp/)
- EBS General Purpose page — https://aws.amazon.com/ebs/general-purpose/
- EMR gp2/gp3 comparison — https://docs.aws.amazon.com/emr/latest/ManagementGuide/emr-plan-storage-compare-volume-types.html
- EMR gp3 IOPS/throughput selection — https://docs.aws.amazon.com/emr/latest/ManagementGuide/emr-plan-storage-gp3-migration-selection.html
- AWS Storage Blog, gp2→gp3 — https://aws.amazon.com/blogs/storage/migrate-your-amazon-ebs-volumes-from-gp2-to-gp3-and-save-up-to-20-on-costs/
- Prescriptive guidance, gp2→gp3 — https://docs.aws.amazon.com/prescriptive-guidance/latest/optimize-costs-microsoft-workloads/ebs-migrate-gp2-gp3.html
- gp3 limits What's New (2025-09) — https://aws.amazon.com/about-aws/whats-new/2025/09/amazon-ebs-size-provisioned-performance-gp3-volumes
- gp3 launch post (2020) — https://aws.amazon.com/blogs/aws/new-amazon-ebs-gp3-volume-lets-you-provision-performance-separate-from-capacity-and-offers-20-lower-price
- re:Post, gp3 throughput Price List unit — https://repost.aws/questions/QUcQ2CJR9dQveSwtJy-SsDDQ/bug-with-provisioned-throughput-in-pricing-api-for-amazonec2
- Elastic Volumes modification limits What's New (2026-01) — https://aws.amazon.com/about-aws/whats-new/2026/01/amazon-ebs-up-to-four-volume-modifications
- Modify-volume requirements — https://docs.aws.amazon.com/ebs/latest/userguide/modify-volume-requirements.html
- Monitoring volume modifications — https://docs.aws.amazon.com/ebs/latest/userguide/monitoring-volume-modifications.html
- Adaptive volumes — https://aws.amazon.com/ebs/adaptive-volumes/ ; https://aws.amazon.com/about-aws/whats-new/2026/11/ebs-adaptive-volumes ; https://dev.classmethod.jp/en/articles/amazon-ebs-adaptive-volumes-gp3a/ (third-party)
- EBS volume types — https://docs.aws.amazon.com/ebs/latest/userguide/ebs-volume-types.html
- Provisioned IOPS volumes — https://docs.aws.amazon.com/ebs/latest/userguide/provisioned-iops.html
- EC2 On-Demand pricing — https://aws.amazon.com/ec2/pricing/on-demand/ plus its awsstatic JSON (us-east-1 Linux)
- EC2 instance types — https://aws.amazon.com/ec2/instance-types/ ; https://docs.aws.amazon.com/ec2/latest/instancetypes/gp.html ; https://docs.aws.amazon.com/ec2/latest/instancetypes/ec2-nitro-instances.html
- New instance launches:
  - M8i/M8i-flex — https://aws.amazon.com/blogs/aws/new-general-purpose-amazon-ec2-m8i-and-m8i-flex-instances-are-now-available
  - M8a — https://aws.amazon.com/blogs/aws/new-general-purpose-amazon-ec2-m8a-instances-are-now-available
  - C9g — https://aws.amazon.com/about-aws/whats-new/2026/06/ec2-c9g-c9gd-instances-graviton5-processors-available/
  - R9g — https://aws.amazon.com/about-aws/whats-new/2026/08/amazon-ec2-r9g-and-r9gd-memory-optimized-instances-are-now-available/
  - T8i — https://aws.amazon.com/blogs/aws/new-low-cost-burstable-amazon-ec2-t8i-instances-are-generally-available/
  - T9g — https://aws.amazon.com/about-aws/whats-new/2026/11/ec2-t9g-instances-ga/
- Burstable Unlimited mode — https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/burstable-performance-instances-unlimited-mode-concepts.html ; https://aws.amazon.com/premiumsupport/knowledge-center/ec2-calculate-burst-credit-billing/
- Graviton — https://aws.github.io/graviton/os.html ; https://aws.amazon.com/ec2/graviton/getting-started/
- Compute Optimizer inferred workload types — https://docs.aws.amazon.com/compute-optimizer/latest/ug/inferred-workload-type.html
- Price List:
  - Reading service price list files — https://docs.aws.amazon.com/awsaccountbilling/latest/aboutv2/reading-service-price-list-file-for-services.html
  - Finding prices — https://docs.aws.amazon.com/awsaccountbilling/latest/aboutv2/finding-prices-in-service-price-list-files.html
  - Price notifications — https://docs.aws.amazon.com/awsaccountbilling/latest/aboutv2/price-notification.html
  - CLI pricing examples — https://docs.aws.amazon.com/cli/latest/userguide/cli_pricing_code_examples.html
- DescribeInstanceTypeOfferings — https://docs.aws.amazon.com/AWSEC2/latest/APIReference/API_DescribeInstanceTypeOfferings.html
- Plus every URL in `_verified-so-far.md` cited above.

---

#### Cross-track digest (Track B: 5 most important findings)

1. Same-size newer EC2 generations are **not cheaper per hour** in 2026 (m5 = m6i $0.192 < m7i < m8i; m6g < m7g < m8g < m9g). Like-for-like savings come from prev-gen exits, AMD 6th gen, t3a and Graviton. Rank by Price List, never by generation.
2. gp3 throughput in us-east-1 is **$0.04/MiB/s-month**. The pricing page's $0.06 is a hypothetical-region example. The Price List publishes this SKU per **GiBps-mo (40.96)**, a unit trap for D-PRICING-TRUTH.
3. gp2→gp3 at equal sustained performance is never more expensive in us-east-1. Flat bills get a provable savings band of **[≈5%, 20%]**.
4. gp3a/io2a (GA 2026-11-30) bill on stored bytes that no bill shows, and gp3a has no free baseline. They are advisory only, and "already gp3" is no longer automatically optimal.
5. The bill can only ever set `arch_compatible=false` (Windows/SQL op codes; Windows unsupported on Graviton). Local-NVMe add-backs usually cost more than the source, so those default to already-optimal (bundle).

#### Independent verification notes (2026-12-09)

No wrong numbers found. This file is RIGHT on the gp2→gp3 conflict with E (see `_verification-report.md` for the recomputation).

| Claim (location) | Verdict | Correct value / URL |
|---|---|---|
| us-east-1 gp3 throughput = $0.04 per MiB/s-month over 125 (§2.1) | confirmed | https://docs.aws.amazon.com/emr/latest/ManagementGuide/emr-plan-storage-compare-volume-types.html (explicitly US East (N. Virginia): $0.08/GiB, $0.04 per MiB/s-month over 125; gp2 $0.10) |
| aws.amazon.com/ebs/pricing $0.06 is an unnamed-region example; Multi-AZ example uses $0.080 = 2 x $0.04 (§2.1) | confirmed | https://aws.amazon.com/ebs/pricing/ (no N. Virginia rate table in the static page) |
| gp3 limits 3,000 IOPS / 125 MiB/s baseline, max 80,000 IOPS / 2,000 MiB/s, 1 GiB-64 TiB; gp2 3 IOPS/GiB min 100 max 16,000 at 5,334 GiB, 128 MiB/s <=170 GiB, burst to 250 for 170-334, 250 at >=334 | confirmed | https://docs.aws.amazon.com/ebs/latest/userguide/general-purpose.html |
| gp3a/io2a "GA 2026-11-30", billed on stored data, no gp3a baseline (§2.3) | confirmed with wording caveat | Page is dated "Nov 30, 2026" and says "available in the majority of AWS regions"; it does not use the words "generally available". https://aws.amazon.com/about-aws/whats-new/2026/11/ebs-adaptive-volumes |
| EBS modification limit: 4 per rolling 24 h, since 2026-01-15 (§2.2) | confirmed (posting date; no separate effective date) | https://aws.amazon.com/about-aws/whats-new/2026/01/amazon-ebs-up-to-four-volume-modifications |
| EC2 us-east-1 Linux OD $/h (§3.2): m5 .192, m6i .192, m7i .2016, m8i .21168, m7i-flex .19152, m8i-flex .2011, m6g .154, m7g .1632, m8g .17952, m9g .19568, m6a .1728, m7a .23184, m8a .24344 | confirmed (all 13) | official pricing JSON, publication 2026-12-08T22:57:38Z: https://b0.p.awsstatic.com/pricing/2.0/meteredUnitMaps/ec2/USD/current/ec2-ondemand-without-sec-sel/US%20East%20(N.%20Virginia)/Linux/index.json |
| Derived percentages in §3.2 and §3.6 (m6a -10%, m6g -19.8%, m9g +1.9%, m5d/i3/d3 add-back table, all x 730 h) | confirmed arithmetic | recomputed from the above. Minor: "AMD 6th gen about 10-15%" - data supports 10% only (m6a, r6a) |
| Windows (all versions) unsupported on Graviton; AL2 EOL 2026-06-30; Graviton5 does not support AL2 kernel 4.14 (§4) | confirmed | https://aws.github.io/graviton/os.html |
| -flex has half the EBS and network baseline (m7i-flex 625 Mbps / 3,600 IOPS / 0.781 Gbps; m8i-flex 630 / 3,600 / 0.937) (§3.3) | confirmed | https://docs.aws.amazon.com/ec2/latest/instancetypes/gp.html |
| -flex priced 5% below, full CPU 95% of time, max 16xlarge (§3.3) | confirmed | https://aws.amazon.com/blogs/aws/new-general-purpose-amazon-ec2-m8i-and-m8i-flex-instances-are-now-available |
| m7a/m8a no SMT (1 vCPU = 1 core) | confirmed | gp.html (threads per core 1) and https://aws.amazon.com/blogs/aws/new-general-purpose-amazon-ec2-m8a-instances-are-now-available |
| m5 and m6g EBS/network rows, m6a "2x2", m9g network "2.1/15" (§3.3) | could not confirm | the fetched slices of gp.html did not include them (m9g.xlarge EBS is 1500/12000 Mbps, 6000/48000 IOPS, not in B) |
| Unlimited credit prices T2/T3 $0.05 (Win $0.096), T4g $0.04, T8i $0.06 (Win $0.115), T9g $0.05 | confirmed | https://aws.amazon.com/ec2/pricing/on-demand/ |
| Launch dates: M8a 2025-10-08, M9g 2026-06-10, C9g 2026-06-30, R9g 2026-08-31, T8i 2026-09-17, T9g 2026-11-20 | confirmed | the six URLs in B §10 |
| Price-performance claims M8i 15% (not re-fetched), M8a 19%, T8i 30%, T9g 45%, Graviton5 25% | confirmed except M8i 15% (not re-fetched) | same URLs |
| COH effort: EBS upgrade Low; EC2 upgrade Medium/High; Graviton EC2 High/Very high | confirmed | https://docs.aws.amazon.com/cost-management/latest/userguide/coh-optimization-strategies.html |

Cross-file: (1) gp2→gp3: trust B over E. (2) E1 effort `none` is B's stated OPINION; COH says Low and E says low. Decide centrally; B documents the difference. (3) Gen-bump effort: B says low for Nitro-to-Nitro; E says Medium floor (COH). Decide centrally.


---

### Track C — `C-managed-db-and-commitments`

> **Correction (independent check, 2026-12-09):** db.m7i/r7i for Oracle is BYOL-only at every size, so Oracle License Included can never take an m7i/r7i twin. See "Independent verification notes" at the end.


Retrieval date for every `[VERIFIED …]` tag below: **2026-12-09** (several official pages were served from fetch caches dated 2026-11-07 → 2026-12-09; the content was current as served). Tags: `[VERIFIED url]`, `[INFERENCE]`, `[OPINION]`, `UNVERIFIED`.

---

#### 1. Summary

- RDS twins are **engine-gated, version-gated and licence-gated**: Graviton classes are MySQL/MariaDB/PostgreSQL only, with minimum minor versions per class. Newest x86 classes split by engine. `db.m8i`/`db.r8i` are SQL Server and Oracle only. `db.m8a`/`db.r8a` are MariaDB, MySQL, PostgreSQL and SQL Server up to 16xl. CUR does not carry the engine *version*, so a Graviton or 8th-gen twin can never be `automatic`.
- **Extended Support (ES) is the largest clean, bill-detectable RDS win.** RDS MySQL 8.0 entered ES on **2026-08-01**. RDS PostgreSQL 13 entered on 2026-03-01. Aurora MySQL v2 reaches its year-3 rate on **2026-12-01**. ES lines are separate usage types containing `ExtendedSupport`, RIs do not discount them, and they are also charged on Multi-AZ standbys.
- **SQL Server on 7th/8th-gen x86 is a different bill shape.** The licence is billed per vCPU-hour, separately ("unbundled"), and SMT is off by default from 2xlarge. That licence portion gets no commitment discount. A naive m5→m7i twin mis-prices both sides.
- **Aurora I/O-Optimized can be computed from bill data alone.** In us-east-1 the instance costs about 1.30× and storage 2.25×, and I/O drops to $0. Switch when IO$ > 0.30·Instance$ + 1.25·Storage$. The multipliers must be pulled per region from the price list, not hard-coded.
- **ElastiCache has three findings.** Redis OSS has **no 8th-gen Graviton nodes**; only Valkey and Memcached do. Valkey is 20% cheaper node-based, Redis OSS reservations carry over to Valkey, and Database SP covers only Valkey. Redis OSS v4/v5 have paid an 80% ES premium since 2026-02-01. Redis OSS→Valkey is a valid twin, but it is `needs-review` on bill-only data.
- **Pipeline 3: "discounted twin" must not be a per-row discount % carried across.** Commitments differ in whether they *follow* the twin:
  - Compute SP: follows.
  - Database SP: follows only to Gen 7+.
  - EC2 Instance SP, standard RI, RDS RI and ElastiCache RI: **strand** on a family change.
  - Recommendation: compute the per-row rate level, then run a mandatory portfolio-level commitment pass.

---

#### 2. Findings

##### 2.1 RDS instance-class × engine matrix (newest classes)

Source for this subsection: [VERIFIED https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/Concepts.DBInstanceClass.Support.html]. The page was only partly extracted: db.m6a, db.m7a, db.r5, db.t3 and db.t4g were not visible, so those rows are UNVERIFIED.

| Class | Db2 | MariaDB | MySQL | PostgreSQL | Oracle | SQL Server |
|---|---|---|---|---|---|---|
| db.m5 | No | Yes | Yes | Yes | Yes | Yes |
| db.m6i / db.r6i | Yes | Yes | 8.0, 8.4 | Yes | Yes | Yes |
| db.m7i / db.r7i | Yes | Yes | 8.0.32+ | 13.11+/14.9+/15.4+/16.1+/17.1+ | **BYOL only for 4xl+** (EE only for the largest sizes) | Yes (unbundled licence, see 2.2) |
| db.m8i / db.r8i | No | No | **No** | **No** | ≤4xl Yes; ≥8xl BYOL + EE only | Yes |
| db.m8a / db.r8a | No | Yes | Yes | Yes | No | Yes ≤16xl; no 24xl/48xl |
| db.m6g / db.r6g | No | Yes | 8.0, 8.4 | 12.7+ … | No | No |
| db.m7g / db.r7g | No | Yes | 8.0, 8.4 | 13.4+/14.5+/15+ | No | No |
| db.m8g / db.r8g | No | Yes | 8.0.32+ | 13.11+/14.9+/15.4+/16.1+/17.1+ | No | No |
| db.m9g | No | Yes | 8.0.40+ / 8.4.3+ | 13.18+/14.17+/15.10+/16.6+/17.2+/18.1+ | No | No |
| db.r9g | No | Yes | **8.4.5+ only** (not 8.0) | 14.18+/15.13+/16.9+/17.5+/18.1+ | No | No |
| db.x2iedn | Yes | Yes | 8.0, 8.4 | 13.4+ … | ≤4xl EE+SE2; ≥8xl EE | EE/SE only |
| db.z1d | No | No | No | No | Yes | Yes |

- Generation paths that follow from the table `[INFERENCE]`:
  - MySQL/MariaDB/PostgreSQL x86: `m5 → m6i → m7i → m8a`. There is **no m8i or r8i for these engines**; the 8th-gen x86 target is AMD m8a/r8a.
  - MySQL/MariaDB/PostgreSQL Graviton: `m6g → m7g → m8g → m9g`. r-family: `r6g → r7g → r8g → r9g`, with r9g requiring MySQL 8.4.5+.
  - SQL Server: `m5 → m6i → m7i → m8i | m8a(≤16xl)`.
  - Oracle LI: `m5 → m6i → m8i(≤4xl)`. m7i/r7i at 4xl and above is BYOL-only, so Oracle LI cannot take an m7i twin at those sizes.
  - Db2: `m6i → m7i`, with no 8th-gen class listed.
- Metal classes (`db.*.metal*`) are Oracle BYOL only. Treat them as passthrough. [VERIFIED same URL]
- Aurora classes (MySQL / PostgreSQL) [VERIFIED https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/Concepts.DBInstanceClass.SupportAurora.html]:
  - Graviton: r6g, r7g (Aurora MySQL 2.12+/3.03.1+), r8g (Aurora MySQL 3.08.0+; Aurora PostgreSQL 13.15+/14.12+/15.7+/16.3+/17.4+), r9g (specific version list only) and x2g.
  - x86: r5, r6i, r7i (Aurora MySQL 3.08.0+).
  - Burstable: t3/t4g, **medium and large only**.
  - Optimized Reads classes (r6gd, r6id, r8gd) are Aurora PostgreSQL only.
  - No r8i/m-classes are listed for Aurora.
- Previous-generation lifecycle: only db.m4, m3, x1e and x1 are marked "Deprecated". **db.m5/r5 are not flagged previous-gen.** [VERIFIED Concepts.DBInstanceClass.Support.html]

##### 2.2 Licence models

- **Oracle:**
  - License Included (LI) is **SE2 only**. BYOL covers SE2 and EE, and the BYOL price does not vary by edition. [VERIFIED https://aws.amazon.com/rds/oracle/pricing/]
  - RI size flexibility applies to **BYOL only**. [VERIFIED same; and https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/USER_WorkingWithReservedDBInstances.html]
- **SQL Server:**
  - LI covers Enterprise, Standard, Web and Express. BYOM (License Mobility with Software Assurance) covers EE, SE and Developer. [VERIFIED https://aws.amazon.com/rds/sqlserver/pricing/]
  - On M7i/R7i (and M8i/R8i/M8a/R8a per the pricing page) the instance and the SQL Server/Windows licence are **billed separately**. The licence is charged **per vCPU-hour** and "doesn't count toward AWS discounts".
  - Optimize CPU disables SMT on Intel 2xlarge and above (this halves licensed vCPUs). On AMD 2xl and above, 50% of cores are disabled by default.
  - Microsoft has a 4-vCPU licensing minimum, so xlarge and smaller cannot reduce vCPUs.
  - AWS claims "up to 55%" lower than the previous generation, largest at 2xl+ and Multi-AZ.
  - Sources: [VERIFIED https://aws.amazon.com/about-aws/whats-new/2025/12/amazon-rds-sql-server-optimized-cpu-lower-prices], [VERIFIED https://aws.amazon.com/rds/sqlserver/pricing/]
- Database SP on SQL Server covers the instance price only; the licence is billed at on-demand rates. [VERIFIED https://aws.amazon.com/savingsplans/database-pricing/]
- RDS RIs: no size flexibility for **SQL Server or Oracle LI**. Matching requires region, engine, edition, licence type and (for those engines) exact size. [VERIFIED USER_WorkingWithReservedDBInstances.html]
- `[INFERENCE]` For SQL Server/Oracle LI the licence usually dominates the line cost. The twin must be priced as **instance + licence as two components** (D-BUNDLE applies to licence, not just storage). The licence component should be shown as *non-discountable* in Pipeline 3.
- UNVERIFIED: how unbundled SQL Server licence lines are named in CUR (separate usage type? separate SKU?).

##### 2.3 Multi-AZ variants

- **Multi-AZ DB cluster** (one writer and two readable standbys) [VERIFIED https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/multi-az-db-clusters-concepts.html]:
  - Engines named on the page: MySQL and PostgreSQL.
  - Instance classes are restricted to local-NVMe "d" classes: db.c6gd, m5d, m6gd, m6id, m6idn, **m8gd**, r5d, r6gd, r6id, r6idn, **r8gd**, x2iedn.
  - It is not Aurora.
- RI normalization: Single-AZ large = 4, Multi-AZ instance = 8, **Multi-AZ DB cluster = 12** (3×). Reserved instances apply to both Single-AZ and Multi-AZ. [VERIFIED USER_WorkingWithReservedDBInstances.html]
- `[INFERENCE]` Rules that follow:
  - A twin must keep `deployment_option` (Single-AZ / Multi-AZ instance / Multi-AZ cluster) **exactly**.
  - A Multi-AZ cluster can only twin to another cluster-eligible d-class (`m6gd → m8gd`, `r6gd → r8gd`; x86 `m5d → m6id`).
  - Never twin a cluster to a non-d class.
- UNVERIFIED (officially): the usage-type token for Multi-AZ cluster in CUR. Only third-party sources show `Multi-AZUsage:` / `Multi-AZClusterUsage:`.

##### 2.4 RDS storage

- gp3 striping thresholds: Db2/MariaDB/MySQL/PostgreSQL 400 GiB; Oracle 200 GiB; SQL Server has none. Crossing a threshold re-provisions volumes, can take hours and adds I/O latency. [VERIFIED https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/CHAP_Storage.html — from _verified-so-far]
- `[INFERENCE]` **gp2→gp3 twin rule on RDS:**
  - Below the threshold, gp3 is fixed at 3,000 IOPS / 125 MiB/s and cannot be raised. A gp2 volume below 400 GiB has a baseline of at most 1,197 IOPS (3 IOPS/GiB), which is under gp3's 3,000. A gp2 volume only exceeds 3,000 IOPS above 1,000 GiB, where gp3 has a 12,000 baseline. So there is **no under-provision gap at baseline** for MySQL/MariaDB/PostgreSQL.
  - **Oracle:** 200–399 GiB is striped with a 12,000 baseline, so there is no gap either.
  - **SQL Server:** no striping. A gp2 volume over 1,000 GiB (baseline above 3,000 IOPS) needs provisioned gp3 IOPS (billed) to match. The add-back must be priced (D-BUNDLE).
  - Burst: gp2 striped volumes burst to 12,000 between the threshold and 3,999 GiB. A workload that relies on burst for <400 GiB volumes gets only 3,000 on gp3. The same burst-reliance caveat as EBS applies (needs-review if unknowable).
- **gp3 vs gp2 price on RDS: UNVERIFIED.** The RDS engine pricing pages' storage tables did not extract, and no official text compares the two. The RDS gp3 launch post says only that gp3 includes 3,000 IOPS in the storage price. [VERIFIED https://aws.amazon.com/about-aws/whats-new/2022/11/amazon-rds-general-purpose-gp3-storage-volumes] Price it from the AmazonRDS offer file per region. **Do not assume the EBS 20% discount carries over.**
- **io1 → io2 Block Express:**
  - io1 and io2 BE "are billed at the same rate".
  - io1, gp2 and gp3 can all be modified without downtime.
  - io2 BE durability is 99.999% vs 99.9%.
  - Source: [VERIFIED https://aws.amazon.com/blogs/database/optimize-amazon-rds-performance-with-io2-block-express-storage-for-production-workloads]
  - `[INFERENCE]` This is a **zero-$-saving, perf/durability-only** twin. Mark it `already-optimal-on-price` or advisory, not "optimized".
  - Note the storage-optimization lock: no further modification until that state finishes. [VERIFIED same blog]
- Dedicated Log Volume (io1) example: $0.125/GiB-mo + $0.10/IOPS-mo Single-AZ; double for Multi-AZ, us-east-1. [VERIFIED https://aws.amazon.com/rds/postgresql/pricing/]

##### 2.5 Extended Support (ES)

Dates:

| Engine/version | ES yr1 rate from | ES yr3 rate from | ES end | Source |
|---|---|---|---|---|
| RDS MySQL 5.7 | 2024-03-01 | 2026-03-01 | **2029-06-30** (extended) | [VERIFIED https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/MySQL.Concepts.VersionMgmt.html] |
| **RDS MySQL 8.0** | **2026-08-01** | 2028-08-01 | 2029-07-31 | same |
| RDS MySQL 8.4 | 2029-08-01 | 2031-08-01 | 2032-07-31 | same |
| RDS PostgreSQL 11 | 2024-04-01 | 2026-04-01 | 2027-03-31 | [VERIFIED https://docs.aws.amazon.com/AmazonRDS/latest/PostgreSQLReleaseNotes/postgresql-release-calendar.html] |
| RDS PostgreSQL 12 | 2025-03-01 | 2027-03-01 | 2028-02-29 | same |
| RDS PostgreSQL 13 | **2026-03-01** | 2028-03-01 | 2029-02-28 | same |
| RDS PostgreSQL 14 | 2027-03-01 | 2029-03-01 | 2030-02-28 | same |
| Aurora MySQL v2 (5.7) | 2024-12-01 | **2026-12-01** | 2029-06-30 | [VERIFIED https://docs.aws.amazon.com/AmazonRDS/latest/AuroraMySQLReleaseNotes/AuroraMySQL.release-calendars.html] |
| Aurora MySQL v3 (8.0) | 2028-05-01 | n/a | 2029-07-31 | same (standard support until 2028-04-30) |
| Aurora PostgreSQL 11/12/13 | UNVERIFIED (release calendar not fetched) | | | |
| ElastiCache Redis OSS v4, v5 | **2026-02-01** | 2028-02-01 | 2029-01-31 | [VERIFIED https://docs.aws.amazon.com/AmazonElastiCache/latest/dg/extended-support-versions.html] |
| ElastiCache Redis OSS v6 | 2027-02-01 | 2029-02-01 | 2030-01-31 | same |

Rates:

- RDS MySQL 5.7, US East (Ohio): $0.100/vCPU-hr in years 1–2 and $0.200 in year 3. [VERIFIED https://aws.amazon.com/rds/mysql/pricing/]
- PostgreSQL 12, Ohio: same $0.100 / $0.200. [VERIFIED https://aws.amazon.com/rds/postgresql/pricing/]
- Aurora: per vCPU-hr (provisioned) or **per ACU-hr (Serverless)**; Aurora PostgreSQL 12 Ohio $0.100 → $0.200. [VERIFIED https://aws.amazon.com/rds/aurora/pricing/]
- MySQL 8.0 and PostgreSQL 13 rates: UNVERIFIED (not shown; likely the same schedule, but do not assume).
- ElastiCache Redis OSS: premium of **80% of the OD node price in years 1–2 and 160% in year 3**. Example cache.m5.large, Ohio: $0.156 → $0.2808/hr. [VERIFIED https://aws.amazon.com/elasticache/pricing/]

Billing rules:

- RDS ES applies to Multi-AZ standbys and all cluster members. [VERIFIED https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/extended-support-charges.html; https://aws.amazon.com/blogs/aws-cloud-financial-management/estimating-the-charges-for-amazon-rds-extended-support]
- RIs do not discount RDS ES. [VERIFIED https://aws.amazon.com/rds/mysql/pricing/]
- ElastiCache ES = RI-discounted node rate **plus** a premium computed on the **OD** price. [VERIFIED https://docs.aws.amazon.com/AmazonElastiCache/latest/dg/extended-support-charges.html]

How ES appears in the bill:

- It is a separate usage type. Filter usage type on `ExtendedSupport`. [VERIFIED AWS CFM blog above]
- An Athena example uses `line_item_usage_type LIKE '%ExtendedSupport%'` with product `AmazonRDS` and line type `Usage`. [re:Post article, authorship unstated → treat the pattern as semi-official]
- Exact token format (e.g. `…ExtendedSupport:Yr1-Yr2:MySQL5.7`): UNVERIFIED. ElastiCache ES usage type: UNVERIFIED.

Opt-out mechanics: setting `EngineLifecycleSupport=open-source-rds-extended-support-disabled` on an instance already past end of support **forces a major-version upgrade**. [VERIFIED extended-support-charges.html]

`[INFERENCE]` Treat ES as its own optimization dimension, not a twin:
- Savings = 100% of the ES lines. This needs no rate lookup, because the lines are already in the bill.
- Effort is `medium` (major-version upgrade: Blue/Green, app testing).
- Confidence is `safe` for the $ figure and `needs-review` for the action.
- In CUR the ES line is also the only bill signal of the **engine major version**, which feeds the Graviton version gate. An instance with MySQL 5.7 ES lines cannot take any Graviton class (all need 8.0+).

##### 2.6 Aurora I/O-Optimized vs Standard; Serverless v2

Rates in US East (N. Virginia) [VERIFIED https://aws.amazon.com/rds/aurora/pricing/]:

| Item | Standard | I/O-Optimized |
|---|---|---|
| db.r6i.large | $0.29/hr | $0.377/hr (**×1.30**) |
| Storage | $0.10/GB-mo | $0.225/GB-mo (**×2.25**) |
| I/O | $0.20 per million | $0 |
| Serverless | $0.12/ACU-hr | $0.156/ACU-hr (×1.30) |

Rules:

- The page says Serverless, not "v2"; it is treated as v2 here `[INFERENCE]`.
- AWS's rule of thumb: if I/O is more than 25% of Aurora spend, I/O-Optimized can save up to 40%. [VERIFIED same]
- I/O-Optimized instances consume **30% more normalized RI units**, and existing Aurora RIs apply to both configurations. [VERIFIED https://aws.amazon.com/blogs/aws-cloud-financial-management/aurora-i-o-optimized-recommendations]
- You can switch to I/O-Optimized once per 30 days and back to Standard at any time. Switching has no downtime unless instances use NVMe-based storage. [VERIFIED same]
- Backup, snapshot and backtrack prices are unchanged, and cross-Region replication I/O is still charged. [VERIFIED https://docs.aws.amazon.com/rds/latest/auroraextendedcontent/aurora-faq-billing.html]

Bill-only break-even `[INFERENCE]`, per cluster (CUR with resource IDs) or per region/account (flat):

- `Std = I + S + IO`
- `Opt = a·I + b·S` (plus unchanged backup and replication I/O)
- Switch iff `IO > (a−1)·I + (b−1)·S`. With us-east-1 ratios (a = 1.30, b = 2.25): `IO > 0.30·I + 1.25·S`.
- `a` and `b` must be derived per region and per class from the price list. Ratios outside us-east-1 are UNVERIFIED.
- Use the OD-basis `I`. If `I` is RI-covered, the RI still applies but needs 30% more units, so the extra uncovered 30% is billed OD.
- Aurora usage-type tokens (`Aurora:StorageUsage`, `Aurora:StorageIOUsage`, IO-Optimized variants): UNVERIFIED officially. Detect I/O lines by `pricing_unit` / usage type containing `IO` under product AmazonRDS with database engine Aurora.

Flat-CSV caveat `[INFERENCE]`: without resource IDs, one I/O-heavy cluster and several idle ones aggregate together. The recommendation is then "region-level hint", `needs-review`.

##### 2.7 ElastiCache

Node families by engine [VERIFIED https://docs.aws.amazon.com/AmazonElastiCache/latest/dg/CacheNodes.SupportedTypes.html]:

| Engine | General | Memory | Data tiering | Network | Burstable | Min version for Graviton |
|---|---|---|---|---|---|---|
| Valkey | M8g, M7g, M6g, M5, M4 | R8g, R7g, R6g, R5, R4 | R8gd, R7gd, R6gd | C8gn, C7gn | **none listed** | 7.2 (all families) |
| Redis OSS | M7g, M6g, M5, M4 | R7g, R6g, R5, R4 | R6gd | C7gn | T4g, T3 | m6g/r6g/t4g 5.0.6; m7g/r7g/c7gn 6.2; r6gd 6.2.0 |
| Memcached | M8g, M7g, M6g, M5, M4 | R8g, R7g, R6g, R5, R4 | — | C8gn, C7gn | T4g, T3 | 1.5.16; 8g/c7gn/c8gn 1.6.6 |

- Only cache.t2 is previous generation.
- **Redis OSS has no 8th-gen node types.** Getting cache.r8g requires changing engine to Valkey.
- Valkey shows no T-family in the extracted table. UNVERIFIED whether T4g exists for Valkey; recheck before emitting a t→Valkey twin.

Pricing [VERIFIED https://aws.amazon.com/elasticache/pricing/; https://aws.amazon.com/about-aws/whats-new/2024/10/amazon-elasticache-valkey]:

- Valkey node-based is 20% lower and Serverless 33% lower than other engines.
- Serverless Valkey: $0.084/GB-hr storage, $0.0023 per million ECPU. Memcached: $0.125/GB-hr, $0.0034 per million ECPU.
- Example: cache.r7g.large $0.1752/hr. The page's examples conflict on cache.r7g.xlarge ($0.3496 vs $0.437), so example rates are **not** a rate card; use the price list.
- Graviton vs x86 per-node premium/discount: UNVERIFIED (tables not extractable).

Reserved nodes [VERIFIED https://docs.aws.amazon.com/AmazonElastiCache/latest/dg/CacheNodes.Reserved.html]:

- Size-flexible within the **same family and region**; r6g does not cover r6gd.
- Terms are 1 or 3 years, No, Partial or All Upfront. Discounts up to 48.2% / 52% / 55% respectively. [pricing page]
- Reservations cannot be cancelled and have no exchange program.
- Redis OSS reservations apply to Valkey. Valkey normalization is 0.8× (large: 3.2 vs 4), so a Redis OSS reservation covers about 20% more Valkey capacity.
- Valkey reservations apply to Valkey only.

Database SP covers ElastiCache **Valkey only**, Gen 7+, including ElastiCache Serverless for Valkey. [VERIFIED https://aws.amazon.com/savingsplans/faq/]

Redis OSS → Valkey [VERIFIED https://docs.aws.amazon.com/AmazonElastiCache/latest/dg/VersionManagement.HowTo.cross-engine-upgrade.html]:

- Described as a "drop-in replacement for Redis OSS 7".
- Minimal downtime (a few seconds of failover) from Redis OSS 5.0.6 or later; 30–60 s DNS failover from earlier versions.
- The endpoint is unchanged, but node IPs change.
- A cluster-mode-disabled single node must first be put in a replication group.
- Rollback exists only from Valkey 7.2 to Redis OSS 7.1.
- A custom parameter group needs matching static parameters.

**Recommendation** `[OPINION]`:
- Treat Redis OSS→Valkey as a valid twin under a **separate anchor** (`elasticache_engine_valkey`), with effort `low` and confidence `needs-review` by default.
- Raise to `safe` only when the customer asserts that the engine is Redis OSS ≥5.0.6 (≥7 ideal) and that the application uses no Redis-Ltd-only modules (ElastiCache never offered them, so the risk is low).
- Never mark it `automatic`: it is an engine change, and rollback is constrained.
- Emit the engine-only twin (`r7g Redis → r7g Valkey`) separately from the combined twin (`r6g Redis → r8g Valkey`), so finance sees the 20% engine saving apart from the generation saving.

##### 2.8 How commitments appear in CUR

| Commitment | Line item types | Key columns | Notes |
|---|---|---|---|
| Compute / EC2 Instance SP | `SavingsPlanCoveredUsage` (+ `SavingsPlanNegation` offset), `SavingsPlanRecurringFee`, `SavingsPlanUpfrontFee` | `savings_plan_savings_plan_a_r_n`, `_offering_type` (`ComputeSavingsPlans` / `EC2InstanceSavingsPlans`), `_purchase_term`, `_payment_option`, `_savings_plan_rate`, `_savings_plan_effective_cost`, `_instance_type_family`, `_region`, `_used_commitment`, `_total_commitment_to_date`, `_start_time`, `_end_time` | On covered usage, `UnblendedCost` is the OD equivalent and `SavingsPlanEffectiveCost` the actual cost `[INFERENCE from example]`. Negation carries blank SP rate. [VERIFIED https://docs.aws.amazon.com/cur/latest/userguide/cur-sp.html; https://docs.aws.amazon.com/cur/latest/userguide/table-dictionary-cur2-savings-plan.html] |
| Database SP | presumably the same SP line types | `offering_type` value for Database SP: **UNVERIFIED** (cur-sp page lists only Compute/EC2Instance) | 1-yr, no upfront (advance pay possible). Up to 35% (serverless), **up to 20% provisioned**. Gen 7+; ElastiCache Valkey only; licence excluded on SQL Server; can't combine with RIs on the same workload. [VERIFIED https://aws.amazon.com/savingsplans/faq/; https://aws.amazon.com/blogs/aws/introducing-database-savings-plans-for-aws-databases; https://aws.amazon.com/savingsplans/database-pricing/] |
| RI (EC2, RDS, ElastiCache, …) | `DiscountedUsage` (unblended rate 0), `RIFee` (monthly recurring), `Fee` (upfront) | `reservation_reservation_a_r_n`, `_effective_cost` (= amortized upfront for usage + recurring fee for usage), `_unused_quantity`, `_unused_recurring_fee`, `_unused_amortized_upfront_fee_for_billing_period`, `_normalized_units_per_reservation`, `_total_reserved_normalized_units`, `_unused_normalized_unit_quantity`, `_start_time`, `_end_time`, `_availability_zone`, `_modification_status`; `pricing_offering_class` (`Standard` / `Convertible`), `pricing_purchase_option`, `pricing_lease_contract_length`, `pricing_term`=`Reserved` | [VERIFIED https://docs.aws.amazon.com/cur/latest/userguide/table-dictionary-cur2-reservation.html; https://docs.aws.amazon.com/cur/latest/userguide/pricing-columns.html]. Zonal vs regional scope: **not documented as a column**. `reservation_availability_zone` exists, but its blank-for-regional semantics are UNVERIFIED. |
| Spot | `Usage` with usage type `region-SpotUsage:<type>` | Price List excludes Spot, so `pricing_*` / public-OD columns may be empty | [VERIFIED https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/ec2-billing-usage-reports.html; https://docs.aws.amazon.com/cur/latest/userguide/pricing-columns.html]. Operation gets a zone suffix (`RunInstances:…:SV006`) [from _verified-so-far]. |

- Application order: RIs first, then EC2 Instance SP, then Compute SP. The hourly commitment does not carry over. [VERIFIED https://docs.aws.amazon.com/savingsplans/latest/userguide/sp-applying.html — from _verified-so-far]
- **EC2 RI flexibility** [VERIFIED https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/apply_ri.html; https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/ri-modifying.html]:
  - Regional RIs are size-flexible. Size flexibility excludes zonal RIs, Windows, Windows+SQL, RHEL, SUSE, dedicated tenancy and some GPU/u7i types.
  - Standard RIs can be modified (AZ, scope, size within family and generation) but **cannot change family**.
- **Convertible RI** [VERIFIED https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/ri-convertible-exchange.html]:
  - Can be exchanged for another family, OS or tenancy in the same region, at equal or higher value (true-up for upfront).
  - The term end is unchanged. At least 24 h must remain. Many-to-one only.
- **RI Marketplace** [VERIFIED https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/ri-market-general.html]:
  - EC2 **Standard** only. Convertible, RDS and ElastiCache reservations cannot be sold.
  - At least 1 month must remain, with 30 days active. Volume-discount RIs are excluded. AWS India customers are excluded. Fee is 12% of upfront.
- **RDS RIs** [VERIFIED USER_WorkingWithReservedDBInstances.html]:
  - Size-flexible only within the class *type*; a db.r6i RI does not cover db.r6id or db.r7g.
  - No size flexibility for SQL Server or Oracle LI.
  - Cannot be cancelled. No Upfront is 1-year only.
  - No exchange program on the page.
- **Stranding matrix for a family/gen change** `[INFERENCE from the above]`:

| Current coverage | m5→m7i (same arch) | m5→m7g (Graviton) | db.r6g→db.r8g | Redis r6g→Valkey r8g |
|---|---|---|---|---|
| Compute SP | follows (rate changes) | follows | n/a | n/a |
| EC2 Instance SP (m5) | **stranded** until SP end | **stranded** | n/a | n/a |
| EC2 Standard RI (m5) | **stranded** (sellable on Marketplace if eligible) | **stranded** | n/a | n/a |
| EC2 Convertible RI | exchangeable (true-up) | exchangeable | n/a | n/a |
| RDS RI (db.r6g) | n/a | n/a | **stranded** (no exchange, no resale) | n/a |
| Database SP | n/a | n/a | r6g is Gen 6, so **not covered today**; the twin r8g **newly qualifies** | Valkey Gen 7+ **newly qualifies** |
| ElastiCache RI (r6g Redis) | n/a | n/a | n/a | covers Valkey **r6g only**; r8g is **stranded** |

##### 2.9 Discounted current vs discounted twin without inventing rates

Options compared `[OPINION]`:

| Option | Method | Verdict |
|---|---|---|
| A. Carry the row's observed discount % to the twin OD | `twin_disc = twin_OD × (1 − row_disc%)` | **Reject as default.** SP discount % differs per instance type and region, and RI/EC2-Instance-SP don't transfer at all. Acceptable only as a fallback labelled `reconstructed_observed_pct`. |
| B. Price-list rate for the twin under the **same plan type/term/payment** the row has | Compute SP: look up `discountedRate` for the twin's `discountedUsageType` in the SP offer file. EC2 Instance SP / RI: look up the **new** family's SP/RI rate (hypothetical re-commit). | **Adopt.** Uses the published `terms.savingsPlan[].rates[].discountedRate` (fields VERIFIED: https://docs.aws.amazon.com/awsaccountbilling/latest/aboutv2/reading-service-price-list-file-for-savings-plans.html). The Database SP offer-file code is UNVERIFIED. |
| C. Portfolio defaults (0.38 / 0.52 / 0.30 …) | `apply_od_basis` level 3 | Only when the plan type cannot be read from the row (flat CSV). Label `reconstructed_default`. |

Each Pipeline-3 twin row should carry **two numbers** and a commitment status `[OPINION]`:
- `disc_twin_as_committed`: what you would pay **today** if you moved before the commitment ends.
  - Compute SP: the twin's SP rate.
  - Stranded (EC2 Instance SP / RI): the twin at **OD**, plus the unchanged commitment fee that now goes unused (or floats to other eligible usage).
- `disc_twin_recommit`: the twin under a fresh commitment of the same type/term/payment, from the price-list rate. Show it only after the commitment `end_time`.

Label format to stamp, for example:
`basis=ec2_instance_sp | family=m5 | region=us-east-1 | term=3yr | payment=no_upfront | arn_end=2027-05-01 | twin_status=stranded | twin_rate_source=price_list:ComputeSavingsPlans@2026-12-09`

**Per-row vs portfolio** `[OPINION]`: do both, in sequence, and never sum per-row discounted savings into a "bill reduction" without the portfolio pass.
1. **Per-row** (rate level): stamp the twin's discounted *rate* and label on every row, using option B. This is apples-to-apples and auditable.
2. **Portfolio pass** (mandatory before any total): SPs and size-flexible RIs are pools, and the hourly SP commitment is fixed and does not carry over. Moving covered usage to a cheaper twin **frees** commitment dollars. Those dollars either absorb other OD usage (real saving) or go unused (zero saving until expiry). The pass:
   - aggregates per ARN;
   - re-runs coverage greedily in AWS order (RI → EC2 Instance SP → Compute SP);
   - reports realised savings, newly stranded $ per ARN with its end date, and the date savings become fully realisable.
   - This is the honest D-PRICING answer for Pipeline 3.
3. Flags (structured fields, not note text, per the passthrough-reason policy):
   - `commitment_strands` (ARN, type, end_time, $/hr at risk);
   - `commitment_newly_eligible` (e.g. Database SP after r6g→r8g);
   - `ri_exchangeable` (convertible) / `ri_resellable` (EC2 standard).

##### 2.10 OPEN-COMMITMENT-MODELING — minimum-viable "strong RI/SP candidate" flag

**CUR-only** (best with `TIME_GRANULARITY=HOURLY`) `[OPINION]`:
1. Key = (payer, region, commitment-scope key). The scope key is:
   - EC2 Instance SP / RI: family + OS + tenancy;
   - Compute SP: region-agnostic $;
   - RDS RI: engine + edition + licence + deployment + family;
   - ElastiCache: engine + family;
   - Database SP: Gen 7+ $.
2. Per hour, uncovered usage = `line_item_type='Usage'` AND `pricing_term='On-Demand'`. Exclude Spot (`SpotUsage`), `DiscountedUsage` and `SavingsPlanCoveredUsage`.
   - Express usage in normalized units: `lineItem` normalization factor for EC2/RDS-size-flex. ElastiCache Valkey uses 0.8×.
   - For SP, use OD $ per hour instead.
3. Baseline = **P10 of hourly uncovered usage** over the full period, requiring at least 28 days of data.
4. Coverage % = covered / (covered + uncovered) on the same key.
5. Discount `d`:
   - from the price list (RI offer term or SP `discountedRate`) for the exact SKU, term and payment;
   - otherwise `reconstructed_default`, labelled as such.
   - Break-even utilisation = `1 − d`. A commitment sized to `B` pays off iff usage is at least `B` for more than `(1−d)` of the hours.
6. Flag **strong** iff all hold:
   - the baseline at least 1 normalized instance (or at least $X/hr);
   - the baseline was present in ≥ (1−d) + margin (e.g. +15 pp) of hours;
   - no recommended twin moves that usage off the family. If a twin is recommended, flag the commitment **on the twin family** or use **Compute/Database SP** instead (cross-pipeline consistency);
   - the engine is not on ES (an upgrade comes first);
   - Database SP: the family is Gen 7+.
7. Output a size (`B`), $/hr, the label and the confidence. **Never** output a purchase quantity beyond `B`.

**False-positive risks** `[INFERENCE]`:
- Daily or monthly granularity hides troughs. Average/24 overstates the baseline; use min-day/24 and downgrade to `possible`.
- Org-level commitments float across accounts. A member-account CUR shows only its own data ([VERIFIED via _verified-so-far, table-dictionary-cur2]), so it may flag usage the payer already covers.
- Migrations or decommissions inside the period: the last N days may be zero. Check a trailing-14-day baseline too.
- Commitments expiring soon (`end_time`): the "uncovered" usage looks steady only after expiry. Include coverage that ends within 60 days as uncovered-soon.
- EDP or private pricing reduces the marginal value of `d`. CUR `net_*` columns appear only when discounts exist.
- SQL Server/Windows licence portions are not discountable by Database SP or the unbundled licence. Exclude them from the committable base.
- Spot and burstable credit charges (T-class CPU credits $0.075/vCPU-hr on RDS) are not covered by RIs. [VERIFIED https://aws.amazon.com/rds/mysql/pricing/]
- A Database SP cannot stack with an RDS RI on the same workload. Don't flag both.

**Flat CSV only** `[OPINION]`:
- There is no time dimension and no coverage columns. The only signal is `Usage Quantity` in hours per instance-type usage type over the file period.
- If `qty ≥ 0.95 × hours_in_period × k` for an integer k ≥ 1, flag `possible candidate: ≈k always-on` (low confidence).
- Exclude any usage type that also appears with RI/SP rows. Whether the CE detail CSV distinguishes covered rows is UNVERIFIED.
- Discount: `reconstructed_default` only.
- Main false positive: k part-time instances that sum to a round number.

---

#### 3. Twin-rule tables (draft)

Effort uses D-EFFORT; confidence uses D-CONFIDENCE. "Gate" = must pass or the twin is not emitted. Note that **engine version is not in CUR** (UNVERIFIED that any CUR column carries it). Version-gated twins therefore default to `needs-review` unless the customer asserts the version.

##### 3.1 RDS

| Source | Target(s) | Gate / conditions | Effort | Confidence | Caveats | URL |
|---|---|---|---|---|---|---|
| db.m5/m6i (MySQL, MariaDB, PG) | db.m7i → db.m8a (same size) | same engine; MySQL ≥8.0.32 / PG ≥13.11… for m7i; deployment_option equal; region offers class | low (reboot / Blue-Green) | needs-review (version unknown) → safe if asserted | Price-list check that newer is cheaper per region | Concepts.DBInstanceClass.Support.html |
| db.r5/r6i (same engines) | db.r7i → db.r8a | same | low | as above | as above | same |
| db.m5/m6i/m7i (MySQL/MariaDB/PG) | db.m7g/m8g/m9g | **ARM gate N/A in the app sense** (managed engine), but **version gate** (m8g MySQL 8.0.32+, m9g 8.0.40+) | medium (COH lists RDS Graviton as Medium) | safe if version asserted; else needs-review | Extensions/plugins compatibility; RI stranding | same; https://docs.aws.amazon.com/cost-management/latest/userguide/coh-optimization-strategies.html |
| db.r6g/r7g | db.r8g / db.r9g | r9g MySQL **8.4.5+ only** | low | needs-review (version) | Database SP newly eligible at Gen 7+; RDS RI strands | same |
| SQL Server LI db.m5/m6i/r5/r6i | db.m7i/r7i/m8i/r8i, m8a/r8a ≤16xl | same edition; LI stays LI; Multi-AZ preserved | low–medium | needs-review | **Unbundled licence per vCPU-hr; SMT off by default ≥2xl (vCPU halved) — perf equivalence must be argued on physical cores, not vCPU**; licence not discountable | https://aws.amazon.com/about-aws/whats-new/2025/12/amazon-rds-sql-server-optimized-cpu-lower-prices |
| Oracle LI (SE2) db.m5/m6i/r5/r6i | db.m8i/r8i **≤4xl only**; m6i/r6i | LI only SE2; m7i/r7i 4xl+ are BYOL-only → invalid for LI | low | needs-review | No RI size flexibility for LI | Concepts.DBInstanceClass.Support.html; https://aws.amazon.com/rds/oracle/pricing/ |
| Oracle BYOL | m7i/r7i/m8i/r8i (EE-only rules ≥8xl) | edition gate (EE vs SE2) | low | needs-review | Customer licence entitlement per core may change → licensing review | same |
| Db2 | db.m6i/m7i/r6i/r7i | no Graviton, no 8th gen | low | needs-review | gp2 not supported for Db2 | same; CHAP_Storage.html |
| Multi-AZ DB cluster (m6gd/r6gd/m5d/r5d…) | m8gd/r8gd (ARM) or m6id/r6id (x86) | must stay a cluster-eligible d-class | low | needs-review | RI 3× normalization; local NVMe used for write logs | multi-az-db-clusters-concepts.html |
| Aurora db.r5/r6i | db.r7i (Aurora MySQL 3.08+) | engine version | low | needs-review | — | SupportAurora.html |
| Aurora db.r6g/r7g | db.r8g (AMS 3.08+, APG 13.15+…) / db.r9g (explicit version list) | engine version | low | needs-review | Database SP eligible at r7g+ | same |
| Aurora Standard cluster | Aurora I/O-Optimized | `IO > (a−1)·I + (b−1)·S` with per-region a, b | none (config switch; no downtime unless NVMe) | safe on CUR-with-resource-ID; needs-review on flat | 30-day switch cadence; RI needs +30% units | aurora/pricing; aurora-i-o-optimized-recommendations blog |
| Aurora I/O-Optimized cluster | Aurora Standard | inverse inequality | none | safe / needs-review | can switch back any time | same |
| RDS gp2 (MySQL/MariaDB/PG/Oracle) | gp3 | gp3 price < gp2 in the price list (UNVERIFIED parity); size known (CUR) | none (online modify; storage-optimization state) | safe (CUR) / needs-review (flat) | burst-reliant <400 GiB (<200 Oracle) volumes lose 3,000 → 3,000 fixed; crossing threshold = re-stripe hours | CHAP_Storage.html |
| RDS gp2 (SQL Server) | gp3 + provisioned IOPS add-back if gp2 >1,000 GiB | add-back priced (D-BUNDLE) | none | needs-review | no striping on SQL Server | same |
| RDS io1 | io2 Block Express | — | none | safe | **$0 saving**: same price, better durability. Report as advisory, not savings | io2 BE blog |
| Any engine on ES version | same engine, supported major version | — | medium (major upgrade) | safe on $ / needs-review on action | MySQL 5.7 → 8.0 lands **in ES again** (8.0 ES since 2026-08-01): target 8.4; PG 13 → ≥14 (14 enters ES 2027-03-01, prefer ≥15) | MySQL.Concepts.VersionMgmt.html; postgresql-release-calendar.html |

##### 3.2 ElastiCache

| Source | Target(s) | Gate / conditions | Effort | Confidence | Caveats | URL |
|---|---|---|---|---|---|---|
| Redis OSS cache.m5/r5 | cache.m6g/m7g, r6g/r7g (Redis OSS) | Redis OSS ≥5.0.6 (6g) / ≥6.2 (7g) | low (node type modify) | needs-review (version unknown) | Graviton vs x86 price delta UNVERIFIED; reserved node strands (family-locked) | CacheNodes.SupportedTypes.html |
| Redis OSS any family | **Valkey same node type** | Redis OSS ≥5.0.6 for minimal downtime; single-node CMD cluster must first join a replication group | low | needs-review (default) / safe if version + no custom-param mismatch asserted | 20% lower; Redis OSS RIs carry over (0.8 NU); rollback only Valkey 7.2→Redis 7.1; node IPs change | VersionManagement.HowTo.cross-engine-upgrade.html; CacheNodes.Reserved.html |
| Redis OSS r6g/r7g/m7g | **Valkey r8g/m8g** | engine change required (Redis OSS has no 8g) | low–medium | needs-review | RI on r6g covers Valkey r6g only, so r8g strands it; Database SP newly eligible | same |
| Redis OSS r6gd | Valkey r7gd/r8gd | data-tiering workload; Valkey 7.2 | low–medium | needs-review | r6gd ≠ r6g family for RI | CacheNodes.SupportedTypes.html |
| Redis OSS t3 | Redis OSS t4g | ≥5.0.6 | low | needs-review | **Burstable trap** (AGENTS.md §8.4); `appendonly` unsupported on T; Valkey T-family availability UNVERIFIED | same |
| Memcached m5/r5 | m6g/m7g/m8g, r6g/r7g/r8g | 8g needs ≥1.6.6 | low (new cluster; cache refill) | needs-review | Memcached has no replication, so node replacement = cold cache | same |
| Redis OSS / Memcached Serverless | Valkey Serverless | — | low | needs-review | 33% lower; min storage 100 MB vs 1 GB | elasticache/pricing |
| Node-based ↔ Serverless | — | **not a twin** (pricing model differs: ECPU + GB-hr vs node-hr; needs utilisation data) | — | passthrough | OPEN-RIGHTSIZING territory | — |
| Redis OSS v4/v5 (ES since 2026-02-01) | Valkey or Redis OSS ≥6 (v6 enters ES 2027-02-01, so prefer Valkey or 7) | — | low–medium | safe on $ | ES premium 80% → 160% from 2028-02-01, computed on OD even if RI-covered | extended-support-versions.html; extended-support-charges.html |

---

#### 4. Must stay passthrough (v1)

1. **Engine changes other than Redis OSS→Valkey**: Oracle→PostgreSQL, SQL Server→Babelfish, RDS→Aurora, MySQL→Aurora. These are migrations, not twins.
2. **SQL Server and Oracle licence components.** Pass the licence $ through unchanged and twin only the instance component, and only when the unbundled split is identifiable. If it is not identifiable (flat CSV, bundled older class), mark the whole row `needs-review` or passthrough with reason `licence_bundled_unsplittable`.
3. **Oracle BYOL / SQL Server BYOM entitlement effects.** Per-core licensing changes are outside the bill.
4. **RDS metal and `tpc2.mem` classes** (Oracle BYOL only), and **db.z1d** / **x2iedn** (specialised memory/clock).
5. **RDS Custom and RDS on Outposts.** Not researched; UNVERIFIED.
6. **Multi-AZ DB cluster → non-d class**, and any change of deployment option (Single↔Multi-AZ), which changes availability.
7. **Aurora Serverless v2 ↔ provisioned, ElastiCache Serverless ↔ node-based.** Different pricing model; needs utilisation data.
8. **Aurora Global Database / cross-Region replication I/O.** Not removed by I/O-Optimized.
9. **ES lines themselves.** They stay as their own optimization dimension with an upgrade action, not as a twin of the instance.
10. **Commitment line items:** `RIFee`, `Fee` (upfront), `SavingsPlanRecurringFee`, `SavingsPlanUpfrontFee`, `SavingsPlanNegation`, Database SP fees. They are not resources; they go through the portfolio pass.
11. **Spot rows** in Pipeline 3. There is no public-OD basis in the price list.
12. **T-class CPU-credit charges** on RDS and ElastiCache.
13. **RDS io1→io2.** Advisory, $0 saving.
14. **Anything without an engine signal on flat CSV.** If the description does not name the engine/licence, the row stays passthrough with reason `engine_unknown`.

---

#### 5. Impact on the plan

- **§8.3 / D-GATE: refine.** The managed-DB filter order should be:
  1. engine;
  2. licence model and edition;
  3. **engine-version gate** (new; unknown → needs-review);
  4. deployment option;
  5. class-per-engine availability;
  6. region;
  7. capability.
- Arch is *not* a customer-workload gate for managed RDS (AWS runs the engine). The version gate replaces it, so the `arch_compatible` default should not block RDS Graviton. Effort stays `medium` per Cost Optimization Hub.
- **D-IR (the draft `ResourceUsage`):** add these fields:
  - `engine_major_version` (nullable; derivable only from ES lines or customer input);
  - `deployment_option` (Single-AZ / Multi-AZ instance / Multi-AZ cluster);
  - `licence_component_cost` (unbundled SQL Server/Oracle);
  - `commitment_arn`, `commitment_type`, `commitment_end`, `commitment_scope_key`;
  - `aurora_storage_config` (Standard / I/O-Optimized).
- **D-BUNDLE: confirm and extend** to licences. The licence is part of the bundle and is non-discountable in Pipeline 3.
- **D-PRICING / Pipeline 3 (§2): contradicts** "reuse od_basis wholesale". `od_basis` gives the *current* row's basis but says nothing about whether the commitment *follows the twin*. Add a `commitment_follows ∈ {follows, follows_if_gen7plus, strands, exchangeable}` stamp and the mandatory portfolio pass (2.9).
- **§9 sequencing: refine.** "RDS gen bumps" is lower value and higher risk than two other wins:
  - **(a) Extended Support:** pure bill signal, large $, and MySQL 8.0 just entered ES;
  - **(b) Aurora I/O-Optimized:** formula from bill lines.
  - Put both before RDS class twins.
- **D-ANCHORS:** add the anchors `rds_extended_support`, `aurora_io_optimized`, `rds_storage_gp3`, `elasticache_engine_valkey`, `elasticache_extended_support` and `commitment_stranding_flag`.
- **OPEN-COMMITMENT-MODELING:** a minimum heuristic is proposed (2.10). Cross-pipeline consistency rule: never flag an RI or EC2 Instance SP on a family the twin generator is moving off.

#### 6. Brainstorm (ranked by credibility risk if missed)

1. **Recommending MySQL 5.7 → 8.0 as "end ES".** 8.0 has been in ES since 2026-08-01, so the target must be 8.4. Any version table must be date-aware.
2. **SQL Server m5 → m7i priced on vCPU parity.** SMT-off halves vCPU, so "same vCPU" means 2× physical cores and a different licence bill. The perf basis must state physical cores.
3. **Counting the per-row SP-rate saving as bill saving** while a Compute SP is fully utilised. Nothing drops until renewal.
4. **Redis OSS r7g → r8g "gen bump"** does not exist without an engine change.
5. **An ElastiCache RI on Redis r6g** keeps covering Valkey r6g (0.8 NU). An engine-only switch frees 20% of the reservation, which is a real portfolio effect.
6. **Aurora I/O-Optimized with high RI coverage:** a 30% unit uplift pushes part of the instance hours to OD, which can wipe out the saving.
7. **Database SP crowding:** a customer moving r6g → r8g can buy a Database SP, but not on workloads still covered by RDS RIs.
8. **ES on Multi-AZ standbys and read replicas:** the ES $ per "instance" is about 2× what a naive model says.
9. **RDS storage-type change on a 390 GiB MySQL volume** that later grows past 400 GiB triggers a multi-hour re-stripe. Mention it in caveats.
10. **Oracle LI at ≥4xl:** the "newer gen" (m7i) is BYOL-only, so an invalid twin is easy to emit.

#### 7. Open questions for the engineering leads

- Does the ingest keep `line_item_resource_id`? Without it, Aurora I/O-Optimized and ES are region-level hints only.
- Is engine major version obtainable from any customer-supplied inventory (e.g. a DescribeDBInstances export)? It unlocks most RDS twins from `needs-review`.
- Do we accept a two-number Pipeline-3 output (`as_committed` vs `recommit`), or must the report show one?
- Should ES be shown as "optimized" savings or as a separate "avoidable fees" bucket (D-COVERAGE taxonomy)?
- Is the Savings Plans offer file (incl. Database SP code) in scope of the DuckDB catalog refresh? Its service codes need verification.
- Is a payer-level CUR guaranteed? A member-account CUR breaks the commitment pass.

#### 8. Sources (all retrieved/served 2026-12-09 unless noted in fetch caches)

- RDS classes: https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/Concepts.DBInstanceClass.Support.html
- Aurora classes: https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/Concepts.DBInstanceClass.SupportAurora.html
- RDS reserved: https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/USER_WorkingWithReservedDBInstances.html
- Multi-AZ cluster: https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/multi-az-db-clusters-concepts.html
- Storage: https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/CHAP_Storage.html ; https://aws.amazon.com/about-aws/whats-new/2022/11/amazon-rds-general-purpose-gp3-storage-volumes ; https://aws.amazon.com/blogs/database/optimize-amazon-rds-performance-with-io2-block-express-storage-for-production-workloads
- Engine pricing: https://aws.amazon.com/rds/mysql/pricing/ ; https://aws.amazon.com/rds/postgresql/pricing/ ; https://aws.amazon.com/rds/oracle/pricing/ ; https://aws.amazon.com/rds/sqlserver/pricing/ ; https://aws.amazon.com/about-aws/whats-new/2025/12/amazon-rds-sql-server-optimized-cpu-lower-prices
- ES: https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/extended-support-charges.html ; https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/MySQL.Concepts.VersionMgmt.html ; https://docs.aws.amazon.com/AmazonRDS/latest/PostgreSQLReleaseNotes/postgresql-release-calendar.html ; https://docs.aws.amazon.com/AmazonRDS/latest/AuroraMySQLReleaseNotes/AuroraMySQL.release-calendars.html ; https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/extended-support-charges.html ; https://aws.amazon.com/blogs/aws-cloud-financial-management/estimating-the-charges-for-amazon-rds-extended-support ; https://repost.aws/articles/ARPqK95xPaTeGDDegVhrOVNA/how-can-i-find-rds-extended-support-costs-from-the-aws-cost-and-usage-report-cur
- Aurora: https://aws.amazon.com/rds/aurora/pricing/ ; https://aws.amazon.com/blogs/aws-cloud-financial-management/aurora-i-o-optimized-recommendations ; https://docs.aws.amazon.com/rds/latest/auroraextendedcontent/aurora-faq-billing.html
- ElastiCache: https://docs.aws.amazon.com/AmazonElastiCache/latest/dg/CacheNodes.SupportedTypes.html ; https://docs.aws.amazon.com/AmazonElastiCache/latest/dg/CacheNodes.Reserved.html ; https://aws.amazon.com/elasticache/pricing/ ; https://docs.aws.amazon.com/AmazonElastiCache/latest/dg/extended-support-versions.html ; https://docs.aws.amazon.com/AmazonElastiCache/latest/dg/extended-support.html ; https://docs.aws.amazon.com/AmazonElastiCache/latest/dg/extended-support-charges.html ; https://docs.aws.amazon.com/AmazonElastiCache/latest/dg/VersionManagement.HowTo.cross-engine-upgrade.html
- Savings Plans: https://aws.amazon.com/savingsplans/faq/ ; https://aws.amazon.com/savingsplans/database-pricing/ ; https://aws.amazon.com/blogs/aws/introducing-database-savings-plans-for-aws-databases ; https://docs.aws.amazon.com/savingsplans/latest/userguide/plan-types.html ; https://docs.aws.amazon.com/awsaccountbilling/latest/aboutv2/reading-service-price-list-file-for-savings-plans.html
- CUR: https://docs.aws.amazon.com/cur/latest/userguide/cur-sp.html ; https://docs.aws.amazon.com/cur/latest/userguide/table-dictionary-cur2-savings-plan.html ; https://docs.aws.amazon.com/cur/latest/userguide/table-dictionary-cur2-reservation.html ; https://docs.aws.amazon.com/cur/latest/userguide/table-dictionary-cur2-pricing.html ; https://docs.aws.amazon.com/cur/latest/userguide/pricing-columns.html
- EC2 RI: https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/apply_ri.html ; https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/ri-modifying.html ; https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/ri-convertible-exchange.html ; https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/ri-market-general.html ; https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/ec2-billing-usage-reports.html

##### UNVERIFIED (carry forward)
- RDS gp3 vs gp2 per-GB price parity, and all RDS storage rates.
- MySQL 8.0 and PostgreSQL 13 ES $/vCPU-hr. Aurora PostgreSQL ES dates.
- Exact ES usage-type tokens for RDS and ElastiCache.
- RDS Multi-AZ / Multi-AZ-cluster usage-type tokens. Aurora storage and I/O usage-type tokens.
- How unbundled SQL Server licence lines are named in CUR.
- Database SP `savings_plan_offering_type` value and its SP offer-file code.
- Zonal vs regional RI distinguishability in CUR.
- ElastiCache Graviton vs x86 per-node price deltas. Valkey T-family availability.
- Aurora I/O-Optimized multipliers outside us-east-1.
- Whether the flat CE CSV distinguishes SP/RI-covered rows.

---

#### Cross-track digest (Track C)

1. **MySQL 8.0 has been in RDS Extended Support since 2026-08-01** (PostgreSQL 13 since 2026-03-01; Aurora MySQL v2 at the year-3 rate from 2026-12-01). ES is a separate `ExtendedSupport` usage-type line that RIs do not discount and that is charged on standbys too. It is the cleanest bill-only RDS win. Upgrade targets must be date-aware (5.7→**8.4**, not 8.0).
2. **RDS twins need an engine-version gate, and CUR has no version column.** Graviton classes are MySQL/MariaDB/PostgreSQL only, with minimum minor versions; db.r9g is MySQL 8.4.5+ only; m8i/r8i are SQL Server/Oracle only. So most RDS twins are `needs-review` unless the version is asserted.
3. **SQL Server on 7th/8th-gen is unbundled.** The licence is per vCPU-hr, non-discountable, with SMT off from 2xl. Twins must price instance + licence separately and argue performance on physical cores. Oracle LI is SE2-only, and m7i/r7i at 4xl+ are BYOL-only.
4. **Aurora I/O-Optimized break-even from bill lines:** `IO > (a−1)·Inst + (b−1)·Storage`, with a ≈ 1.30 and b = 2.25 in us-east-1. The RI uplift is +30% units. ElastiCache: Redis OSS has no 8g nodes; Valkey is 20% cheaper, keeps Redis reservations, and alone qualifies for Database SP. It is a valid but `needs-review` twin.
5. **Pipeline 3 cannot reuse a per-row discount %.** Stamp `commitment_follows` (Compute SP follows; Database SP Gen 7+; EC2 Instance SP, standard RI, RDS RI and ElastiCache RI strand), price twins from SP/RI price-list rates under the same term and payment, and run a mandatory portfolio pass before quoting any discounted total.

#### Independent verification notes (2026-12-09)

One WRONG item (Oracle on m7i/r7i). All other checked claims confirmed.

**WRONG**
- Claim: "db.m7i/r7i Oracle = BYOL only for 4xl+ (EE only for the largest sizes)", and the derived rules "m7i/r7i at 4xl+ are BYOL-only, so Oracle LI cannot take an m7i twin at those sizes" (§2.1 matrix, generation paths bullet, §3.1 Oracle rows, §6 item 10, digest item 3).
- Correct: the RDS class-support page lists db.m7i and db.r7i Oracle as "BYOL only" at EVERY size (4xlarge and smaller read "BYOL only, all editions"; 8xlarge and above "BYOL only" and, for m7i, "Enterprise Edition only"; metal "BYOL only"). So Oracle License Included can never take an m7i/r7i twin at any size. db.m8i/r8i: Oracle "Yes" up to 4xlarge, "BYOL only, EE only" from 8xlarge (C is right on that). https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/Concepts.DBInstanceClass.Support.html

**Confirmed**

| Claim | Verdict | URL |
|---|---|---|
| ES dates: MySQL 5.7 (2024-03-01 / 2026-03-01 / 2029-06-30), 8.0 (2026-08-01 / 2028-08-01 / 2029-07-31), 8.4 (2029-08-01 / 2031-08-01 / 2032-07-31) | confirmed | https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/MySQL.Concepts.VersionMgmt.html |
| PostgreSQL 11/12/13/14 ES dates (13: 2026-03-01 / 2028-03-01 / 2029-02-28) | confirmed | https://docs.aws.amazon.com/AmazonRDS/latest/PostgreSQLReleaseNotes/postgresql-release-calendar.html |
| Aurora MySQL v2 yr1 2024-12-01, yr3 2026-12-01, end 2029-06-30; v3 yr1 2028-05-01, end 2029-07-31 | confirmed | https://docs.aws.amazon.com/AmazonRDS/latest/AuroraMySQLReleaseNotes/AuroraMySQL.release-calendars.html |
| ElastiCache Redis OSS v4/v5 ES from 2026-02-01, yr3 2028-02-01, end 2029-01-31; v6 2027-02-01 | confirmed | https://docs.aws.amazon.com/AmazonElastiCache/latest/dg/extended-support-versions.html |
| ES premium 80% yr1-2, 160% yr3; cache.m5.large Ohio $0.156 -> $0.2808 | confirmed | https://aws.amazon.com/elasticache/pricing/ |
| RDS ES $0.100/vCPU-hr yr1-2, $0.200 yr3 (MySQL 5.7 Ohio); RIs do not discount ES; T-class credits $0.075 | confirmed | https://aws.amazon.com/rds/mysql/pricing/ |
| Aurora I/O-Optimized: r6i.large $0.29 vs $0.377 (x1.30), storage $0.10 vs $0.225 (x2.25), I/O $0.20/M vs $0, Serverless $0.12 vs $0.156; 25% rule | confirmed (instance ratio rests on one Global Database example) | https://aws.amazon.com/rds/aurora/pricing/ |
| Break-even `IO > 0.30*I + 1.25*S` | confirmed (algebra from the above) | recomputed |
| I/O-Optimized +30% normalized units, existing RIs apply to both, switch once per 30 days | confirmed | https://aws.amazon.com/blogs/aws-cloud-financial-management/aurora-i-o-optimized-recommendations |
| Valkey 20% node-based, 33% serverless | confirmed | https://aws.amazon.com/elasticache/pricing/ |
| Database SP: Gen 7+, ElastiCache Valkey only, 1-year, no upfront, cannot combine with RIs on same workload, up to 35% serverless / up to 20% provisioned, launch 2025-12-02, licence not discounted on SQL Server | confirmed | https://aws.amazon.com/savingsplans/faq/ ; https://aws.amazon.com/blogs/aws/introducing-database-savings-plans-for-aws-databases ; https://aws.amazon.com/savingsplans/database-pricing/ |
| SP order: RI, then EC2 Instance SP, then Compute SP; hourly commitment not carried over | confirmed | https://docs.aws.amazon.com/savingsplans/latest/userguide/sp-applying.html |
| db.m8i/r8i not MariaDB/MySQL/PostgreSQL; m8a/r8a Maria/MySQL/PG + SQL Server up to 16xl; db.r9g MySQL 8.4.5+ only | confirmed | Concepts.DBInstanceClass.Support.html |
| RI Marketplace: EC2 Standard only, >=1 month left, 30 days active, 12% fee, no volume-discount RIs, AWS India excluded | confirmed | https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/ri-market-general.html |
| Standard RI cannot change family/generation | confirmed | https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/ri-modifying.html |
| RDS RI: no size flexibility for SQL Server / Oracle LI; No Upfront only 1-year; Multi-AZ cluster normalization (large = 12); cannot cancel | confirmed | https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/USER_WorkingWithReservedDBInstances.html |
| Redis OSS -> Valkey: minimal downtime (failover of a few seconds), 30-60 s DNS failover from pre-5.0.6, rollback only Valkey 7.2 -> Redis OSS 7.1 | confirmed (C is right; D and E say "zero-downtime", which is wrong) | https://docs.aws.amazon.com/AmazonElastiCache/latest/dg/VersionManagement.HowTo.cross-engine-upgrade.html |
| SQL Server SMT off by default on Intel 2xlarge+, AMD 50% cores off by default, 4-vCPU Microsoft minimum | confirmed | https://aws.amazon.com/rds/sqlserver/pricing/ |
| "Licence does not count toward AWS discounts"; "up to 55%" | partly: the pricing page is silent on discounts and quotes "up to 39%" vs bundled; the 55% figure is on the 2025-12-02 What's New (M7i/R7i vs previous generation). Licence-not-discounted is confirmed for Database SP only | https://aws.amazon.com/about-aws/whats-new/2025/12/amazon-rds-sql-server-optimized-cpu-lower-prices ; database-pricing page |
| Oracle LI = SE2 only; BYOL SE2 + EE; RI size flexibility under BYOL | confirmed | https://aws.amazon.com/rds/oracle/pricing/ |

Cross-file: C is the file to trust for ElastiCache Valkey downtime (over D, E) and for Database SP limits (D quotes only 35%).


---

### Track D: D-competitive-and-product

> **Corrections (independent check, 2026-12-09):** Redis OSS to Valkey is minimal-downtime, not zero-downtime; Database Savings Plans are up to 35% for serverless and up to 20% for provisioned instances; the public IPv4 $0.005/hr charge is not region-specific; use Track B's ~5-20% band for gp2 to gp3, not 8-19%. See "Independent verification notes" at the end.


Retrieval date for everything below: 2026-12-09. Tags: `[VERIFIED url, 2026-12-09]`, `[INFERENCE]`, `[OPINION]`, `UNVERIFIED`.
Caveat on dates: WebFetch returns stored copies, and several pages reported an earlier retrieval stamp (noted per source in Sources). "Verified" here means "read in the vendor's own docs during this session", not "confirmed live today".

#### 1. Summary

- AWS-native tools already cover gp2->gp3, generation upgrades, Graviton, RDS, idle/unattached resources, NAT, EIP, snapshots, log retention, for free, with utilisation data and (in Cost Optimization Hub "after discounts" mode) the customer's RI/SP discounts. "We do gp3/Graviton recs" is not a differentiator.
- AWS tools gate Graviton by *inferred workload type* and a Graviton-preference setting, and express risk as effort (Very low..Very high); none of the vendor docs I read describes an `arch_compatible=unknown -> never recommend` hard gate. Our hard gate is stricter than theirs, but the doc evidence is thin (absence in docs is not proof).
- Almost every competitor needs account access (IAM role / Cost Optimization Hub / Compute Optimizer opt-in) or IaC. The only bill-upload-without-access tools I found are commitment-focused (Usage.ai calculator, Harness assessment). I found none that does like-for-like resource twins from a bill alone. That is the real, narrow gap.
- "100% reconciliation" is a genuine UX differentiator against COH, which reports savings opportunities, not a full-bill ledger. But it is only honest if the non-resource lines (tax, support, credits, EDP, SP/RI fees, data transfer) get their own buckets; proposed taxonomy in section 5.
- Biggest overclaim risk: gp2->gp3 "automatic" on a flat bill, and any savings number that mixes bases. Compute Optimizer needs 14 days of CloudWatch to size gp3 IOPS/throughput; we cannot.
- Biggest missed opportunity: the blueprint omits several higher-savings, CUR-detectable, safe wins (public IPv4 / idle EIP, NAT vs endpoints, RDS Extended Support, CloudWatch Logs, unattached/old snapshots, Valkey). Ranking in section 7.

#### 2. Findings

##### 2a. Competitor comparison table

Legend: "NV" = not verified (page unreachable or silent). Cells describe vendor docs as read, not tested behaviour.

| Tool | gp2->gp3 | Gen upgrade | Graviton / arch gating | RDS | Local-NVMe / bundles | Confidence / effort / provenance | Input / access |
|---|---|---|---|---|---|---|---|
| **AWS Compute Optimizer** | EBS recs for gp2/gp3/gp3a/io1/io2/io2a/st1/sc1 attached volumes; "Optimized" volumes may still get a newer-generation type suggestion; automation can upgrade previous-gen volume types with an Optimized finding (gp3, io2 named; gp2 not named) | Via rightsizing options; only listed instance types supported; no Spot | Graviton is a CPU-architecture preference (Graviton vs Current); effort Very low..High from *inferred workload type*; docs advise checking binaries/libs/licensing, test first | MySQL/PostgreSQL/Aurora MySQL/PG only; no Aurora Serverless v2 | NV (docs read did not discuss) | Performance risk (very low..very high), migration effort, savings "after discounts" or On-Demand; 14-day default lookback (32/93 optional, 93 paid); memory needs CloudWatch agent | Account opt-in; CloudWatch metrics |
| **Cost Optimization Hub (COH)** | "Upgrade EBS volume": Low effort, no restart, rollback yes | Upgrade EC2: Medium (no hypervisor change) / High (with) | "Migrate to Graviton" EC2: High (compatible inferred workload) / Very high (otherwise); RDS: Medium | Upgrade RDS instance Medium; RDS storage Low; RDS Graviton Medium | NV | Effort/restart/rollback columns; savings "after discounts" or "before discounts"; dedups overlapping recs (highest-savings action per resource); estimates normalised to 730h; "quick approximation" | Account opt-in (+ Compute Optimizer for many types) |
| **Cost Explorer rightsizing** | NV (EC2 rightsizing only; not verified for EBS) | Rightsizing within/among families | NV | NV | NV | NV | Account |
| **Trusted Advisor** | EBS check now sourced from COH | EC2 check sourced from COH | No Graviton check found in the visible part of the checks page (page truncated at ~100k of 110k chars) | RDS instance + storage checks sourced from COH | NV | Inherits COH | Business/Enterprise support tier (NV in pages read); COH + Compute Optimizer opt-in |
| **Vantage** | "GP2-to-GP3 modernization" listed, identified by Vantage itself | EC2/RDS/OpenSearch "generational upgrade" | No distinct Graviton rec in the AWS recommendation list; a 2022 blog (dated, prices stale) says ~10% on RDS Graviton and warns not all versions support it | Rightsizing/idle from Compute Optimizer; Extended Support types; RDS RIs | NV | EC2 rightsizing shows risk score 0-4, effort, projected CPU; other types: none documented; commitments default 1-yr no-upfront | Account connection; Compute Optimizer must be enabled for CO-sourced types |
| **CloudHealth (Broadcom)** | KB article "GP2/GP3 EBS volumes in the EBS Rightsizing Report" exists (title only) | NV | NV | NV | NV | NV | Broadcom KB pages redirected and did not load. **All cells NV** |
| **nOps** | Automated EBS gp2->gp3 migration via EventBridge+Lambda in customer account, or Terraform merge request; user can deselect resources; checks 50 TB gp3 regional soft quota; docs do not say how IOPS/throughput are set | NV | Graviton recs (nOps listed in lead notes, not re-verified) | NV | NV | Human review step only | IAM role + stack deploy |
| **ProsperOps** | Not applicable (commitment management) | N/A | N/A | Savings scopes extend to RDS/ElastiCache/OpenSearch/MemoryDB/Redshift commitments | N/A | Reports "savings scopes" | Billing access |
| **Cast AI** | N/A (Kubernetes) | Node selection | Node templates set architecture ARM or Any; docs *recommend* multi-arch images and taints; page does not describe verifying image arch or blocking a mismatched pod. Cast says x86-only workloads fail on ARM nodes | Database Optimizer exists (not described) | N/A | NV | Cluster agent; EKS/GKE/AKS/OCI |
| **Spot by NetApp** | Spot Eco = commitments; Ocean = K8s; Elastigroup = spot scaling | N/A | NV | N/A | N/A | NV | NV |
| **IBM Cloudability (Apptio)** | Rightsizing API covers AWS EC2, ASG, EBS, S3, RDS, Redshift, Lambda; gp2->gp3 specifically NV | NV | NV | RDS yes | NV | `risk` 0-5 plus cpu/memory/disk/network risk; savings basis On-Demand default or `effective` (EC2/RDS only); utilisation source cloudwatch or datadog; lookback 10 or 30 days | Account + utilisation source |
| **CloudZero** | NV | Older-gen instance rec ($500 threshold) | RDS "Migrate to Graviton" rec exists | RDS RIs: MySQL/PG/MariaDB/Oracle/SQL Server | NV | Savings formulas are rules of thumb (e.g. fixed 75% cross-region transfer reduction, 50% CloudFront bypass, 20% EMR-to-ARM) | Some recs from own billing analysis ("no additional AWS config"), others need COH/CO/Trusted Advisor |
| **Harness CCM** | NV (docs URL 404; page not found) | NV | NV | NV | NV | Free "savings assessment": upload CUR/Azure export/GCP BQ export or connect read-only; emailed report in ~24h; findings across commitments, anomalies, AutoStopping, tag governance; medium-confidence findings carry labelled assumptions | **Upload-only option exists** |
| **Infracost FinOps policies** | Flags `aws_ebs_volume` type gp2 (or unset) in Terraform PRs; page itself lists the IOPS/throughput caveats (large gp2 needs paid extra IOPS/throughput; instance EBS caps) | Latest-gen policies per family | "Consider Graviton": Linux only, Windows stays x86, arm64 AMI must change with instance type, check agents/native libs, review Standard RIs first | RDS gp3 policy exists | NV | Warn/block modes; ~20% claim | IaC (Terraform) only, not bills |
| **Usage.ai calculator** | No (commitments only) | No | No | Database commitments | N/A | Shows eligible vs ineligible rows and confidence | **Bill upload (PDF/TXT/CSV, 2 MiB CSV cap), no credentials** |

Sources for the table: see Sources (S1-S27). `[VERIFIED, per row, 2026-12-09]` unless "NV".

Spot ownership: `[VERIFIED https://www.flexera.com/about-us/press-center/flexera-completes-acquisition-of-netapps-spot-finops-portfolio, 2026-12-09]` Flexera completed the acquisition of NetApp's Spot FinOps portfolio on 2025-03-03 (Spot Eco, Ocean, Elastigroup, CloudCheckr). TechTarget reported the price as $100M (headline only; not independently confirmed in body). Treat "Spot by NetApp" as stale branding.

##### 2b. What the AWS-native tools prove about our "differentiator"

- `[VERIFIED https://docs.aws.amazon.com/cost-management/latest/userguide/coh-savings-estimation.html, 2026-12-09]` COH has an "after discounts" mode that includes RIs and Savings Plans; "before discounts" uses public On-Demand. So the claim "AWS tools ignore your discounts" is false for COH/Compute Optimizer when the mode is enabled (Compute Optimizer: if COH is enabled it uses COH data including your specific discounts, else Cost Explorer data and On-Demand, per https://docs.aws.amazon.com/compute-optimizer/latest/ug/view-ebs-recommendations.html).
- `[VERIFIED https://docs.aws.amazon.com/cost-management/latest/userguide/coh-savings-opportunities.html, 2026-12-09]` COH dedups per resource (highest-savings action only) and reduces aggregate savings for overlapping recs. It warns estimated savings may not match CUR/Cost Explorer when Billing Conductor is used.
- `[VERIFIED https://docs.aws.amazon.com/compute-optimizer/latest/ug/view-ebs-recommendations.html, 2026-12-09]` Compute Optimizer EBS uses the last 14 days of utilisation, refreshed daily, max point per 5-minute interval. We have none of this on a flat bill; so we cannot size gp3 IOPS/throughput from usage, only from provisioned size.
- `[VERIFIED https://docs.aws.amazon.com/compute-optimizer/latest/ug/automation-rec.html, 2026-12-09]` AWS now offers automation rules for (1) snapshot-and-delete of volumes unattached 32+ days and (2) upgrading previous-gen volume types with an Optimized finding; max 10 actions at a time, 4 Elastic Volumes modifications per volume per 24h. The "automatic" tier for gp2->gp3 is therefore *AWS's own product direction*, but gated on an Optimized finding backed by CloudWatch data.

#### 3. Common complaints about recommendation trust (all `[OPINION]` unless a docs caveat)

| Complaint | Evidence | Tag |
|---|---|---|
| Graviton is not a drop-in; tools recommend it anyway | A FinOps practitioner blog says COH often recommends Graviton but they chose AMD x86 because Graviton was not always drop-in and added delivery risk (https://www.hcltech.com/blogs/finops-beyond-aws-cost-optimization-hub). AWS's own Compute Optimizer blog says defer Graviton for legacy x86 apps, arch-bound licensing, untested binaries (https://aws.amazon.com/blogs/compute/optimize-ec2-costs-with-aws-compute-optimizer-right-sizing/). | [OPINION] + [VERIFIED docs caveat] |
| Memory not seen, so rightsizing cuts are risky | Compute Optimizer memory metrics are not collected by default; need the CloudWatch agent or external ingestion (same blog; https://docs.aws.amazon.com/compute-optimizer/latest/ug/rightsizing-preferences.html). A vendor article (Virtana PM, undated) says memory-heavy DBs cannot accept memory cuts without proof. | [VERIFIED docs] + [OPINION] |
| Black-box recs, only "easy/medium/hard" labels | Same Virtana/Solutions Review piece (vendor-authored, biased). | [OPINION] |
| Dashboard "potential savings" never materialises | Indie Hackers post, 2026-06-04, author unnamed, argues recs sit unactioned so the bill does not move; it does not discuss discounts or overlap. | [OPINION] |
| Savings estimates are approximations, can differ from the bill | COH itself calls its estimate a "quick approximation" (https://docs.aws.amazon.com/cost-management/latest/userguide/coh-estimated-monthly-savings.html); may differ from CUR with Billing Conductor. CloudZero's own docs use fixed assumed percentages (75% cross-region transfer reduction etc.). | [VERIFIED docs] |
| Coverage gaps: governance drift, retention "Never Expire", duplicate CloudTrail, idle TGW attachments | HCLTech blog (above). | [OPINION] |
| gp2->gp3 can cost more or hurt perf for large volumes | Infracost's policy page and AWS's migration guidance: gp2 >1,000 GiB has >3,000 baseline IOPS, >170 GiB up to 250 MiB/s; matching on gp3 costs extra; savings roughly 8-19% for large volumes, not 20%. | [VERIFIED docs, Infracost vendor page] |
| Noise | Not found as a sourced complaint about COH specifically (HCLTech says coverage, not noise). G2 review text did not load. **UNVERIFIED** that noise is a top complaint. | UNVERIFIED |

Gap in this section: G2/Reddit/HN review text could not be retrieved (G2 pages returned only aggregate ratings; no Reddit/HN threads surfaced). Treat the table as thin; a human should read G2 "cons" for CloudHealth, Cloudability, Vantage directly.

#### 4. Blunt assessment: differentiator vs overclaim

Claim-by-claim `[OPINION]` (reasoned from the verified docs above):

| Claim | Verdict | Why |
|---|---|---|
| "We find gp2->gp3 / gen bump / Graviton savings" | **Overclaim as a headline** | Free in COH/Compute Optimizer; Trusted Advisor consumes COH; Vantage/Infracost/nOps also do it. |
| "We account for your RI/SP discounts" | **Overclaim as unique**; real only as "from bill alone" | COH after-discounts mode does it with actual commitments. Ours reconstructs from CUR fields (`od_basis`), which is a weaker source than AWS's. Where it helps: the customer has not enabled COH or does not want to share access. |
| "Gated twins: never recommend an invalid one" | **Partly real** | AWS gates arch by inferred workload and preference, not by a customer-asserted flag; docs found do not show an unknown->suppress rule. But a gate that suppresses everything unknown yields *zero Graviton rows on a bill-only run*; that is honest but weak. Frame it as "we never claim what we cannot prove", not as better recommendations. |
| "100% reconciliation to the bill" | **Real differentiator vs COH/Compute Optimizer** (they list opportunities; none of the docs read reconcile to total spend), but **table stakes for a CUR-first FinOps tool** (Vantage/CloudZero/Cloudability ingest the whole CUR). Value is the *per-row status for every dollar*, including "no opinion" rows. Be careful: reconciling is easy, *classifying honestly* is the work. |
| "Cross-cloud and same-cloud in one engine" | **Real, narrow, and unproven demand** | I found no tool doing both from a bill; Harness/Usage.ai assessments are commitments-only. But the buyer must care about both in one report (migration evaluation / pre-sales / FinOps for multi-cloud). Ask whether the same-cloud result is used as a *baseline for the GCP comparison* ("fair AWS number vs GCP number"): that is the strongest framing. `[INFERENCE]` |
| "Works from a bill alone, no IAM role" | **Real edge, and the most defensible** | Competitors that accept an upload (Harness assessment, Usage.ai) cover commitments; all resource-level recs I verified need account access, Compute Optimizer/COH opt-in, or Terraform. Good for pre-sales, security-restricted orgs, consultants, M&A diligence. |
| "Explainable provenance per row" | **Partly real** | COH has effort/restart/rollback and Compute Optimizer has risk; none documented a per-row *pricing basis* label. Cheap to do, valuable to finance. |

Genuine edge cases where AWS-native tools are weak or absent:
1. No account access (pre-sales, auditors, consultants, customers who cannot enable COH). `[VERIFIED]` that upload tools exist for commitments only.
2. Accounts where COH/Compute Optimizer is not enabled, or member accounts that cannot see org-level data (CUR 2.0 member export contains only own data; same limitation applies on our side).
3. Cross-cloud normalisation of "what is the *fair* AWS number" before pricing GCP. `[INFERENCE]`
4. Rows AWS tools do not model: Extended Support surcharges, public IPv4 charges, NAT, CloudWatch Logs tiers are partly covered (COH lists NAT idle, EIP, log retention per Vantage page); RDS Extended Support, Valkey, public IPv4 total charge: COH page I read does not list them as strategies (Vantage lists Extended Support types, so someone surfaces them).

Where we will lose: any customer with COH enabled gets utilisation-aware, discount-aware, free recs with rollback info. Our output must not be shown next to theirs claiming higher savings, because on a flat bill ours will be *less informed* by construction.

Honest positioning `[OPINION]`: "A bill-only, auditable ledger of every dollar with the *safe, provable* like-for-like savings flagged, plus the fair-baseline for cross-cloud," not "better recommendations than AWS."

#### 5. OPEN-COVERAGE-GAPS: services that resist `optimized / already-optimal / passthrough`

##### 5.1 Why they resist

| Line family | Why bucketing fails | CUR evidence |
|---|---|---|
| Data transfer (inter-AZ, inter-region, internet egress), NAT data processing | Not a resource; depends on traffic topology; no twin without architecture change | resource_id blank for data transfer/API requests `[VERIFIED https://docs.aws.amazon.com/cur/latest/userguide/table-dictionary-cur2-line-item.html, 2026-12-09]` |
| Tax, Support, Marketplace | Not optimizable by twin; Marketplace is third-party, Price List excludes it | Line types Tax, Fee; Price List excludes Marketplace `[VERIFIED product-columns page, 2026-12-09]` |
| Credits, Refund, Discount, BundledDiscount, EDP | Negative lines; apply across other lines; EDP not a listed line item type (surfaces via Discount lines/columns) `[VERIFIED, 2026-12-09]` | `Credit`, `Refund`, `Discount`, `BundledDiscount` |
| SP/RI fee lines (`SavingsPlanRecurringFee`, `SavingsPlanUpfrontFee`, `RIFee`, `SavingsPlanNegation`, `SavingsPlanCoveredUsage`, `DiscountedUsage`) | Same dollars appear in two places (covered usage + the fee); naive sum double counts or nets to zero | Official amortized-cost definition zeros Negation/UpfrontFee and allocates the rest `[VERIFIED cur-dashboard dictionary page, 2026-12-09]` |
| Lambda, DynamoDB, S3 tiers, CloudWatch, Route 53, KMS, API Gateway, SQS/SNS | Usage-pattern priced (requests, GB-s, objects); like-for-like equivalence is workload-dependent; some have mechanical twins (Lambda arm64, DynamoDB Standard-IA) that change cost *structure* | Usage types per request/GB |
| Public IPv4 | Per-address-hour charge on in-use and idle addresses (`[VERIFIED https://aws.amazon.com/vpc/pricing/, 2026-12-09]` $0.005/hr, US East Ohio example); no twin but detectable and actionable | usage type string UNVERIFIED |
| EBS snapshots / S3 / EFS | Storage capacity with access-pattern-dependent tiering | `EBS:SnapshotUsage`, `...Archive...` `[VERIFIED ebs-billing-usage-reports, 2026-12-09]` |
| Free-tier / zero-cost lines | $0 lines still need a home | `[INFERENCE]` |

##### 5.2 Proposed bucket taxonomy (every line lands in exactly one)

Two axes: `bucket` (what kind of line it is) and `status` (what we claim). Never overload `passthrough`.

| # | Bucket | Contains | Allowed statuses |
|---|---|---|---|
| B1 | `resource-twinnable` | EC2/EBS/RDS/ElastiCache lines with a twin rule | `optimized` (saving rec) / `already-optimal` / `blocked-gate` (twin exists but gated: arch unknown, local NVMe, engine/licence) |
| B2 | `resource-no-twin-defined` | Resource lines without a rule yet (Lambda, DynamoDB, OpenSearch, ...) | `passthrough: no-rule-yet` (a *defect-kind* reason in the existing enum, to be distinct from intentional) |
| B3 | `usage-driven-service` | Requests/GB/traffic-priced items: S3 requests, CloudWatch, KMS, Route 53, API Gateway | `passthrough: usage-priced` (intentional) or `advisory` where a rule exists (log retention, S3 class) |
| B4 | `network-transfer` | Data transfer, NAT processing, cross-AZ | `passthrough: architecture-dependent`; advisory flags (NAT vs endpoint) |
| B5 | `commitment-ledger` | RIFee, SP recurring/upfront fees, Negation, DiscountedUsage, SavingsPlanCoveredUsage | `ledger` (not a saving; carries the commitment attribution and unused-commitment amount; feeds Pipeline 3 basis) |
| B6 | `not-a-resource` | Tax, Support, Marketplace/third-party, professional services, subscriptions | `not-optimizable` (intentional); Support shown as % of spend, tax shown separately |
| B7 | `adjustments` (negative lines) | Credit, Refund, Discount, BundledDiscount, EDP/private-rate discount lines | `adjustment` (never optimized; signed) |
| B8 | `unclassified` | Anything the classifier cannot place | `unclassified: defect`, surfaced loudly, counted in coverage % |

Reconciliation rules for negative and double-booked lines `[INFERENCE]`:
1. Reconcile on **one declared basis per run** (recommend: *net unblended as billed* for the ledger total, because that is what finance pays; show amortized as a second column). State the basis in the report header and per row, consistent with D-PRICING.
2. Invariant: `sum(all B1..B8 signed amounts) == input total (to the cent)`. Negative lines keep their sign; do not net them silently into positive rows. Show "gross usage", "adjustments (credits, EDP, discounts)", "commitment ledger", "not-a-resource", "net billed" as five subtotals.
3. SP/RI: under billed basis, `SavingsPlanCoveredUsage` and `SavingsPlanNegation` cancel and the fee line carries the cost; under amortized basis, use the official definition (Negation/Upfront -> 0; covered usage -> SP effective cost; recurring fee -> unused commitment). Pick one; label rows; never mix in one total.
4. Credits/EDP: if the credit is a lump sum not tied to a resource, keep it in B7 and do **not** reduce per-row savings. Savings stay on pre-credit rows; add a footer "credits may offset X% of the total". If EDP is a percentage applied via Discount lines, compute a per-run effective EDP % and *apply it to the twin price too* (otherwise savings are overstated by the discount, the exact complaint in section 3); this needs the CUR discount columns (flat CSV: UNKNOWN; surface as caveat).
5. Coverage % is reported twice: "classified with a rule" and "classified at all" (B8 must be near 0). A report that says 100% while B2+B3+B4 is 60% of spend is technically reconciled and substantively empty; show the *actionable-coverage* share (B1 with a status) next to it.

#### 6. OPEN-PROVENANCE-DISPLAY: UX options

All options keep structured fields as the decision source; display text is output-only.

**Option 1: Badge columns with row expander (current lean, refined).**
```
 Resource        Cur $   Twin       Save $   Basis        Conf   Effort  [v]
 gp2 (aggr.)     1,240   gp3         248     OD           safe   none    [v]
 m5.xl x12       3,900   m7i.xl      410     SP-3y-NU*    safe   low     [v]
 * row-level basis; expander: priced-as-of, perf basis, caveats, od_basis, source URL
```
Trade-offs: familiar, sortable by $ and by effort; but the basis column carries free-text variety (OD / 3yr NU SP / reconstructed default), which breaks sorting and hides that "SP-3y-NU" came from `reconstructed_default` portfolio assumptions. Mitigate with a fixed small enum plus a warning glyph on reconstructed-default rows.

**Option 2: Two lenses over the same data (toggle "Finance view / Engineering view").**
```
 Finance:  sort $; columns: Save $ (basis chip), Confidence of the *number* (public_od / reconstructed / default / amortized), Bundle add-backs included $
 Engineering: sort effort; columns: Twin, Gate result (arch unknown?), Effort, Restart?, Rollback?, Caveats
```
Trade-offs: each audience sees only what it needs; mirrors COH's separation of savings vs effort/restart/rollback; but two views drift apart and "same table serves both" (D-EFFORT rationale) is lost; need a shared row id and permalink.

**Option 3: Group-by-basis sections with a per-section header assumption, plus a "trust bar" per row.**
```
 == Pipeline 1: On-Demand basis (assumption: public OD, priced 2026-12-09) ==
   rows ... [trust: ####-]   (#=how many of 4 inputs came from the bill itself vs assumed)
 == Pipeline 3: 3yr no-upfront Compute SP (assumed; od_basis=reconstructed_default for 7 rows) ==
```
Trade-offs: solves "basis varies per row" by making basis the grouping key so totals never mix bases (hard to cross by accident); finance reads section totals; but engineering sorting across sections is awkward and a long report fragments the effort ranking. A trust bar is a score, which conflicts with the gate-not-score ethos; label it "evidence level" with fixed enum instead of a numeric bar.

Recommendation `[OPINION]`: Option 1 as default with the basis enum hardened, plus Option 3's rule that **totals are only ever shown per basis** (never one grand "savings" number summing OD and discounted rows). Add a fixed "evidence" enum per row (`bill-exact | bill-derived | assumed`) so the confidence of the *number* is separate from the confidence of the *recommendation*; COH/Compute Optimizer conflate these less than we might, and finance's question is almost always about the number.

#### 7. Brainstorm: other like-for-like same-cloud wins, ranked

Score = savings x safety x detectability-from-CUR-only (H/M/L). Price figures only where verified on an official AWS page today; otherwise UNVERIFIED.

| Rank | Win | Savings | Safety | CUR-only detectable | Verified figures / notes |
|---|---|---|---|---|---|
| 1 | **Public IPv4 charge + idle EIP** | M (scales with count) | H (release/replace is reversible-ish; IPv6/shared ingress is real work) | H (own usage type; hourly quantity) | `[VERIFIED https://aws.amazon.com/vpc/pricing/, 2026-12-09]` $0.005 per IPv4 address-hour, in-use and idle (US East (Ohio) example). Usage-type string: UNVERIFIED. Idle vs in-use split in CUR: UNVERIFIED. |
| 2 | **RDS / ElastiCache Extended Support surcharge** (old engine versions) | H when present | H (upgrade is a real project; flag, do not twin) | H (separate line item) | `[VERIFIED https://aws.amazon.com/rds/postgresql/pricing/, per lead notes]` PostgreSQL 12, US East (Ohio): $0.100 per vCPU-hour years 1-2, $0.200 year 3, includes Multi-AZ standbys. ElastiCache Redis OSS Extended Support 80% premium years 1-2, 160% year 3. Effort is Medium-High; this is a *flag*, not a twin. |
| 3 | **Unattached EBS / old snapshots -> archive tier** | M | M-H (unattached: delete is irreversible; archive: 90-day minimum) | M (volume lines with no instance; flat CSV cannot see attachment, CUR resource_id can) | `[VERIFIED https://aws.amazon.com/ebs/pricing, per lead notes]` snapshot standard $0.05/GB-mo vs archive $0.0125/GB-mo, 90-day minimum, $0.03/GB retrieval (examples, not a rate card). AWS automates delete only for volumes unattached 32+ days `[VERIFIED automation-rec page]`. |
| 4 | **NAT gateway: S3/DynamoDB gateway endpoints; endpoint vs NAT data processing** | H on data-heavy workloads | M (needs routing change) | M (NAT usage types visible; whether traffic is S3-bound is *not* in CUR) | `[VERIFIED https://aws.amazon.com/vpc/pricing/, 2026-12-09]` NAT $0.045/hr and $0.045/GB processed (US East (Ohio) example); gateway endpoints have no hourly or data-processing charge. Detecting savable traffic needs flow logs: flag as advisory, not twin. Interface endpoint price NOT on that page: UNVERIFIED. |
| 5 | **Lambda arm64** | M (~20% duration) | M (needs arm-compatible deps/layers) | M (CUR shows GB-s by arch usage type: UNVERIFIED; flat CSV description string distinguishes) | `[VERIFIED https://aws.amazon.com/lambda/pricing/, 2026-12-09]` x86 $0.0000166667 vs Arm $0.0000133334 per GB-s (US East (N. Virginia)); ratio = 0.80, i.e. 20% lower. Gated by the same `arch_compatible` rule. |
| 6 | **Fargate on Graviton / ECS** | M (~20%) | M | M | `[VERIFIED https://aws.amazon.com/fargate/pricing/, 2026-12-09]` Linux/ARM vCPU-s $0.0000089944 vs x86 $0.000011244; GB-s $0.0000009889 vs $0.000001235 (US East (N. Virginia)); ratio 0.80 both. |
| 7 | **CloudWatch Logs: retention + Infrequent Access class** | M | H for IA class (no data loss; features differ) / M for retention (deletes logs) | M (ingestion and storage usage types visible; retention *setting* is not in CUR) | `[VERIFIED https://aws.amazon.com/cloudwatch/pricing/, 2026-12-09]` ingestion $0.50/GB Standard vs $0.25/GB Infrequent Access (example rates; region not stated on the page; treat as illustrative). Retention policy itself needs config data. |
| 8 | **RDS gp2 -> gp3 (and Aurora I/O-Optimized)** | M | M (RDS striping thresholds: crossing causes data copy, hours of latency) `[VERIFIED RDS CHAP_Storage, per lead notes]` | M (storage usage type), Aurora I/O share is computable from CUR | Aurora I/O-Optimized: no I/O charges; AWS says if I/O spend exceeds 25% of Aurora spend you can save up to 40% `[VERIFIED aws.amazon.com/rds/aurora/pricing, per lead notes]`; once per 30 days switch. CUR-only detectable (I/O line / total). |
| 9 | **Redis OSS -> Valkey (ElastiCache)** | M | H (in-place zero-downtime upgrade per AWS) | H | `[VERIFIED elasticache pricing + 2024-10 announcement, per lead notes]` Valkey node-based 20% lower, Serverless 33% lower; Redis reserved nodes carry over in same family/region. |
| 10 | **DynamoDB Standard-IA** | M for storage-heavy tables | M (write/read +~24% so not always cheaper) | L (storage vs throughput split visible, access pattern is not) | `[VERIFIED https://aws.amazon.com/dynamodb/pricing/on-demand/, 2026-12-09]` storage $0.25 vs $0.10 per GB-month; writes $0.625 vs $0.780/M; reads $0.125 vs $0.155/M (US East (N. Virginia) examples). Needs storage-to-throughput cost ratio test; deterministic from CUR if both lines present. |
| 11 | **S3 class (Standard -> Intelligent-Tiering / IA / Glacier IR)** | H for large cold data | M (retrieval fees, 30/90-day minimums, 128 KB min billable) | L (CUR shows GB-month by class; access pattern needs S3 Storage Lens) | Rules `[VERIFIED https://aws.amazon.com/s3/pricing/, 2026-12-09]`: IA 128 KB minimum and 30-day minimum; Glacier IR 90-day; Intelligent-Tiering monthly per-object monitoring charge (amount not on page). **Per-GB rates: UNVERIFIED.** Vantage computes S3 IT savings at list rates without monitoring/transition fees (docs caveat). |
| 12 | **gp3a / io2a (new adaptive volumes)** | M-H for large, mostly-empty volumes | M | M | `[VERIFIED ebs general-purpose docs + pricing, per lead notes]` billed on written storage; AWS guidance <250 GiB provisioned -> gp3; >1.5 TiB or >250 GiB unused -> gp3a; gp3a has no free baseline (min 1,000 IOPS provisioned). **Needs "used vs provisioned" data absent from CUR**: advisory only. Also: current-state claims depend on whether gp3a is GA in the customer's region (UNVERIFIED). |
| 13 | **EFS Standard -> IA/Archive** | M | M | L | Rates UNVERIFIED (pricing table did not load). |
| 14 | **OpenSearch Graviton + gp3, io1->gp3** | M | M | M (instance family visible) | Rates UNVERIFIED. COH/Vantage list OpenSearch generational upgrades. |
| 15 | **RDS/ElastiCache/OpenSearch commitments** (RI/Database Savings Plan flag) | H | H (no restart) | H | Database SP: up to 35%, 1-yr no-upfront, Gen 7+, ElastiCache Valkey only, cannot combine with RDS RIs on same workload `[VERIFIED savingsplans FAQ, per lead notes]`. Belongs to OPEN-COMMITMENT-MODELING. |

Highest value-for-credibility ordering for a bill-only v1 (`[OPINION]`): public IPv4/idle EIP, Extended Support flag, Valkey, Aurora I/O-Optimized check, then NAT as advisory. These are detectable from line items alone, mostly reversible, and not what a "gp3/Graviton" competitor demo leads with.

Note on "gp3->gp3a" in the request: gp3a is a new type per AWS docs; moving a *gp3* volume to gp3a is not like-for-like (billing model and baseline differ), so it must be advisory with an explicit used-vs-provisioned input, never a twin. `[INFERENCE]`

#### 8. Impact on the plan

| Item | Effect |
|---|---|
| OPEN-COMPETITIVE | Refines: drop "better recs" framing. Positioning = bill-only ledger + provable like-for-like + cross-cloud fair baseline. Confirms cross-cloud+same-cloud is unoccupied but unvalidated demand. |
| D-GATE / arch gate (AGENTS.md §3.1, §8.1) | Confirms the hard gate is stricter than AWS's inferred-workload approach. Add: expect near-zero Graviton rows on bill-only runs; message it as "N candidates blocked: arch unknown" so the gate is visible value, not silence. |
| D-CONFIDENCE (`automatic`) | Refines: AWS only upgrades volumes with an Optimized finding from 14 days of CloudWatch; our `automatic` for gp2->gp3 should require CUR resource-level data and still not claim IOPS equivalence for >1,000 GiB gp2. |
| D-PRICING / Pipeline 3 | Contradicts the idea that discount-awareness differentiates: COH after-discounts mode does it. Keep `od_basis` for the no-access case; label it as reconstructed. |
| D-COVERAGE (OPEN-COVERAGE-GAPS) | Resolved proposal: 8 buckets, signed reconciliation, two coverage percentages (section 5). Contradicts "optimized/already-optimal/passthrough" being sufficient: `passthrough` is overloaded; split intentional vs no-rule-yet vs usage-priced vs ledger. |
| OPEN-PROVENANCE-DISPLAY | Refines (section 6): Option 1 plus per-basis subtotals; separate "evidence of the number" from "confidence of the rec". |
| D-NOISE | Confirms need; COH normalises to 730 h and dedups per resource, our threshold must also dedup overlapping recs (e.g. gen bump and Graviton on the same instance; gp3 and snapshot actions) to avoid double counted savings. |
| D-EFFORT | Our none/low/medium/high is coarser than COH/Compute Optimizer (Very low..Very high; plus restart/rollback). Consider adding `restart` and `rollback` flags; COH Graviton is "High", ours "medium" (see below). |
| OPEN-RIGHTSIZING | Confirms: v1 should state "not rightsized"; competitors' headline value is rightsizing, which we explicitly omit. |

Effort-scale mismatch `[VERIFIED coh-optimization-strategies, 2026-12-09]`: COH rates EC2 Graviton migration High/Very high, EC2 upgrade without hypervisor change Medium, with hypervisor change High, EBS upgrade Low, RDS Graviton Medium. The stub's `LOW = in-place gen bump` is below COH's Medium; finance may compare against COH. Recommend aligning labels or footnoting the difference.

#### 9. Open questions for Harsh/Prashant

1. Is the buyer pre-sales/consultant (no access) or an existing FinOps team with COH available? The positioning splits on this.
2. Is same-cloud output used as the fair baseline inside the AWS-vs-GCP comparison? If yes, say so in the report; that is the unique value.
3. Will customers supply CUR with resource IDs, or only Cost Explorer flat CSV? (The strongest rules need resource IDs; I can only verify the docs, not customer behaviour.)
4. Do you need to match COH numbers when a customer has COH on (reconciliation against AWS's own estimates)? If yes, define the tolerance and expected divergence reasons (their utilisation sizing vs our like-for-like).
5. Should Extended Support / public IPv4 / Valkey be in v1 despite not being "twins"? They are flags/advisories with real money and no gate problems.
6. Is `passthrough` an enum value consumed by cur-web's isolated reason pipeline? The new buckets (ledger, adjustments, usage-priced) need reasons in the same closed enum; confirm before adding a parallel mechanism (AGENTS.md rule).

#### 10. Sources

Retrieval stamps are WebFetch stored-copy timestamps where given; all treated as read on 2026-12-09 as instructed.

- S1 https://docs.aws.amazon.com/cost-management/latest/userguide/coh-optimization-strategies.html (stamp 2026-12-04)
- S2 https://docs.aws.amazon.com/cost-management/latest/userguide/coh-savings-estimation.html (stamp unknown)
- S3 https://docs.aws.amazon.com/cost-management/latest/userguide/coh-estimated-monthly-savings.html (2026-10-21)
- S4 https://docs.aws.amazon.com/cost-management/latest/userguide/coh-savings-opportunities.html (2026-12-06)
- S5 https://docs.aws.amazon.com/compute-optimizer/latest/ug/view-ebs-recommendations.html (stamp 2026-10-10)
- S6 https://docs.aws.amazon.com/compute-optimizer/latest/ug/automation-rec.html (2026-11-02)
- S7 https://docs.aws.amazon.com/compute-optimizer/latest/ug/supported-resources.html (2026-12-01)
- S8 https://docs.aws.amazon.com/compute-optimizer/latest/ug/rightsizing-preferences.html (2026-12-03)
- S9 https://aws.amazon.com/blogs/compute/optimize-ec2-costs-with-aws-compute-optimizer-right-sizing/ (2026-11-18)
- S10 https://aws.amazon.com/blogs/storage/cost-optimizing-amazon-ebs-volumes-using-compute-optimizer/
- S11 https://docs.aws.amazon.com/awssupport/latest/user/cost-optimization-checks.html (2026-12-05; truncated at 100,000/110,755 chars)
- S12 https://docs.vantage.sh/cost_recommendations
- S13 https://www.vantage.sh/blog/rds-graviton-cost-savings (dated 2022-03-23; prices stale)
- S14 https://help.nops.io/docs/products/essentials/essentials-storage-configuration
- S15 https://www.ibm.com/docs/en/SSFG2DK/cloudability/api/v3/rightsizing_end_points.html
- S16 https://docs.cloudzero.com/docs/amazon-rds-migrate-to-graviton (first 100k of 177k chars)
- S17 https://www.infracost.io/resources/finops-policies/amazon-ebs-consider-upgrading-gp2-volumes
- S18 https://infracost.io/finops-policies/amazon-ec2-consider-graviton-instances
- S19 https://docs.cast.ai/docs/guide-arm-and-graviton-support and https://docs.cast.ai/docs/getting-started
- S20 https://www.flexera.com/about-us/press-center/flexera-completes-acquisition-of-netapps-spot-finops-portfolio; https://techtarget.com/searchstorage/news/366618155/NetApp-sells-Spot-business-to-Flexera-for-100M (headline only)
- S21 https://www.usage.ai/blogs/aws/guides/usage-ai/savings-calculator-launch/
- S22 https://www.harness.io/assessments/cloud-ai-costs (2026-11-30)
- S23 https://aws.amazon.com/vpc/pricing/ (2026-12-09); https://aws.amazon.com/cloudwatch/pricing/ (2026-12-09); https://aws.amazon.com/lambda/pricing/ (2026-12-08); https://aws.amazon.com/fargate/pricing/ (2026-12-08); https://aws.amazon.com/dynamodb/pricing/on-demand/ (2026-12-08); https://aws.amazon.com/s3/pricing/ (2026-12-08)
- S24 Opinion: https://www.hcltech.com/blogs/finops-beyond-aws-cost-optimization-hub (2026-12-07); https://www.indiehackers.com/post/your-finops-dashboard-says-you-could-save-487k-your-aws-bill-disagrees-845940dc45 (2026-06-04); https://solutionsreview.com/cloud-platforms/cloud-rightsizing-the-ugly-truth-about-most-recommendations (Virtana-authored, undated)
- S25 Lead notes `_verified-so-far.md` (CUR dictionary pages, EBS pricing/doc pages, RDS/ElastiCache/Aurora pricing, Savings Plans FAQ)

#### UNVERIFIED / not reachable

- CloudHealth (Broadcom) recs: KB pages redirected and failed; whole row NV.
- Harness CCM resource-level AWS recs: docs URL 404.
- Cost Explorer rightsizing and Trusted Advisor behaviour beyond what COH sources; Trusted Advisor tier requirement.
- Spot/NetApp (now Flexera) recommendation behaviour; nOps Graviton details; Cloudability gp2->gp3 specifically; CloudZero gp3.
- G2/Reddit/HN complaint text (G2 pages gave only aggregate scores); "noise" as a sourced complaint.
- Per-GB rates for S3 classes, EFS, interface endpoints, CloudWatch Logs *storage*; CUR usage-type strings for public IPv4 idle vs in-use and Lambda arm64; gp3a GA regions.
- Whether any tool actually suppresses Graviton recs when arch is unknown (docs silent; absence is not proof).
- Cost Explorer/COH behaviour on member accounts and exact opt-in prerequisites.

#### Cross-track digest (top 5)

1. gp2->gp3, generation, Graviton, RDS recs are free from AWS COH/Compute Optimizer, utilisation-aware and (after-discounts mode) discount-aware; do not pitch them as the differentiator.
2. Real edge: bill-only (no IAM role) like-for-like + every-dollar ledger + cross-cloud fair baseline. Competing bill-upload tools found (Harness, Usage.ai) are commitments-only.
3. Compute Optimizer sizes EBS from 14 days of CloudWatch; on a flat bill gp2->gp3 cannot be `automatic`, and large gp2 (>1,000 GiB / >170 GiB throughput) can save only about 8-19% or need paid IOPS.
4. 100% coverage needs 8 signed buckets incl. not-a-resource, adjustments, commitment-ledger; reconcile on one declared basis, report "actionable coverage" separately.
5. Missing wins: public IPv4/idle EIP ($0.005/hr), RDS/ElastiCache Extended Support, Valkey, Aurora I/O-Optimized check, NAT/endpoints (advisory), Lambda/Fargate arm64 (20% lower rates) rank above S3/DynamoDB tiering for CUR-only detectability.

#### Independent verification notes (2026-12-09)

Four items need correcting; the rest of the checked claims are confirmed.

**WRONG / imprecise**
1. Redis OSS -> Valkey "in-place zero-downtime upgrade per AWS" with safety H (§7 rank 9, and the lead-notes wording it cites). Correct: AWS says "minimal downtime", a failover of a few seconds from Redis OSS 5.0.6+, 30-60 s DNS failover from earlier versions, rollback only Valkey 7.2 -> Redis OSS 7.1. Trust C-managed-db-and-commitments (needs-review default). https://docs.aws.amazon.com/AmazonElastiCache/latest/dg/VersionManagement.HowTo.cross-engine-upgrade.html
2. Public IPv4 "$0.005/hr, US East (Ohio) example" (§5.1, §7 rank 1). Correct: $0.005 per hour for in-use and idle addresses is confirmed, but the page names no region and says the price applies in all commercial, GovCloud and China regions and Local Zones. (The NAT $0.045/hr and $0.045/GB figures are the Ohio example.) https://aws.amazon.com/vpc/pricing/
3. "Database SP: up to 35%" (§7 rank 15, digest). Correct: up to 35% is for serverless; provisioned instances are up to 20% (DynamoDB/Keyspaces 18% / 12%). Other rules (1-year, no upfront, Gen 7+, Valkey only, no stacking with RIs on same workload) are confirmed. https://aws.amazon.com/blogs/aws/introducing-database-savings-plans-for-aws-databases ; https://aws.amazon.com/savingsplans/faq/
4. "gp2->gp3 savings roughly 8-19% for large volumes" (§3 table, digest item 3). The figure is quoted from an unlinked Infracost attribution to AWS and is not reproducible from AWS rates. Recomputed at the confirmed us-east-1 rates ($0.04 throughput), matched gp3 saves 5.0% (334 GiB), 10% (500 and 2,000 GiB), 15% (1,000 GiB), 6.9% (5,334 GiB). Trust B's band [~5%, 20%]. https://docs.aws.amazon.com/emr/latest/ManagementGuide/emr-plan-storage-compare-volume-types.html

**Could not confirm:** "COH: Upgrade RDS instance = Medium" (§2a) - the COH page rows I fetched listed Upgrade EBS (Low), EC2 (Medium/High), RDS storage (Low) and Graviton RDS (Medium); an RDS-instance upgrade row was not seen. https://docs.aws.amazon.com/cost-management/latest/userguide/coh-optimization-strategies.html

**Confirmed**

| Claim | URL |
|---|---|
| Flexera completed acquisition of NetApp's Spot portfolio on 2025-03-03 (Spot Eco, Ocean, Elastigroup, CloudCheckr) | https://www.flexera.com/about-us/press-center/flexera-completes-acquisition-of-netapps-spot-finops-portfolio |
| Lambda Arm $0.0000133334 vs x86 $0.0000166667 per GB-s (ratio 0.80) | https://aws.amazon.com/lambda/pricing/ |
| Fargate ARM $0.0000089944 vCPU-s / $0.0000009889 GB-s vs x86 $0.000011244 / $0.000001235 (ratio 0.80) | https://aws.amazon.com/fargate/pricing/ |
| Valkey 20% node-based / 33% serverless; Redis ES premium 80% / 160% | https://aws.amazon.com/elasticache/pricing/ |
| COH effort: EBS upgrade Low, EC2 upgrade Medium/High, Graviton EC2 High/Very high, RDS Graviton Medium, RDS storage Low | coh-optimization-strategies page above |
| RDS ES PostgreSQL 12 Ohio $0.100 / $0.200 (same schedule confirmed on the MySQL page) | https://aws.amazon.com/rds/mysql/pricing/ |
| Bills-page CSV removal date is not in this file; see A | - |

Cross-file: D rank 12 (gp3a) agrees with B; D "automatic needs CUR resource-level data" agrees with A and B.


---

### Track E — `E-design-critique`

> **Correction (independent check, 2026-12-09):** the gp2 to gp3 figures in this file were computed at $0.06 per MiB/s-month. The us-east-1 rate is $0.04, so the "334-375 GiB costs more" band and the "6-9% on large volumes" figure do not hold there; trust Track B (loss case only when matching the 250 MiB/s burst on 171-249 GiB volumes). Redis OSS to Valkey is minimal-downtime, not zero-downtime. See "Independent verification notes" at the end.


Scope: critique of AGENTS.md, the interface stub, the draft `ResourceUsage`,
the anchors example and the cur-web digest, as a skeptical staff engineer. Date: 2026-12-09.
Facts come from `_verified-so-far.md` (fetched 2026-12-09) plus two RI pages fetched today. Everything else
is tagged `[INFERENCE]` / `[OPINION]` or `UNVERIFIED`.

---

#### 1. Summary

1. The blueprint is built around per-resource CUR thinking. The most common input, the 6-column flat CSV, has no resource, no date, no account, no unit and no cost-basis column. About half of the draft `ResourceUsage` cannot be filled from it, and four D-* decisions (D-PRICING, D-IDEMPOTENT, D-BUNDLE for EBS, D-CONFIDENCE) quietly fail on it.
2. Pipeline 3 contradicts D-PRICING. EC2 Instance SPs and Standard RIs are family-locked, so the discount on a covered `m5` does not move to `m7i`/`m7g`. A "discounted twin" either crosses bases or invents a rate.
3. "gp3 = optimal" and "m7g = already optimal" are out of date: gp3a/io2a, m8i/m8a, Graviton5 m9g. D-IDEMPOTENT and D-FRESHNESS pull against each other.
4. "gp2→gp3 is always cheaper, effort none, automatic" holds only if you **don't** match gp2's throughput and IOPS. With the official example rates, matched gp3 costs **more** than gp2 for 334–375 GiB volumes. For large volumes the saving drops to about 6–9%, not 20%.
5. Pipeline 1, "global cheapest, ignores availability", is undefined when prices are keyed by region.
6. The stub returns `list[Twin]`, which loses *why* a row has no twin. That breaks D-COVERAGE and the inherited passthrough-reason policy. `Twin` also has no price, quantity or rule-version fields.
7. `arch_compatible` has no input path at all. On flat input, Graviton (the "biggest savings" tier) produces exactly $0 of recommendations, which is correct but means it ships empty.
8. "Deterministic, no LLM" holds only if equivalence across vendors, generations and SMT, twin preference order, and description parsing are written down as versioned data tables. Today they are implied judgement.
9. Smallest convincing demo: one sandbox account and one month, exported as both the flat CSV and CUR 2.0. Scope is EBS gp2→gp3 plus same-architecture EC2 generation bumps, OD basis only, reconciling to the cent, with savings shown as **ranges** on flat input.

---

#### 2. Findings

##### 2.1 Internal contradictions (quoted by section / decision ID)

| # | Contradiction | Where | Tag |
|---|---|---|---|
| C1 | **Pipeline 3 vs D-PRICING.** §2: Pipeline 3 is "same as 1/2 but on the committed/effective basis (SP/RI ↔ SP/RI), never crossed". But a Standard RI can only change size "within the same instance family and generation"; AWS says you "can't modify a Reserved Instance from T2 to M2 or from T2 to T3". An EC2 Instance SP covers "one family in one region". Move a covered `m5` to `m7i` and its current effective rate no longer exists, so the twin's "effective" price can only be (a) OD, which crosses bases, or (b) a hypothetical new commitment, which is an invented rate and conflicts with `amortized_fallback`'s "no rate invented". The Database SP covers "Gen 7 and newer instances only", so a gen bump can **gain** commitment eligibility it didn't have. Only Compute SP (and Convertible RI via exchange) carries over. | §2, D-PRICING, §10 "Reuse the od_basis policy wholesale" | [VERIFIED https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/ri-modifying.html, 2026-12-09; https://aws.amazon.com/savingsplans/faq/, 2026-12-09; https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/reserved-instances-types.html, 2026-12-09] + [INFERENCE] |
| C2 | **D-IDEMPOTENT vs reality and D-FRESHNESS.** "Already gp3, already m7g → already optimal". gp3a exists, and AWS guidance says >1.5 TiB or >250 GiB unused → gp3a. m8g and Graviton5 m9g exist. So "already optimal" is a function of *today's* rule set, not a fixed property. D-FRESHNESS ("notice new generations") guarantees re-nagging next month, which D-IDEMPOTENT forbids. | D-IDEMPOTENT, D-FRESHNESS, §8.5 | [VERIFIED https://docs.aws.amazon.com/ebs/latest/userguide/general-purpose.html, 2026-12-09; https://aws.amazon.com/about-aws/whats-new/2026/06/ec2-m9g-m9gd-instances-graviton5-processors-available, 2026-12-09] |
| C3 | **D-FRESHNESS vs D-PRICING-TRUTH.** D-FRESHNESS: "rates sourced from the AWS Price List API, not a hand-maintained table". D-PRICING-TRUTH: "the official page wins over catalog… Pin rates with the source URL in a comment", which is a hand-maintained table. AWS confirms that the pricing page wins over the price list file. Two sources of truth, and no rule for which one the engine reads at runtime. | D-FRESHNESS, D-PRICING-TRUTH, §12 | [VERIFIED https://docs.aws.amazon.com/awsaccountbilling/latest/aboutv2/price-changes.html, 2026-12-09] |
| C4 | **gp2→gp3 confidence.** §4 says effort `none`. The interface stub comment says `AUTOMATIC  # just do it (gp2 -> gp3)`. The anchors example says `default_confidence: "automatic"`. Known tension #1 (working position) says `safe` on flat input. Three places, two answers. | §4, interface stub, anchors example, tension #1 | [INFERENCE] |
| C5 | **Effort scale vs AWS's own tool.** The blueprint gives gp2→gp3 `none`, gen bump `low` and Graviton `medium`. Cost Optimization Hub gives EBS upgrade Low, EC2 upgrade without hypervisor change Medium (with change High), and Graviton High / Very high. Finance will see our numbers next to AWS's and conclude we understate effort. | §4, interface stub, anchors example | [VERIFIED https://docs.aws.amazon.com/cost-management/latest/userguide/coh-optimization-strategies.html, 2026-12-09] |
| C6 | **D-GATE vs D-CONFIDENCE.** "A candidate is either a valid twin or it is not emitted." Yet `NEEDS_REVIEW  # Graviton, anything workload-dependent` is emitted. If validity depends on the workload, it wasn't proven, so the gate is soft. Either needs-review twins are "valid" (and the label is cosmetic) or the gate lets unproven twins through. Also, cur-web's PERFECT/EQUIVALENT/COMPROMISE tiering (the cur-web digest) is a graded scheme the blueprint says it borrows, which sits awkwardly with "gate, not score". | §3.1, D-GATE, D-CONFIDENCE, interface stub | [INFERENCE] |
| C7 | **Arch rule, two versions.** §3 says `arch` "must match source unless arch_compatible=true" (both directions). The stub's `arch_gate_ok` returns `True` for ARM→x86 with a comment that it is "not gated here". | §3, interface stub | [INFERENCE] |
| C8 | **D-ENGINE vs §9 and §3.** D-ENGINE: "If built standalone and 'unified later', unification never happens cleanly". §3: `aws_to_gcp` refactored "LATER… Until then it stays in cur-web". §9 step 5 does exactly what D-ENGINE says fails. | D-ENGINE, §3, §9 | [INFERENCE] |
| C9 | **"Almost the entire pipeline is reused" vs the cur-web digest.** §1: "The only new work is pointing the candidate generator at AWS targets". §10: the sizer "IS the twin-finder core. Swap GCP family tables". The cur-web digest says the sizer is an 11.8k-line GCP-coupled file and the plan is a *new* generator. Also, cur-web's Mapping, Review and Outlier-triage phases are LLM sub-agents, so "reuse the pipeline" and "deterministic v1" can't both hold for phases 2, 3 and 5. | §1, §10, the cur-web digest | [INFERENCE] |
| C10 | **Pipeline 1 is undefined.** "Global cheapest valid twin (ignores availability)". Pricing is "region-keyed" (§1). A twin not offered in the region has no price there, so P1 must take a price from another region, and that is the cross-region move §7 says is advisory only. | §2, §7 | [INFERENCE] |
| C11 | **Statuses are per resource, but there are three pipelines.** D-COVERAGE has one status per resource. A row can be `optimized` in P1, `passthrough(not offered in region)` in P2 and "commitment stranded" in P3. The §7 column set has one `status` column. | D-COVERAGE, §7 | [INFERENCE] |
| C12 | **D-NOISE vs D-COVERAGE.** Rows "filtered" by the threshold must still be counted in the 100%. There is no status for "twin exists, saving below threshold". The anchor has both `absolute_usd_per_month: 1.0` and `percent_of_current: 0.5`, and AND/OR is undefined. | D-NOISE, D-COVERAGE, anchors example | [INFERENCE] |
| C13 | **D-ANCHORS `compute` vs `display`.** If `compute=false`, what status do rows of that dimension get? Is the run's total savings computed over displayed or computed dimensions? If gp2→gp3 is computed but not displayed, does the headline include it? Different answers make two reports of the same bill disagree. | D-ANCHORS, anchors example | [INFERENCE] |
| C14 | **Effort enum covers cases that are never recommended.** `HIGH = "high"  # region move, cross-engine`. Region moves are "advisory, not a recommendation" (§7) and RDS twins "stay within the same engine" (§8.3). Meanwhile Redis OSS → Valkey **is** a cross-engine move that AWS documents as zero-downtime in-place. | interface stub, §7, §8.3 | [VERIFIED https://aws.amazon.com/elasticache/pricing/, 2026-12-09] + [INFERENCE] |
| C15 | **Free-text proof vs inherited policy.** The cur-web digest says the customer-facing note text "must never be read to make decisions — decisions use structured fields". Yet `perf_equivalence_basis: str`, `caveats: list[str]` and `addback_components: list[str]` are free text, and the "proof" (§0, §3) is a sentence. | interface stub, the cur-web digest | [INFERENCE] |
| C16 | **Provenance layering.** `Twin` carries `pricing_basis`, `priced_as_of`, `source_pricing_url`, but the docstring says "Ranking by price happens downstream", so the generator does not price. Defaults are `""`, which means "never emit a number without its provenance" (§12) is violated silently by default. | interface stub, §5, §12 | [INFERENCE] |
| C17 | **`od_basis` enum drift.** The draft `ResourceUsage` lists `reconstructed`. cur-web uses `reconstructed_resolved`. Small, but it is exactly what breaks a "reuse wholesale" port. | draft ResourceUsage, cur-web digest | [INFERENCE] |
| C18 | **`arch` source.** The draft `ResourceUsage` maps `arch` to `product/processorArchitecture`. The verified product-column docs show only "32-bit"/"64-bit" sample values, not x86 vs Arm. Arch must come from an instance-type table (cur-web `ec2-instance-types.json` has `arch`). | draft ResourceUsage | [VERIFIED https://docs.aws.amazon.com/cur/latest/userguide/product-columns.html, 2026-12-09] |

##### 2.2 the draft `ResourceUsage`, field by field, against the flat 6-column CSV

Input columns: `Service, Region, Custom Usage Type, Description, Usage Quantity, Cost ($)`. There is no date, account, unit, resource ID, line-item type or cost-type column.

| Field | Flat-CSV source | Survives? | Problem / required decision |
|---|---|---|---|
| `line_item_id` | none | **No** | A flat row is an *aggregate* of N resources over an unknown period, not a line item. You can synthesise a key such as hash(service, region, usage type, description), but it is not stable across exports if descriptions change (AWS warns description text "can change over time"). Add a `grain` field: `resource` / `usage_type_aggregate` / `bill_summary`. [VERIFIED https://docs.aws.amazon.com/cur/latest/userguide/table-dictionary-cur2-line-item.html, 2026-12-09] |
| `service` | `Service` + normalizer | Yes | — |
| `resource_type` | parse `Custom Usage Type` | Mostly | Must handle the regional prefix (`APS3-`), `BoxUsage`, `SpotUsage`, `DedicatedUsage`, `HeavyUsage`, `EBS:VolumeUsage.*`, `EBS:VolumeP-IOPS.*`, snapshots, and gp3a/io2a codes that are not yet documented on the usage-type page. [VERIFIED https://docs.aws.amazon.com/ebs/latest/userguide/ebs-billing-usage-reports.html, 2026-12-09] |
| `instance_type` | parse usage type | Mostly | It is a volume type for EBS, a class for RDS. Overloading one field with an instance type and a volume type is a smell; split it into `sku_family` + `size` or keep it typed per `resource_type`. |
| `region` | `Region` display name and/or usage-type prefix | Mostly | "Global"/no-region rows (support, Route 53, CloudFront) need a sentinel. If the display name and the prefix disagree, which wins? |
| `usage_hours` | `Usage Quantity` | **Misnamed** | The units vary: Hrs, GB-Mo, IOPS-Mo, MiB/s-Mo, requests, GB transferred. There is no unit column, so the unit comes from the usage type or description. Rename to `usage_quantity` + `usage_unit`. **Partial month / period is unknowable**: 1,440 hrs of `m5.xlarge` could be 2 instances × 1 month, 1 × 2 months, or 3 instances part-time. |
| `current_effective_cost` | `Cost ($)` | **Basis unknown** | Cost Explorer can export unblended, blended, amortized or net cost. The flat CSV doesn't say which. If it is unblended, SP-covered usage and RI fees show up differently than if amortized. That decides whether D-PRICING can hold at all. → Open question Q1. [INFERENCE] |
| `public_on_demand_cost` | quantity × rate parsed from `Description` ("$0.616 per On Demand Linux…") | Fragile | Deterministic, but AWS warns against parsing description text programmatically. Tiered SKUs and free tier make quantity × rate wrong. Unknown what the description says on SP-covered usage. Needs a parser with a versioned regex set and **fail-closed** behaviour (no parse → `amortized_fallback`, never a guess). |
| `pricing_model` | usage type (`SpotUsage`, `HeavyUsage`) + description ("On Demand", "Reserved") | Partial | SP coverage is probably invisible on a flat row. UNVERIFIED. Missing values in the enum: `dedicated_host`, `capacity_reservation`, `free_tier`, `credit`/`refund`/`tax` (not-a-resource). |
| `od_basis` | computed | Degrades | On flat input it is effectively always `reconstructed_*` or `amortized_fallback`. The "single most important reuse" (§1) mostly runs in its weakest mode on the most common input. |
| `sp_ri_discount_pct` | none | **No** | The draft `ResourceUsage` says "Per-SP/RI granularity, NOT bill-wide avg", which flat input cannot give. Only portfolio defaults are left (`0.38/0.52/0.30/0.70` from cur-web config). Those are UNVERIFIED assumptions, not AWS facts, and must be labelled as such on every Pipeline-3 number. |
| `arch` | instance-type table lookup | Yes, when an instance type parses | Not `processorArchitecture` (C18). Needs an `unknown` value for rows without an instance type. |
| `arch_compatible` | **nothing** | **No** | See 2.5. On flat input there is not even a resource to attach the assertion to. |
| `vcpus`, `memory_gb` | instance-type table | Yes | The table must be refreshed for m8*/m9g (D-FRESHNESS). |
| `attached_storage` | instance-type table | Partial | cur-web's `ec2-instance-types.json` has "vcpus, ram_gb, arch, chip" and **no storage** (the cur-web digest). CUR `product/storage` has it ("1 x 900 NVMe SSD", "EBS Only"), so the table must be extended. [VERIFIED https://docs.aws.amazon.com/cur/latest/userguide/product-columns.html, 2026-12-09] |
| `baseline_iops`, `baseline_throughput` | none | **No (EBS)** | gp2 IOPS is 3/GiB **per volume**. An aggregate GB-month gives no volume count or size distribution. |
| `engine` | parse RDS usage type / description | Partial | RDS usage-type and operation engine codes are only third-party sourced, so UNVERIFIED (per `_verified-so-far`). **Engine version** is absent from both flat CSV and the product columns, yet Graviton RDS eligibility depends on minimum minor versions. Extended Support usage rows imply an old major version only. [VERIFIED https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/Concepts.DBInstanceClass.Support.html, 2026-12-09] |
| `license` | description text ("Windows", "RHEL", "SQL Std") | Partial | The operation codes (`RunInstances:0002`, `:0800` BYOL…) are not in the flat CSV, and BYOL vs license-included is ambiguous from text. [VERIFIED https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/billing-info-fields.html, 2026-12-09] |
| `is_workload` | classifier | Yes | A boolean is too coarse. Needs the not-a-resource bucket (tax, support, credit, refund, Marketplace, data transfer). |
| *(missing)* | — | — | `tenancy`, `period_start/end`, `account_id`, `currency`, `usage_unit`, `grain`, `data_richness`, `source_row_refs` (for the reconciliation audit), `commitment_scope` (family-locked vs flexible). |

##### 2.3 §6 decisions, one by one, against flat input

| Decision | Holds on flat CSV? | Why |
|---|---|---|
| D-ENGINE | n/a | — |
| D-IR | **Partially** | One record type is used for a resource *and* an aggregate. Needs a `grain` + `data_richness` discriminator or every consumer will assume per-resource semantics. |
| D-GATE | **Degrades to "reject everything uncertain"** | Gates need facts the flat CSV doesn't have (arch_compatible, volume size, engine version, tenancy detail). Binary gates over tri-state facts need an explicit `unknown → reject + reason` rule for *every* gate, not only arch. |
| D-BUNDLE | Instances: yes (via table). EBS: **no** | You can't price the IOPS/throughput add-back without per-volume sizes. Bundle also has to cover **charges on other rows tied to the instance type**: Windows/SQL license-included uplift, Marketplace software fees, EMR per-instance surcharge. On flat input those sit in other rows that can't be joined to a resource. [INFERENCE] |
| D-PRICING | **Not guaranteed** | Basis of `Cost ($)` is unknown (Q1). Twin OD price comes from the catalog. Current OD is either parsed from the description or rebuilt. "Never cross bases" can't be verified if one side's basis is unknown. |
| D-EFFORT | Yes | — but recalibrate (C5). |
| D-CONFIDENCE | **Needs a richness input** | The same rule (gp2→gp3) should be `automatic` on CUR with volume IDs and `safe` on flat. Confidence is f(rule, data_richness, how gate facts were sourced), not a constant per anchor. |
| D-PROVENANCE | Yes | Add `data_richness` + `od_basis` to the provenance shown. |
| D-ANCHORS | Yes | — |
| D-COVERAGE | **Reconciles $, not resources** | You can reconcile Σ`Cost ($)` exactly, but "each resource is optimized / …" becomes "each usage-type aggregate". Partial rows (some of the GB-months gp2 are big volumes) can't be split. |
| D-IDEMPOTENT | **Weak** | An aggregate gp3 row can't be called "already optimal" because over-provisioned IOPS/throughput, or gp3a-better volumes, may hide inside it. |
| D-FRESHNESS | **Gains a new problem** | There is no date column, so the bill period is unknown. The current cost is at *bill-period* prices; the twin is at *today's* catalog. Any price change in between gets reported as "savings". |
| D-NOISE | Shifts meaning | Thresholds apply to aggregates. Many tiny resources pass together, and one large rec can hide a loss on a subset. |
| D-PRICING-TRUTH | Yes | Also applies to the description-parsed rate (cross-check against the catalog; mismatch → outlier). |

##### 2.4 Where "deterministic v1, no LLM" breaks or hides judgement

1. **"Performs the same" across vendors, generations and SMT is a judgement table.** "Same vCPU/mem" is not a performance claim. On Intel and (most) AMD, a vCPU is a hyperthread; on Graviton it is a physical core. Some AMD generations change this (UNVERIFIED which). Intel→AMD at the same architecture can lose ISA extensions or vendor-specific accelerators and change ISV licensing. Someone has to write `equivalence_class(source) → allowed twins` by hand. That's fine, but it is curated data with an owner and a version, not a derivation. [INFERENCE]
2. **Twin preference order.** For `m5.xlarge`, valid x86 twins include m6i/m6a/m7i/m7a/m8i/m8a and `-flex` variants. When the cheapest is an *older* AMD (m6a) or a `flex` variant with different CPU behaviour (UNVERIFIED specifics), is that the rec? Deterministic code needs an explicit, written tie-break (e.g. exclude flex; prefer same vendor; at most N generations ahead; cheapest among those). Otherwise the "cheapest" rule picks something an engineer will reject. [OPINION]
3. **Description and usage-type parsing.** Deterministic but brittle (AWS warns). cur-web's LLM mappers presumably absorbed unknown strings; v1 must route every unparsed row to `passthrough(unclassified)`. 100% reconciliation still holds, but the *optimized share* depends on rule coverage, so track it as a KPI. [INFERENCE]
4. **Losing cur-web Phase 3 (Review) and Phase 5 (Outlier triage).** Those LLM phases are the safety net that catches bad picks. Without them, the replacement must be a golden-fixture corpus (synthetic, not customer data) + catalog cross-checks + a "rejected candidates" audit trail. [INFERENCE]
5. **Price List SKU selection.** One instance type has several SKUs (OS, license, tenancy, preinstalled software, `capacitystatus` Used/Unused/Allocated). Picking "the" OD price is a deterministic filter that must be specified per resource type. [VERIFIED https://docs.aws.amazon.com/cur/latest/userguide/product-columns.html, 2026-12-09] + [INFERENCE]
6. **gp2→gp3 provisioning level.** Match gp2 baseline? gp2 burst? gp3 default? AWS's own page "gives no guidance on what IOPS/throughput to provision" (verified note). Whatever is chosen is a policy, and it must be stated in the provenance. [VERIFIED https://docs.aws.amazon.com/ebs/latest/userguide/general-purpose.html, 2026-12-09]
7. **"Pricing page wins" is a manual duty.** Verifying the catalog against pages cannot be deterministic runtime behaviour. It needs a scheduled human or offline check and a pinned override table (C3).

##### 2.5 Risks in each D-* decision

| ID | Risk | Mitigation (suggested) |
|---|---|---|
| D-ENGINE | Fake generality: designing the interface for GCP before AWS→AWS works makes both slower. §9 already defers it (C8). | Commit to the *interface*, not to a shared implementation. Add a contract test that a toy GCP adapter can satisfy. [OPINION] |
| D-IR | Freezing a per-resource record when the dominant input is aggregates. | Add `grain`, `data_richness`, `usage_unit`, `period`, `account_id`, `currency`. |
| D-GATE | Gates over unknown facts either reject almost everything (useless) or are quietly relaxed (dangerous). | Every gate returns {pass, fail, unknown} + a reason code; `unknown` → not emitted, but recorded as a *rejected candidate with potential $* (shown separately, never added to savings). |
| D-BUNDLE | Missing out-of-row coupled charges (license, Marketplace, EMR fee); local-NVMe add-back is never really equivalent. | Make local-NVMe families passthrough in v1. The bundle add-back is an engineering project of its own. |
| D-PRICING | Cost basis of flat input unknown; the Pipeline-3 family lock (C1); time-basis mismatch (bill prices vs today's catalog). | Compute savings as `catalog(current) − catalog(twin)`, both at the same `priced_as_of`, and show the difference between billed cost and catalog(current) as an explicit "price drift / discount" bucket. |
| D-EFFORT | Disagrees with COH (C5) → credibility hit. | Use COH's scale as the floor or explain the difference. |
| D-CONFIDENCE | Hard-coded per anchor and ignores data richness. | confidence = f(rule, richness, fact provenance). |
| D-PROVENANCE | `""` defaults; free-text basis. | Required, typed fields; rule_id + rule_version + catalog_version. |
| D-ANCHORS | Partial runs make reports incomparable (C13). | Anchor-off → `passthrough(dimension_disabled)` status; totals always over computed set; display filter never changes totals. |
| D-COVERAGE | 100% of $ reconciles trivially if "passthrough" absorbs everything. That is honest but uninformative. | Report the optimized / already-optimal / passthrough / not-a-resource **shares** as first-class KPIs. |
| D-IDEMPOTENT | Contradicts freshness (C2); gp3a/m9g make "already optimal" go stale. | Redefine as "no valid twin saving ≥ threshold under rule set vX". Re-nag only when the rule version changes, and say so ("new: Graviton5 available"). |
| D-FRESHNESS | Twin tables rot (m8*, m9g, gp3a appeared this year); the bill period is unknown on flat input. | Automated diff of the Price List `instanceType`/`volumeType` set against the rule tables. Any unknown new family → CI failure / review ticket. |
| D-NOISE | Below-threshold rows vanish from the status model (C12). | Status `optimized_below_threshold` (counted, collapsed). |
| D-PRICING-TRUTH | Two sources of truth (C3). | Runtime reads the catalog. A pinned override table (with URL + date) wins when present. Weekly diff job flags catalog vs override disagreements. |

##### 2.6 gp2→gp3 is not "always cheaper at equal-or-better perf" (worked example)

Uses the **example** rates on the EBS pricing page ("in a region that charges"), so treat the absolute numbers as illustrative and the *shape* as the finding. [VERIFIED https://aws.amazon.com/ebs/pricing, 2026-12-09; https://docs.aws.amazon.com/ebs/latest/userguide/general-purpose.html, 2026-12-09]
Inputs: gp2 $0.10/GB-mo; gp3 $0.08/GB-mo, $0.005/IOPS-mo above 3,000, throughput $0.06/MB/s-mo above 125 (the pricing page; other AWS pages say **$0.04**, conflict unresolved). gp2 = 3 IOPS/GiB (max 16,000), throughput 250 MiB/s at ≥334 GiB.

| gp2 size | gp2 $/mo | gp3 matched to gp2 baseline (IOPS + throughput) | Saving | [INFERENCE] |
|---|---|---|---|---|
| 100 GiB | 10.00 | 8.00 + ~0.18 (128 MiB/s) | ~18% | |
| 350 GiB | 35.00 | 28.00 + 7.50 (250 MiB/s) = 35.50 | **−1.4% (gp3 costs more)** | break-even 375 GiB @ $0.06, 250 GiB @ $0.04 |
| 2,000 GiB | 200.00 | 160 + 15 (6,000 IOPS) + 7.50 = 182.50 | 8.75% | |
| 5,334 GiB | 533.40 | 426.72 + 65 (16,000 IOPS) + 7.50 = 499.22 | 6.4% | |

The 20% headline holds only if you **don't** provision gp3 to gp2's throughput and IOPS. In the 334–375 GiB band, matching costs more. On flat input the volume-size mix is unknown, so the honest output is a **range**: `[saving with full matching (unknown mix → conservative), 20% × gp2 GB-mo $]`. Adding gp3a makes "gp3 is the target" wrong for large or mostly-empty volumes. For RDS, gp3 has fixed 3,000/125 below 400 GiB (MySQL/PG; Oracle 200 GiB) and striping changes at the threshold, so `effort=none` for RDS storage is not established. [VERIFIED https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/CHAP_Storage.html, 2026-12-09]

##### 2.7 Missing decisions

| # | Missing decision | Why it matters | Tag |
|---|---|---|---|
| M1 | **Time grain and partial months.** Flat CSV has no date. CUR can be hourly/daily/monthly. The cur-web digest's scope rule: "never ask the user to pick a month". So is the output "$ over the input period" or "$/month"? How do you normalise multi-month files? | Every savings figure carries a unit. | [VERIFIED https://docs.aws.amazon.com/cur/latest/userguide/table-dictionary-cur2.html, 2026-12-09] + [INFERENCE] |
| M2 | **Multi-account.** Flat CSV has no account column. A member-account CUR export "contains only its own data". Who owns a rec? Does arch_compatible apply per account? Do SP/RI sharing effects across accounts get counted? | Actionability; Pipeline 3 correctness. | [VERIFIED https://docs.aws.amazon.com/cur/latest/userguide/table-dictionary-cur2.html, 2026-12-09] |
| M3 | **Currency.** The header says `Cost ($)`. cur-web has "currency detection". The Price List is in USD (UNVERIFIED for non-USD entities, e.g. India-billed accounts). Mumbai appears in the example row. | Silent FX mismatch = all savings wrong. | UNVERIFIED |
| M4 | **How `arch_compatible` gets supplied at all.** Options: per account, per tag, per ASG/usage-type group, per uploaded sheet, inferred (Compute Optimizer's inferred workload type; AMI arch is per resource and absent from CUR). Who asserts it, with what provenance and expiry? | Without it, Graviton = $0 forever. | [VERIFIED https://docs.aws.amazon.com/compute-optimizer/latest/ug/graviton-recommendations.html, 2026-12-09] + [INFERENCE] |
| M5 | **What "performs the same" means** across Intel/AMD/Graviton, SMT vs physical cores, and network/EBS bandwidth per size. Is it "AWS-documented ≥", "same vCPU/mem", or "benchmark class"? | The perf "proof" is the product. | [INFERENCE] |
| M6 | **Twin selection policy** when the cheapest valid twin is 2+ generations ahead, older, a different vendor, or `-flex`; and when P1's pick isn't in-region (P2 falls back to an older gen). | Determinism + engineer trust. | [OPINION] |
| M7 | **Managed / non-free-choice instances.** EKS managed node groups, Karpenter, ASG mixed-instance policies, EMR, Batch, Beanstalk, plus service-owned capacity (OpenSearch, MSK, SageMaker). The instance type isn't one knob; EMR adds per-type surcharges (bundle). | A rec that can't be actioned is noise, and effort is understated. | [INFERENCE] |
| M8 | **Spot rows.** The Price List excludes Spot, so there is no catalog price for a Spot twin. → `passthrough(spot)` or OD-basis comparison, explicitly labelled. | D-PRICING. | [VERIFIED https://docs.aws.amazon.com/cur/latest/userguide/product-columns.html, 2026-12-09] |
| M9 | **Marketplace AMIs / software.** Software fees are often per instance type and may not exist for arm64 or newer types. Marketplace is also excluded from the Price List. | Bundle and validity gate. | [VERIFIED same URL] + [INFERENCE] |
| M10 | **Dedicated tenancy and Dedicated Hosts.** Host rows are billed per host, not per instance. Twins must exist as host families. BYOL licensing per physical core can change with a gen bump. | Validity + license compliance. | [VERIFIED https://docs.aws.amazon.com/cur/latest/userguide/product-columns.html (tenancy values), 2026-12-09] + [INFERENCE] |
| M11 | **Savings double counting.** (a) P1, P2 and P3 savings are alternatives, not additive. (b) Gen bump vs Graviton vs commitment flag on the same row are mutually exclusive. (c) gp3 vs gp3a. (d) RDS Graviton + Extended Support exit both need the same engine upgrade. (e) Twin savings shrink commitment utilisation (stranding), which is negative savings elsewhere. Rule needed: **one chosen action per row per pipeline; headline = Σ chosen; alternatives shown, never summed.** | Finance will add up the columns. | [INFERENCE] |
| M12 | **Commitment stranding as a negative line.** Moving covered usage off a family-locked SP/RI leaves unused commitment (`SavingsPlanRecurringFee` unused portion / RIFee unused). That cost should be subtracted, not footnoted. | C1. | [VERIFIED https://docs.aws.amazon.com/cur/latest/userguide/table-dictionary-cur-dashboard.html, 2026-12-09] + [INFERENCE] |
| M13 | **Price-as-of vs bill period** (see D-FRESHNESS row). | Phantom savings. | [INFERENCE] |
| M14 | **T-family credits.** `CPUCredits` usage rows can't be joined to instances on flat input. Twin must preserve burst semantics. → passthrough in v1. | §8.4 says "treat carefully" without a rule. | [INFERENCE] |
| M15 | **Capacity Reservations / ODCR, free tier, credits, refunds, EDP/private-rate discounts.** Each needs a bucket. EDP/private-rate shows up as Discount lines / net_* columns, not line-item types. | D-COVERAGE taxonomy. | [VERIFIED https://docs.aws.amazon.com/cur/latest/userguide/table-dictionary-cur2-line-item.html, 2026-12-09] |
| M16 | **Reproducibility.** Pin `rule_version` + `catalog_version` (Price List version timestamps exist) per run, so a rerun is byte-identical. | Debuggability, audit. | [VERIFIED https://docs.aws.amazon.com/awsaccountbilling/latest/aboutv2/using-the-aws-price-list-bulk-api-fetching-price-list-files-manually.html, 2026-12-09] |
| M17 | **Rejected-candidate audit trail.** Store "considered m7g, rejected: arch unknown, potential $X". It is the best credibility asset and the upsell to supply `arch_compatible`. | D-GATE explainability. | [OPINION] |

##### 2.8 Interface stub (the interface stub) defects

| # | Defect | Fix direction | Tag |
|---|---|---|---|
| S1 | `generate_candidates → list[Twin]`: `[]` means already-optimal **or** no rule **or** all gated out **or** unsupported service **or** anchor off. The cur-web digest's policy is that the reason is stamped by "the mapper that knows why". The generator knows, but the return type throws it away, and the caller would have to re-derive it, which is a parallel reason-stamping mechanism (forbidden). | Return a `CandidateResult{status, passthrough_reason(enum), twins, rejected[]}`. | [INFERENCE] |
| S2 | `Twin` has no `unit_price`, `quantity`, `total_cost`, `region`, `sku`, `rule_id`, `rule_version`, `catalog_version`, `addback_cost`. Bundle add-back has names but no $. | Split `Twin` (generator, price-free) from `PricedTwin` (pricing engine, carries all provenance). | [INFERENCE] |
| S3 | `arch_gate_ok` lets ARM→x86 through ungated, contradicting §3 (C7). ARM→x86 is a rebuild of equal effort. | Symmetric gate: any arch change requires assertion. | [INFERENCE] |
| S4 | `Arch` has no `UNKNOWN` (rows without an instance type) and no way to express Mac families (UNVERIFIED how CUR labels them). `arch_compatible: bool|None` carries no provenance (who, when, scope). | Add `UNKNOWN`; make the assertion an object. | [INFERENCE] |
| S5 | Confidence and effort defaults are hard-coded in enum comments (`AUTOMATIC  # gp2 -> gp3`, `MEDIUM # Graviton`), contradicting tension #1 (flat → safe) and COH (C4, C5). | Compute from (rule, data_richness); keep defaults only in the anchor/rule data. | [INFERENCE] |
| S6 | Filter order: step 3 "capability equivalence" runs before step 4 "bundle re-add", so `r5d → r6i + EBS` is rejected at step 3 for missing local disk before it can be re-added. | Either bundle-compose before the capability check, or declare local-NVMe = passthrough in v1. | [INFERENCE] |
| S7 | `perf_equivalence_basis: str`, `caveats: list[str]` are free text (C15). | Structured: `{rule_id, compared: {vcpu: (src, tgt), …}, unchecked: [...]}` (reuse `meets_or_exceeds`'s "unchecked" concept); caveat codes as an enum; render text at report time only. | [INFERENCE] |
| S8 | `resource` is untyped; no context param (catalog, region availability, assumption set, anchors), so implementations will reach for globals and determinism suffers. | `generate_candidates(resource, ctx)`. | [OPINION] |
| S9 | Provenance defaults `""` (C16). | Required fields; validation gate rejects empties. | [INFERENCE] |
| S10 | No notion of *one chosen* twin vs alternatives (M11). | Ranking output marks `chosen` per pipeline. | [INFERENCE] |

---

#### 3. Impact on the plan

| Item | Effect |
|---|---|
| **§2 Pipeline 3 / D-PRICING** | **Contradicted** (C1). Redefine P3 as: "current effective cost vs twin at OD, **plus** a separate, labelled scenario: twin under a *new* commitment of type X from the assumption set, minus stranded-commitment cost". Treat Compute SP and Convertible RI as the only "portable" discounts. Database SP eligibility depends on generation. |
| **§2 Pipeline 1** | **Refine** (C10): define P1 as "cheapest valid twin in the source region regardless of whether that region currently offers it, priced at ___". Otherwise drop P1 and keep P2. |
| **§4 gp2→gp3** | **Contradicted as stated**: not always cheaper when matched (2.6). Flat input → `safe` + range. CUR with volume IDs → `automatic` only for volumes with a computed saving > 0 after matching. Add gp3a as a candidate target. Effort `low` (COH), not `none`. |
| **§4 EC2 gen bumps** | **Refine**: effort Medium (COH). Newer gen being cheaper must be *checked per region in the catalog*, not assumed. Needs a twin preference policy (M6). |
| **§4 Graviton / §3.1** | **Confirmed as a gate**, but it ships empty until M4 is decided. Show gated potential separately. Graviton effort High/Very high (COH). |
| **D-IR / OPEN-IR** | **Refine**: add `grain`, `data_richness`, `usage_unit`, `period`, `account_id`, `currency`, `tenancy`, `commitment_scope`, `source_row_refs`. Rename `usage_hours`. Take arch from the type table, not `processorArchitecture`. |
| **D-GATE** | **Refine**: tri-state gates + rejected-candidate record (S1, M17). Resolve C6: needs-review twins are either removed or the doc admits a soft gate. |
| **D-BUNDLE** | **Refine**: include out-of-row coupled charges. Local NVMe = passthrough in v1. |
| **D-CONFIDENCE** | **Refine**: a function of data richness. |
| **D-EFFORT** | **Refine**: align with COH or state why not. |
| **D-IDEMPOTENT vs D-FRESHNESS** | **Contradiction → redefine** (C2) with a rule version. |
| **D-PRICING-TRUTH vs D-FRESHNESS** | **Contradiction → define precedence** (C3). |
| **D-COVERAGE** | **Refine**: statuses per pipeline (C11); add `not-a-resource`, `optimized_below_threshold`, `dimension_disabled`, `gated_potential` (display-only, excluded from totals). |
| **D-NOISE / D-ANCHORS** | **Refine** (C12, C13). |
| **D-ENGINE / §9** | **Contradiction** (C8): commit to the interface + contract test now, or drop the "unification never happens" rationale. |
| **§1 / §10 reuse claims** | **Overclaimed** (C9). Replace "This IS the twin-finder core" with the cur-web digest's "new small generator, borrow leaves". |
| **Part 3 #5 build order** | **Confirmed**, with two changes: (1) the vertical slice should run P1/P2 on OD only; P3 waits for the C1 redesign. (2) Before step 1, add a "flat-vs-CUR same-month" fixture (see Demo). |
| **OPEN-COMMITMENT-MODELING** | **Interacts with C1/M12**: the flag must be computed *after* the twin choice, on the twin's family. Otherwise you flag an RI for a box you're telling them to leave. |

---

#### 4. Brainstorm (ranked by credibility risk: highest first)

1. **Phantom savings from price drift**: bill-period prices vs today's catalog on a file with no date. Every row would be wrong in the same direction. [INFERENCE]
2. **Recommending a move off a family-locked RI/EC2-Instance SP** and showing the gross saving while the commitment keeps billing. Finance spots this immediately. [VERIFIED ri-modifying.html / SP FAQ] + [INFERENCE]
3. **"20% off EBS" headline on a bill dominated by 300–400 GiB gp2 volumes**, where matched gp3 is break-even or worse (2.6). [INFERENCE]
4. **Summing alternatives** (P1 + P3, gen bump + Graviton, twin + commitment flag) into one headline (M11). [INFERENCE]
5. **Intel→AMD "gen bump"** silently treated as safe (ISA, ISV licensing, per-vCPU semantics). [INFERENCE]
6. **Windows / SQL Server license-included rows**: twin priced as Linux, or license per vCPU changing with core layout. [INFERENCE]
7. **Effort labels lower than AWS's own COH** for the same action (C5). [VERIFIED coh-optimization-strategies]
8. **Instances owned by a managed service** (EKS/EMR/Karpenter/Beanstalk) recommended as if they were a free knob (M7). [INFERENCE]
9. **"Already optimal" on m7g/gp3** in a report read by someone who knows about m8g/m9g/gp3a (C2). [VERIFIED]
10. **Description-parse drift**: AWS changes a description string, rows fall to passthrough, and the optimized share drops month over month for no visible reason. [VERIFIED line-item docs warning] + [INFERENCE]
11. **Spot / Marketplace rows** given an OD-priced twin (M8, M9). [VERIFIED Price List exclusions]
12. **Currency**: an INR- or other-currency file compared against a USD catalog (M3). UNVERIFIED
13. **RDS gp2→gp3 around striping thresholds**: "effort none" on an operation AWS says can take hours with raised latency (when a threshold is crossed). [VERIFIED CHAP_Storage]
14. **Graviton RDS recommended without an engine-version check** (minimum minor versions required). [VERIFIED Concepts.DBInstanceClass.Support]
15. **Region-advisory column read as a recommendation** despite the label (UX risk). [OPINION]

---

#### 5. Five riskiest assumptions (each with a cheap test)

| # | Assumption | Why risky | Cheap test (≤1 day, no customer data) |
|---|---|---|---|
| R1 | **The flat CSV's `Cost ($)` has a knowable, consistent basis that can be compared to catalog OD twin prices** (D-PRICING holds on the most common input). | The basis (unblended/amortized/net) isn't in the file; SP coverage may be invisible; the description rate may not equal the catalog rate; no date column. | In a sandbox account with one small SP or RI, export the same month as the flat CE CSV *and* CUR 2.0. Join on (region, usage type). Check which CUR cost column `Cost ($)` equals, and whether the description rate == `pricing_public_on_demand_rate` == the Price List rate. |
| R2 | **A newer generation at the same vCPU/mem is cheaper and "performs the same"** (§4 easy tier). | Newer is not always cheaper per hour (UNVERIFIED for specific pairs, e.g. m6i→m7i). Cross-vendor and SMT differences. | Script over the Price List bulk files for ~10 regions: for every (family N, size) → (N+1, N+2, AMD, Graviton) pair, compute the % where the twin is cheaper in the same region and OS. Output a matrix; any pair <100% cheaper becomes a catalog-driven rule, not an assumption. |
| R3 | **Pipeline 3 can show a discounted twin "on the same basis"** as the current committed row. | Standard RIs and EC2 Instance SPs are family-locked; Database SP is Gen 7+ only; a twin either strands or gains coverage (C1, M12). | Paper exercise on 3 synthetic CUR rows (Compute SP-covered m5, EC2-Instance-SP-covered m5, standard-RI-covered m5). Have Harsh/Prashant compute P3 by hand per the current spec. If the three hand results disagree, the spec is under-defined. |
| R4 | **gp2→gp3 is safe and saving from aggregate GB-months** (`automatic`/`none` per interface stub / anchors example). | Matched gp3 is costlier for 334–375 GiB volumes and saves only ~6–9% on large ones (2.6). gp3a is now better for large/empty volumes. The throughput rate itself is in conflict ($0.06 vs $0.04). | Take a size histogram from any sandbox or public-sample CUR with resource IDs, run the matched-cost formula per volume, and compare with the naive 20%. Resolve the $0.04/$0.06 conflict against the regional pricing page (Track B). |
| R5 | **`arch_compatible` will be supplied, so Graviton produces recommendations.** | No input path exists (M4). Flat input has no resource to attach it to. Default unknown → $0. The "biggest savings" tier may ship empty. | Before building: mock the report with a "Graviton potential (gated, not counted)" column and show it to 2–3 prospective users. Ask "would you fill in this per-account/per-group sheet?" Count yeses. If <2/3, Graviton is v2, or it needs inference (Compute Optimizer export ingestion). |

Runner-up: R6, that description and usage-type parsing stays stable enough for deterministic rules. Test: diff the descriptions of the same usage types across 3 Price List versions.

---

#### 6. Smallest end-to-end demo that convinces finance and engineering

**Inputs (no customer data):** one sandbox/own AWS account, one calendar month, exported **twice**: the flat 6-column CE CSV and CUR 2.0 (resources on). About 30–60 rows, deliberately including: x86 EC2 on-demand (m5), one already-Graviton instance, one Compute-SP-covered row, gp2 volumes at ~100 GiB / ~350 GiB / ~2 TiB, one gp3 volume, snapshots, one RDS row, data transfer, support, tax, one credit.

**Shown:**
- One table per input shape. Every row has a status (`optimized` / `already-optimal` / `passthrough(reason enum)` / `not-a-resource`), and **Σ statuses = input total to the cent**.
- Scope of twins: **EBS gp2→gp3 and same-architecture, same-vendor EC2 gen bump only**, priced at OD vs OD from one pinned Price List version, region-local (P2 semantics).
- Savings on flat input shown as a **range** (matched vs unmatched provisioning). On CUR it is a point figure per volume, including the 350 GiB volume showing **no** saving.
- Per row: basis label (`od_basis`), `data_richness`, confidence, effort (COH-aligned), rule_id/version, catalog version, priced_as_of, official pricing URL.
- "Gated potential" column: m5→m7g with "arch unknown — not counted", excluded from totals.
- SP-covered row: savings shown on OD basis only, with the label "commitment present; discounted basis not computed in v1".

**Explicitly out of scope (printed on the report):** rightsizing, Pipeline 3 numbers, RDS/ElastiCache twins (passthrough with reason), local-NVMe and T-family (passthrough), Spot/Marketplace (passthrough), region advisory, gp3a.

**Acceptance checks:**
1. Σ(all buckets) == Σ input `Cost ($)` (flat) and == Σ the chosen CUR cost column (CUR), exactly.
2. Flat-run savings range **contains** the CUR-run point savings for the same month.
3. Zero $ in headline savings from gated, alternative, or below-threshold rows; no alternatives summed.
4. Three rows hand-checked by a finance person against the official pricing page match to the cent (D-PRICING-TRUTH).
5. Re-run on a synthetic "post-migration" bill (gp2 rows rewritten as gp3, m5 as the chosen twin) → those rows read `already-optimal`, zero new recs under the same rule version (D-IDEMPOTENT).
6. Two runs with the same catalog + rule version are byte-identical (determinism).
7. Every emitted number has non-empty provenance (validation gate fails the run otherwise).

---

#### 7. Open questions for Harsh/Prashant

1. **Q1** Which Cost Explorer cost metric do customers export into the flat CSV (unblended / amortized / net)? Does cur-web detect it, or assume?
2. What does cur-web's `apply_od_basis` actually produce on flat CSV rows today? What is the share of `public_od` vs `reconstructed_*` vs `amortized_fallback` on its test corpus (aggregate stats only)?
3. Does cur-web's currency detection ever see non-USD files? What does it do with them?
4. Does cur-web's description parser exist as a reusable unit, and how does it fail?
5. Is the flat CSV ever multi-month or multi-account in practice? Does any export variant carry a date or account column?
6. Where would `arch_compatible` come from commercially: a customer sheet, tags, Compute Optimizer export, or never in v1?
7. Pipeline 1: what exactly is "global cheapest ignoring availability" priced at?
8. Is the Review phase (LLM) in cur-web what catches bad family picks today? If so, what replaces it in v1: a golden corpus?
9. Which `-flex`, AMD, and N+2 twins are acceptable to your users' engineers (M6)?
10. Do you accept recalibrating effort to Cost Optimization Hub's scale?
11. Is `aws_ri_*`/`aws_sp_*` default discount config (0.38/0.52/0.30/0.70) sourced anywhere official, or customer-portfolio derived? (Currently UNVERIFIED.)
12. Should the anchor noise threshold be AND or OR of absolute/percent?

---

#### 8. Sources (all retrieved 2026-12-09)

- https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/ri-modifying.html — Standard RI modifiable attributes; family/generation cannot change (fetched today).
- https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/reserved-instances-types.html — Standard "can't be exchanged"; Convertible exchange across family/platform/tenancy (fetched today).
- https://aws.amazon.com/savingsplans/faq/ — SP types; EC2 Instance SP one family/region; Database SP Gen 7+ only.
- https://docs.aws.amazon.com/savingsplans/latest/userguide/sp-applying.html — application order.
- https://docs.aws.amazon.com/ebs/latest/userguide/general-purpose.html — gp2/gp3 limits; gp3a/io2a guidance.
- https://aws.amazon.com/ebs/pricing — example rates (throughput $0.06 conflict vs $0.04 on https://aws.amazon.com/ebs/general-purpose/).
- https://docs.aws.amazon.com/ebs/latest/userguide/ebs-billing-usage-reports.html — EBS usage types.
- https://aws.amazon.com/about-aws/whats-new/2026/06/ec2-m9g-m9gd-instances-graviton5-processors-available — Graviton5.
- https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/resize-limitations.html — same-arch requirement, driver constraints.
- https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/billing-info-fields.html — operation codes.
- https://docs.aws.amazon.com/cur/latest/userguide/table-dictionary-cur2.html, …/table-dictionary-cur2-line-item.html, …/table-dictionary-cur-dashboard.html, …/product-columns.html — CUR 2.0 config, line-item types, description warning, amortized definition, processorArchitecture values, Price List exclusions.
- https://docs.aws.amazon.com/awsaccountbilling/latest/aboutv2/price-changes.html — pricing page wins over price list file.
- https://docs.aws.amazon.com/awsaccountbilling/latest/aboutv2/using-the-aws-price-list-bulk-api-fetching-price-list-files-manually.html — versioned offer files.
- https://docs.aws.amazon.com/cost-management/latest/userguide/coh-optimization-strategies.html — COH effort scale.
- https://docs.aws.amazon.com/compute-optimizer/latest/ug/graviton-recommendations.html — Graviton preference / inferred workload.
- https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/CHAP_Storage.html — RDS gp3 thresholds/striping.
- https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/Concepts.DBInstanceClass.Support.html — RDS Graviton engine/version support.
- https://aws.amazon.com/elasticache/pricing/ — Valkey / Redis OSS in-place upgrade.

---

#### Digest — 5 most important findings

1. Pipeline 3 as written contradicts D-PRICING: family-locked Standard RIs and EC2 Instance SPs don't follow a gen bump or Graviton move. Redesign P3 with stranded-commitment cost as a negative line.
2. The flat 6-column CSV breaks per-resource assumptions: no date, account, unit, cost basis or volume sizes. Add `grain`/`data_richness`, make confidence depend on it, and show flat savings as ranges.
3. gp2→gp3 is not "always cheaper at equal perf". Matched gp3 is break-even or costlier around 334–375 GiB and saves ~6–9% on large volumes. gp3a, m8*/m9g make "already optimal" perishable (D-IDEMPOTENT vs D-FRESHNESS).
4. The interface stub loses passthrough reasons (`[]`), has no price fields, gates ARM→x86 asymmetrically, and uses free-text "proofs". Return a typed result with rejected candidates.
5. Graviton ships at $0 until an `arch_compatible` input path is decided. Determinism needs curated, versioned equivalence and twin-preference tables, and effort labels aligned with AWS's own Cost Optimization Hub.

#### Independent verification notes (2026-12-09)

**WRONG: the gp2->gp3 "can cost more" finding rests on the wrong rate. B-ebs-ec2-equivalence.md is right; use B.**
- Where in this file: Summary item 4; §2.6 (whole worked example and its sentence "the 20% headline holds only if..."); §3 impact row "§4 gp2->gp3: Contradicted as stated"; Brainstorm item 3; R4; the Demo ("350 GiB volume showing no saving"); Digest item 3.
- Why: the file computes with $0.06 per MiB/s-month and says the $0.04 vs $0.06 conflict is "unresolved". It is resolved: the AWS EMR guide states US East (N. Virginia) gp3 at $0.08/GiB-month, $0.04 per provisioned MiB/s-month over 125 MiB/s, gp2 $0.10. The $0.06 on the EBS pricing page is an example for an unnamed region (its Multi-AZ example, $0.080, is exactly 2 x $0.04). https://docs.aws.amazon.com/emr/latest/ManagementGuide/emr-plan-storage-compare-volume-types.html ; https://aws.amazon.com/ebs/pricing/
- Corrected numbers in us-east-1 for the same rows (matched to gp2 sustained IOPS and throughput): 100 GiB $8.12 vs $10.00 (18.8% saving); 350 GiB $33.00 vs $35.00 (5.7% saving, NOT -1.4%); 2,000 GiB $180.00 vs $200.00 (10.0%, not 8.75%); 5,334 GiB $496.72 vs $533.40 (6.9%, not 6.4%). Large volumes save about 7-10%, not "6-9%", and there is no loss band at >=334 GiB. The only loss case at $0.04 is matching the 250 MiB/s burst on 171-249 GiB volumes (at most $1.58 per month). The file's own break-even line "250 GiB @ $0.04" is correct, but that case applies only when burst is matched.
- Still valid: flat input -> `safe` with a range (lower bound about 5%, upper 20%); automatic only with per-volume size; the cost impact must be computed per region from the Price List (and per GiBps-month unit trap, see B); effort label disagrees with B (see below).

**Also WRONG:** C14 says Redis OSS -> Valkey is "documented as zero-downtime in-place" (cites the ElastiCache pricing page). The cross-engine upgrade page says minimal downtime (a few seconds of failover; 30-60 s DNS failover from pre-5.0.6), with constrained rollback. Trust C. https://docs.aws.amazon.com/AmazonElastiCache/latest/dg/VersionManagement.HowTo.cross-engine-upgrade.html

**Superseded by B (not wrong when written):** R2 "newer generation cheaper is UNVERIFIED (e.g. m6i->m7i)". Verified: m5 = m6i = $0.192, m7i $0.2016 (+5%), m8i $0.21168 (+10%) per hour in us-east-1 Linux. Same-size newer Intel and Graviton generations cost the same or more. m7a/m8a have no SMT (answers 2.4 item 1's "UNVERIFIED which AMD generations").

**Confirmed**
- Standard RI cannot be modified across family or generation ("T2 to M2 or T2 to T3"): https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/ri-modifying.html
- Database SP covers Gen 7+; EC2 Instance SP is one family in one region: https://aws.amazon.com/savingsplans/faq/
- COH effort scale (EBS Low; EC2 Medium/High; Graviton High/Very high): https://docs.aws.amazon.com/cost-management/latest/userguide/coh-optimization-strategies.html
- CUR `processorArchitecture` sample values are only 32-bit/64-bit (via lead notes; A re-confirmed product columns).
- Price List excludes Spot (via A and lead notes).

Cross-file decision conflicts (not factual errors): gp2->gp3 effort is `low` here and in D (COH), `none` in B (documented opinion). Gen-bump effort is Medium here, low for Nitro-to-Nitro in B.


---

### Independent verification report (2026-12-09)

Checked 65 claims: 52 confirmed, 8 wrong, 5 could not confirm. Sources are official AWS pages fetched via WebFetch (stored copies, stamps 2026-10 to 2026-12-09); no shell curl. 'Confirmed' for EC2 prices means read from AWS's own pricing JSON (publication 2026-12-08T22:57:38Z).

#### 1. gp2 -> gp3 recomputation (us-east-1)

Inputs: gp2 $0.10/GiB-mo; gp3 $0.08/GiB-mo, 3,000 IOPS and 125 MiB/s included, $0.005 per IOPS above 3,000, throughput above 125 MiB/s at $0.04 (confirmed us-east-1 rate, EMR guide) or $0.06 (pricing-page example, unnamed region). gp2 IOPS = min(3S, 16,000); gp3 matched IOPS = max(3,000, gp2 IOPS). Throughput matched: <=170 GiB 128 MiB/s; >=334 GiB 250 MiB/s; 170-334 GiB either gp2 baseline 0.75*S (column 'base') or the 250 MiB/s burst (column 'burst').

| GiB | gp2 $/mo | gp3 @ $0.04 (base) | saving | gp3 @ $0.04 (burst) | saving | gp3 @ $0.06 (base) | saving | gp3 @ $0.06 (burst) | saving |
|---|---|---|---|---|---|---|---|---|---|
| 100 | 10.00 | 8.12 | +18.8% | 8.12 | +18.8% | 8.18 | +18.2% | 8.18 | +18.2% |
| 170 | 17.00 | 13.72 | +19.3% | 13.72 | +19.3% | 13.78 | +18.9% | 13.78 | +18.9% |
| 250 | 25.00 | 22.50 | +10.0% | 25.00 | +0.0% | 23.75 | +5.0% | 27.50 | -10.0% |
| 334 | 33.40 | 31.72 | +5.0% | 31.72 | +5.0% | 34.22 | -2.5% | 34.22 | -2.5% |
| 500 | 50.00 | 45.00 | +10.0% | 45.00 | +10.0% | 47.50 | +5.0% | 47.50 | +5.0% |
| 1,000 | 100.00 | 85.00 | +15.0% | 85.00 | +15.0% | 87.50 | +12.5% | 87.50 | +12.5% |
| 2,000 | 200.00 | 180.00 | +10.0% | 180.00 | +10.0% | 182.50 | +8.8% | 182.50 | +8.8% |
| 5,334 | 533.40 | 496.72 | +6.9% | 496.72 | +6.9% | 499.22 | +6.4% | 499.22 | +6.4% |

Reading the table:
- At $0.04 (the us-east-1 rate), matched gp3 is never more expensive when matching sustained performance. Savings are 5.0% at 334 GiB, 10-15% at 500-2,000 GiB, 6.9% at 5,334 GiB, about 19% at <=170 GiB. The only loss case is matching the 250 MiB/s burst on 171-249 GiB volumes: at most $1.58 per month (0.0% at 250 GiB). B is right.
- At $0.06, gp3 costs more for about 301-374 GiB (sustained-baseline matching, max loss about $0.82) and for 171-374 GiB if the burst is matched (max about $4.08); large volumes save 6.4% (5,334 GiB) to 8.8% (2,000 GiB). E's numbers are exactly the $0.06 case (350 GiB $35.50, 2,000 GiB $182.50, 5,334 GiB $499.22). E is right only if $0.06 were the rate. It is not for us-east-1.
- Unmatched gp3 (3,000 IOPS / 125 MiB/s only) saves exactly 20% at every size, as both files say.
- Other regions: the pricing-page $0.06 may be a real rate somewhere (a third-party source gives gp3a throughput 1.2x us-east in Tokyo). Recompute per region from the Price List; the throughput SKU is published per GiBps-month, so divide by 1,024.

Resolution: B is correct for us-east-1 ($0.04 confirmed by the AWS EMR guide, which names US East (N. Virginia); the pricing page's $0.06 is an unnamed-region example and its Multi-AZ example $0.080 equals 2 x $0.04). E's 'can cost more at 334-375 GiB' and '6-9% on large volumes' follow from $0.06 and should be dropped for us-east-1; keep E's point that the flat-bill output should be a range and that burst-reliant 170-250 GiB volumes can lose a little.

#### 2. Everything checked

| # | File | Claim | Verdict | Correct value / URL |
|---|---|---|---|---|
| 1 | B | gp3 throughput us-east-1 = $0.04/MiB/s-mo over 125 | confirmed | EMR guide (explicit N. Virginia): https://docs.aws.amazon.com/emr/latest/ManagementGuide/emr-plan-storage-compare-volume-types.html |
| 2 | B,E | $0.06 on EBS pricing page is an unnamed-region example; Multi-AZ gp3 example $0.080 = 2 x $0.04 | confirmed | https://aws.amazon.com/ebs/pricing/ |
| 3 | B | gp3 limits: 3,000 IOPS/125 MiB/s baseline, 80,000 IOPS, 2,000 MiB/s, 1 GiB-64 TiB, 500 IOPS/GiB, 0.25 MiB/s per IOPS | confirmed | https://docs.aws.amazon.com/ebs/latest/userguide/general-purpose.html |
| 4 | B,E | gp2 limits: 3 IOPS/GiB min 100 max 16,000 (5,334 GiB); burst to 3,000 <1 TiB; 128 MiB/s <=170; burst 250 for 170-334; 250 at >=334; 1 GiB-16 TiB | confirmed | same |
| 5 | B | gp3a/io2a 'GA 2026-11-30' | confirmed (page dated 2026-11-30, says 'available in the majority of regions'; no 'generally available' wording) | https://aws.amazon.com/about-aws/whats-new/2026/11/ebs-adaptive-volumes |
| 6 | B,D | gp3a/io2a billed on stored data; same per-GB as gp3/io2, up to 28% lower >500 GB; gp3a no baseline, min 1,000 IOPS/125 MiB/s | confirmed | What's New above; general-purpose.html |
| 7 | B,D,E | EBS modification limit 4 per rolling 24 h (posted 2026-01-15) | confirmed | https://aws.amazon.com/about-aws/whats-new/2026/01/amazon-ebs-up-to-four-volume-modifications |
| 8 | B | m5.xlarge and m6i.xlarge $0.192/h us-east-1 Linux | confirmed | official pricing JSON (pub. 2026-12-08T22:57:38Z): https://b0.p.awsstatic.com/pricing/2.0/meteredUnitMaps/ec2/USD/current/ec2-ondemand-without-sec-sel/US%20East%20(N.%20Virginia)/Linux/index.json |
| 9 | B | m7i.xlarge $0.2016 | confirmed | same JSON |
| 10 | B | m8i.xlarge $0.21168 | confirmed | same JSON |
| 11 | B | m6g.xlarge $0.154 | confirmed | same JSON |
| 12 | B | m9g.xlarge $0.19568 | confirmed | same JSON |
| 13 | B | m6a.xlarge $0.1728 | confirmed | same JSON |
| 14 | B | m7g $0.1632, m8g $0.17952 | confirmed | same JSON |
| 15 | B | m7a $0.23184, m8a $0.24344 | confirmed | same JSON |
| 16 | B | m7i-flex $0.19152, m8i-flex $0.2011 (=0.95 x non-flex) | confirmed | same JSON |
| 17 | B | Derived % (m6a -10%, m6g -19.8%, m7g -15%, m8g -6.5%, m9g +1.9%, m7a +34% over m6a, +20-27% over m5) and 730 h add-back table | confirmed (recomputed) | arithmetic on JSON prices |
| 18 | B | Windows (all versions) unsupported on Graviton | confirmed | https://aws.github.io/graviton/os.html |
| 19 | B | AL2 EOL 2026-06-30; Graviton5 no AL2 kernel 4.14 | confirmed | same |
| 20 | B | -flex has half EBS/network baseline (m7i-flex 625 Mbps, 3,600 IOPS, 0.781 Gbps; m8i-flex 630, 3,600, 0.937) | confirmed | https://docs.aws.amazon.com/ec2/latest/instancetypes/gp.html |
| 21 | B | m7a/m8a no SMT (1 vCPU = 1 core); m5, m6g, m7i, m8i threads | confirmed | gp.html; https://aws.amazon.com/blogs/aws/new-general-purpose-amazon-ec2-m8a-instances-are-now-available |
| 22 | B | -flex priced 5% lower, full CPU 95% of time, max 16xlarge | confirmed | https://aws.amazon.com/blogs/aws/new-general-purpose-amazon-ec2-m8i-and-m8i-flex-instances-are-now-available |
| 23 | B | Unlimited-mode credit prices T2/T3 $0.05 (Win $0.096), T4g $0.04, T8i $0.06 (Win $0.115), T9g $0.05 | confirmed | https://aws.amazon.com/ec2/pricing/on-demand/ |
| 24 | B | Launch dates M8a 2025-10-08, M9g 2026-06-10, C9g 2026-06-30, R9g 2026-08-31, T8i 2026-09-17, T9g 2026-11-20 and claims M8a 19%, T8i 30%, T9g 45%, G5 25% | confirmed | the What's New / blog pages in B section 10 |
| 25 | B | m5 and m6g EBS/network rows, m6a '2x2', m9g network 2.1/15, M8i '15% better price-performance' | could not confirm | fetched slices of gp.html/M8i blog did not include them |
| 26 | B | Price List publishes gp3 throughput per GiBps-mo (40.96) | could not confirm | source is an AWS Support answer on re:Post, not fetched; not an AWS docs page |
| 27 | B | 'AMD 6th gen about 10-15% cheaper' | wrong (minor) | data shows 10% only (m6a -10%, r6a -10%, t3a -9.6%); use 'about 10%' |
| 28 | C | MySQL ES dates 5.7 / 8.0 (2026-08-01) / 8.4 | confirmed | https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/MySQL.Concepts.VersionMgmt.html |
| 29 | C,D | PostgreSQL 11/12/13 (2026-03-01)/14 ES dates | confirmed | https://docs.aws.amazon.com/AmazonRDS/latest/PostgreSQLReleaseNotes/postgresql-release-calendar.html |
| 30 | C | Aurora MySQL v2 yr3 2026-12-01, end 2029-06-30; v3 yr1 2028-05-01 | confirmed | https://docs.aws.amazon.com/AmazonRDS/latest/AuroraMySQLReleaseNotes/AuroraMySQL.release-calendars.html |
| 31 | C | ElastiCache Redis OSS v4/v5 ES 2026-02-01, yr3 2028-02-01, end 2029-01-31; v6 2027-02-01 | confirmed | https://docs.aws.amazon.com/AmazonElastiCache/latest/dg/extended-support-versions.html |
| 32 | C,D | Redis OSS ES premium 80% yr1-2 / 160% yr3; m5.large Ohio $0.156 -> $0.2808 | confirmed | https://aws.amazon.com/elasticache/pricing/ |
| 33 | C,D | RDS ES $0.100/vCPU-hr yr1-2, $0.200 yr3; RIs do not discount ES; T-class credits $0.075 | confirmed | https://aws.amazon.com/rds/mysql/pricing/ |
| 34 | C | Aurora I/O-Optimized instance x1.30 and storage x2.25 (us-east-1); I/O $0.20/M vs $0 | confirmed | https://aws.amazon.com/rds/aurora/pricing/ |
| 35 | C | Break-even IO > 0.30*I + 1.25*S | confirmed (algebra) | recomputed from the multipliers |
| 36 | C | I/O-Optimized +30% normalized units; RIs apply to both; switch once per 30 days | confirmed | https://aws.amazon.com/blogs/aws-cloud-financial-management/aurora-i-o-optimized-recommendations |
| 37 | C,D | Valkey 20% (node-based) / 33% (serverless) | confirmed | https://aws.amazon.com/elasticache/pricing/ |
| 38 | C,D,E | Database SP: Gen 7+, Valkey only, 1-year, no upfront, no stacking with RIs on same workload, 35% max, launched 2025-12-02, licence not discounted (SQL Server) | confirmed | https://aws.amazon.com/savingsplans/faq/ ; https://aws.amazon.com/blogs/aws/introducing-database-savings-plans-for-aws-databases ; https://aws.amazon.com/savingsplans/database-pricing/ |
| 39 | C,E | SP application order RI -> EC2 Instance SP -> Compute SP; commitment not carried over | confirmed | https://docs.aws.amazon.com/savingsplans/latest/userguide/sp-applying.html |
| 40 | D | Public IPv4 $0.005 per hour (in-use and idle) | confirmed (value) | https://aws.amazon.com/vpc/pricing/ |
| 41 | D | 'US East (Ohio) example' qualifier on the IPv4 price | wrong | page names no region; price applies in all commercial/GovCloud/China regions and Local Zones. NAT $0.045 is the Ohio example |
| 42 | D | Lambda arm64 20% lower ($0.0000133334 vs $0.0000166667 per GB-s) | confirmed | https://aws.amazon.com/lambda/pricing/ |
| 43 | D | Fargate ARM 20% lower (0.0000089944 vs 0.000011244 vCPU-s) | confirmed | https://aws.amazon.com/fargate/pricing/ |
| 44 | D | Spot (NetApp) sold to Flexera, completed 2025-03-03 | confirmed | https://www.flexera.com/about-us/press-center/flexera-completes-acquisition-of-netapps-spot-finops-portfolio |
| 45 | A | Bills-page 'Download all to CSV' removed 2025-11-01 | confirmed | https://docs.aws.amazon.com/awsaccountbilling/latest/aboutv2/getting-viewing-bill.html |
| 46 | A | identity_line_item_id unique only within partition, not consistent across reports | confirmed | https://docs.aws.amazon.com/cur/latest/userguide/table-dictionary-cur2-identity.html |
| 47 | A | Region billing codes (USE1, EU, EUC1, APS3, APS1) | confirmed | https://docs.aws.amazon.com/global-infrastructure/latest/regions/aws-region-billing-codes.html |
| 48 | A,E | CUR 2.0: 14 column groups, fixed schema, 14 cost_analytics_ columns for standardized cost/rate | confirmed | https://docs.aws.amazon.com/cur/latest/userguide/table-dictionary-cur2.html |
| 49 | A | Standardized-cost columns launched 2026-11-20 | could not confirm | third-party only; no AWS page found |
| 50 | C | db.m7i/r7i Oracle 'BYOL only for 4xl+' and 'LI can take m7i below 4xl' | wrong | BYOL-only at every size (4xlarge and smaller: 'BYOL only, all editions'). https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/Concepts.DBInstanceClass.Support.html |
| 51 | C | db.m8i/r8i not MariaDB/MySQL/PG; m8a/r8a SQL Server <=16xl; db.r9g MySQL 8.4.5+ only; m8i Oracle <=4xl Yes, >=8xl BYOL+EE | confirmed | same URL |
| 52 | C | SQL Server: SMT off by default on Intel 2xl+, AMD 50% cores off by default, 4-vCPU minimum | confirmed | https://aws.amazon.com/rds/sqlserver/pricing/ |
| 53 | C | SQL Server licence 'doesn't count toward AWS discounts' and 'up to 55%' on the pricing page | could not confirm | pricing page is silent on discounts and shows 'up to 39%'; 55% is on 2025-12-02 What's New (M7i/R7i). Licence not discounted is confirmed for Database SP only |
| 54 | C | Oracle LI = SE2 only; BYOL SE2+EE; RI size flex BYOL only | confirmed | https://aws.amazon.com/rds/oracle/pricing/ |
| 55 | C | RI Marketplace: EC2 Standard only, 1 month left, 30 days active, 12% fee, India excluded | confirmed | https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/ri-market-general.html |
| 56 | C,E | Standard RI cannot change family/generation | confirmed | https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/ri-modifying.html |
| 57 | C | RDS RI: no size flex for SQL Server/Oracle LI; No Upfront 1-year only; cluster normalization large=12; cannot cancel | confirmed | https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/USER_WorkingWithReservedDBInstances.html |
| 58 | C | Redis OSS -> Valkey: minimal downtime (few-second failover), rollback only 7.2 -> 7.1 | confirmed | https://docs.aws.amazon.com/AmazonElastiCache/latest/dg/VersionManagement.HowTo.cross-engine-upgrade.html |
| 59 | D | Redis OSS -> Valkey 'zero-downtime in-place' (safety H) | wrong | minimal downtime, few-second failover, constrained rollback (same URL). Trust C |
| 60 | E | Redis OSS -> Valkey 'documented as zero-downtime in-place' (C14) | wrong | same as above. Trust C |
| 61 | D | Database SP 'up to 35%' without qualification | wrong (imprecise) | 35% serverless; 20% provisioned; DynamoDB/Keyspaces 18%/12% |
| 62 | D | 'gp2->gp3 saves roughly 8-19% for large volumes' | wrong (not reproducible) | at us-east-1 rates: 5.0% (334 GiB), 10% (500, 2,000), 15% (1,000), 6.9% (5,334). Infracost quote is an unlinked attribution |
| 63 | E | gp2->gp3 matched is more expensive for 334-375 GiB; saves ~6-9% on large; 350 GiB shows no saving (computed at $0.06) | wrong | us-east-1 rate is $0.04: 350 GiB saves 5.7%, 2,000 GiB 10.0%, 5,334 GiB 6.9%. See recomputation. Trust B |
| 64 | B,D,E | COH effort: EBS upgrade Low, EC2 upgrade Medium/High, Graviton EC2 High/Very high, RDS Graviton Medium, RDS storage Low | confirmed | https://docs.aws.amazon.com/cost-management/latest/userguide/coh-optimization-strategies.html |
| 65 | D | COH 'Upgrade RDS instance = Medium' | could not confirm | row not seen in fetched COH table |

#### 3. Cross-file consistency

- gp2->gp3 saving: B (band ~5-20%, never worse at equal sustained performance) vs E (can lose at 334-375 GiB, 6-9% on large) vs D (8-19% on large). B is right; E and D rest on $0.06 or an unlinked vendor figure.
- gp2->gp3 confidence: A, B, D and E agree (flat and no-resource-ID CUR = safe; CUR with resource IDs = automatic). No conflict.
- gp2->gp3 effort: B `none` (stated opinion), E and D `low` (COH). Policy decision, not a fact error. B itself notes COH says Low.
- Gen-bump effort: B low for Nitro-to-Nitro and medium for Xen or Nitro v<=4 to v5+; E Medium (COH); C low for RDS gen bumps but notes COH Medium for RDS Graviton. Decide once.
- Generation lists: B (EC2 m8i/m8a/m9g, c9g, r9g, t8i, t9g) and C (db.m8i/r8i SQL Server and Oracle only; db.m8a/r8a MariaDB/MySQL/PG; db.m9g/r9g) agree with the AWS pages. E's 'm8g and m9g exist' is right.
- Commitment rules: A, C, D and E agree (order RI -> EC2 Instance SP -> Compute SP; EC2 Instance SP and Standard RI are family-locked; Database SP Gen 7+, Valkey only, 1-year no upfront; Compute SP follows). D omits that Database SP is 20% for provisioned.
- Redis OSS -> Valkey: C (minimal downtime, needs-review) is right; D and E say zero-downtime.
- `od_basis` enum name: A and E both flag `reconstructed` vs `reconstructed_resolved`; unresolved in the design, not an AWS fact.
- Arch gate: C says arch_compatible is not a gate for managed RDS (version gate instead); A, B, D and E apply the arch gate to EC2 only. Compatible, but the design doc should say so.


---



---

## Part 3. Follow-up research

### F1: Verification of CUR tokens and tools (follow-up to the Part 2 research)

Date: 2026-12-09. Scope: Q1, Q2, Q6, Q7, Q8 from the follow-up question list. Items already confirmed in Part 2 are not repeated unless they are re-confirmed or refined here.

Tags: `[VERIFIED url, 2026-12-09]` means an official AWS source fetched today (WebFetch sometimes served a stored copy; the copy's date is noted where it matters). `[INFERENCE]` is reasoning from verified facts. `UNVERIFIED` means no official source was found; any third-party lead is labelled **third-party lead** and is not a citation.

Source-strength note: several answers rest on **AWS sample code** in the AWS-owned GitHub org `aws-solutions-library-samples` (Cloud Intelligence Dashboards, CID). That counts as official under the project's source rules. However, it is AWS's dashboard team's working code, not a documented schema contract. Where an answer rests only on CID code, the URL is the raw GitHub file.

CID files used:
- `CID-proxy` = https://raw.githubusercontent.com/aws-solutions-library-samples/cloud-intelligence-dashboards-framework/main/cid/helpers/cur_proxy.py (the hand-written `cur1to2_mapping` that maps legacy CUR columns to CUR 2.0 expressions)
- `CID-KPI` = https://raw.githubusercontent.com/aws-solutions-library-samples/cloud-intelligence-dashboards-framework/main/cid/builtin/core/data/queries/kpi/kpi_instance_all_view.sql
- `CID-summary` = https://raw.githubusercontent.com/aws-solutions-library-samples/cloud-intelligence-dashboards-framework/main/cid/builtin/core/data/queries/cid/summary_view.sql

---

#### Q1. CUR 2.0 `product` map key spellings, and which product fields are top-level columns

**Summary.** The AWS dictionary page still documents only 4 Bedrock example keys. AWS's own CID code maps each legacy Athena column `product_<x>` to `product['<x>']`, so a map key is the legacy snake_case Athena name with the `product_` prefix removed (for example, `product_product_name` becomes `product['product_name']`). An AWS CFM blog confirms the same pattern for `product_name`. The documented access forms are `product.<key>` (dot operator, in Data Exports SQL) and `product['<key>']` (Athena).

| Item | Answer | Tag | URL |
|---|---|---|---|
| Top-level product columns (CUR 2.0) | `product_comment`, `product_fee_code`, `product_fee_description`, `product_from_location`, `product_from_location_type`, `product_from_region_code`, `product_instanceSKU`, `product_instance_family`, `product_instance_type`, `product_location`, `product_location_type`, `product_operation`, `product_pricing_unit`, `product_product_family`, `product_region_code`, `product_servicecode`, `product_sku`, `product_to_location`, `product_to_location_type` (the page has a stray space, "product_to _location_type"), `product_to_region_code`, `product_usagetype`. Everything else is in the `product` map (`map<string,string>`). This matches the earlier F3 finding. | [VERIFIED https://docs.aws.amazon.com/cur/latest/userguide/table-dictionary-cur2-product.html, 2026-12-09] | same |
| Officially documented map keys | Bedrock only: `provider`, `model`, `inference_type`, `feature`; examples `product.provider`, `product.inference_type`. There is no naming rule. | [VERIFIED same page, 2026-12-09] | same |
| Access syntax | Data Exports SQL: `SELECT product.from_location AS product_from_location ...`. The default output column name is the bare key. CUR 2.0 columns are snake_case, and "certain `product` … columns" need the dot operator. | [VERIFIED https://docs.aws.amazon.com/cur/latest/userguide/dataexports-data-query.html ; https://docs.aws.amazon.com/cur/latest/userguide/data-exports-migrate-one.html, 2026-12-09] | |
| Naming pattern (legacy to key) | Legacy `product_product_name` becomes `product['product_name']` (Athena bracket form). | [VERIFIED https://aws.amazon.com/blogs/aws-cloud-financial-management/how-and-why-you-should-move-to-cost-and-usage-report-cur-2-0, 2026-12-09] | |
| `vcpu` | `product['vcpu']` | [VERIFIED CID-proxy, 2026-12-09] | CID-proxy |
| `memory` | `product['memory']` | [VERIFIED CID-proxy, 2026-12-09] | CID-proxy |
| `storage` | `product['storage']` | [VERIFIED CID-proxy, 2026-12-09] | CID-proxy |
| operating system | `product['operating_system']` (also used in CID-KPI and CID-summary) | [VERIFIED CID-proxy; CID-KPI, 2026-12-09] | CID-proxy |
| license model | `product['license_model']` (used in CID-KPI) | [VERIFIED CID-proxy; CID-KPI, 2026-12-09] | CID-proxy |
| database engine | `product['database_engine']`. CID-KPI compares it to the literal values `Aurora MySQL`, `Aurora PostgreSQL`, `MariaDB`, `PostgreSQL`, `MySQL`, `Oracle`, `SQL Server`. | [VERIFIED CID-proxy; CID-KPI, 2026-12-09] | CID-KPI |
| cache engine | `product['cache_engine']` (used in CID-KPI) | [VERIFIED CID-proxy; CID-KPI, 2026-12-09] | CID-proxy |
| deployment option | `product['deployment_option']`. CID-KPI selects it but never compares a literal, so the values are not confirmed here. The legacy dictionary gives Single-AZ/Multi-AZ (earlier finding). | [VERIFIED CID-proxy, 2026-12-09] | CID-proxy |
| instance type family | `product['instance_type_family']` (used in CID-summary). Note that `product_instance_family` is a separate **top-level** column. | [VERIFIED CID-proxy; CID-summary, 2026-12-09] | CID-proxy |
| tenancy | `product['tenancy']` | [VERIFIED CID-proxy; CID-KPI, 2026-12-09] | CID-proxy |
| physical processor | `product['physical_processor']` (CID-KPI uses `LIKE '%Graviton%'` / `'%AMD%'`) | [VERIFIED CID-proxy; CID-KPI, 2026-12-09] | CID-KPI |
| region | `product['region']` (the map key). Distinct from the top-level `product_region_code`. | [VERIFIED CID-proxy; CID-summary, 2026-12-09] | CID-proxy |
| processor architecture | `product['processor_architecture']` | [VERIFIED CID-proxy, 2026-12-09] | CID-proxy |
| Other useful keys in CID-proxy | `current_generation`, `pre_installed_sw`, `normalization_size_factor`, `size_flex`, `volume_api_name`, `volume_type`, `max_iopsvolume`, `max_throughputvolume`, `engine_code`, `edition`, `network_performance`, `processor_features`, `memory_gib`, `storage_class`, `capacitystatus`, `marketoption`, **`engine_major_version`**, **`extended_support_pricing_year`** | [VERIFIED CID-proxy, 2026-12-09] | CID-proxy |
| database edition | No `database_edition` key in CID-proxy. CID maps only `product_edition` to `product['edition']`. The legacy column `product/databaseEdition` exists (earlier finding), so the CUR 2.0 key is most likely `database_edition`. | [INFERENCE]; key UNVERIFIED | |

Impact: the IR mapping table in Track A (Track A section 3) can replace "`product.database_engine`? (UNVERIFIED)" with `product['database_engine']`, sourced from AWS sample code. The keys `engine_major_version` and `extended_support_pricing_year` in CID-proxy suggest that Extended Support rows carry the engine major version as a product attribute. That would partly close the "engine version is not in CUR" gap for ES rows. `[INFERENCE]`: confirm against a real CUR 2.0 file before relying on it.

---

#### Q2. Usage-type and operation tokens

**Summary.** Only the public IPv4 tokens are in AWS documentation. Aurora storage/I-O tokens appear in an AWS-employee post on AWS Builder Center, and the Lambda ARM and ES tokens appear only as LIKE patterns in AWS sample SQL or blogs. Every other token (RDS Multi-AZ, Multi-AZ cluster, ElastiCache NodeUsage, CPUCredits, gp3a/io2a) is third-party only, or was not found at all.

| Item | Token | Tag | URL / lead |
|---|---|---|---|
| Public IPv4, in use | `region-PublicIPv4:InUseAddress` (Hours, per-second granularity) | [VERIFIED https://docs.aws.amazon.com/vpc/latest/userguide/vpc-billing-usage-reports.html, 2026-12-09] | same |
| Public IPv4, idle | `region-PublicIPv4:IdleAddress` (Hours, per-second). The same page also lists `region-PublicIPv4:ContiguousBlock` and `region-IPAddressManager-IP-Hours`. | [VERIFIED same, 2026-12-09] | same. The in-use vs idle split question from Track D is **closed**. |
| RDS Extended Support | Official sources give only a substring: filter usage type on `ExtendedSupport`, which is a separate SKU/line item. The full token is not official. | [VERIFIED https://aws.amazon.com/blogs/aws-cloud-financial-management/estimating-the-charges-for-amazon-rds-extended-support, 2026-12-09] (substring only) | Full token UNVERIFIED. **Third-party lead:** `[REGION-]ExtendedSupport:Yr1-Yr2:MySQL5.7`, also `ExtendedSupport:Yr1-Yr2` (cur.vantage.sh). A re:Post article (authorship not stated) uses `line_item_usage_type LIKE '%ExtendedSupport%'` with product `AmazonRDS`. |
| RDS ES product attributes | `product['engine_major_version']` and `product['extended_support_pricing_year']` exist as mapped keys | [VERIFIED CID-proxy, 2026-12-09] (mapping exists; values not seen) | CID-proxy |
| ElastiCache Extended Support | No usage type, line item name or filter on the official ES charges page | UNVERIFIED (not found officially) | https://docs.aws.amazon.com/AmazonElastiCache/latest/dg/extended-support-charges.html has none. No third-party token found either. [INFERENCE] Match `ExtendedSupport` under `AmazonElastiCache` and log unknowns. |
| RDS Multi-AZ (instance) | not found officially | UNVERIFIED | **Third-party lead:** `[REGION-]Multi-AZUsage:db.<class>` (cur.vantage.sh). Note the leads show **abbreviated sizes** (`db.r5.xl`, `db.m6g.8xl`, `db.r5.12xl`) as well as full ones (`db.r4.2xlarge`). The regex must accept `xl`/`Nxl` and must not reuse `product_instance_type` spellings. |
| RDS Multi-AZ DB cluster | not found officially | UNVERIFIED | **Third-party lead:** `[REGION-]Multi-AZClusterUsage:db.<class>`, e.g. `Multi-AZClusterUsage:db.m6gd.large`, `db.m6id.xl`, `db.r6idn.2xl` (cur.vantage.sh) |
| RDS / Aurora single-AZ instance | `InstanceUsage:db.*` was already official (sample `SAE1-InstanceUsage:db.t2.medium`). Aurora instance hours also match `%-InstanceUsage:%`, and Serverless v2 matches `%-Aurora:ServerlessV2Usage`. | [VERIFIED https://docs.aws.amazon.com/cur/latest/userguide/product-columns.html (earlier)]; Aurora patterns from the Builder Center post below | |
| Aurora storage (Standard) | `region-Aurora:StorageUsage` (SQL pattern `%-Aurora:StorageUsage`) | [VERIFIED https://builder.aws.com/content/2xTeU6O1MGlKSrA48Gexj7hjJZ1/aurora-i-o-optimized-cut-costs-for-i-o-intensive-workloads, 2026-12-09]. Weaker source: AWS Builder Center post by an author labelled "AWS Employee", not AWS documentation. | same |
| Aurora I/O (Standard) | `region-Aurora:StorageIOUsage` (pattern `%-Aurora:StorageIOUsage`) | [VERIFIED same Builder Center post, 2026-12-09] (same caveat) | same. Third-party cur.vantage.sh agrees and says it is I/O for Aurora Standard. |
| Aurora I/O-Optimized storage / instance | not found officially. AWS docs and blogs say I/O-Optimized has no I/O charge but give no token. | UNVERIFIED | **Third-party lead:** `[REGION-]Aurora:IO-OptimizedStorageUsage` (cur.vantage.sh, e.g. `EU-`, `CAN1-`). No lead found for the I/O-Optimized **instance** usage type. [INFERENCE] Detect it from the price, or from the storage token, at cluster level. |
| ElastiCache node hours | not found officially. AWS sample SQL (CID-KPI) identifies ElastiCache by `line_item_product_code = 'AmazonElastiCache'` plus `product_instance_type`, not by usage type. | UNVERIFIED | **Third-party lead:** `[REGION-]NodeUsage:cache.<type>`, e.g. `NodeUsage:cache.m5.xlarge`, `EUS1-NodeUsage:cache.r5.large` (cur.vantage.sh). Recommendation: key on `product_instance_type` (verified top-level) and the product code instead of parsing the usage type. |
| EC2 T-family CPU credits | not on the EC2 billing-codes page (which lists BoxUsage, HostBoxUsage, SpotUsage, HostUsage, ReservedHostUsage, DedicatedUsage, EBSOptimized, Reservation, UnusedBox, DedicatedRes, UnusedDed) or on the unlimited-mode examples page | UNVERIFIED | https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/ec2-billing-usage-reports.html (absence). **Third-party lead:** `[REGION-]CPUCredits:t3` (e.g. `USW1-`, `EU-`) (cur.vantage.sh) |
| RDS T-class CPU credits | not found officially | UNVERIFIED | **Third-party lead:** `[REGION-]CPUCredits:db.t3`, `CPUCredits:db.t4g` (cur.vantage.sh). The same token also appears under DocumentDB, so always pair it with the product code. |
| gp3a / io2a volumes | **Not found anywhere.** The EBS billing-codes page (stored copy 2026-12-08) still lists only gp2/gp3/io2/piops/st1/sc1/magnetic codes. The adaptive-volumes product page and a third-party gp3a hands-on post give no tokens. | UNVERIFIED (no official source, no third-party lead) | https://docs.aws.amazon.com/ebs/latest/userguide/ebs-billing-usage-reports.html ; https://aws.amazon.com/ebs/adaptive-volumes/. [INFERENCE] The pattern would likely be `EBS:VolumeUsage.gp3a` / `EBS:VolumeP-IOPS.gp3a`, but **do not hard-code**. Keep D-FRESHNESS passthrough. |
| Lambda arm64 duration | AWS sample SQL classifies Lambda rows as Graviton when `line_item_usage_type LIKE '%ARM%'`, alongside the patterns `%Lambda-GB-Second%`, `%Lambda-Provisioned-GB-Second%` and `%Lambda-Provisioned-Concurrency%`. The exact full token is not documented. | [VERIFIED CID-KPI, 2026-12-09] (pattern level) | CID-KPI. **Third-party lead** for exact tokens: `[REGION-]Lambda-GB-Second-ARM`, `Lambda-Provisioned-GB-Second-ARM`, `Lambda-Storage-GB-Second-ARM` (cur.vantage.sh) |
| RDS operation engine codes (`CreateDBInstance:00NN`) | not re-searched beyond the earlier result | UNVERIFIED (unchanged) | Prefer `product['database_engine']` (Q1), which is now sourced. |

---

#### Q6. Source of the 6-column CSV `Service, Region, Custom Usage Type, Description, Usage Quantity, Cost ($)`

**Summary.** No official AWS tool documented today exports exactly these columns. The phrase "Custom Usage Type" does not appear in any AWS page found. The cost basis is therefore unknown. The likeliest origin is a third-party or reseller tool, or a hand-built export, that reformats data like the Bills page "Charges by service" view (`[INFERENCE]`).

| Candidate | Actual columns / shape | Matches? | Cost basis / SP-RI visibility | Tag | URL |
|---|---|---|---|---|---|
| Billing console Bills page CSV ("Download all to CSV") | Removed on 2025-11-01. Previously configured eCSV keeps going to S3; new reports go through Data Exports. The page lists no column set. | No (removed) | The Bills page Savings tab says Savings Plans, credits and other discounts are "also reflected" in Charges by service / by account / Invoices. In other words, the Bills view is net of those savings. | [VERIFIED https://docs.aws.amazon.com/awsaccountbilling/latest/aboutv2/getting-viewing-bill.html, 2026-12-09] | same |
| Monthly report (legacy eCSV) | One line per product + usage type + operation, management account only. Columns are not listed on the page. | No (no "Custom Usage Type"; has operation) | not stated | [VERIFIED https://docs.aws.amazon.com/cur/latest/userguide/monthly-report.html, 2026-12-09] | same |
| Cost Explorer CSV download | Chart dataset: **columns are costs, rows are time** (transposed relative to the console table) | No | The metric is whatever was selected in the UI (unblended/amortized/net); not stated in the CSV | [VERIFIED https://docs.aws.amazon.com/cost-management/latest/userguide/ce-download-csv.html, 2026-12-09] | same |
| AWS Pricing Calculator (public) export | CSV or PDF; the docs list no columns | Not determinable; it is an estimate, not a bill, so the row values would be configured usage | n/a | [VERIFIED https://docs.aws.amazon.com/pricing-calculator/latest/userguide/export-estimate.html, 2026-12-09] | same |
| Pricing Calculator in console (workload / bill estimates) | Workload estimates export to CSV/JSON; no columns listed. The bill-estimate line-item API fields are `serviceCode, usageType, operation, location, availabilityZone, historicalUsageQuantity, estimatedUsageQuantity, historicalCost, estimatedCost, lineItemType, savingsPlanArns, payerAccountId, usageAccountId, id, lineItemId` | Closest structural match (service/usage type/location/quantity/cost) but no "Description" and different names | Rate type: before discounts (public OD), after discounts, or after discounts and commitments. Bill estimates include commitments; workload estimates cannot model commitments. | [VERIFIED https://docs.aws.amazon.com/cost-management/latest/userguide/pc-export-estimates.html ; https://docs.aws.amazon.com/cost-management/latest/userguide/pc-concepts.html ; https://docs.aws.amazon.com/aws-cost-management/latest/APIReference/API_AWSBCMPricingCalculator_BillEstimateLineItemSummary.html, 2026-12-09] | |
| AWS Usage Report | XML/CSV per service by usage type, operation and time; columns not listed; cost not stated | No | n/a | [VERIFIED https://docs.aws.amazon.com/cur/latest/userguide/usage-report.html, 2026-12-09] | same |
| Invoices | PDF | No | n/a | [VERIFIED getting-viewing-bill.html, 2026-12-09] | |
| AWS Billing Conductor, Migration Evaluator, reseller portals | Not researched to column level; no official page uses "Custom Usage Type" | Unknown | Unknown | UNVERIFIED | |

Conclusion for the design:
- Cost basis of the flat CSV stays **unknown**. `[INFERENCE]` If it was derived from Bills-page data, SP/credit effects are netted in (per the Savings-tab statement), and covered rows are not distinguishable except through Description text.
- Keep the existing rule: the flat input is `L1`, its cost basis is unknown, and the source of the file must be asked for, not assumed.

---

#### Q7. Savings Plans codes: Price List and CUR `savings_plan_offering_type`

| Item | Answer | Tag | URL |
|---|---|---|---|
| Compute SP, Price List code | `AWSComputeSavingsPlan` (singular). URL pattern `.../savingsPlan/v1.0/aws/<savingsPlanCode>/current/region_index.json` | [VERIFIED https://docs.aws.amazon.com/awsaccountbilling/latest/aboutv2/using-the-aws-price-list-bulk-api-fetching-price-list-files-manually.html, 2026-12-09] | same |
| Database SP, Price List code | **`AWSDatabaseSavingsPlans`** (plural). Evidence: `.../savingsPlan/v1.0/aws/AWSDatabaseSavingsPlans/current/region_index.json` and `/current/index.json` returned content (binary), while the controls `AWSDatabaseSavingsPlan` (singular) and `AWSNonexistentSavingsPlans` returned **HTTP 404**. | [VERIFIED by HTTP probe of the official Price List endpoint, https://pricing.us-east-1.amazonaws.com/savingsPlan/v1.0/aws/AWSDatabaseSavingsPlans/current/region_index.json, 2026-12-09]. Existence only: the file body was not readable through WebFetch, and no doc page names the code. | |
| SageMaker / ML SP, Price List code | `AWSMachineLearningSavingsPlans` returned content (same probe method) | [VERIFIED by probe, https://pricing.us-east-1.amazonaws.com/savingsPlan/v1.0/aws/AWSMachineLearningSavingsPlans/current/region_index.json, 2026-12-09]. Existence only. | |
| Savings Plans API plan types | `planType`: `Compute | EC2Instance | SageMaker | Database`. productTypes include `RDS, DSQL, DynamoDB, ElastiCache, DocDB, Neptune, Timestream, Keyspaces, DMS, OpenSearch`. | [VERIFIED https://docs.aws.amazon.com/savingsplans/latest/APIReference/API_SavingsPlanOffering.html, 2026-12-09] | same |
| CUR offering_type: Compute | `ComputeSavingsPlans` | [VERIFIED https://docs.aws.amazon.com/cur/latest/userguide/cur-sp.html ; https://docs.aws.amazon.com/cur/latest/userguide/savingsplans-columns.html, 2026-12-09]. AWS sample SQL also compares `savings_plan_offering_type = 'ComputeSavingsPlans'` and `NOT LIKE '%EC2%'` (CID-KPI). | |
| CUR offering_type: EC2 Instance | `EC2InstanceSavingsPlans` | [VERIFIED same two pages, 2026-12-09] | |
| CUR offering_type: SageMaker | `SageMakerSavingsPlans` (sample value on the legacy column page) | [VERIFIED https://docs.aws.amazon.com/cur/latest/userguide/savingsplans-columns.html, 2026-12-09] | same |
| CUR offering_type: Database | **Not documented.** The CUR 2.0 SP dictionary lists no values; cur-sp and the legacy columns page do not mention Database SP. | UNVERIFIED | [INFERENCE] Following the pattern `<PlanType>SavingsPlans`, `DatabaseSavingsPlans` is likely. No third-party lead with the exact string was found. Code should treat any unknown offering type as a generic SP and log it. |
| SP line_item_product_code values | `ComputeSavingsPlans` (cur-sp upfront-fee example; the recurring-fee example writes "Compute Savings Plans" with spaces). AWS sample SQL also uses `MachineLearningSavingsPlans`. Database SP product code: UNVERIFIED. | [VERIFIED cur-sp.html; CID-KPI, 2026-12-09] | |

---

#### Q8. Graviton recommendations when the workload type is unknown; COH "Upgrade → RDS DB instance"

| Item | Answer | Tag | URL |
|---|---|---|---|
| Compute Optimizer, unknown workload | **Still shown, not suppressed.** Migration effort is **Medium** when a workload type "can't be inferred" but a Graviton type is recommended. The other levels: Very low = same CPU architecture; Low = EMR inferred plus Graviton; High = different architecture and no known compatible version of the workload. Graviton recommendations appear when the CPU architecture preference is set to `Graviton (aws-arm64)` ("Current" shows same-vendor/architecture ones). | [VERIFIED https://docs.aws.amazon.com/compute-optimizer/latest/ug/view-ec2-recommendations.html, 2026-12-09] | same |
| Compute Optimizer, inferred types | EMR, Cassandra, Hadoop, Memcached, NGINX, PostgreSQL, Redis, Kafka, SQL Server. Inference can be deactivated. The page says nothing about suppression. | [VERIFIED https://docs.aws.amazon.com/compute-optimizer/latest/ug/inferred-workload-type.html, 2026-12-09] | same |
| Cost Optimization Hub, unknown workload | **Still shown, with higher effort.** "Migrate to Graviton": EC2 instance / ASG *with* a Graviton-compatible inferred workload type = **High**; *without* one = **Very high**; restart Yes, rollback Yes. | [VERIFIED https://docs.aws.amazon.com/cost-management/latest/userguide/coh-optimization-strategies.html, 2026-12-09] | same |
| COH Upgrade → RDS DB instance | **Re-confirmed:** Upgrade / RDS DB instance / All / **Medium** / restart Yes / rollback Yes. Also: Upgrade / RDS DB instance storage / All / Low / No / Yes; Migrate to Graviton / RDS DB instance / All / Medium / Yes / Yes. This closes verification-report item #65 ("could not confirm"). | [VERIFIED same, 2026-12-09] | same |
| Implication | AWS tools rank unknown-compatibility Graviton moves by effort; they do not gate them out. The project's hard gate (`arch_compatible=unknown` means no Graviton twin) is stricter than both AWS tools, and this is now documented, not just "absence in docs". | [INFERENCE] | |

---

#### Still unverified (carry forward)

1. Q1: `database_edition` key spelling (CID maps only `edition`); the value sets of `deployment_option` and `memory`; whether `engine_major_version` / `extended_support_pricing_year` are populated on real ES rows. All keys rest on AWS sample code, not the dictionary page, so confirm them against one real CUR 2.0 file.
2. Q2: full RDS ES token format; ElastiCache ES token (no lead at all); RDS `Multi-AZUsage` and `Multi-AZClusterUsage` (third-party only, and the abbreviated `xl` sizes need handling); Aurora I/O-Optimized storage and instance tokens (third-party storage lead only; no instance lead); ElastiCache `NodeUsage` (third-party only); EC2 and RDS `CPUCredits` (third-party only); gp3a/io2a (nothing anywhere); exact Lambda ARM tokens (official only as the `%ARM%` pattern); `CreateDBInstance:00NN` codes.
3. Aurora `StorageUsage`/`StorageIOUsage` rest on an AWS-employee Builder Center post, not AWS docs.
4. Q6: no official tool matches the 6-column shape, so its origin and cost basis remain unknown. Billing Conductor, Migration Evaluator and reseller portals were not checked to column level. The public Pricing Calculator CSV column set is undocumented.
5. Q7: CUR `savings_plan_offering_type` and `line_item_product_code` values for Database SP. The contents of `AWSDatabaseSavingsPlans` / `AWSMachineLearningSavingsPlans` are unread (existence-only probe).

#### Third-party leads used (not citations)
- cur.vantage.sh usage-type pages: Multi-AZUsage, Multi-AZClusterUsage, ExtendedSupport:Yr1-Yr2:MySQL5.7, Aurora:StorageIOUsage, Aurora:IO-OptimizedStorageUsage, NodeUsage:cache.*, CPUCredits:t3, CPUCredits:db.t3/db.t4g, Lambda-GB-Second-ARM.
- re:Post article on RDS ES costs (authorship not stated; LIKE '%ExtendedSupport%').
- dev.classmethod.jp gp3a posts (no tokens found).


---

### F2 — Price List value verification (Q3, Q4, Q5)

Retrieved 2026-12-09. Official AWS sources only. Builds on Track B §2.1 and Track C §2.5 of Part 2. Items already confirmed there are only referenced here.

#### How the data was obtained (routes)

| Route | Result |
|---|---|
| (1) Price List bulk API: `pricing.us-east-1.amazonaws.com/offers/v1.0/aws/index.json`, `AmazonEC2/current/region_index.json`, `AmazonRDS/current/us-east-1/index.csv`, `AmazonEC2/current/us-east-1/index.csv` | **FAILED.** WebFetch returned "[binary data]" (the JSON indexes and the RDS CSV) or a client error (the EC2 CSV, which is multi-GB). No usagetype rows could be read. |
| (2a) Static JSON loaded by the EBS pricing page: `https://b0.p.awsstatic.com/pricing/2.0/meteredUnitMaps/ec2/USD/current/ebs.json` | **WORKED.** Manifest: `serviceId` ec2, `source` ebs, published 2026-12-07T19:42:34Z, index `plc-ec2-usd-20261207194234`. The file holds about 711k characters and was read in seven 100k-character windows. Each region maps either a descriptive key (for example `"Provisioned Throughput gp3 per GiBps mo"`) or an opaque hash key to `{rateCode (SKU.offerTermCode.rateCode), price}`. It has **no** usagetype or unit fields; the unit is only in the descriptive key text. |
| (2b) Static JSON for RDS storage: `https://b0.p.awsstatic.com/pricing/2.0/meteredUnitMaps/rds/USD/current/rds-storage.json` | **WORKED.** Manifest: `source` rds-storage, published 2026-12-02T14:22:57Z. WebFetch served a copy stored on 2026-12-04. Keys are engine-agnostic (for example `"Database Storage Single AZ General Purpose-GP3"`). |
| (2c) `rds-postgresql-ondemand.json` (same path) | Exists, published 2026-12-08, but holds instance-hour rates only; none of its 16 set names mention Extended Support. Guessed names (`rds-postgresql-storage`, `rds-mysql-storage`, `rds-extended-support`, `rds-postgresql-extended-support`, `rds-mysql-extended-support`, `rds-extendedsupport`, `rds-extended-support-ondemand`, `rds-postgresql-general-purpose-storage`, `rds-postgresql-gp3-storage`) all returned **404**. |
| (3) Official pricing pages and docs | The EBS, RDS MySQL, RDS PostgreSQL and Aurora pricing pages render their rate tables with JavaScript; WebFetch sees only worked examples. Release-calendar docs worked (Q5). |
| (4) Pricing Calculator definitions | Not attempted beyond (2). The JSON in (2) is the same "plc" price-list-catalog data the calculator and pricing pages use. |

---

#### Q3. us-east-1 list values

Route 2a = `ebs.json`, route 2b = `rds-storage.json`. "Hash" means the entry sits under an opaque key, so it is not labelled in the file.

##### EBS (AmazonEC2)

| Item | Unit as published (key text) | Value as published | Normalised | Source / route | Tag |
|---|---|---|---|---|---|
| gp3 throughput above 125 | `Provisioned Throughput gp3 per GiBps mo` | **40.96** | **$0.04 per MiB/s-month** (40.96 / 1,024) | ebs.json, 2a | [VERIFIED https://b0.p.awsstatic.com/pricing/2.0/meteredUnitMaps/ec2/USD/current/ebs.json, 2026-12-09] |
| gp3 storage | `Storage General Purpose gp3 GB Mo` | 0.08 | $0.08/GB-mo | same, 2a | [VERIFIED same] |
| gp3 IOPS above 3,000 | `Provisioned EBS IOPS gp3 Volumes per IOPS Mo` | 0.005 | $0.005/IOPS-mo | same, 2a | [VERIFIED same] |
| gp2 storage | `Storage General Purpose gp2 GB Mo` (also untyped `Storage General Purpose GB Mo`) | 0.10 | $0.10/GB-mo | same, 2a | [VERIFIED same] |
| Magnetic (standard) storage | `Storage Magnetic standard GB Mo` (also `Storage Magnetic GB Mo`) | 0.05 | $0.05/GB-mo | same, 2a | [VERIFIED same] |
| Magnetic I/O | `Provisioned EBS I O Requests standard Volumes per IOs` | 0.00000005 | **$0.05 per million I/O requests** | same, 2a | [VERIFIED same] |
| io1 storage / IOPS | `Storage Provisioned IOPS io1 GB Mo` / `Provisioned EBS IOPS io1 Volumes per IOPS Mo` | 0.125 / 0.065 | $0.125/GB-mo; $0.065/IOPS-mo | same, 2a | [VERIFIED same] |
| io2 storage | `Storage Provisioned IOPS io2 GB month` | 0.125 | $0.125/GB-mo | same, 2a | [VERIFIED same] |
| io2 IOPS tiers | `...io2 Volumes per IOPS Mo` / `...Tier 2 io2...` / `...Tier 3 io2...` | 0.065 / 0.0455 / 0.03185 | ≤32k, 32,001–64k, >64k IOPS | same, 2a | [VERIFIED same] |
| st1 / sc1 | `...st1 GB Mo` / `...sc1 GB Mo` | 0.045 / 0.015 | $/GB-mo | same, 2a | [VERIFIED same] |
| gp3a storage tier 1 / tier 2 (>500 GB stored) | not labelled (hash keys) | hash entries at 0.08 and 0.06 in N. Virginia | probably $0.08 / $0.06 per GB-mo *stored* | ebs.json hash entries, 2a | **UNVERIFIED** as gp3a rates. [INFERENCE] The values match the EBS pricing page's unnamed-region Example 14 (gp3a $0.08 / $0.06). |
| gp3a IOPS / throughput | not labelled | hash entries at 0.005 and 40.96 exist | probably $0.005/IOPS-mo (1,000 min, no free baseline) and $0.04/MiB/s-mo | 2a | **UNVERIFIED** [INFERENCE]. The pricing page's Example 14 uses $0.06/MB/s, the same hypothetical rate as its gp3 example. |
| io2a storage tier 1 / tier 2 | not labelled | hash entries at 0.125 and 0.09 | probably $0.125 / $0.09 per GB-mo stored (0.09 is 28% below 0.125, matching "up to 28% lower") | 2a | **UNVERIFIED** [INFERENCE]. Matches Example 15 (unnamed region). |
| io2a IOPS | not labelled | 0.065 / 0.0455 hash entries | same as io2 tiers 1–2 | 2a | **UNVERIFIED** [INFERENCE]. Example 15 uses $0.065 / $0.0455. |
| Multi-AZ EBS (gp3/io2) | not labelled | hash entries 0.16, 0.01, 81.92, 0.25, 0.13, 0.091, 0.0637 | Each is exactly 2× a single-AZ rate (gp3 GB, gp3 IOPS, gp3 throughput, io2 GB, io2 IOPS tiers 1–3) | 2a | **UNVERIFIED** labels [INFERENCE]. This fits Track B's finding that the pricing page's Multi-AZ gp3 example is $0.16 / $0.010 / $0.080. |

Pricing-page wording for gp3a/io2a (unnamed region, "in a region that charges"): gp3a $0.08 / $0.06 per GB-mo, $0.005/IOPS, $0.06/MB/s; io2a $0.125 / $0.09, $0.065 / $0.0455 per IOPS. [VERIFIED https://aws.amazon.com/ebs/pricing/, 2026-12-09; example values, no region named]. The adaptive-volumes page and the 2026-11-30 What's New give no rates; they defer to the pricing page. [VERIFIED https://aws.amazon.com/ebs/adaptive-volumes/ ; https://aws.amazon.com/about-aws/whats-new/2026/11/ebs-adaptive-volumes, 2026-12-09]

##### RDS (MySQL / PostgreSQL / MariaDB): storage, us-east-1

The storage keys in `rds-storage.json` carry **no engine**: one General Purpose rate applies to MySQL, PostgreSQL and MariaDB. Engine-specific keys exist only for SQL Server Mirror and Aurora. [INFERENCE] The MySQL and PostgreSQL pricing pages share these rates.

| Item | Key as published | Value | Normalised | Tag |
|---|---|---|---|---|
| gp2 storage, Single-AZ | `Database Storage Single AZ General Purpose` | 0.115 | $0.115/GB-mo | [VERIFIED https://b0.p.awsstatic.com/pricing/2.0/meteredUnitMaps/rds/USD/current/rds-storage.json, 2026-12-09] |
| **gp3 storage, Single-AZ** | `Database Storage Single AZ General Purpose-GP3` | **0.115** | $0.115/GB-mo | [VERIFIED same] |
| gp2 storage, Multi-AZ | `Database Storage Multi AZ General Purpose` | 0.23 | $0.23/GB-mo | [VERIFIED same] |
| **gp3 storage, Multi-AZ** | `Database Storage Multi AZ General Purpose-GP3` | **0.23** | $0.23/GB-mo | [VERIFIED same] |
| gp3 IOPS above baseline, Single-AZ / Multi-AZ | `Provisioned GP3 IOPS Single AZ` / `...Multi AZ` | 0.02 / 0.04 | $/IOPS-mo | [VERIFIED same] |
| gp3 throughput above baseline, Single-AZ / Multi-AZ | `Provisioned Throughput Single AZ` / `...Multi AZ` | 0.08 / 0.16 | probably $/MiB/s-mo; the unit is not in the file | value [VERIFIED same]; unit **UNVERIFIED** |
| Magnetic, Single-AZ / Multi-AZ; I/O | `Database Storage Single AZ Magnetic` / `...Multi AZ Magnetic` / `System Operation Magnetic` | 0.10 / 0.20 / 0.0000001 | $/GB-mo; $0.10 per million I/O | [VERIFIED same] |
| io1 / io2 storage, Single-AZ; io1 IOPS | `...Provisioned IOPS` / `...Provisioned IOPS-IO2` / `Provisioned IOPS Single AZ` | 0.125 / 0.125 / 0.10 | $/GB-mo; $/IOPS-mo | [VERIFIED same]. Also matches the io1 example on the pricing pages: $0.125 × GiB + $0.10 × IOPS Single-AZ, doubled for Multi-AZ. [VERIFIED https://aws.amazon.com/rds/mysql/pricing/, 2026-12-09] |
| Aurora Standard storage (reference) | `Database Storage Single AZ General Purpose-Aurora` | 0.10 | $/GB-mo | [VERIFIED same]; agrees with Track C |

**RDS gp3 vs gp2 result:** in us-east-1 the per-GB price is **the same** ($0.115 Single-AZ, $0.23 Multi-AZ). The EBS 20% gp3 discount does **not** carry over to RDS. On RDS, gp3 is a storage-cost-neutral move, and it adds charges whenever IOPS or throughput is provisioned above baseline.

Counter-example (wording is the fetch model's reading, not a verbatim quote): in Africa (Cape Town) the Multi-AZ rates are gp2 **0.301** vs gp3 **0.302**, so gp3 is slightly dearer; Single-AZ is 0.151 for both. [VERIFIED rds-storage.json Cape Town block, 2026-12-09]. The engine must price RDS gp2→gp3 per region from the catalog and must never assume parity or a discount.

##### RDS Extended Support rates (per vCPU-hour)

| Item | Value | Tag |
|---|---|---|
| RDS MySQL 8.0, us-east-1, year 1–2 / year 3 | not obtained | **UNVERIFIED**. The pricing-page tables are JavaScript-collapsed; no static ES JSON was found (all guessed names 404); the docs ES charges page gives no rates. |
| RDS PostgreSQL 13, us-east-1, year 1–2 / year 3 | not obtained | **UNVERIFIED**, same reasons |
| Only published examples (all $0.100 → $0.200) | MySQL 5.7, Ohio: $0.100 (2024-03-01 to 2026-02-28), then $0.200. PostgreSQL 12, Ohio: $0.100 (2025-03-01 to 2027-02-28), then $0.200. PostgreSQL 11, N. Virginia, year 1: $0.100 (db.r5.large, 2 vCPU = $0.200/hr). Aurora PostgreSQL 12, Ohio: $0.100 then $0.200. | [VERIFIED https://aws.amazon.com/rds/mysql/pricing/ ; https://aws.amazon.com/rds/postgresql/pricing/ ; https://aws.amazon.com/rds/aurora/pricing/, 2026-12-09] |
| MySQL 5.7 (RDS and Aurora v2), after the extension to 2029-06-30 | stays at the year-3 price through 2029-06-30; no year-4 price | [VERIFIED https://aws.amazon.com/about-aws/whats-new/2026/06/rds-mysql-es-extension, 2026-12-09] |
| Region dependence | Pricing pages say ES rates depend on Region and calendar date. Example: the EU sovereign cloud page lists PostgreSQL 12 at €0.858137 → €1.716274. | [VERIFIED https://www.aws.eu/rds/postgresql/pricing/, 2026-12-09] |

[INFERENCE, not a value] Every published example uses $0.100 / $0.200 for US regions, so the MySQL 8.0 and PG 13 US rates are probably the same. The engine should not hard-code this; ES lines are already priced in the bill (Track C).

---

#### Q4. Per-region gp3 / gp2 table (from ebs.json, route 2a)

Throughput is published as **per GiBps-mo**. "Normalised" = value / 1,024. All values: [VERIFIED https://b0.p.awsstatic.com/pricing/2.0/meteredUnitMaps/ec2/USD/current/ebs.json, 2026-12-09], except where noted.

| Region | gp3 $/GB-mo | gp3 $/IOPS-mo | gp3 throughput as published (GiBps-mo) | gp3 $/MiB/s-mo | gp2 $/GB-mo |
|---|---|---|---|---|---|
| us-east-1 N. Virginia | 0.08 | 0.005 | 40.96 | **0.040** | 0.10 |
| us-east-2 Ohio | 0.08 | 0.005 | 40.96 | 0.040 | 0.10 |
| us-west-2 Oregon | 0.08 | 0.005 | 40.96 | 0.040 | 0.10 |
| eu-west-1 Ireland | 0.088 | 0.0055 | 45.056 | 0.044 | 0.11 |
| eu-central-1 Frankfurt | 0.0952 | 0.006 | 48.7424 | 0.0476 | 0.119 |
| eu-west-2 London | 0.0928 | 0.0058 | 47.5136 | 0.0464 | 0.116 |
| ap-south-1 Mumbai | 0.0912 | 0.0057 | 46.6944 | 0.0456 | 0.114 |
| ap-southeast-1 Singapore | 0.096 | 0.006 | 49.152 | 0.048 | 0.12 |
| ap-southeast-2 Sydney | 0.096 | 0.006 | 49.152 (hash keys only; no labelled throughput key) | 0.048 | 0.12 |
| ap-northeast-1 Tokyo | 0.096 | 0.006 | 49.152 | 0.048 | 0.12 |
| sa-east-1 São Paulo | 0.152 | 0.0095 | 77.824 | **0.076** | 0.19 |

The Sydney throughput value is [INFERENCE]. Two hash-keyed entries in the Sydney block are priced at 49.152 (plus one at 98.304 = 2×), and 49.152 is what the regional pattern below predicts.

Regional pattern, holding in every row above and in every other region checked: gp3 GB = 0.8 × gp2 GB; gp3 $/MiB/s = 0.5 × gp3 $/GB; gp3 $/IOPS = gp3 $/GB / 16. [INFERENCE: arithmetic on the verified values. Useful as an engine sanity check, not as a source.]

Other parent regions seen in the scan (normalised $/MiB/s-mo): Cape Town 0.0524, Zurich 0.0571, Bahrain/UAE 0.0484, Stockholm 0.0418, Milan 0.0462, Canada Central 0.044, Hong Kong (no labelled gp3 key), N. California 0.048, GovCloud 0.048.

##### Verdict: "$0.06 per MiB/s-month anywhere?"

- **No parent AWS Region charges exactly $0.06.** Among the 11 requested regions, the range is $0.040 (US East/West) to $0.076 (São Paulo, which is **above** $0.06).
- **Exactly $0.06 does exist, but only in US Local Zones.** These are priced at 61.44 per GiBps-mo = $0.06/MiB/s-mo, with gp3 at $0.12/GB-mo: Atlanta, Chicago, Dallas, Houston, Miami, Minneapolis, Las Vegas (gp3 IOPS $0.0075, gp2 $0.15), Denver, Portland, and New York City (hash key only). [VERIFIED ebs.json, 2026-12-09]
- Other zones above $0.06: Colombia (Bogotá) 62.3616 → $0.0609; Greece (Athens) $0.072, Turkey (Istanbul) $0.0696 and Vietnam (Hanoi) $0.0672. The last three are published in a different unit (see traps).
- So the pricing page's "$0.06" example is a real rate, the US Local Zone rate, and **not** the us-east-1 rate. us-east-1 is $0.04, which confirms Track B.

---

#### Q5. Aurora Extended Support dates

"ES start" is the day after end of standard support. "Charge start" is the year-1 pricing date.

| Engine / major | End of standard support | ES start (enrolled) | Charges start (yr 1–2 rate) | Year-3 rate from | End of ES | Tag |
|---|---|---|---|---|---|---|
| Aurora PostgreSQL 11 | 2024-02-29 | 2024-03-01 | **2024-04-01** (one-month no-charge gap) | 2026-04-01 | 2027-03-31 | [VERIFIED https://docs.aws.amazon.com/AmazonRDS/latest/AuroraPostgreSQLReleaseNotes/aurorapostgresql-release-calendar.html ; gap stated on https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/extended-support-charges.html, 2026-12-09] |
| Aurora PostgreSQL 12 | 2025-02-28 | 2025-03-01 | 2025-03-01 | 2027-03-01 | 2028-02-29 | [VERIFIED calendar, 2026-12-09] |
| **Aurora PostgreSQL 13** | 2026-02-28 | 2026-03-01 | **2026-03-01** | 2028-03-01 | 2029-02-28 | [VERIFIED calendar, 2026-12-09] |
| Aurora PostgreSQL 14 | 2027-02-28 | 2027-03-01 | 2027-03-01 | 2029-03-01 | 2030-02-28 | [VERIFIED calendar] |
| Aurora PostgreSQL 15 | 2028-02-29 | 2028-03-01 | 2028-03-01 | 2030-03-01 | 2031-02-28 | [VERIFIED calendar] |
| Aurora PostgreSQL 16 | 2029-02-28 | 2029-03-01 | 2029-03-01 | 2031-03-01 | 2032-02-28 | [VERIFIED calendar] |
| Aurora PostgreSQL 17 | 2030-02-28 | 2030-03-01 | 2030-03-01 | 2032-03-01 | 2033-02-28 | [VERIFIED calendar] |
| Aurora MySQL v2 (5.7) | 2024-10-31 | 2024-11-01 [INFERENCE: day after end of standard support] | **2024-12-01** (one-month gap) | **2026-12-01** (in effect now) | 2029-06-30 (year-3 price held to the end) | [VERIFIED https://docs.aws.amazon.com/AmazonRDS/latest/AuroraMySQLReleaseNotes/AuroraMySQL.release-calendars.html ; whats-new 2026/06 rds-mysql-es-extension, 2026-12-09] |
| Aurora MySQL v3 (8.0) | 2028-04-30 | 2028-05-01 | 2028-05-01 | not applicable (ES ends before year 3) | 2029-07-31 | [VERIFIED same calendar] |
| Aurora MySQL 8.4 | April 2032 | TBD | TBD | TBD | TBD | [VERIFIED same calendar] |

RDS (non-Aurora) MySQL 8.0 (2026-08-01 / 2028-08-01 / 2029-07-31) and RDS PostgreSQL 13 (2026-03-01 / 2028-03-01 / 2029-02-28) were already confirmed in Track C and are not repeated.

Engine rule: the ES "start" date and the "charge start" date can differ (Aurora PG 11, Aurora MySQL v2). Key bill logic on the **charge start** (year-1 pricing) column, and treat the ES line in the bill as ground truth.

---

#### Price List unit traps the engine must handle

1. **gp3 throughput is published per GiBps-month** (key `Provisioned Throughput gp3 per GiBps mo`, us-east-1 = 40.96). Divide by 1,024 to get $/MiB/s-month. Reading 40.96 as $/MiBps overstates cost 1,024×. This confirms the claim from re:Post/AWS Support with official JSON. [VERIFIED ebs.json]
2. **Mixed units under the same key.** In some Local Zones (Greece/Athens 0.072, Turkey/Istanbul 0.0696, Vietnam/Hanoi 0.0672) the value under the *same* "per GiBps mo" key is evidently already per MiBps: dividing by 1,024 would give about $0.00007, and each value is exactly 0.5 × that zone's gp3 $/GB. [VERIFIED values; INFERENCE on the unit]. **Gate:** after normalising, require $/MiBps-mo to fall in about [0.3, 0.7] × gp3 $/GB-mo. If the raw value is < 1, treat it as per-MiBps; if it is > 1, divide by 1,024. Otherwise flag `price_unit_anomaly`. Check the Price List `unit` field per SKU and never trust the region-wide label.
3. **RDS throughput is published around $0.08** (no unit in the file), so it is not on the GiBps scale. Do not apply the EC2 ÷1,024 rule to AmazonRDS. RDS unit: UNVERIFIED (probably MiBps-mo).
4. **Per-IO units.** Magnetic I/O is published per single I/O (0.00000005); multiply by 1e6 to get "per million". RDS magnetic `System Operation` is 0.0000001 per I/O.
5. **Duplicate and untyped keys.** gp2 appears both as `Storage General Purpose GB Mo` and `...gp2 GB Mo`, and magnetic both as `Storage Magnetic GB Mo` and `...standard GB Mo`, with the same rate code. Dedupe on SKU/rateCode, not on description.
6. **Unlabelled SKUs.** New products (gp3a/io2a) and Multi-AZ EBS appear only under hash keys in the page JSON. Their values collide exactly with gp3/io2 values (0.08, 0.005, 40.96, 0.125, 0.065), so matching on price alone is ambiguous. Resolve via the Price List `usagetype`/`volumeApiName` attributes only, never by value.
7. **RDS storage is engine-agnostic**, with `-GP3` / `-IO2` / `-Aurora` suffixes; the gp2 key has **no** suffix. Single-AZ and Multi-AZ are separate SKUs (Multi-AZ ≈ 2×, but not always exactly: Cape Town gp3 0.302 vs gp2 0.301).
8. **Local Zones sit beside regions** in the same file with prices about 1.5× (US LZs) and sometimes no gp3 storage key at all. Map the CUR `product/location` exactly; never fall back from a Local Zone to its parent region silently.

#### Could not obtain

- Price List bulk files (AmazonEC2/AmazonRDS index.json, region_index.json and per-region CSV): WebFetch returned binary data or a client error. So **no usagetype strings** were verified from the Price List: `EBS:VolumeP-Throughput.gp3`, `EBS:VolumeUsage.*`, `RDS:GP3-Storage`, `RDS:GP2-Storage` and the ExtendedSupport usagetypes all remain UNVERIFIED as Price List values. The static JSON carries no usagetype.
- The Price List `unit` field itself. The GiBps unit is evidenced by the JSON key text and the re:Post answer, not by the `unit` attribute.
- gp3a and io2a us-east-1 rates as labelled values: only unlabelled hash-keyed candidates and unnamed-region page examples.
- RDS Extended Support per-vCPU-hour rates for MySQL 8.0 and PostgreSQL 13 in any region.
- RDS gp3 throughput unit.
- Aurora MySQL v2 "ES enrollment" date as an explicit statement (2024-11-01 is inferred).
- Labelled gp3 throughput key for Sydney (inferred from hash entries).

#### Sources

- https://b0.p.awsstatic.com/pricing/2.0/meteredUnitMaps/ec2/USD/current/ebs.json (published 2026-12-07)
- https://b0.p.awsstatic.com/pricing/2.0/meteredUnitMaps/rds/USD/current/rds-storage.json (published 2026-12-02)
- https://b0.p.awsstatic.com/pricing/2.0/meteredUnitMaps/rds/USD/current/rds-postgresql-ondemand.json (published 2026-12-08; instances only)
- https://aws.amazon.com/ebs/pricing/ ; https://aws.amazon.com/ebs/adaptive-volumes/ ; https://aws.amazon.com/about-aws/whats-new/2026/11/ebs-adaptive-volumes
- https://aws.amazon.com/rds/mysql/pricing/ ; https://aws.amazon.com/rds/postgresql/pricing/ ; https://aws.amazon.com/rds/aurora/pricing/ ; https://www.aws.eu/rds/postgresql/pricing/
- https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/extended-support-charges.html ; https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/extended-support-charges.html
- https://docs.aws.amazon.com/AmazonRDS/latest/AuroraPostgreSQLReleaseNotes/aurorapostgresql-release-calendar.html ; https://docs.aws.amazon.com/AmazonRDS/latest/AuroraMySQLReleaseNotes/AuroraMySQL.release-calendars.html
- https://aws.amazon.com/about-aws/whats-new/2026/06/rds-mysql-es-extension
- https://aws.amazon.com/blogs/aws-cloud-financial-management/estimating-the-charges-for-amazon-rds-extended-support


---

### G1-schemas-draft.py

Full text: [adapters/aws/candidate_generator/schemas_draft.py](adapters/aws/candidate_generator/schemas_draft.py) (identical to the draft that was embedded here).

---

### G2-ec2-equivalence-table.yaml

Full text: [adapters/aws/rules/ec2_equivalence_table.draft.yaml](adapters/aws/rules/ec2_equivalence_table.draft.yaml) (identical to the draft that was embedded here).

---

### G2: EC2 equivalence table, companion notes (DRAFT, 2026-12-09)

Files: `G2-ec2-equivalence-table.yaml` (data) and `G1-schemas-draft.py` (types it refers to).

#### What the table is

- It lists which families a source may be compared with, grouped by kind: same-vendor generation bump, cross-vendor x86, cross-arch (gated), local-storage variant, EBS add-back (anchor off). It also lists known exclusions with reason codes.
- It never says which family is cheaper. The engine ranks by Price List price at run time. Same-size newer Intel and Graviton generations cost the same or more per hour in every class, and AMD 5th gen is cheaper than AMD 6th for M and R (`policies.tie_break_policy.newer_gen_price_evidence`).
- Size-level specs (cores, memory, network/EBS baselines, instance store) come from the spec table. The xlarge values quoted in the YAML are evidence, not inputs.

#### Main design choices

1. **Price decides, gates first.** Ranking: cheapest valid bundle. Inside a 1% tie set, the order is same vendor, then nearest generation, then lowest effort, then highest confidence, then lexical. There is no maximum generation distance.
2. **No generation downgrades.** Per-core speed is not a checked dimension, so a move like m7i to m6a would hide a performance loss. That is why m7i, m8i, m7a, m8a and every Graviton row end up already-optimal on x86.
3. **Physical cores is a required dimension.** Thread to core is valid (the target exceeds the source). Core to thread is rejected. The one exception is t2 (Xen, shown as 1 thread per core), which is allowed at needs-review.
4. **Flex is never an automatic twin of non-flex.** Sustained CPU is BELOW the source (95%) and the network/EBS baselines are halved. Flex would otherwise win on price, e.g. c7i-flex 0.16958 < c5 0.17. It is available only through an opt-in anchor, at needs-review.
5. **Network-enhanced sources (m5n/c5n/r5n) hard-gate on network baseline.** Only n-variants (m6in/m8in, c6in, r6in/r8in) or gated c6gn/c7gn qualify.
6. **Effort follows Cost Optimization Hub, not AGENTS.md.** Nitro to Nitro is medium, Xen to Nitro is high, Graviton is high. The COH label is carried for display. This contradicts the blueprint's `low` for generation bumps and needs a central decision.
7. **Cross-vendor x86 (Intel to AMD) is needs-review.** That is where most x86 savings sit (m5/m6i to m6a, r5/r6i to r6a, t3 to t3a, about 10%). Instruction-set extensions and ISV licensing are not visible on a bill.
8. **Confidence for EC2 never reaches automatic in v1**, at any data-richness level, because there is no utilisation data.

#### Findings made while building it (new today, verified)

- **m5a fails the EBS gate for m5.** m5a.xlarge has an EBS baseline of 1,085 Mbps (burst 2,880 Mbps, 16,000 IOPS) against m5.xlarge's 1,150 Mbps (burst 4,750, 18,750 IOPS). So m5 to m5a is not like-for-like even though m5a is cheaper (0.172 vs 0.192). r5a and c5a may fail the same way; that is listed under `open_checks`. Source: gp.html.
- **m9g.xlarge network is 2.1 / 15 Gbps, m6a is 2 cores × 2 threads, and m6g EBS is 1,188 / 4,750 Mbps.** All three are confirmed. Track B's verification report had marked them "could not confirm".
- **Hypervisors confirmed:**
  - Xen: m4, c4, r4 (pg.html), t2 (gp.html), i3 (so.html; i3.metal is Nitro).
  - Nitro: d3 is v3; m5n, c5n and r5n are v3; m6g, c6g and r6g are v2.
  - Every other source row matches the gp/co/mo tables.
- **d3.xlarge instance store is 3 × 1,980 GB NVMe HDD** (so.html), not the 3 × 2,000 used in Track B.
- **i4i.xlarge is not a twin of i3.xlarge.** Its instance store is 937 GB against 950 GB, which fails the strict ≥ rule, and it costs 10% more.
- **Same-size price reversals:**
  - c6a (0.153) is cheaper than c5a (0.154).
  - r8i-flex (0.26394) is cheaper than r7i (0.2646).
  - c7i-flex (0.16958) is cheaper than c5 (0.17).

  Each one shows why a table must not encode "cheaper".
- **No r7i-flex family exists.** The memory-optimized flex family is r8i-flex.

#### Rows marked unverified or partial

| Row / item | What is unverified |
|---|---|
| m4, c4, r4 | SMT semantics (previous-gen page shows no threads per core). Assumed thread. Hypervisor Xen is verified. |
| t2 | `previous_generation` (t2 is on the current gp.html page, so read `currentGeneration` from the Price List). Default credit mode. The core-to-thread exception is a stated opinion. |
| t3a | Unlimited CPU-credit price. |
| m5d, c5d, r5d | Instance-store sizes for every size except m5d.xlarge (1 × 150). Same gap for the twins m6id/m8id/c6id/r6id/r8id. |
| c5n, r5n | n-variant twins c6in, c8ine, r6in, r8in: existence, hypervisor and price not fetched today. m6in and m8in network/EBS figures are verified; their hypervisor is not. |
| i3, i4i | i7i instance store per size. SMT not fetched for I and D families. |
| c5/r5/m4 vs c5a/r5a/m5a | EBS baseline comparison (`open_checks`). |
| `exclusions.managed_fleet` | Tag key spellings. |
| `exclusions.t_family_unlimited` | CPU-credit usage-type string (`CPUCredits:<family>`). |
| target_only | m8id, r8id, c6in, r6in, r8in, c8ine (whole rows). Hypervisor of m6in, m8in, m7gd. Flex maximum size for c7i/c8i/r8i-flex. t8i SMT. |

The verified prices are xlarge (T family: medium), us-east-1, Linux, from the official pricing JSON, publication 2026-12-08T22:57:38Z. That JSON is undocumented, so pin rates from the Price List before using them anywhere.

#### Open decisions for the leads

1. Effort scale: keep the COH alignment used here, or the blueprint's `low` for generation bumps?
2. Cross-vendor x86 at needs-review: acceptable, given it carries most of the x86 savings?
3. Should the t2 core-to-thread exception stay, or should t2 go to passthrough?
4. Tie tolerance (1%) and its interaction with the D-NOISE threshold. For example, c5a to c6a saves 0.6%.
5. Should Intel↔AMD switches sit under `ec2_generation_bump` or a new `ec2_vendor_switch` anchor? Should flex get the proposed `ec2_flex_variant` anchor?


---

### H1 — Pipeline 3 by hand: three commitment-covered m5.xlarge rows

Date: 2026-12-09. Design artifact, not engine code. Applies the Pipeline 3 redesign from Track C §2.8–2.9 and Track E C1/M12 (`commitment_follows` stamp, stranded-commitment cost, mandatory portfolio pass) to three synthetic rows.

> **Commitment rates in this file are ILLUSTRATIVE, not AWS prices.** I could not get an official per-instance Savings Plan or RI rate:
> - https://aws.amazon.com/savingsplans/compute-pricing/ — the static text has no rate values; the tables load separately. Stored copy 2026-12-08.
> - https://aws.amazon.com/ec2/pricing/reserved-instances/pricing/ — only the "up to 72% / 66%" headlines and the volume-discount tiers. Stored copy 2026-12-07.
> - A guessed awsstatic Savings Plans JSON path returned HTTP 404.
> - Web search found only third-party rate sites, which don't count as official.
>
> So every discounted figure below is computed **symbolically** first and then evaluated with placeholder discounts. The placeholders are the cur-web portfolio defaults quoted in the cur-web digest. They are config values, not AWS facts (Track E Q11). Before anyone pins a rate: pull `terms.savingsPlan[].rates[].discountedRate` from the Savings Plans offer file, and `Reserved` terms from the AmazonEC2 offer file (field names verified: https://docs.aws.amazon.com/awsaccountbilling/latest/aboutv2/reading-service-price-list-file-for-savings-plans.html).

#### 0. Inputs

##### 0.1 Verified On-Demand rates (us-east-1, Linux, shared tenancy, $/h)

Source: AWS's official pricing JSON behind the EC2 On-Demand page, publication 2026-12-08T22:57:38Z: https://b0.p.awsstatic.com/pricing/2.0/meteredUnitMaps/ec2/USD/current/ec2-ondemand-without-sec-sel/US%20East%20(N.%20Virginia)/Linux/index.json. These are Track B §3.2 values, all confirmed in the independent verification report.

| Symbol | Type | $/h | Role |
|---|---|---|---|
| `OD_m5` | m5.xlarge | 0.192 | source |
| `OD_m6i` | m6i.xlarge | 0.192 | same-vendor twin |
| `OD_m7i` | m7i.xlarge | 0.2016 | same-vendor twin |
| `OD_m6a` | m6a.xlarge | 0.1728 | AMD twin (vendor switch) |
| `OD_m7g` | m7g.xlarge | 0.1632 | Graviton twin. `arch_compatible=true` is **assumed for the arithmetic only** |

`H` = 730 hours per month. This is the AWS calculator convention (Track B), not the length of a real calendar month.

##### 0.2 Verified commitment rules (official pages, fetched for the research 2026-12-09)

| Rule | Source |
|---|---|
| Compute SP applies across families, regions and OS, so it **follows** a twin | https://aws.amazon.com/savingsplans/faq/ |
| EC2 Instance SP covers **one family in one region** | same |
| A Standard RI can't be modified across family or generation | https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/ri-modifying.html |
| Application order is RI → EC2 Instance SP → Compute SP, highest savings % first. **The hourly commitment does not carry over.** | https://docs.aws.amazon.com/savingsplans/latest/userguide/sp-applying.html |
| Regional RIs are size-flexible within a family (Linux, shared tenancy) | https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/apply_ri.html |
| RI Marketplace is EC2 Standard only: ≥1 month left, 30 days active, 12% fee on upfront | https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/ri-market-general.html |
| In CUR, SP-covered usage `unblended_cost` = OD equivalent. `savings_plan_savings_plan_effective_cost` = actual charge. The negation is grouped per ARN/hour, not per resource. | https://docs.aws.amazon.com/cur/latest/userguide/cur-sp.html |

##### 0.3 ILLUSTRATIVE commitment parameters (not AWS prices)

| Symbol | Meaning | Value | Why this value |
|---|---|---|---|
| `d_C` | Compute SP, 1-yr, No Upfront discount vs OD | **0.30 ILLUSTRATIVE** | cur-web `aws_sp_discount_pct` default |
| `d_I` | EC2 Instance SP (m5, us-east-1), 1-yr, No Upfront | **0.35 ILLUSTRATIVE** | arbitrary; chosen to differ from `d_R` |
| `d_R` | Standard RI, m5.xlarge regional, 1-yr, No Upfront | **0.38 ILLUSTRATIVE** | cur-web `aws_ri_1yr_discount_pct` default |
| `end` | commitment end for all three | 2027-06-01T00:00Z (synthetic) | — |
| `H_rem` | hours from 2026-12-01 to `end` | 182 d × 24 = **4,368 h** | — |

Simplification: one uniform discount per plan type, applied to every instance type. Real SP discounts differ by instance type and region (Track C §2.9 option A, rejected). A real run must use the offer-file rate for each twin.

Each commitment is sized to **exactly** cover the source instance, so the commitment is 100% used today:

- (a) `C_a = OD_m5·(1−d_C) = 0.192 × 0.70 = $0.1344/h` → current effective cost 0.1344 × 730 = **$98.112/mo**
- (b) `C_b = OD_m5·(1−d_I) = 0.192 × 0.65 = $0.1248/h` → **$91.104/mo**
- (c) `C_c = OD_m5·(1−d_R) = 0.192 × 0.62 = $0.11904/h` → **$86.8992/mo** (No Upfront, so all of it is `RIFee` recurring; `DiscountedUsage` unblended = $0)

##### 0.4 OD basis for reference (Pipelines 1/2; same for all three rows)

`ΔOD = (OD_m5 − OD_twin) × 730`. Positive means a saving.

| Twin | Arithmetic | ΔOD $/mo |
|---|---|---|
| m6i | (0.192 − 0.192) × 730 | **0.000** (already-optimal on same vendor) |
| m7i | (0.192 − 0.2016) × 730 | **−7.008** (costs more; never chosen) |
| m6a | (0.192 − 0.1728) × 730 | **+14.016** |
| m7g | (0.192 − 0.1632) × 730 | **+21.024** (gated unless arch asserted) |

Label: `basis=public_od | od_source=awsstatic ec2-ondemand 2026-12-08T22:57:38Z | priced_as_of=2026-12-09 | hours=730`.

#### 1. The redesign, in one paragraph

Each twin gets a stamp, `commitment_follows ∈ {follows, follows_if_gen7plus, strands, exchangeable}`, and **two** discounted numbers:

- **`disc_twin_as_committed`**: what the bill would be if the move happened **now**, with the existing commitment still running.
- **`disc_twin_recommit`**: the twin under a fresh commitment of the same type, term and payment. This is valid only from `end`.

Per-row figures are **rate-level only**. No dollar saving may be quoted until the **portfolio pass** has run:
1. aggregate per ARN;
2. re-run coverage greedily in AWS order (RI → EC2 Instance SP → Compute SP);
3. report the realised saving, the newly stranded $ per ARN with its end date, and the date the saving becomes realisable.

The pass needs one fact the row can't supply: **is there other eligible usage that can absorb freed commitment?** So every row is evaluated in two portfolio states:
- **ISO**: no other eligible usage;
- **ABS**: enough other eligible On-Demand usage exists, here the fixture's second m5.xlarge on OD in the same account and region.

---

#### 2. Row (a): m5.xlarge covered by a Compute Savings Plan

`commitment_follows = follows` for all four twins (Compute SP is family-, region- and OS-agnostic).

##### 2.1 Per-row rate level (Track C option B)

Twin SP rate = `OD_twin × (1 − d_C)`. Using one `d_C` for all twins is the ILLUSTRATIVE simplification.

| Twin | Twin SP rate $/h | × 730 | Row-level Δ vs 98.112 |
|---|---|---|---|
| m6i | 0.192 × 0.70 = 0.13440 | 98.1120 | **0.0000** |
| m7i | 0.2016 × 0.70 = 0.14112 | 103.0176 | **−4.9056** |
| m6a | 0.1728 × 0.70 = 0.12096 | 88.3008 | **+9.8112** |
| m7g | 0.1632 × 0.70 = 0.11424 | 83.3952 | **+14.7168** |

##### 2.2 Portfolio pass (fixed hourly commitment `C_a = 0.1344`)

Freed commitment per hour: `F = C_a − OD_twin·(1−d_C)`.

**m6a:** F = 0.1344 − 0.12096 = **0.01344 $/h**.
- **ISO.** The SP still bills 0.1344 × 730 = 98.112. The m6a is fully covered, and 0.01344 × 730 = **$9.8112/mo is unused commitment**. Realised saving = **$0.00** until `end`. Stranded $ to end = 0.01344 × 4,368 = **$58.71**.
- **ABS.** The freed 0.01344 $/h covers part of the OD m5 at its SP rate. It covers 0.01344 / 0.1344 = 0.1 m5-hours per hour, which would otherwise cost 0.1 × 0.192 = 0.0192 $/h at OD. Realised saving = 0.0192 × 730 = **$14.016/mo**, equal to ΔOD.
  - General form: `saving = F / (1 − d_absorber) × 730`.

**m7g:** F = 0.1344 − 0.11424 = 0.02016 $/h.
- ISO: realised **$0.00**. Unused **$14.7168/mo**. Stranded to end 0.02016 × 4,368 = **$88.06**.
- ABS: 0.02016 / 0.70 × 730 = **$21.024/mo** (= ΔOD).

**m6i:** F = 0. Realised **$0.00** in both states.

**m7i:** F = 0.1344 − 0.14112 = −0.00672 (the twin overflows the commitment).
- The commitment covers 0.1344 / 0.14112 = 0.95238 of each m7i hour. The rest, 0.047619 h × 0.2016 = 0.0096 $/h, bills at OD.
- New cost = (0.1344 + 0.0096) × 730 = 105.12 → **−$7.008/mo** in both states (= ΔOD, because the overflow is priced at OD).

##### 2.3 Re-commit at `end`

Valid only after 2027-06-01: twin Compute SP rate × 730 = the 2.1 column.
- m6a: $88.30/mo, saving **$9.81/mo** vs a re-commit on m5.
- m7g: $83.40/mo, saving **$14.72/mo** vs a re-commit on m5.

##### 2.4 Labels

- m6a row: `basis=compute_sp | term=1yr | payment=no_upfront | region=any | arn=…c0de | arn_end=2027-06-01 | twin_status=follows | twin_rate_source=ILLUSTRATIVE(d_C=0.30) | portfolio_state=ISO|ABS | od_source=awsstatic 2026-12-08T22:57:38Z | priced_as_of=2026-12-09`
- m7g row: the same label, plus `arch_compatible=asserted(assumed-for-arithmetic)`.

**Finding (a):** the per-row number (+9.81 for m6a) is **neither** realised answer: 0 if ISO, 14.02 if ABS.
- With full absorption at a uniform discount, the realised discounted saving equals the **OD-basis** saving.
- With no absorption it is zero until expiry.
- The per-row SP-rate saving is only the right number at re-commit time.

---

#### 3. Row (b): m5.xlarge covered by an EC2 Instance Savings Plan (m5, us-east-1)

`commitment_follows = strands` for **all four twins**. Every one is outside the m5 family, including m6i, the "free" twin on OD basis.

##### 3.1 Per-row rate level

The twin can't use this plan, so its "discounted" rate **today** is its OD rate (`disc_twin_as_committed`). A twin EC2 Instance SP rate exists only as a re-commit: `OD_twin × (1 − d_I)`.

##### 3.2 Portfolio pass (fixed `C_b = 0.1248 $/h` = $91.104/mo)

Stranded hourly commitment if nothing absorbs it: **0.1248 $/h**. Stranded commitment to `end` = 0.1248 × 4,368 = **$545.13**. That is the negative line M12 asks for.

| Twin | ISO: new cost = C_b·730 + OD_twin·730 | Δ vs 91.104 | ABS: other m5 OD absorbs the whole C_b (covers exactly one m5.xlarge-hour per hour, avoiding 0.192 × 730 = 140.16 of OD) | Δ |
|---|---|---|---|---|
| m6i | 91.104 + 140.160 = 231.264 | **−140.160** | 140.16 − 140.16 | **0.000** |
| m7i | 91.104 + 147.168 = 238.272 | **−147.168** | 140.16 − 147.168 | **−7.008** |
| m6a | 91.104 + 126.144 = 217.248 | **−126.144** | 140.16 − 126.144 | **+14.016** |
| m7g | 91.104 + 119.136 = 210.240 | **−119.136** | 140.16 − 119.136 | **+21.024** |

##### 3.3 Re-commit at `end`

Valid only after 2027-06-01. An EC2 Instance SP on the twin family, `(C_b − OD_twin·0.65) × 730`:

| Twin | Arithmetic | Δ $/mo |
|---|---|---|
| m6i | (0.1248 − 0.1248) × 730 | 0.00 |
| m7i | (0.1248 − 0.13104) × 730 | −4.56 |
| m6a | (0.1248 − 0.11232) × 730 | **+9.11** |
| m7g | (0.1248 − 0.10608) × 730 | **+13.67** |

##### 3.4 Labels and flags

- Label: `basis=ec2_instance_sp | family=m5 | region=us-east-1 | term=1yr | payment=no_upfront | arn_end=2027-06-01 | twin_status=stranded | stranded_usd_per_hr=0.1248 | stranded_usd_to_end=545.13 | twin_rate_source=OD(as_committed); ILLUSTRATIVE(d_I=0.35)(recommit) | portfolio_state=ISO|ABS`
- Flags (structured): `commitment_strands{arn, type=ec2_instance_sp, end=2027-06-01, usd_per_hr=0.1248}`.

**Finding (b):** moving off the family *now* costs **$119–147/mo more** in ISO, the opposite sign of the OD headline.
- In ABS the result collapses to ΔOD again.
- The honest recommendation is "**move at or after 2027-06-01**". Alternatively, move only if other m5 usage ≥ 1 m5.xlarge-equivalent will keep the plan full.

---

#### 4. Row (c): m5.xlarge covered by a Standard RI (regional, 1-yr, No Upfront)

`commitment_follows = strands` for all twins, because a Standard RI can't change family or generation. Size flexibility within m5 (Linux, shared tenancy, regional) still lets **any m5 size** absorb it.

##### 4.1 CUR shape today

- `DiscountedUsage` BoxUsage:m5.xlarge: 730 h, unblended **$0.00**, `reservation_effective_cost` = 86.8992.
- `RIFee` (`HeavyUsage:m5.xlarge`): unblended 86.8992. `reservation_unused_recurring_fee` = 0.

##### 4.2 Portfolio pass (fixed `C_c = 0.11904 $/h` = $86.8992/mo)

After the move, `RIFee` is unchanged but `unused_recurring_fee` = 86.8992 (ISO). Stranded to `end` = 0.11904 × 4,368 = **$519.97**.

| Twin | ISO Δ = −OD_twin × 730 | ABS Δ (another m5.xlarge-equivalent absorbs the RI) |
|---|---|---|
| m6i | **−140.160** | **0.000** |
| m7i | **−147.168** | **−7.008** |
| m6a | **−126.144** | **+14.016** |
| m7g | **−119.136** | **+21.024** |

##### 4.3 Re-commit at `end`

`(C_c − OD_twin·0.62) × 730`:

| Twin | Arithmetic | Δ $/mo |
|---|---|---|
| m6i | (0.11904 − 0.11904) × 730 | 0 |
| m7i | (0.11904 − 0.124992) × 730 | −4.35 |
| m6a | (0.11904 − 0.107136) × 730 | **+8.69** |
| m7g | (0.11904 − 0.101184) × 730 | **+13.03** |

##### 4.4 Extra exits that (b) doesn't have

- **Resale** on the RI Marketplace (EC2 Standard only, subject to the verified conditions). Whether a **No Upfront** RI can be listed is UNVERIFIED. Any proceeds are a sale, not a saving, so they are reported separately.
- **Convertible** RIs would be `exchangeable` (same region, equal-or-higher value, term unchanged). Not this row.

##### 4.5 Labels and flags

- Label: `basis=standard_ri | scope=regional | family=m5 | os=linux | tenancy=shared | term=1yr | payment=no_upfront | arn_end=2027-06-01 | twin_status=stranded | stranded_usd_to_end=519.97 | ri_resellable=UNVERIFIED(no_upfront) | twin_rate_source=OD(as_committed); ILLUSTRATIVE(d_R=0.38)(recommit) | portfolio_state=ISO|ABS`

**Cascade (c+a):** RIs apply first.
- If the absorbing m5 was previously covered by a Compute SP, the freed RI now covers it. That frees Compute SP dollars, which then look for their own absorber.
- The pass must therefore run all ARNs together in AWS order, not one ARN at a time.

---

#### 5. Summary ($/mo; positive = saving)

| Row | Twin | ΔOD (P1/P2) | Per-row rate level | Realised now, ISO | Realised now, ABS | Re-commit after end | Stranded $ to end (ISO) |
|---|---|---|---|---|---|---|---|
| (a) Compute SP | m6i | 0 | 0 | 0 | 0 | 0 | 0 |
| | m7i | −7.01 | −4.91 | −7.01 | −7.01 | −4.91 | 0 |
| | m6a | 14.02 | 9.81 | **0** | 14.02 | 9.81 | 58.71 (partial) |
| | m7g | 21.02 | 14.72 | **0** | 21.02 | 14.72 | 88.06 (partial) |
| (b) EC2 Instance SP | m6i | 0 | n/a (strands) | **−140.16** | 0 | 0 | 545.13 |
| | m7i | −7.01 | n/a | −147.17 | −7.01 | −4.56 | 545.13 |
| | m6a | 14.02 | n/a | **−126.14** | 14.02 | 9.11 | 545.13 |
| | m7g | 21.02 | n/a | **−119.14** | 21.02 | 13.67 | 545.13 |
| (c) Standard RI | m6i | 0 | n/a | −140.16 | 0 | 0 | 519.97 |
| | m7i | −7.01 | n/a | −147.17 | −7.01 | −4.35 | 519.97 |
| | m6a | 14.02 | n/a | **−126.14** | 14.02 | 8.69 | 519.97 |
| | m7g | 21.02 | n/a | **−119.14** | 21.02 | 13.03 | 519.97 |

All discounted columns are ILLUSTRATIVE (placeholder `d_C`, `d_I`, `d_R`). The ΔOD column uses verified OD rates.

Chosen twin per pipeline, under the gate and twin policy of the fixture (H2):
- P1/P2: **m6a** (m7g is gated unless asserted).
- P3: "**m6a at or after end; hold until then**" for (b) and (c). For (a), m6a now, with the realised saving conditional on absorption.

#### 6. Where it breaks

1. **The per-row answer depends on portfolio state.** The same row is worth 0, 9.81 or 14.02 (a), or −126 vs +14 (b, c), depending on whether *other* rows can absorb the freed commitment. A row-local engine cannot produce a correct number. The pass is mandatory, and the report must state which state it assumed. Partial absorption gives anything in between: `saving = α · F / (1 − d_absorber)`, with absorber discounts that differ per type.
2. **Savings are mostly realisable only at renewal.** For family-locked commitments the honest P3 output is a *date* (`arn_end`) plus `disc_twin_recommit`, not a present-month saving. Showing the OD saving on a stranded row is the credibility killer named in Track E brainstorm #2.
3. **Flat-CSV input can't see coverage.** In the fixture (H2), the SP-covered m5 merges with the OD m5 into one flat row (1,460 h at OD $). The `SavingsPlanNegation` lands on a separate, non-attributable row. Flat input gives no ARN, no type, no term and no end date, so `commitment_follows` is unknowable. Only `reconstructed_default` (portfolio defaults) is possible, and it should be labelled as such or omitted.
4. **Negation rows aren't attributable to a resource.** The negation is aggregated per ARN, hour, usage type and AZ. Per-resource discounted cost must come from `savings_plan_savings_plan_effective_cost` on the covered row. Never apportion the negation.
5. **Partial-hour coverage and hourly granularity.** The commitment is hourly and does not carry over. With monthly-granularity CUR (the fixture), a commitment that is 100% used *on average* can be 60% used at night and spilling to OD by day. ISO/ABS then needs hourly data. On daily or monthly data, downgrade P3 confidence and use min-day/24 as Track C suggests.
6. **Upfront amortisation.** These rows are No Upfront. With All or Partial Upfront:
   - the "freed" commitment is a sunk amortised charge (`unused_amortized_upfront_fee_for_billing_period`);
   - realised ISO saving is still 0, but the stranded $ split moves between `Fee`/`RIFee`;
   - a resale recovers upfront minus the 12% fee. That is cash, not run-rate.
   - Amortised and billed bases diverge month by month, so pick one per report.
7. **One discount per plan type is wrong.** Real Compute SP rates differ per instance type. m6a and m7g can carry different % than m5, so "freed commitment" isn't simply `ΔOD × (1−d)`. Rates must come from the offer file per twin SKU.
8. **Double counting with the RI/SP-candidate flag** (OPEN-COMMITMENT-MODELING).
   - The candidate flag on the OD m5 (the ABS absorber) and the twin saving both use the same freed commitment. If the absorber's hours are counted as "uncovered → buy a commitment" *and* as "absorbs freed SP", the saving is counted twice.
   - Rule: run the candidate flag **after** the portfolio pass and on the **twin** family (Track C 2.10 step 6).
9. **Cascades across ARNs.** RI → EC2 Instance SP → Compute SP ordering means one move re-shuffles every plan below it. Single-ARN reasoning undercounts or overcounts.
10. **Member-account CUR.** Org-level commitments float across accounts. A member export shows only its own data, so ISO/ABS can't be decided. The pass must refuse, or at least label the result `payer_view_missing`.
11. **Convertible/resale exits** change the stranded $. A Convertible RI is exchangeable (true-up); a Standard RI may be resellable. Neither is a saving on the run-rate. These need their own columns, never netted into P3.

`[INFERENCE]` throughout §6, built on the verified rules in §0.2.


---

### H2 — Synthetic "same month, two shapes" fixture

Date: 2026-12-09. Design artifact, not engine code. Everything here is **synthetic**:
- account IDs `111122223333` (payer and member) and `444455556666` (member);
- invented resource IDs (`i-0f1e2d3c4b5a6000N`, `vol-0a1b2c3d4e5f6000N`, …);
- invented SP ARN, Marketplace product code and descriptions.

No customer data was used or consulted. This is the fixture Track E §6 asks for, plus the Pipeline-3 context from H1 and the coverage buckets from H3.

#### 1. Files

| File | What |
|---|---|
| `fixture/fixture_flat.csv` | 34 rows. Columns exactly `Service,Region,Custom Usage Type,Description,Usage Quantity,Cost ($)` |
| `fixture/fixture_cur2.csv` | 38 rows. CUR 2.0 snake_case, monthly granularity, with resource IDs (INCLUDE_RESOURCES on) |
| `fixture/fixture_expected.csv` | 72 rows: one per flat row (`shape=flat`) and one per CUR row (`shape=cur`) |
| `H2-fixture-design.md` | this document |

The generator and verifier were throwaway scripts kept in `/tmp/fixture_build/`, outside the fixture directory, and run with `python3 -I`. They are not deliverables.

#### 2. Conventions

- **Billing period:** 2026-11 (`bill_billing_period_start_date = 2026-11-01T00:00:00Z`). Usage start/end is 2026-11-01 → 2026-12-01.
- **Hours:** every always-on resource uses **730 h**. This is the AWS calculator convention used across the research; a real 30-day November has 720 h. The fixture deliberately ignores that difference, and a real export would not.
- **Region:** us-east-1 only. Usage types carry **no** `USE1-` prefix; Track A F18 says us-east-1 may appear "USE1 (or no prefix)". The flat `Region` is the long name "US East (N. Virginia)". Rows with a blank `product_region_code` (SP fee, support, Marketplace, tax, credit, discount) show `Global` on flat. That is a fixture convention; the real flat export's convention is unknown.
- **Cost basis of both shapes: unblended, as billed.**
  - Each flat `Cost ($)` = Σ `line_item_unblended_cost` of its CUR rows.
  - This is a stated **assumption** about the flat export. Track A F23/F24 and Track E R1 say the real flat basis is unknown.
  - SP-covered usage therefore appears at OD in the twinnable bucket, cancelled by the negation in the commitment-ledger bucket (see H3).
- **Flat aggregation key:** (product long name, region long name, usage type, description). The flat file has no account, resource, operation or line-item-type column. Consequences built into the fixture:
  - the OD m5 and the SP-covered m5 share a description, so they **merge** into one flat row (F01, 1,460 h);
  - the Windows m5 (other account, operation `RunInstances:0002`) stays separate only because its description says "Windows";
  - three gp2 volumes in two accounts merge into F09 (2,450 GB-Mo);
  - two snapshots merge into F11.
- **Rounding:** each CUR row cost = round(qty × rate, 2). Flat = exact sum of cents. Expected savings are carried at 4 dp, so per-resource points add up exactly to flat points.
- **CUR 2.0 `product` map:** stored as a JSON string. Key spellings such as `operating_system` and `database_engine` are **UNVERIFIED** (Track A F3); they are placeholders.
- **Strings not documented by AWS** are marked `USAGE_TYPE_UNVERIFIED` in the caveats:
  - `CPUCredits:t3`, `ExtendedSupport:Yr1-Yr2:PostgreSQL12`, `RDS:GP2-Storage`, `NodeUsage:cache.r7g.large`, `PublicIPv4:*`;
  - the SP fee usage type, the support `Dollar` usage type, and the `EBS:VolumeUsage.gp3a` code (invented on purpose; see F12).

#### 3. Rates used

"VERIFIED" means an official AWS page or AWS's own pricing JSON, as cited in the research file or fetched today. Anything else is labelled ILLUSTRATIVE, and its numbers are **not** AWS prices.

| Item | Rate used | Label | URL / note |
|---|---|---|---|
| m5.xlarge Linux | $0.192/h | VERIFIED | https://b0.p.awsstatic.com/pricing/2.0/meteredUnitMaps/ec2/USD/current/ec2-ondemand-without-sec-sel/US%20East%20(N.%20Virginia)/Linux/index.json (pub. 2026-12-08T22:57:38Z), Track B §3.2 |
| m6a.xlarge Linux (twin) | $0.1728/h | VERIFIED | same |
| m6i.xlarge / m7i.xlarge Linux (rejected twins) | $0.192 / $0.2016 | VERIFIED | same |
| m6g.xlarge Linux | $0.154/h | VERIFIED | same |
| m7g.xlarge (H1 only) | $0.1632/h | VERIFIED | same |
| t3.medium / t3a.medium / t4g.medium | $0.0416 / $0.0376 / $0.0336 | VERIFIED (Track B §3.2 table, same JSON) | same |
| m5d.xlarge / m7gd.xlarge | $0.226 / $0.2136 | VERIFIED (Track B §3.2) | same |
| m5.xlarge **Windows** / m6i / m6a / m7i Windows | $0.376 / $0.376 / $0.3568 / $0.3856 | VERIFIED (fetched today, same publication 2026-12-08T22:57:38Z) | https://b0.p.awsstatic.com/pricing/2.0/meteredUnitMaps/ec2/USD/current/ec2-ondemand-without-sec-sel/US%20East%20(N.%20Virginia)/Windows/index.json |
| T2/T3 Unlimited CPU credit, Linux | $0.05/vCPU-h | VERIFIED | https://aws.amazon.com/ec2/pricing/on-demand/ |
| gp2 | $0.10/GB-mo | VERIFIED (us-east-1) | https://docs.aws.amazon.com/emr/latest/ManagementGuide/emr-plan-storage-compare-volume-types.html |
| gp3 storage / IOPS > 3,000 / throughput > 125 MiB/s | $0.08 / $0.005 / **$0.04** | VERIFIED (us-east-1; $0.04 per the correction banners) | same EMR page; https://aws.amazon.com/ebs/pricing/ (the $0.06 there is an unnamed-region example) |
| EBS snapshot standard | $0.05/GB-mo | VERIFIED (pricing-page example) | https://aws.amazon.com/ebs/pricing/ |
| "gp3a" line (F12) | $0.08/GB-mo | **ILLUSTRATIVE**: invented usage-type string; the real gp3a billing model has no baseline and tiers | — |
| Public IPv4 (in-use and idle) | $0.005/h | VERIFIED (applies in all commercial regions) | https://aws.amazon.com/vpc/pricing/ |
| NAT gateway hour / GB processed | $0.045 / $0.045 | **ILLUSTRATIVE for us-east-1**: VERIFIED only as the US East (Ohio) example | https://aws.amazon.com/vpc/pricing/ |
| Data transfer out to internet | $0.09/GB | **ILLUSTRATIVE** (not on any fetched page; 100 GB free tier ignored) | — |
| Inter-AZ / regional data transfer | $0.01/GB | **ILLUSTRATIVE** | — |
| RDS PostgreSQL db.m5.large Single-AZ | $0.178/h | **ILLUSTRATIVE** (RDS rate table not extractable) | https://aws.amazon.com/rds/postgresql/pricing/ (no value in static text) |
| RDS Extended Support, PostgreSQL 12, years 1–2 | $0.100/vCPU-h × 2 vCPU | VERIFIED as composite: $0.100 is the PG 12 Ohio example (window 2025-03-01 → 2027-02-28); the same $0.100/vCPU-h is shown for a US East (N. Virginia) PG 11 db.r5.large example | https://aws.amazon.com/rds/postgresql/pricing/ |
| RDS gp2 storage | $0.115/GB-mo | **ILLUSTRATIVE** (RDS storage rates UNVERIFIED, Track C §2.4) | — |
| ElastiCache cache.r7g.large | $0.1752/h | VERIFIED as an N. Virginia example price; the page doesn't name the engine, so treating it as Redis OSS is an assumption | https://aws.amazon.com/elasticache/pricing/ |
| Valkey vs other engines, node-based | −20% | VERIFIED | https://aws.amazon.com/elasticache/pricing/ |
| S3 Standard storage / Tier-1 requests | $0.023/GB-mo / $0.005 per 1k | **ILLUSTRATIVE** (S3 per-GB rates UNVERIFIED, Track D) | — |
| CloudWatch Logs ingestion | $0.50/GB | **ILLUSTRATIVE** (figure appears on https://aws.amazon.com/cloudwatch/pricing/, but no region is named) | — |
| CloudWatch metric | $0.30/metric-mo | **ILLUSTRATIVE** | — |
| Lambda duration x86 | $0.0000166667/GB-s | VERIFIED (US East N. Virginia) | https://aws.amazon.com/lambda/pricing/ |
| Lambda requests | $0.20/M | **ILLUSTRATIVE** | — |
| Compute SP rate for m5.xlarge | $0.1344/h (= 0.192 × 0.70) | **ILLUSTRATIVE** (see H1 §0.3) | — |
| Support, Marketplace, Tax, Credit, Discount amounts | $100 / $29 / $45 + $10 / −$50 / −$20 | **Synthetic amounts** (not rates) | — |

#### 4. Row catalogue (flat row ← CUR rows)

| Flat | CUR rows | What it exercises | Bucket | Status (flat / CUR) |
|---|---|---|---|---|
| F01 | C01 (OD), C02 (SavingsPlanCoveredUsage) | m5.xlarge on-demand plus an m5 covered by a Compute SP. They merge on flat. | twinnable | optimized → m6a.xlarge |
| F02 | C03 SavingsPlanNegation (−730 h, −140.16, no resource ID) | negation that can't be attributed | commitment_ledger | passthrough(commitment_ledger) |
| F03 | C04 SavingsPlanRecurringFee 98.11 | SP fee (fully used) | commitment_ledger | passthrough(commitment_ledger) |
| F04 | C05 m6g.xlarge | already on Graviton (cheapest M Graviton) | twinnable | already-optimal |
| F05 | C06 t3.medium | burstable instance-hours | twinnable | optimized → t3a.medium |
| F06 | C07 CPUCredits:t3 120 vCPU-h | T-family credits | twinnable | passthrough(burstable_credit_addback) |
| F07 | C08 m5d.xlarge | local NVMe (D-BUNDLE) | twinnable | already-optimal (bundle); m7gd gated |
| F08 | C09 Windows m5.xlarge (account 4444…) | Windows, licence-included, no Graviton | twinnable | optimized → m6a.xlarge (Windows) |
| F09 | C10 100 GiB, C11 350 GiB, C12 2,000 GiB gp2 | per-volume sizes unknown on flat | twinnable | optimized → gp3 (range on flat, point on CUR) |
| F10 | C13 gp3 500 GiB | already gp3 | twinnable | already-optimal (gp3a advisory) |
| F11 | C14, C15 snapshots | snapshots | no_twin_yet | passthrough(no_rule_yet) |
| F12 | C16 `EBS:VolumeUsage.gp3a` (invented code) | unrecognised usage type | unclassified | passthrough(unrecognized_usage_type) |
| F13 | C17 RDS PostgreSQL db.m5.large | RDS instance; anchor `rds_optimize` compute=false | twinnable | passthrough(dimension_disabled) |
| F14 | C18 Extended Support PG 12, 1,460 vCPU-h | ES charge line | twinnable | optimized → major-version upgrade (≥15) |
| F15 | C19 RDS gp2 200 GiB | RDS storage | twinnable | gated(twin_rate_unverified) |
| F16 | C20 ElastiCache Redis OSS cache.r7g.large | Redis OSS → Valkey | twinnable | gated(engine_change_needs_assertion) |
| F17–F18 | C21–C22 NAT hours / bytes | NAT gateway | network_transfer | passthrough(architecture_dependent) |
| F19–F20 | C23–C24 data transfer out / regional | data transfer | network_transfer | passthrough(architecture_dependent) |
| F21–F22 | C25–C26 public IPv4 in-use / idle | public IPv4 | network_transfer | passthrough(architecture_dependent) |
| F23–F24 | C27–C28 S3 storage / requests | S3 | usage_priced | passthrough(usage_priced) |
| F25–F26 | C29–C30 CloudWatch logs / metrics | CloudWatch | usage_priced | passthrough(usage_priced) |
| F27–F28 | C31–C32 Lambda GB-s / requests | Lambda | usage_priced | passthrough(usage_priced) |
| F29 | C33 Fee, AWSSupportBusiness | Support | not_a_resource | passthrough(not_a_resource) |
| F30 | C34 billing entity "AWS Marketplace" | Marketplace | not_a_resource | passthrough(marketplace) |
| F31–F32 | C35–C36 Tax (EC2, RDS) | Tax | not_a_resource | passthrough(tax) |
| F33 | C37 Credit −50 | Credit | adjustments | passthrough(adjustment) |
| F34 | C38 Discount −20 | EDP/private-rate style Discount line | adjustments | passthrough(adjustment) |

#### 5. Decision policy encoded in `fixture_expected.csv`

##### 5.1 Statuses

| Status | Meaning |
|---|---|
| `optimized` | A valid twin or action with a saving ≥ the D-NOISE threshold ($1/mo); counted in the headline |
| `already-optimal` | Every valid twin costs the same or more, or the row is a local-NVMe bundle |
| `passthrough(reason)` | Closed reason codes: `commitment_ledger`, `burstable_credit_addback`, `no_rule_yet`, `unrecognized_usage_type`, `dimension_disabled`, `architecture_dependent`, `usage_priced`, `not_a_resource`, `marketplace`, `tax`, `adjustment` |
| `gated` | A twin exists but a gate blocks it (rate unverified, engine change needs an assertion). Not counted. In the blueprint's 3-status model this is `passthrough(<gate reason>)` (see H3). |

**Gated potential** (`gated_twin`, `gated_potential_usd`) is display-only and **never** included in savings totals (Track E acceptance check 3). It also appears on optimized and already-optimal rows when a cheaper twin was rejected by the ARM gate:
- m5 → m6g;
- t3 → t4g;
- m5d → m7gd (`arch_compatible` unknown → not emitted).

##### 5.2 Twin policy (fixture assumptions)

- Rank all valid **same-arch** twins by verified OD price. AMD 6th gen (SMT) counts as an equivalent x86 twin (Track B C2), and -flex is excluded.
- So m5 → **m6a**:
  - m6i is a $0 tie;
  - m7i costs more;
  - m7a/m8a cost more and have no SMT.
- Under a **same-vendor-only** policy (Track E demo scope), F01 and F08 would be `already-optimal` (m6i ties).
- **Windows:** priced with Windows rates; Graviton is hard-blocked (WINDOWS_NO_GRAVITON).
- **T-family:** twin the instance-hours only. Credits are carried unchanged as an add-back. The t3a credit rate is UNVERIFIED, so the t3 rate is used. Credits are $6.00 / $30.37 = 20% of instance cost, which is below the ~50% "sustained" flag.
- **m5d:** m6id costs +5% and an EBS add-back is not equivalent, so `already-optimal (bundle)` (Track B §3.6).
- **gp2 → gp3, CUR:** each volume is provisioned to match gp2 *sustained* IOPS and throughput (Track B E1 and the verification report):

  | Volume | Matched gp3 | gp2 | Saving |
  |---|---|---|---|
  | 100 GiB | 8.00 + 3 MiB/s × 0.04 = **8.12** | 10.00 | **1.88** |
  | 350 GiB | 28.00 + 125 MiB/s × 0.04 = **33.00** | 35.00 | **2.00** |
  | 2,000 GiB | 160.00 + 3,000 IOPS × 0.005 + 125 × 0.04 = **180.00** | 200.00 | **20.00** |

  Point total **23.88**.
- **gp2 → gp3, flat:** band [4.9%, 20%] of $245.00 = **[12.005, 49.00]**.
  - 4.9% is a floor just under Track B's ≈5% minimum (4.97% at 334 GiB).
  - The band assumes no volume < 6 GiB, where strict 128 MiB/s matching costs more than the 20% storage saving, and no burst matching on 170–250 GiB volumes.
- **RDS Extended Support:** saving = 100% of the ES line ($146.00). Confidence needs-review, effort medium (Track C §2.5).
- **Confidence by data richness (Track A §5):**
  - gp2 is `automatic` per volume on CUR (L3) and `safe` on flat (L1).
  - Windows and t3 are `safe` on CUR and `needs-review` on flat: OS comes from Description, and credits can't be joined.
  - Linux m5 is `safe` on both.
- **Effort:** the Cost Optimization Hub scale is used as a floor (the decision is still open across B/D/E):
  - gp2 → gp3 `low`;
  - EC2 Intel → AMD with Nitro v2 → v4 `medium`;
  - ES major upgrade `medium`.

##### 5.3 Caveat codes

| Code | Meaning |
|---|---|
| `VENDOR_SWITCH_AMD` | Intel → AMD twin |
| `NITRO_V2_TO_V4_DRIVERS` | ENA/NVMe driver check for an older AMI |
| `OS_FROM_DESCRIPTION` | OS parsed from Description text (flat) |
| `FLAT_COVERAGE_INVISIBLE` | Covered and OD usage merged on flat |
| `COMMITMENT_COVERED_P3_PENDING` | OD-basis saving only; P3 per H1 |
| `RATE_ILLUSTRATIVE_COMMITMENT` | Commitment rate is ILLUSTRATIVE |
| `NEGATION_NOT_ATTRIBUTABLE` | Negation can't be tied to a resource |
| `WINDOWS_NO_GRAVITON` | Graviton hard-blocked for Windows |
| `BURSTABLE_CREDITS_CARRIED` | T-family credits carried unchanged |
| `T3A_CREDIT_RATE_UNVERIFIED` | t3a credit rate not verified |
| `CREDITS_NOT_JOINABLE_FLAT` | Credits can't be joined to an instance on flat |
| `LOCAL_NVME_BUNDLE` | Local-NVMe bundle |
| `ARCH_UNKNOWN_GRAVITON_GATED` | Graviton twin blocked: arch unknown |
| `GP2_PERF_MATCHED` | gp3 provisioned to gp2 sustained performance |
| `FLAT_SIZE_UNKNOWN_RANGE` | Per-volume size unknown on flat, so a range |
| `GP3A_ADVISORY` | gp3a advisory only |
| `SNAPSHOT_ARCHIVE_ADVISORY` | Snapshot archive advisory only |
| `UNKNOWN_USAGE_TYPE` | Usage type not recognised |
| `ANCHOR_DISABLED` | Dimension anchor is off |
| `ENGINE_VERSION_GATE` | Engine version gate applies |
| `ES_MAJOR_UPGRADE_REQUIRED` | Extended Support exit needs a major upgrade |
| `ES_RATE_REGION_NOTE` | ES rate verified as a composite across regions |
| `RATE_UNVERIFIED` | Twin rate not verified |
| `RATE_ILLUSTRATIVE` | Row cost uses an illustrative rate |
| `ENGINE_CHANGE_VALKEY` | Redis OSS → Valkey engine change |
| `NAT_ENDPOINT_ADVISORY` | NAT vs endpoint advisory |
| `IDLE_IPV4_ADVISORY` | Idle public IPv4 advisory |
| `S3_CLASS_ADVISORY` | S3 storage class advisory |
| `LOG_CLASS_ADVISORY` | CloudWatch Logs class advisory |
| `LAMBDA_ARM64_ADVISORY_GATED` | Lambda arm64 advisory, gated |
| `BELOW_NOISE_THRESHOLD` | Below the D-NOISE threshold |
| `USAGE_TYPE_UNVERIFIED` | Usage-type string not documented by AWS |
| `AMOUNT_SYNTHETIC` | Synthetic amount |
| `CREDIT_NOT_ALLOCATED` | Credit not allocated to rows |
| `DISCOUNT_NOT_APPLIED_TO_TWIN` | Discount not applied to the twin price |

##### 5.4 Columns of `fixture_expected.csv`

`shape, row_ref, maps_to_flat, service, usage_type, cost_usd, coverage_bucket, status, status_reason, chosen_twin, savings_kind (range|point|none), expected_od_savings_low, expected_od_savings_high, gated_twin, gated_potential_usd, confidence, effort, caveat_codes, data_richness (L1_flat | L3_cur_resources)`

On CUR rows low = high (a point). On flat F09, low < high.

#### 6. Verification result (run 2026-12-09, `python3 -I /tmp/fixture_build/verify.py`)

| Check | Result |
|---|---|
| Σ flat `Cost ($)` = Σ CUR `line_item_unblended_cost` | **$1,947.06 = $1,947.06** PASS |
| Every CUR row aggregates to its flat row (service, region, usage type, description, Σ qty, Σ cost) | 34/34 PASS |
| Σ bucket totals = input total, to the cent (flat and CUR) | PASS; bucket totals identical across shapes |
| Flat savings range contains the CUR point, per flat row and in total | PASS |
| Gated potential identical across shapes (display only) | $95.9512 both, PASS |
| Amortized total by the official per-line-item-type recipe | $1,947.06 (equals billed because the SP is 100% used) |

**Bucket totals (both shapes):**

| Bucket | $ |
|---|---|
| twinnable | 1,580.41 |
| no_twin_yet | 25.00 |
| usage_priced | 61.40 |
| network_transfer | 176.30 |
| commitment_ledger | −42.05 (−140.16 negation + 98.11 fee) |
| not_a_resource | 184.00 |
| adjustments | −70.00 |
| unclassified | 32.00 |
| **Total** | **1,947.06** |

**Headline OD-basis savings:**

- **CUR: $214.848**, made up of:

  | Item | $ |
  |---|---|
  | m5 OD → m6a | 14.016 |
  | m5 SP-covered → m6a | 14.016 |
  | t3 → t3a | 2.92 |
  | Windows m5 → m6a | 14.016 |
  | gp2 → gp3 (1.88 + 2.00 + 20.00) | 23.88 |
  | RDS Extended Support | 146.00 |

- **Flat: [$202.973, $239.968]**, which contains the CUR figure. The only range row is gp2 F09 [12.005, 49.00].
- 14.016 of the CUR headline sits on an SP-covered row. It is labelled `COMMITMENT_COVERED_P3_PENDING`; per H1, under P3 it realises $0 (ISO) or $14.016 (ABS).
- Excluded **gated potential: $95.9512**:

  | Twin | $ |
  |---|---|
  | m6g ×2 | 55.48 |
  | t4g | 5.84 |
  | m7gd | 9.052 |
  | Valkey | 25.5792 |

  RDS gp3 has no $ because its rate is unverified.

**Coverage (CUR, over gross positive spend $2,157.22):**
- **actionable** (status optimized or already-optimal) **$1,293.57 = 60.0%**;
- **classified** (everything except `unclassified`) **$2,125.22 = 98.5%**.

#### 7. Known limitations of the fixture

- The flat file's real provenance and cost basis are unknown (Track A F23/F24). The fixture *defines* flat = unblended aggregation by (service, region, usage type, description). A real export could hide the negation or merge differently.
- All usage is monthly and steady (730 h), so partial-hour commitment effects (H1 §6.5) can't appear.
- There are no RI rows; H1 row (c) covers RIs on paper. A second fixture variant should add `DiscountedUsage` + `RIFee`.
- There is no `net_*` column and no discount map. The Discount line is the "manual discount compatibility" form (Track A F14). Per H3 §3, a net-column variant must not also carry Discount lines.
- RDS, ElastiCache, NAT, data-transfer, S3, CloudWatch and Lambda-request rows use ILLUSTRATIVE rates. They are all passthrough or gated, so no headline savings depend on them except the RDS ES row, whose rate is verified as a composite.


---

### fixture/fixture_flat.csv

Full text: [tests/corpus/synthetic_month/fixture_flat.csv](tests/corpus/synthetic_month/fixture_flat.csv) (identical).

---

### fixture/fixture_cur2.csv

Full text: [tests/corpus/synthetic_month/fixture_cur2.csv](tests/corpus/synthetic_month/fixture_cur2.csv) (identical).

---

### fixture/fixture_expected.csv

Full text: [tests/corpus/synthetic_month/fixture_expected.csv](tests/corpus/synthetic_month/fixture_expected.csv) (identical).

---

### H3 — Coverage taxonomy (D-COVERAGE / OPEN-COVERAGE-GAPS)

Date: 2026-12-09. Design proposal, not engine code. This builds on Track D §5.2 (8 buckets, two axes: *bucket* = what kind of line, *status* = what we claim) and Track A §4 (the official amortized-cost recipe per line-item type). It is applied to the H2 fixture in §6.

#### 1. The enum (definition only)

```python
from enum import Enum


class CoverageBucket(str, Enum):
    """Every input line lands in exactly one bucket. Sum of signed amounts over all buckets == input total."""

    TWINNABLE = "twinnable"
    # Resource usage line (Usage / DiscountedUsage / SavingsPlanCoveredUsage) whose service + usage-type family has a rule
    # in the active rule-set version (twin or bill-provable action, e.g. gp2->gp3, EC2 same-arch, RDS Extended Support).

    NO_TWIN_YET = "no_twin_yet"
    # Resource usage line (identifiable provisioned thing: instance, node, volume, snapshot, cluster) with no rule yet
    # (OpenSearch, Redshift, MSK, snapshots, Spot, Dedicated Host, ODCR unused). Reason distinguishes intentional vs defect.

    USAGE_PRICED = "usage_priced"
    # Managed-service usage priced per request / GB-s / GB-month / metric, with no provisioned size knob
    # (S3, CloudWatch, Lambda, DynamoDB on-demand, KMS, Route 53 queries, API Gateway, SQS/SNS). Advisory only.

    NETWORK_TRANSFER = "network_transfer"
    # Traffic- or topology-priced networking: data transfer (all directions), NAT hours + processing, public IPv4,
    # VPC endpoints, Transit Gateway, inter-AZ. No twin without an architecture change; advisory only.

    COMMITMENT_LEDGER = "commitment_ledger"
    # Commitment bookkeeping lines that are not resource usage: SavingsPlanNegation, SavingsPlanRecurringFee,
    # SavingsPlanUpfrontFee, RIFee, Fee carrying a reservation ARN. Feeds the Pipeline-3 portfolio pass; never a saving.

    NOT_A_RESOURCE = "not_a_resource"
    # Spend that is real but not optimizable by a twin: Tax, Support, Marketplace / non-AWS billing entity,
    # FlatRateSubscription, non-reservation Fee (registration, one-off), professional services.

    ADJUSTMENTS = "adjustments"
    # Signed corrections to other lines: Credit, Refund, Discount, BundledDiscount, EDP/private-rate effects
    # (Discount lines or the synthetic net-minus-gross line, see section 3). Never optimized; never allocated to twins.

    UNCLASSIFIED = "unclassified"
    # Anything the classifier cannot place (unknown usage type, unknown line-item type, parse failure).
    # Defect-kind; must be surfaced loudly and should trend to 0. Counted in totals, excluded from "classified coverage".
```

One-line contract per bucket:

| Bucket | Contract |
|---|---|
| `TWINNABLE` | A rule exists, so the row **must** end in `optimized`, `already-optimal`, `gated` or `passthrough(<gate / anchor reason>)`. It never silently has no status. |
| `NO_TWIN_YET` | It is a resource, but no rule applies, so `passthrough(no_rule_yet | spot | dedicated_host | capacity_reservation …)`. Moving a family into `TWINNABLE` is a rule-set change. |
| `USAGE_PRICED` | `passthrough(usage_priced)`. Advisory flags (Lambda arm64, log class, S3 class) are allowed but carry no $ in the headline. |
| `NETWORK_TRANSFER` | `passthrough(architecture_dependent)`. Advisory flags (NAT vs endpoint, idle IPv4) are allowed but carry no $ in the headline. |
| `COMMITMENT_LEDGER` | `passthrough(commitment_ledger)`. It carries ARN, type, term and end date. Its $ only ever changes through the Pipeline-3 portfolio pass (H1). |
| `NOT_A_RESOURCE` | `passthrough(not_a_resource | tax | marketplace | support)`. Shown as its own subtotal. Support may be shown as a % of spend. |
| `ADJUSTMENTS` | `passthrough(adjustment)`. The sign is kept and the amount is never netted into resource rows (see §2). |
| `UNCLASSIFIED` | `passthrough(unclassified | unrecognized_usage_type)`. Defect-kind. The run reports its $ and count. |

**Deliberate deviation from Track D B5.** `DiscountedUsage` and `SavingsPlanCoveredUsage` are **resource usage**. They are bucketed by service family like `Usage`, not into the ledger. Otherwise:
- every commitment-covered instance would be un-twinnable, and
- D-COVERAGE's "each resource has a status" would fail for exactly the rows finance cares about.

These rows carry `commitment_arn` / `commitment_kind` / `commitment_follows` for Pipeline 3. Only the *offsetting and fee* lines go to the ledger.

#### 2. Sign rules

1. Every amount keeps the sign it has in the input. Nothing is `abs()`'d, and no line is netted into another line.
2. **Negative by nature:**
   - `Credit`, `Refund`, `Discount`, `BundledDiscount`;
   - the synthetic EDP/private-rate line (net − gross);
   - `SavingsPlanNegation` (usage amount negative as well).
3. **Positive by nature:**
   - Usage, `DiscountedUsage` (it can be $0 on the billed basis), `SavingsPlanCoveredUsage`;
   - SP and RI fees, Tax, Support, Marketplace.
4. **Anomalies:** a positive Credit or Refund, a negative Tax, or a negative Usage row other than `SavingsPlanNegation`.
   - The line stays in its bucket with its sign.
   - It gets the caveat `SIGN_ANOMALY`.
   - It is never re-signed. A tax refund, for example, may legitimately be negative.
5. Savings are always **≥ 0 per chosen action** in the headline. A twin that costs more is not chosen; a stranded commitment is reported as its own negative P3 line (H1). Credits and adjustments never reduce a row's savings. They appear in a footer:
   - "adjustments of $X offset Y% of the bill";
   - plus, for percentage-style EDP, a note that twin prices are shown **before** the program discount (`DISCOUNT_NOT_APPLIED_TO_TWIN`).

   Applying the effective EDP % to the twin price as well (Track D §5.2 rule 4) is allowed only when the net columns prove a uniform %.
6. Coverage percentages use **gross positive spend** as the denominator (Σ of positive amounts). This stops credits from inflating them.

#### 3. Cost basis for reconciliation

One declared basis per run. It is stamped in the report header and on every row (D-PRICING).

| Basis | When | Ledger identity |
|---|---|---|
| **`billed_net`** (default) | CUR with `line_item_net_unblended_cost` present **and no** separate Discount line items | Σ `line_item_net_unblended_cost` over all rows = invoice-level total. Add one synthetic `ADJUSTMENTS` row `edp_private_rate_effect = Σ(net − gross)` so resource rows can stay at gross for twin pricing. |
| **`billed_gross`** | CUR without net columns, or with "manual discount compatibility" (discounts arrive as separate `Discount` lines, Track A F14) | Σ `line_item_unblended_cost` over all rows, Discount lines included. **Never** combine net columns *and* Discount lines: that double-counts the discount. |
| **`flat_as_exported`** | 6-column flat CSV | Σ `Cost ($)`. Whether this is unblended, amortized or net is **unknown** (Track A F23/F24), and the report must say so. |
| `amortized` (second column only) | CUR | Official per-line-item-type recipe (Track A §4): covered usage → effective cost; Negation and UpfrontFee → 0; RecurringFee → unused commitment; RIFee → unused amortized + unused recurring; Fee with reservation ARN → 0. Same identity: Σ = billed total when commitments are fully used. Otherwise it differs by the amortisation timing of upfront fees, which must be disclosed. |

On the billed basis, an SP-covered resource appears at OD in `TWINNABLE`, and the matching negation (−OD) plus the recurring fee appear in `COMMITMENT_LEDGER`. On the amortized basis the same resource appears at its SP effective cost and the ledger holds only unused commitment. Both bases reconcile; mixing them in one total is forbidden.

**Invariant:** `Σ_bucket Σ_rows signed_amount == input_total` to the cent, on the declared basis. The report shows five subtotals:
- gross resource usage: `TWINNABLE` + `NO_TWIN_YET` + `USAGE_PRICED` + `NETWORK_TRANSFER`;
- commitment ledger;
- not-a-resource;
- adjustments;
- unclassified.

#### 4. Mapping: CUR line-item type → bucket

Line-item types are as listed on https://docs.aws.amazon.com/cur/latest/userguide/table-dictionary-cur2-line-item.html and https://docs.aws.amazon.com/cur/latest/userguide/Lineitem-columns.html (Track A, `_verified-so-far`). EDP/private-rate is **not** a line-item type (Track A F14).

| `line_item_line_item_type` | Bucket | Notes |
|---|---|---|
| `Usage` | **by service family**, §4.1 | — |
| `DiscountedUsage` (RI-covered) | **by service family**, §4.1 | Unblended $0 on the billed basis; amortized = `reservation_effective_cost`. Carries `reservation_reservation_a_r_n`. |
| `SavingsPlanCoveredUsage` | **by service family**, §4.1 | Unblended = OD equivalent; amortized = `savings_plan_savings_plan_effective_cost`. |
| `SavingsPlanNegation` | `COMMITMENT_LEDGER` | Aggregated per ARN, hour, usage type and AZ; not attributable to a resource. Negative. |
| `SavingsPlanUpfrontFee` | `COMMITMENT_LEDGER` | Amortized → 0. |
| `SavingsPlanRecurringFee` | `COMMITMENT_LEDGER` | Amortized → unused commitment. |
| `RIFee` | `COMMITMENT_LEDGER` | Amortized → unused amortized upfront + unused recurring. Appears at $0 for All Upfront. |
| `Fee` with `reservation_reservation_a_r_n` | `COMMITMENT_LEDGER` | RI upfront; amortized → 0. |
| `Fee` without reservation ARN | `NOT_A_RESOURCE` | Support, domain registration, other one-off fees. The fixture uses `Fee` for Support; the exact support line type is UNVERIFIED. |
| `Credit` | `ADJUSTMENTS` | Can land after the month is finalised (Track A F8). |
| `Refund` | `ADJUSTMENTS` | — |
| `Tax` | `NOT_A_RESOURCE` | Separate tax subtotal. |
| `Discount` | `ADJUSTMENTS` | Name and description vary (parse only for display). Includes EDP/private-rate discounts when manual-discount compatibility is on. |
| `BundledDiscount` | `ADJUSTMENTS` | E.g. Shield Advanced → WAF, Network Firewall → NAT GW (owner account first since Aug 2025). |
| `FlatRateSubscription` | `NOT_A_RESOURCE` | Fixed subscription; no twin. |
| *EDP / private rate as columns*: `discount_total_discount`, `discount` map keys, `*_net_*` columns | `ADJUSTMENTS` via one synthetic row per run, = Σ(net − gross) | Only under `billed_net`. The key names `EdpDiscount`/`PrivateRateDiscount` are UNVERIFIED (third-party only), so read the map generically. |
| *EDP / private rate as `Discount` lines* | `ADJUSTMENTS` | Under `billed_gross`. |
| Any other or unknown type | `UNCLASSIFIED` | `passthrough(unclassified)`. |

##### 4.1 Usage / DiscountedUsage / SavingsPlanCoveredUsage, by service family

Decide in this order; the first match wins:

| # | Test | Bucket |
|---|---|---|
| 1 | `bill_billing_entity` = "AWS Marketplace" (or product code is a Marketplace product) | `NOT_A_RESOURCE` (`marketplace`) |
| 2 | Product code is a Support plan (`AWSSupport*`) | `NOT_A_RESOURCE` (`support`) |
| 3 | Usage type matches network patterns: `DataTransfer-*`, `*-AWS-In/Out-Bytes`, two-region-code transfer, `NatGateway-*`, `PublicIPv4:*`, `VpcEndpoint*`, `TransitGateway*`, inter-AZ | `NETWORK_TRANSFER` |
| 4 | EC2 `BoxUsage:`/`DedicatedUsage:` x86/ARM instance; EBS `VolumeUsage.gp2/gp3/io1(piops)/io2/st1/sc1/standard` plus `VolumeP-IOPS.*`/`VolumeP-Throughput.gp3`; `CPUCredits:*` (bundle add-back); RDS `InstanceUsage:`/`Multi-AZUsage:`, RDS storage, RDS/ElastiCache `ExtendedSupport`; ElastiCache `NodeUsage:`; Aurora storage/IO (I/O-Optimized rule) | `TWINNABLE` (*if the matching anchor's rule exists*; status may still be `passthrough(dimension_disabled)` when the anchor's compute=false) |
| 5 | Resource families without a rule: `SpotUsage:`, `HostUsage:`/`ReservedHostUsage:`, ODCR `Reservation`/`UnusedBox`/`DedicatedRes`/`UnusedDed`, `EBS:Snapshot*`, OpenSearch/Redshift/MSK/EMR instance-hours, EKS cluster-hours | `NO_TWIN_YET` |
| 6 | Requests, GB-s, GB-month or metric-priced services: S3 (`TimedStorage-*`, `Requests-*`), CloudWatch, Lambda, DynamoDB, KMS, Route 53, API Gateway, SQS/SNS, Step Functions, Fargate | `USAGE_PRICED` |
| 7 | Unknown EBS code (e.g. undocumented gp3a/io2a), unknown prefix, unparseable usage type | `UNCLASSIFIED` (`unrecognized_usage_type`), never guessed |

These patterns are `[INFERENCE]` built on the verified code lists in Track A §4. The tokens marked UNVERIFIED there stay UNVERIFIED here.

Flat 6-column input: the same table, keyed on `Service` + `Custom Usage Type`. The Description column decides only:
- the negation (its description starts with "SavingsPlanNegation");
- tax, credit and discount rows that have an empty usage type.

This is fail-closed. A row whose description does not parse falls to `UNCLASSIFIED`.

#### 5. Buckets → blueprint statuses and coverage measures

| Bucket | Blueprint status (§7: optimized / already-optimal / passthrough) | Fixture's 4th state | Counts toward **actionable coverage** | Counts toward **classified coverage** |
|---|---|---|---|---|
| `TWINNABLE` | optimized, already-optimal, or passthrough(gate / anchor reason) | `gated` = passthrough(gate reason) with display-only potential | **Yes** when optimized or already-optimal; no when gated or passthrough | Yes |
| `NO_TWIN_YET` | passthrough(no_rule_yet …) | — | No | Yes |
| `USAGE_PRICED` | passthrough(usage_priced) | — | No | Yes |
| `NETWORK_TRANSFER` | passthrough(architecture_dependent) | — | No | Yes |
| `COMMITMENT_LEDGER` | passthrough(commitment_ledger) | — | No | Yes |
| `NOT_A_RESOURCE` | passthrough(not_a_resource / tax / marketplace / support) | — | No | Yes |
| `ADJUSTMENTS` | passthrough(adjustment) | — | No | Yes (negative amounts are excluded from the denominator) |
| `UNCLASSIFIED` | passthrough(unclassified) — defect | — | No | **No** |

Definitions, with denominator `G` = gross positive spend = Σ max(amount, 0):
- **Classified coverage** = (G − positive $ in `UNCLASSIFIED`) / G. "Did every dollar get a home?" Target ≈ 100%.
- **Actionable coverage** = positive $ in rows with status ∈ {optimized, already-optimal} / G. "On how much of the bill can we give an engineer-grade answer?"
- **Rule coverage** (diagnostic) = positive $ in `TWINNABLE` / G.
- Report all three, side by side. A report that is 100% *reconciled* but has 20% *actionable* coverage is honest only if it says so (Track D §5.2 rule 5).

All passthrough reasons belong in the **existing closed passthrough-reason enum**, each with `kind ∈ {intentional, defect}`. They are not a parallel mechanism (cur-web policy):
- `no_rule_yet`, `unrecognized_usage_type` and `unclassified` are `defect`;
- the rest are `intentional`.

`gated` is not a new status in that enum. It is `passthrough` + a gate reason + a display-only `gated_potential_usd`.

#### 6. Applied to the H2 fixture (billed_gross basis; flat = `flat_as_exported`, defined as unblended in H2)

| Bucket | Flat rows | CUR rows | $ (both shapes) | Status breakdown |
|---|---|---|---|---|
| `TWINNABLE` | F01, F04–F10, F13–F16 | C01, C02, C05–C13, C17–C20 | **1,580.41** | see breakdown below |
| `NO_TWIN_YET` | F11 | C14, C15 | **25.00** | passthrough(no_rule_yet): snapshots |
| `USAGE_PRICED` | F23–F28 | C27–C32 | **61.40** | passthrough(usage_priced) |
| `NETWORK_TRANSFER` | F17–F22 | C21–C26 | **176.30** | passthrough(architecture_dependent) |
| `COMMITMENT_LEDGER` | F02, F03 | C03, C04 | **−42.05** | −140.16 negation + 98.11 SP fee |
| `NOT_A_RESOURCE` | F29–F32 | C33–C36 | **184.00** | support 100 + Marketplace 29 + tax 55 |
| `ADJUSTMENTS` | F33, F34 | C37, C38 | **−70.00** | credit −50, discount −20 |
| `UNCLASSIFIED` | F12 | C16 | **32.00** | invented `EBS:VolumeUsage.gp3a` code |
| **Total** | 34 | 38 | **1,947.06** | = Σ flat `Cost ($)` = Σ CUR unblended. Verified to the cent. |

`TWINNABLE` status breakdown:

| Status | $ | Rows |
|---|---|---|
| optimized | 976.17 | m5 ×2 280.32 + t3 30.37 + Windows 274.48 + gp2 245.00 + RDS ES 146.00 |
| already-optimal | 317.40 | m6g 112.42 + m5d 164.98 + gp3 40.00 |
| gated | 150.90 | RDS gp2 23.00 + ElastiCache 127.90 |
| passthrough | 135.94 | t3 credits 6.00 + RDS instance 129.94 |

Sum check: 976.17 + 317.40 + 150.90 + 135.94 = **1,580.41**.

Coverage (CUR rows; G = $2,157.22):
- **classified coverage** = (2,157.22 − 32.00) / 2,157.22 = **98.5%**;
- **actionable coverage** = (976.17 + 317.40) / 2,157.22 = 1,293.57 / 2,157.22 = **60.0%**;
- **rule coverage** = 1,580.41 / 2,157.22 = 73.3%.

The flat run gives the same bucket totals and the same two coverage figures, because bucket assignment is identical per flat row in this fixture. It differs only in confidence and in F09's savings range.

Headline OD-basis savings:
- **CUR $214.85**;
- **flat range [$202.97, $239.97]**;
- the gated potential of $95.95 is excluded.

#### 7. Open points

- The real line-item type for Support charges, and whether Marketplace usage always carries `bill_billing_entity = "AWS Marketplace"`, are UNVERIFIED. Check both against a real CUR 2.0 file.
- Should RDS/ElastiCache Extended Support get its own "avoidable fees" bucket instead of `TWINNABLE`/optimized? (Track C open question.) This proposal keeps it in `TWINNABLE` because it is a bill-provable action with a rule and a saving.
- Under `billed_net`, the synthetic EDP row makes reconciliation exact. Per-row twin savings remain at gross list prices, and that must be printed (`DISCOUNT_NOT_APPLIED_TO_TWIN`).
- Free-tier $0 lines are bucketed by family like any other line. They don't affect $ but do count in row counts.


---



---

## Part 4. Draft files that stay in the repo

| File | Purpose |
|---|---|
| [adapters/aws/candidate_generator/schemas_draft.py](adapters/aws/candidate_generator/schemas_draft.py) | G1 types: `CandidateResult`, `Twin`, `PricedTwin`, reason enums, `PerfProof` |
| [adapters/aws/rules/ec2_equivalence_table.draft.yaml](adapters/aws/rules/ec2_equivalence_table.draft.yaml) | G2 EC2 equivalence table |
| [tests/corpus/synthetic_month/](tests/corpus/synthetic_month/) | H2 fixture: flat, CUR 2.0, expected |
| [docs/decisions/canonical-resource-usage.md](docs/decisions/canonical-resource-usage.md) | Original `ResourceUsage` draft; superseded by Track A section 5 |
| [adapters/aws/candidate_generator/interface.py](adapters/aws/candidate_generator/interface.py) | Original generator stub; superseded by the G1 draft |
| [config/anchors/anchors.example.json](config/anchors/anchors.example.json) | Feature-anchor registry example |

---

## Part 5. Open questions, by who can answer

Checked against `cur-web-fresh` (branch `agy-new`) on 2026-12-09. Code read only, nothing run.
All 222 commits in that repo are by one author (Arnav), including the SKILL.md note on the flat CSV.
"cur-web says" means the code or a comment says so. It is not proof of what AWS does.

### Ask Prashant (decisions)

| # | Question | Why it matters |
|---|---|---|
| 1 | What bill files will customers actually send, and in what mix (CUR, flat CSV, PDF, other)? | Sets the first slice. Flat input cannot see volume sizes or commitments. |
| 2 | How should we know a workload is ARM-compatible (customer sheet, tags, per account)? | Without it, Graviton shows as "gated potential" only. cur-web has nothing on this. |
| 3 | Effort scale: follow AWS (EC2 upgrade Medium, Graviton High) or keep AGENTS.md `low` for generation bumps? | Overrides a locked decision. |
| 4 | Is Intel to AMD at `needs-review` acceptable? | It carries most x86 savings. |
| 5 | Which bill-only flags go in v1: Extended Support, public IPv4, Aurora I/O-Optimized, Redis to Valkey? | Sequencing. |
| 6 | Positioning: pre-sales and assessment tool beside Compute Optimizer, or a replacement? | Shapes the report. |
| 7 | What may be sent to an external model (headers only, redacted samples, nothing)? | cur-web's fallback sends a raw-file preview with no redaction that I saw. |

### Ask Arnav (he wrote cur-web)

| # | Question | What cur-web already says |
|---|---|---|
| 8 | Where did the 6-column "Cost Explorer Detail" files come from, and is `Cost ($)` unblended, amortized or net? | cur-web calls it the "flat AWS Cost Explorer Detail Report" and "the most common input", and its PDF recipe emits that shape. It stores the amount as `aws_amortized_cost` and falls back to `amortized_fallback`. **Basis is not stated anywhere I found.** |
| 9 | Where are the real bills behind `tests/corpus` (enterprise_high_sp, modern_serverless, standard_workload)? Can we get one CUR and one flat file, redacted? | The repo holds only `customer_name.txt` in those folders, so no real data. We need real files to confirm tokens and column names. |
| 10 | Which CUR versions have you actually seen? | Code handles legacy slash headers (`lineItem/UsageType`) and Parquet underscore names. CUR 2.0 is not named. Only `product_name` is read out of the `product` map. |
| 11 | Were the usage-type strings in `classify_mechanics.py` seen on real bills? | It names `ExtendedSupport:Yr1-Yr2:MySQL8.0`, `CPUCredits` (including "T3ACPUCredits" on PDF bills), `StorageIOUsage`, IO-Optimized patterns and `PublicIPv4:ContiguousBlock`. That agrees with the third-party leads in the research, but comments are not verification. |
| 12 | Is the LLM fallback (`agy`, default `gemini-3.8-flash`) used in production, and does anything reconcile its rewritten CSV against the original totals? | I saw no reconciliation. Not run. |

### Already answered by cur-web (no need to ask)

| Topic | Answer |
|---|---|
| File formats | CSV/TSV (plus gzip and zstd), Parquet, JSON, Excel, PDF, ZIP. |
| Currency | Detects bill currency (including INR) and an FX rate, normalises to USD internally, stores the native amount, and refuses multi-currency bills. Reuse `currency_utils`. FX rates are a static file (`fx_rates.json`, dated 2026-10-23). |
| Wrong-cloud files | Rejected up front (exit code 2), no LLM attempt. |
| Commitment columns | Reads SP and RI ARNs, public on-demand cost and rate, and effective cost; `od_basis` precedence is implemented. |

### Still open and nobody has an answer yet
- Database Savings Plan offer-type string in CUR; the Support line-item type; whether Marketplace always has billing entity "AWS Marketplace".
- Whether the engine version appears on Extended Support rows.
- RDS Multi-AZ, ElastiCache and gp3a/io2a usage-type tokens; Extended Support per-vCPU rates.
- `database_edition` key spelling in the CUR 2.0 `product` map.

These need one real CUR 2.0 file (question 9).

