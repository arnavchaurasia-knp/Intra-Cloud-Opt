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
