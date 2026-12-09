# Open questions: one page

Checked against `cur-web-fresh` (branch `agy-new`) on 2026-12-09. Code read only, nothing run.
All 222 commits in that repo are by one author (Arnav), including the SKILL.md note on the flat CSV.
"cur-web says" means the code or a comment says so. It is not proof of what AWS does.

## Ask Prashant (decisions)

| # | Question | Why it matters |
|---|---|---|
| 1 | What bill files will customers actually send, and in what mix (CUR, flat CSV, PDF, other)? | Sets the first slice. Flat input cannot see volume sizes or commitments. |
| 2 | How should we know a workload is ARM-compatible (customer sheet, tags, per account)? | Without it, Graviton shows as "gated potential" only. cur-web has nothing on this. |
| 3 | Effort scale: follow AWS (EC2 upgrade Medium, Graviton High) or keep AGENTS.md `low` for generation bumps? | Overrides a locked decision. |
| 4 | Is Intel to AMD at `needs-review` acceptable? | It carries most x86 savings. |
| 5 | Which bill-only flags go in v1: Extended Support, public IPv4, Aurora I/O-Optimized, Redis to Valkey? | Sequencing. |
| 6 | Positioning: pre-sales and assessment tool beside Compute Optimizer, or a replacement? | Shapes the report. |
| 7 | What may be sent to an external model (headers only, redacted samples, nothing)? | cur-web's fallback sends a raw-file preview with no redaction that I saw. |

## Ask Arnav (he wrote cur-web)

| # | Question | What cur-web already says |
|---|---|---|
| 8 | Where did the 6-column "Cost Explorer Detail" files come from, and is `Cost ($)` unblended, amortized or net? | cur-web calls it the "flat AWS Cost Explorer Detail Report" and "the most common input", and its PDF recipe emits that shape. It stores the amount as `aws_amortized_cost` and falls back to `amortized_fallback`. **Basis is not stated anywhere I found.** |
| 9 | Where are the real bills behind `tests/corpus` (enterprise_high_sp, modern_serverless, standard_workload)? Can we get one CUR and one flat file, redacted? | The repo holds only `customer_name.txt` in those folders, so no real data. We need real files to confirm tokens and column names. |
| 10 | Which CUR versions have you actually seen? | Code handles legacy slash headers (`lineItem/UsageType`) and Parquet underscore names. CUR 2.0 is not named. Only `product_name` is read out of the `product` map. |
| 11 | Were the usage-type strings in `classify_mechanics.py` seen on real bills? | It names `ExtendedSupport:Yr1-Yr2:MySQL8.0`, `CPUCredits` (including "T3ACPUCredits" on PDF bills), `StorageIOUsage`, IO-Optimized patterns and `PublicIPv4:ContiguousBlock`. That agrees with the third-party leads in the research, but comments are not verification. |
| 12 | Is the LLM fallback (`agy`, default `gemini-3.8-flash`) used in production, and does anything reconcile its rewritten CSV against the original totals? | I saw no reconciliation. Not run. |

## Already answered by cur-web (no need to ask)

| Topic | Answer |
|---|---|
| File formats | CSV/TSV (plus gzip and zstd), Parquet, JSON, Excel, PDF, ZIP. |
| Currency | Detects bill currency (including INR) and an FX rate, normalises to USD internally, stores the native amount, and refuses multi-currency bills. Reuse `currency_utils`. FX rates are a static file (`fx_rates.json`, dated 2026-10-23). |
| Wrong-cloud files | Rejected up front (exit code 2), no LLM attempt. |
| Commitment columns | Reads SP and RI ARNs, public on-demand cost and rate, and effective cost; `od_basis` precedence is implemented. |

## Still open and nobody has an answer yet
- Database Savings Plan offer-type string in CUR; the Support line-item type; whether Marketplace always has billing entity "AWS Marketplace".
- Whether the engine version appears on Extended Support rows.
- RDS Multi-AZ, ElastiCache and gp3a/io2a usage-type tokens; Extended Support per-vCPU rates.
- `database_edition` key spelling in the CUR 2.0 `product` map.

These need one real CUR 2.0 file (question 9).
