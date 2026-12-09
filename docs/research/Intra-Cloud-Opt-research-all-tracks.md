# Track A — `A-cur-schema-and-ir` (resolves OPEN-IR)

Retrieval: all `[VERIFIED …]` pages fetched 2026-12-09 (several served from AWS-docs cached copies dated 2026-09 to 2026-12; noted in Sources). Facts reused from `_verified-so-far.md` are cited to their original URLs.

## 1. Summary

- CUR (legacy and 2.0) holds everything the draft IR needs **except** `arch` (`product/processorArchitecture` is only "32-bit"/"64-bit"), `arch_compatible`, and (officially documented) RDS/ElastiCache engine columns. Arch must come from an instance-type spec table.
- The draft field `current_effective_cost` is not one field. It must be split into `unblended_cost`, `amortized_cost` (AWS's official per-line-item-type recipe), and `net_amortized_cost` (EDP/private rate). Otherwise D-PRICING cannot be enforced.
- `identity_line_item_id` is **not a stable key**: it is unique only within a partition and differs between reports. The IR needs a separate stable `resource_key`.
- Usage-type prefix parsing must use the **official billing-code table** (`EU` has no digit, data transfer carries two prefixes, us-east-1 may carry `USE1-` or no prefix). Do not use a generic regex.
- RI-covered usage (`DiscountedUsage`) has unblended cost 0. SP-covered usage has unblended cost equal to OD and is cancelled by `SavingsPlanNegation`, which is aggregated per hour/ARN/usage type/AZ rather than per resource. Naive per-resource sums are therefore wrong in both cases.
- Flat 6-column CSV has no operation, no resource ID and no commitment columns. OS/engine can only come from the Description text, which AWS says not to parse. The **source of this shape is unverified**: the official Cost Explorer CSV is a pivoted time series, and the Bills-page CSV download was removed on 2025-11-01.
- Proposal: add `data_richness` ∈ {`L0_aggregate`, `L1_flat`, `L2_cur`, `L3_cur_resources`}, plus external assertions as an overlay. Confidence tiers are **capped** by richness level. For example, gp2→gp3 can only be `automatic` at L3.

## 2. Findings

### 2.1 Schema basics
- F1 CUR 2.0 has a fixed schema (14 column groups). Legacy CUR's schema is dynamic. Optional CUR 2.0 configs: INCLUDE_RESOURCES (adds `line_item_resource_id`), split cost allocation, capacity reservation, IAM principal, standardized cost & rate, and manual discount compatibility. `[VERIFIED https://docs.aws.amazon.com/cur/latest/userguide/table-dictionary-cur2.html, 2026-12-09]`
- F2 Hundreds of sparse legacy `product/*`, `discount/*`, `resourceTags/*` and `costCategory/*` columns are folded into **4 nested map columns** (`product`, `discount`, `resource_tags`, `cost_category`) in CUR 2.0. Some common product columns stay top-level. Map keys are read with the dot operator (e.g. `product.provider`). `[VERIFIED https://docs.aws.amazon.com/cur/latest/userguide/troubleshooting-cur-2-0.html, 2026-12-09]` `[VERIFIED https://docs.aws.amazon.com/cur/latest/userguide/table-dictionary-cur2-product.html, 2026-12-09]`
- F3 Top-level CUR 2.0 product columns: `product_instance_type`, `product_instance_family`, `product_region_code`, `product_location`, `product_location_type`, `product_operation`, `product_usagetype`, `product_product_family`, `product_servicecode`, `product_sku`, `product_pricing_unit`, `product_from_/to_*`, `product_fee_code/description`, `product_comment`, `product_instanceSKU`. All other legacy product attributes (vcpu, memory, storage, operatingSystem, tenancy, licenseModel, databaseedition, deploymentoption, …) live **inside the `product` map**. The exact key spellings in the map are **not documented**: the doc gives only 4 Bedrock keys. `[VERIFIED table-dictionary-cur2-product.html, 2026-12-09]` Key-name casing in the map (e.g. `vcpu` vs `v_cpu`, `database_engine`) is **UNVERIFIED** and must be read from a real file.
- F4 Naming: legacy uses `lineItem/UsageType`; CUR 2.0 uses `line_item_usage_type`. CSV exports cannot contain `/`, so legacy names can't be reproduced exactly in CUR 2.0. Two CUR 2.0 names have doubled prefixes: `line_item_line_item_type` and `line_item_line_item_description`. Others have odd snake-casing: `savings_plan_savings_plan_a_r_n` and `reservation_reservation_a_r_n`. Tag and cost-category names are normalized in CUR 2.0 and legacy Parquet but not in legacy CSV, and normalization collisions keep only one value. `[VERIFIED troubleshooting-cur-2-0.html; dataexports-migrate.html; table-dictionary-cur2-line-item.html, 2026-12-09]`
- F5 Pro-forma (Billing Conductor) data is legacy-CUR only. Legacy CUR has no deprecation date. `[VERIFIED troubleshooting-cur-2-0.html, 2026-12-09]` → Ingest must accept both shapes indefinitely.
- F6 `identity_line_item_id` is unique only within a partition and is not consistent across reports. `identity_time_interval` is hourly or daily, depending on granularity. `[VERIFIED https://docs.aws.amazon.com/cur/latest/userguide/table-dictionary-cur2-identity.html, 2026-12-09]`
- F7 `line_item_resource_id` is blank for data transfer, API requests, discounts, credits and tax, and is present only if resource IDs were included. `line_item_usage_start/end_date` are UTC, with start inclusive and end exclusive. `line_item_unblended_rate` is 0 for RI-discounted EC2/RDS. `line_item_usage_amount` should be replaced by `reservation/TotalReservedUnits` for size-flex RIs and is 0 for some subscriptions. Example usage type: `USW2-BoxUsage:m2.2xlarge`. `[VERIFIED table-dictionary-cur2-line-item.html, 2026-12-09]`
- F8 Credits and Refunds can be added **after a report is finalized**, e.g. a credit applied in the following month. `Discount` line items have a varying name: parse the description, and expect the wording to change. BlendedCost is blank on Discount rows. `[VERIFIED https://docs.aws.amazon.com/cur/latest/userguide/Lineitem-columns.html, 2026-12-09]`

### 2.2 Commitments, Spot, discounts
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

### 2.3 Usage types, regions, product attributes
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

### 2.4 Flat / console exports
- F23 The official Cost Explorer CSV is the chart dataset: **costs as columns, time as rows**, grouped by one dimension (service, usage type, region, …). `[VERIFIED https://docs.aws.amazon.com/cost-management/latest/userguide/ce-download-csv.html; https://docs.aws.amazon.com/cost-management/latest/userguide/ce-table.html, 2026-12-09]` `[INFERENCE]` It is **not** the 6-column `Service, Region, Custom Usage Type, Description, Usage Quantity, Cost ($)` shape.
- F24 The Bills page "Download all to CSV" was **removed 2025-11-01**. Previously configured eCSV continues to S3; new reports go through Data Exports. `[VERIFIED https://docs.aws.amazon.com/awsaccountbilling/latest/aboutv2/getting-viewing-bill.html, 2026-12-09]` The monthly report has one line per product + usage type + operation, management account only. `[VERIFIED https://docs.aws.amazon.com/cur/latest/userguide/monthly-report.html, 2026-12-09]` `[INFERENCE]` The 6-column shape's provenance and its cost basis (unblended vs amortized vs net) are **unknown**. This is the biggest open risk for L1 inputs.

## 3. Field-by-field mapping (Appendix C draft)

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
| `od_basis` | computed | computed | computed (mostly `amortized_fallback`) | never | The draft lists `reconstructed`; Part 2 says cur-web uses `reconstructed_resolved`. **Align names.** |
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

## 4. Parse rules (regex level) and gotchas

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
4. **EC2 OS/licence.** Operation regex `^RunInstances(?::(?P<code>[0-9a-z]{4}))?(?::SV\d+)?$`, then map the code using the verified table (`:0002` Windows, `:0010` RHEL, `:0006` Win+SQL Std, …). A missing code means Linux/UNIX. A `:SV###` suffix means Spot. **Flat input has no operation**, so match Description against `per On Demand (?P<os>.+?) (?P<it>[a-z0-9-]+\.[a-z0-9]+) Instance Hour` (from the brief's example). AWS warns that description text changes → if it fails to parse, confidence ≤ `needs-review`.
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

### Amortized-cost + public-OD-basis recipe (per row, then aggregate by `resource_key`)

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

## 5. Proposed final `ResourceUsage` + `data_richness`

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

## 6. Impact on the plan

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

## 7. Brainstorm — what breaks naive aggregation (ranked by credibility risk)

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

## 8. Open questions for Harsh/Prashant

1. Where does the 6-column flat CSV come from: a customer-built export, the legacy eCSV, or a third-party tool? Is `Cost ($)` unblended, amortized or net? (F23/F24)
2. Does cur-web's `ingest.py` already handle CUR 2.0 snake_case plus the `product` map, and which map key spellings has it seen in real files (vcpu, memory, databaseEngine, cacheEngine)?
3. Does cur-web parse Description for OS/engine on flat input today? Is there a closed list of parsed phrases?
4. What share of target customers can supply CUR with INCLUDE_RESOURCES and hourly granularity? This decides how often `automatic` is reachable.
5. Exact `od_basis` enum spelling in cur-web (`reconstructed` vs `reconstructed_resolved`), and how it treats Spot rows.
6. How does cur-web currently key a "resource" across months, given that the line item ID is unstable?
7. Are non-USD bills in scope for v1?

## 9. Sources (all fetched 2026-12-09; cached-copy dates in brackets where the tool reported them)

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

## Cross-track digest (Track A only)

1. Split the cost fields (unblended / amortized / net). AWS's official per-line-item-type amortized recipe makes `od_basis` computable at CUR level.
2. `identity_line_item_id` is unstable, so a separate `resource_key` is needed for D-IDEMPOTENT.
3. Arch can't come from `processorArchitecture` ("64-bit"). The spec table is mandatory for the ARM gate.
4. Region-prefix parsing must use the official code table (`EU`, `APS3`, two-code data transfer, unprefixed us-east-1).
5. `data_richness` caps confidence. gp2→gp3 `automatic` needs L3 (resource IDs). The flat CSV's cost basis and origin are unknown and are the top risk.

## Independent verification notes (2026-12-09)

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

# Track B — `B-ebs-ec2-equivalence`

Retrieved 2026-12-09 unless noted. Tags: `[VERIFIED url, date]`, `[INFERENCE]`, `[OPINION]`, `UNVERIFIED`.
Facts already in `_verified-so-far.md` are cited by URL, not re-fetched.
"us-east-1" = US East (N. Virginia). Monthly figures use 730 h/month `[INFERENCE: AWS calculator convention, not verified here]`.

---

## 1. Summary

- **gp3 throughput price conflict: resolved with high confidence (one check still open).** us-east-1 is **$0.04 per MiB/s-month** above 125. The $0.06 on aws.amazon.com/ebs/pricing appears only in worked examples written as "in a region that charges $0.06". The same page's multi-AZ gp3 example charges $0.080, which is 2 × $0.04, consistent with every other multi-AZ rate being double. Final check: one Price List lookup. Watch the unit: per AWS Support on re:Post, the Price List publishes this SKU per **GiBps-month (40.96 USD)**, not per MiBps (§2.1).
- **gp2→gp3 at equal sustained performance is never more expensive in us-east-1.** Savings run from about 5% (around 334 GiB and around 5,334 GiB) to 20% (≤170 GiB, or when no extra provisioning is needed). gp3 costs more only when you match gp2's 250 MiB/s *burst* on 170–250 GiB volumes, and then by at most about $1.60 per month. On a flat bill this gives a **deterministic savings band of [≈5%, 20%] of gp2 GB-month cost** (§2.2).
- **AGENTS.md §4 says "usually cheaper/hr". That is wrong for same-size EC2 generation bumps in 2026.** us-east-1 Linux OD: m5 = m6i = $0.192, m7i $0.2016, m8i $0.21168. Graviton follows the same pattern: m6g $0.154 < m7g < m8g < m9g ($0.19568). AWS claims better *price-performance* for each new generation, and that only turns into savings through rightsizing, which v1 excludes. In strict like-for-like v1, the real EC2 savings come from: previous-generation Xen families (m4/c4/r4/t2), Intel→AMD 6th gen (m6a/r6a, about 10–15%), t3→t3a, Graviton (gated), and -flex variants (with caveats).
- **gp3a/io2a ("Adaptive", GA 2026-11-30)** bill on *stored* data. A bill cannot show stored data before migration, and gp3a has no free baseline. They are not twins in v1. At most they are an advisory flag (§2.3).
- **Local-NVMe families:** under D-BUNDLE, the add-back usually makes the twin *more* expensive, and it never matches local-NVMe latency or IOPS. Default for these is `already-optimal`/passthrough, not a twin (§3.6).
- **Graviton:** AWS's own Graviton OS page says Windows (all versions) does not run on Graviton. The CUR operation code reliably *rules out* ARM (Windows, SQL Server). Nothing on a bill *proves* a workload is ARM-ready, so `arch_compatible=true` must be asserted by the customer (§4).

---

## 2. Findings — EBS

### 2.1 gp3 rates and the $0.04 vs $0.06 conflict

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

### 2.2 gp2 → gp3 break-even at equal performance (us-east-1)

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

### 2.3 gp3a / io2a (Adaptive)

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

### 2.4 io1 → io2, magnetic, st1/sc1, snapshots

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

## 3. Findings — EC2

### 3.1 Generation map as of 2026-12 (families relevant to v1)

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

### 3.2 Same-size On-Demand prices, us-east-1 Linux ($/h)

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

### 3.3 Equivalence axes (xlarge examples)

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

### 3.4 Compatibility gotchas for an "in-place" bump

- **Instance type change requires the same architecture**, plus HVM vs PV, ENA and NVMe drivers, and ENA Express support. `[VERIFIED resize-limitations.html, _verified-so-far]`
- **ENA driver minimums by Nitro version:**
  - Linux ENA 2.2.9g or later is required on Nitro v5+. Earlier versions fail to attach the ENI.
  - Windows ENA ≥ 2.2.3.
  - Linux kernels for Nitro v4+: upstream 5.9, AL2 4.14.186, RHEL 8.4, Ubuntu 20.04 5.4.0-1025-aws.
  - Graviton needs a 64-bit ARM AMI and UEFI/ACPI.

  `[VERIFIED https://docs.aws.amazon.com/ec2/latest/instancetypes/ec2-nitro-instances.html, 2026-12-09]`
  - Consequence: **m5 (Nitro v2) → m8i/m8a/m9g (v6) is not driver-free** for old AMIs. AL2 kernel 4.14 is not supported on Graviton5. `[VERIFIED https://aws.github.io/graviton/os.html, 2026-12-09]`
- **Effort scale:** Cost Optimization Hub rates EC2 upgrades as **Medium** without a hypervisor change and **High** with one (Xen→Nitro). AGENTS.md defaults to `low`. `[VERIFIED coh-optimization-strategies, _verified-so-far]` `[OPINION: use low for Nitro→Nitro of the same vendor, medium for Xen→Nitro or Nitro v≤4→v5+ when the AMI age is unknown]`

### 3.5 T-family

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

### 3.6 Local-NVMe families and the D-BUNDLE add-back (us-east-1, 730 h)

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

## 4. Findings — Graviton gating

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

## 5. Findings — Price List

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

## 6. Rule table draft (`adapters/aws/rules/`)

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

## 7. Impact on the plan

- **AGENTS.md §4 "EC2 generation bumps… usually cheaper/hr": CONTRADICTED** for same-size Intel and Graviton generations (§3.2). Reframe it as "previous-gen exit + vendor switch (AMD 6th gen) + Graviton". Keep "newest gen" only as a tie-break among equal prices.
- **§4 "gp2→gp3 nearly always cheaper": CONFIRMED and sharpened.** Never more expensive at equal sustained performance in us-east-1. There is a lower savings bound of ≈5% for flat bills. Refines Part 3 tension #1: on a flat bill, `safe` with a band; with per-volume sizes, `automatic`.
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

## 8. Brainstorm (ranked by credibility risk)

1. Recommending m8i/m9g "because newer". Our own numbers would show a cost *increase*. Rank purely by price.
2. Reading $0.06 off the pricing page, or reading 40.96 from the Price List per MiB/s. Either overstates gp3 extra-throughput cost by 50% to 1000×. Add a unit-normalization gate.
3. Treating -flex as equal. Half the EBS/network baseline can surface on I/O-heavy hosts.
4. m7a/m8a ↔ Intel: equal vCPU is not equal cores. Both directions mislead.
5. gp2 volumes of 170–250 GiB whose workloads rely on the 250 MiB/s burst. After migration at 125 MiB/s they throttle; surface it as a caveat.
6. Volumes recently modified (≤4/24 h limit). Rare, but applies to automation.
7. Multi-AZ gp3/io2 volumes (2× rates) parsed as single-AZ. Usage types are unknown, so they need Track A.
8. CPU-credit lines orphaned when T is twinned, breaking 100% reconciliation.
9. An old Price List ENA/AMI gate: an m5 on an ancient AL2 kernel cannot boot on Nitro v5/v6.

## 9. Open questions for Harsh/Prashant

- Should v1 present gp2→gp3 on flat bills as a band [≈5%, 20%] or as a single "up to 20%" figure? (Finance trust vs simplicity.)
- Align D-EFFORT with Cost Optimization Hub's scale, or keep the scaled-down one and document the difference?
- Do x86 vendor switches (Intel↔AMD) belong under the `ec2_generation_bump` anchor or under a new `ec2_vendor_switch` anchor (D-ANCHORS)?
- -flex: exclude in v1, or emit as `needs-review`?
- gp3a/io2a: is an advisory-only anchor acceptable for v1, or should it wait until stored bytes can be ingested (CloudWatch is out of v1)?
- Is the undocumented awsstatic OD JSON acceptable as a cross-check source alongside the Price List?

## 10. Sources (all retrieved 2026-12-09)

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

## Cross-track digest (Track B: 5 most important findings)

1. Same-size newer EC2 generations are **not cheaper per hour** in 2026 (m5 = m6i $0.192 < m7i < m8i; m6g < m7g < m8g < m9g). Like-for-like savings come from prev-gen exits, AMD 6th gen, t3a and Graviton. Rank by Price List, never by generation.
2. gp3 throughput in us-east-1 is **$0.04/MiB/s-month**. The pricing page's $0.06 is a hypothetical-region example. The Price List publishes this SKU per **GiBps-mo (40.96)**, a unit trap for D-PRICING-TRUTH.
3. gp2→gp3 at equal sustained performance is never more expensive in us-east-1. Flat bills get a provable savings band of **[≈5%, 20%]**.
4. gp3a/io2a (GA 2026-11-30) bill on stored bytes that no bill shows, and gp3a has no free baseline. They are advisory only, and "already gp3" is no longer automatically optimal.
5. The bill can only ever set `arch_compatible=false` (Windows/SQL op codes; Windows unsupported on Graviton). Local-NVMe add-backs usually cost more than the source, so those default to already-optimal (bundle).

## Independent verification notes (2026-12-09)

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

# Track C — `C-managed-db-and-commitments`

> **Correction (independent check, 2026-12-09):** db.m7i/r7i for Oracle is BYOL-only at every size, so Oracle License Included can never take an m7i/r7i twin. See "Independent verification notes" at the end.


Retrieval date for every `[VERIFIED …]` tag below: **2026-12-09** (several official pages were served from fetch caches dated 2026-11-07 → 2026-12-09; the content was current as served). Tags: `[VERIFIED url]`, `[INFERENCE]`, `[OPINION]`, `UNVERIFIED`.

---

## 1. Summary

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

## 2. Findings

### 2.1 RDS instance-class × engine matrix (newest classes)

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

### 2.2 Licence models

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

### 2.3 Multi-AZ variants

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

### 2.4 RDS storage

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

### 2.5 Extended Support (ES)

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

### 2.6 Aurora I/O-Optimized vs Standard; Serverless v2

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

### 2.7 ElastiCache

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

### 2.8 How commitments appear in CUR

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

### 2.9 Discounted current vs discounted twin without inventing rates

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

### 2.10 OPEN-COMMITMENT-MODELING — minimum-viable "strong RI/SP candidate" flag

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

## 3. Twin-rule tables (draft)

Effort uses D-EFFORT; confidence uses D-CONFIDENCE. "Gate" = must pass or the twin is not emitted. Note that **engine version is not in CUR** (UNVERIFIED that any CUR column carries it). Version-gated twins therefore default to `needs-review` unless the customer asserts the version.

### 3.1 RDS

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

### 3.2 ElastiCache

| Source | Target(s) | Gate / conditions | Effort | Confidence | Caveats | URL |
|---|---|---|---|---|---|---|
| Redis OSS cache.m5/r5 | cache.m6g/m7g, r6g/r7g (Redis OSS) | Redis OSS ≥5.0.6 (6g) / ≥6.2 (7g) | low (node type modify) | needs-review (version unknown) | Graviton vs x86 price delta UNVERIFIED; reserved node strands (family-locked) | CacheNodes.SupportedTypes.html |
| Redis OSS any family | **Valkey same node type** | Redis OSS ≥5.0.6 for minimal downtime; single-node CMD cluster must first join a replication group | low | needs-review (default) / safe if version + no custom-param mismatch asserted | 20% lower; Redis OSS RIs carry over (0.8 NU); rollback only Valkey 7.2→Redis 7.1; node IPs change | VersionManagement.HowTo.cross-engine-upgrade.html; CacheNodes.Reserved.html |
| Redis OSS r6g/r7g/m7g | **Valkey r8g/m8g** | engine change required (Redis OSS has no 8g) | low–medium | needs-review | RI on r6g covers Valkey r6g only, so r8g strands it; Database SP newly eligible | same |
| Redis OSS r6gd | Valkey r7gd/r8gd | data-tiering workload; Valkey 7.2 | low–medium | needs-review | r6gd ≠ r6g family for RI | CacheNodes.SupportedTypes.html |
| Redis OSS t3 | Redis OSS t4g | ≥5.0.6 | low | needs-review | **Burstable trap** (App. A §8.4); `appendonly` unsupported on T; Valkey T-family availability UNVERIFIED | same |
| Memcached m5/r5 | m6g/m7g/m8g, r6g/r7g/r8g | 8g needs ≥1.6.6 | low (new cluster; cache refill) | needs-review | Memcached has no replication, so node replacement = cold cache | same |
| Redis OSS / Memcached Serverless | Valkey Serverless | — | low | needs-review | 33% lower; min storage 100 MB vs 1 GB | elasticache/pricing |
| Node-based ↔ Serverless | — | **not a twin** (pricing model differs: ECPU + GB-hr vs node-hr; needs utilisation data) | — | passthrough | OPEN-RIGHTSIZING territory | — |
| Redis OSS v4/v5 (ES since 2026-02-01) | Valkey or Redis OSS ≥6 (v6 enters ES 2027-02-01, so prefer Valkey or 7) | — | low–medium | safe on $ | ES premium 80% → 160% from 2028-02-01, computed on OD even if RI-covered | extended-support-versions.html; extended-support-charges.html |

---

## 4. Must stay passthrough (v1)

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

## 5. Impact on the plan

- **§8.3 / D-GATE: refine.** The managed-DB filter order should be:
  1. engine;
  2. licence model and edition;
  3. **engine-version gate** (new; unknown → needs-review);
  4. deployment option;
  5. class-per-engine availability;
  6. region;
  7. capability.
- Arch is *not* a customer-workload gate for managed RDS (AWS runs the engine). The version gate replaces it, so the `arch_compatible` default should not block RDS Graviton. Effort stays `medium` per Cost Optimization Hub.
- **D-IR (Appendix C):** add these fields:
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

## 6. Brainstorm (ranked by credibility risk if missed)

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

## 7. Open questions for the engineering leads

- Does the ingest keep `line_item_resource_id`? Without it, Aurora I/O-Optimized and ES are region-level hints only.
- Is engine major version obtainable from any customer-supplied inventory (e.g. a DescribeDBInstances export)? It unlocks most RDS twins from `needs-review`.
- Do we accept a two-number Pipeline-3 output (`as_committed` vs `recommit`), or must the report show one?
- Should ES be shown as "optimized" savings or as a separate "avoidable fees" bucket (D-COVERAGE taxonomy)?
- Is the Savings Plans offer file (incl. Database SP code) in scope of the DuckDB catalog refresh? Its service codes need verification.
- Is a payer-level CUR guaranteed? A member-account CUR breaks the commitment pass.

## 8. Sources (all retrieved/served 2026-12-09 unless noted in fetch caches)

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

### UNVERIFIED (carry forward)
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

## Cross-track digest (Track C)

1. **MySQL 8.0 has been in RDS Extended Support since 2026-08-01** (PostgreSQL 13 since 2026-03-01; Aurora MySQL v2 at the year-3 rate from 2026-12-01). ES is a separate `ExtendedSupport` usage-type line that RIs do not discount and that is charged on standbys too. It is the cleanest bill-only RDS win. Upgrade targets must be date-aware (5.7→**8.4**, not 8.0).
2. **RDS twins need an engine-version gate, and CUR has no version column.** Graviton classes are MySQL/MariaDB/PostgreSQL only, with minimum minor versions; db.r9g is MySQL 8.4.5+ only; m8i/r8i are SQL Server/Oracle only. So most RDS twins are `needs-review` unless the version is asserted.
3. **SQL Server on 7th/8th-gen is unbundled.** The licence is per vCPU-hr, non-discountable, with SMT off from 2xl. Twins must price instance + licence separately and argue performance on physical cores. Oracle LI is SE2-only, and m7i/r7i at 4xl+ are BYOL-only.
4. **Aurora I/O-Optimized break-even from bill lines:** `IO > (a−1)·Inst + (b−1)·Storage`, with a ≈ 1.30 and b = 2.25 in us-east-1. The RI uplift is +30% units. ElastiCache: Redis OSS has no 8g nodes; Valkey is 20% cheaper, keeps Redis reservations, and alone qualifies for Database SP. It is a valid but `needs-review` twin.
5. **Pipeline 3 cannot reuse a per-row discount %.** Stamp `commitment_follows` (Compute SP follows; Database SP Gen 7+; EC2 Instance SP, standard RI, RDS RI and ElastiCache RI strand), price twins from SP/RI price-list rates under the same term and payment, and run a mandatory portfolio pass before quoting any discounted total.

## Independent verification notes (2026-12-09)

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

# Track D: D-competitive-and-product

> **Corrections (independent check, 2026-12-09):** Redis OSS to Valkey is minimal-downtime, not zero-downtime; Database Savings Plans are up to 35% for serverless and up to 20% for provisioned instances; the public IPv4 $0.005/hr charge is not region-specific; use Track B's ~5-20% band for gp2 to gp3, not 8-19%. See "Independent verification notes" at the end.


Retrieval date for everything below: 2026-12-09. Tags: `[VERIFIED url, 2026-12-09]`, `[INFERENCE]`, `[OPINION]`, `UNVERIFIED`.
Caveat on dates: WebFetch returns stored copies, and several pages reported an earlier retrieval stamp (noted per source in Sources). "Verified" here means "read in the vendor's own docs during this session", not "confirmed live today".

## 1. Summary

- AWS-native tools already cover gp2->gp3, generation upgrades, Graviton, RDS, idle/unattached resources, NAT, EIP, snapshots, log retention, for free, with utilisation data and (in Cost Optimization Hub "after discounts" mode) the customer's RI/SP discounts. "We do gp3/Graviton recs" is not a differentiator.
- AWS tools gate Graviton by *inferred workload type* and a Graviton-preference setting, and express risk as effort (Very low..Very high); none of the vendor docs I read describes an `arch_compatible=unknown -> never recommend` hard gate. Our hard gate is stricter than theirs, but the doc evidence is thin (absence in docs is not proof).
- Almost every competitor needs account access (IAM role / Cost Optimization Hub / Compute Optimizer opt-in) or IaC. The only bill-upload-without-access tools I found are commitment-focused (Usage.ai calculator, Harness assessment). I found none that does like-for-like resource twins from a bill alone. That is the real, narrow gap.
- "100% reconciliation" is a genuine UX differentiator against COH, which reports savings opportunities, not a full-bill ledger. But it is only honest if the non-resource lines (tax, support, credits, EDP, SP/RI fees, data transfer) get their own buckets; proposed taxonomy in section 5.
- Biggest overclaim risk: gp2->gp3 "automatic" on a flat bill, and any savings number that mixes bases. Compute Optimizer needs 14 days of CloudWatch to size gp3 IOPS/throughput; we cannot.
- Biggest missed opportunity: the blueprint omits several higher-savings, CUR-detectable, safe wins (public IPv4 / idle EIP, NAT vs endpoints, RDS Extended Support, CloudWatch Logs, unattached/old snapshots, Valkey). Ranking in section 7.

## 2. Findings

### 2a. Competitor comparison table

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

### 2b. What the AWS-native tools prove about our "differentiator"

- `[VERIFIED https://docs.aws.amazon.com/cost-management/latest/userguide/coh-savings-estimation.html, 2026-12-09]` COH has an "after discounts" mode that includes RIs and Savings Plans; "before discounts" uses public On-Demand. So the claim "AWS tools ignore your discounts" is false for COH/Compute Optimizer when the mode is enabled (Compute Optimizer: if COH is enabled it uses COH data including your specific discounts, else Cost Explorer data and On-Demand, per https://docs.aws.amazon.com/compute-optimizer/latest/ug/view-ebs-recommendations.html).
- `[VERIFIED https://docs.aws.amazon.com/cost-management/latest/userguide/coh-savings-opportunities.html, 2026-12-09]` COH dedups per resource (highest-savings action only) and reduces aggregate savings for overlapping recs. It warns estimated savings may not match CUR/Cost Explorer when Billing Conductor is used.
- `[VERIFIED https://docs.aws.amazon.com/compute-optimizer/latest/ug/view-ebs-recommendations.html, 2026-12-09]` Compute Optimizer EBS uses the last 14 days of utilisation, refreshed daily, max point per 5-minute interval. We have none of this on a flat bill; so we cannot size gp3 IOPS/throughput from usage, only from provisioned size.
- `[VERIFIED https://docs.aws.amazon.com/compute-optimizer/latest/ug/automation-rec.html, 2026-12-09]` AWS now offers automation rules for (1) snapshot-and-delete of volumes unattached 32+ days and (2) upgrading previous-gen volume types with an Optimized finding; max 10 actions at a time, 4 Elastic Volumes modifications per volume per 24h. The "automatic" tier for gp2->gp3 is therefore *AWS's own product direction*, but gated on an Optimized finding backed by CloudWatch data.

## 3. Common complaints about recommendation trust (all `[OPINION]` unless a docs caveat)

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

## 4. Blunt assessment: differentiator vs overclaim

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

## 5. OPEN-COVERAGE-GAPS: services that resist `optimized / already-optimal / passthrough`

### 5.1 Why they resist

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

### 5.2 Proposed bucket taxonomy (every line lands in exactly one)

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

## 6. OPEN-PROVENANCE-DISPLAY: UX options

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

## 7. Brainstorm: other like-for-like same-cloud wins, ranked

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

Note on "gp3->gp3a" from the brief: gp3a is a new type per AWS docs; moving a *gp3* volume to gp3a is not like-for-like (billing model and baseline differ), so it must be advisory with an explicit used-vs-provisioned input, never a twin. `[INFERENCE]`

## 8. Impact on the plan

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

## 9. Open questions for Harsh/Prashant

1. Is the buyer pre-sales/consultant (no access) or an existing FinOps team with COH available? The positioning splits on this.
2. Is same-cloud output used as the fair baseline inside the AWS-vs-GCP comparison? If yes, say so in the report; that is the unique value.
3. Will customers supply CUR with resource IDs, or only Cost Explorer flat CSV? (The strongest rules need resource IDs; I can only verify the docs, not customer behaviour.)
4. Do you need to match COH numbers when a customer has COH on (reconciliation against AWS's own estimates)? If yes, define the tolerance and expected divergence reasons (their utilisation sizing vs our like-for-like).
5. Should Extended Support / public IPv4 / Valkey be in v1 despite not being "twins"? They are flags/advisories with real money and no gate problems.
6. Is `passthrough` an enum value consumed by cur-web's isolated reason pipeline? The new buckets (ledger, adjustments, usage-priced) need reasons in the same closed enum; confirm before adding a parallel mechanism (AGENTS.md rule).

## 10. Sources

Retrieval stamps are WebFetch stored-copy timestamps where given; all treated as read on 2026-12-09 per brief.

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

## UNVERIFIED / not reachable

- CloudHealth (Broadcom) recs: KB pages redirected and failed; whole row NV.
- Harness CCM resource-level AWS recs: docs URL 404.
- Cost Explorer rightsizing and Trusted Advisor behaviour beyond what COH sources; Trusted Advisor tier requirement.
- Spot/NetApp (now Flexera) recommendation behaviour; nOps Graviton details; Cloudability gp2->gp3 specifically; CloudZero gp3.
- G2/Reddit/HN complaint text (G2 pages gave only aggregate scores); "noise" as a sourced complaint.
- Per-GB rates for S3 classes, EFS, interface endpoints, CloudWatch Logs *storage*; CUR usage-type strings for public IPv4 idle vs in-use and Lambda arm64; gp3a GA regions.
- Whether any tool actually suppresses Graviton recs when arch is unknown (docs silent; absence is not proof).
- Cost Explorer/COH behaviour on member accounts and exact opt-in prerequisites.

## Cross-track digest (top 5)

1. gp2->gp3, generation, Graviton, RDS recs are free from AWS COH/Compute Optimizer, utilisation-aware and (after-discounts mode) discount-aware; do not pitch them as the differentiator.
2. Real edge: bill-only (no IAM role) like-for-like + every-dollar ledger + cross-cloud fair baseline. Competing bill-upload tools found (Harness, Usage.ai) are commitments-only.
3. Compute Optimizer sizes EBS from 14 days of CloudWatch; on a flat bill gp2->gp3 cannot be `automatic`, and large gp2 (>1,000 GiB / >170 GiB throughput) can save only about 8-19% or need paid IOPS.
4. 100% coverage needs 8 signed buckets incl. not-a-resource, adjustments, commitment-ledger; reconcile on one declared basis, report "actionable coverage" separately.
5. Missing wins: public IPv4/idle EIP ($0.005/hr), RDS/ElastiCache Extended Support, Valkey, Aurora I/O-Optimized check, NAT/endpoints (advisory), Lambda/Fargate arm64 (20% lower rates) rank above S3/DynamoDB tiering for CUR-only detectability.

## Independent verification notes (2026-12-09)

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

# Track E — `E-design-critique`

> **Correction (independent check, 2026-12-09):** the gp2 to gp3 figures in this file were computed at $0.06 per MiB/s-month. The us-east-1 rate is $0.04, so the "334-375 GiB costs more" band and the "6-9% on large volumes" figure do not hold there; trust Track B (loss case only when matching the 250 MiB/s burst on 171-249 GiB volumes). Redis OSS to Valkey is minimal-downtime, not zero-downtime. See "Independent verification notes" at the end.


Scope: critique of Appendix A (AGENTS.md), Appendix B (interface stub), Appendix C (draft `ResourceUsage`),
Appendix D (anchors) and the cur-web digest (Part 2), as a skeptical staff engineer. Date: 2026-12-09.
Facts come from `_verified-so-far.md` (fetched 2026-12-09) plus two RI pages fetched today. Everything else
is tagged `[INFERENCE]` / `[OPINION]` or `UNVERIFIED`.

---

## 1. Summary

1. The blueprint is built around per-resource CUR thinking. The most common input, the 6-column flat CSV, has no resource, no date, no account, no unit and no cost-basis column. About half of Appendix C cannot be filled from it, and four D-* decisions (D-PRICING, D-IDEMPOTENT, D-BUNDLE for EBS, D-CONFIDENCE) quietly fail on it.
2. Pipeline 3 contradicts D-PRICING. EC2 Instance SPs and Standard RIs are family-locked, so the discount on a covered `m5` does not move to `m7i`/`m7g`. A "discounted twin" either crosses bases or invents a rate.
3. "gp3 = optimal" and "m7g = already optimal" are out of date: gp3a/io2a, m8i/m8a, Graviton5 m9g. D-IDEMPOTENT and D-FRESHNESS pull against each other.
4. "gp2→gp3 is always cheaper, effort none, automatic" holds only if you **don't** match gp2's throughput and IOPS. With the official example rates, matched gp3 costs **more** than gp2 for 334–375 GiB volumes. For large volumes the saving drops to about 6–9%, not 20%.
5. Pipeline 1, "global cheapest, ignores availability", is undefined when prices are keyed by region.
6. The stub returns `list[Twin]`, which loses *why* a row has no twin. That breaks D-COVERAGE and the inherited passthrough-reason policy. `Twin` also has no price, quantity or rule-version fields.
7. `arch_compatible` has no input path at all. On flat input, Graviton (the "biggest savings" tier) produces exactly $0 of recommendations, which is correct but means it ships empty.
8. "Deterministic, no LLM" holds only if equivalence across vendors, generations and SMT, twin preference order, and description parsing are written down as versioned data tables. Today they are implied judgement.
9. Smallest convincing demo: one sandbox account and one month, exported as both the flat CSV and CUR 2.0. Scope is EBS gp2→gp3 plus same-architecture EC2 generation bumps, OD basis only, reconciling to the cent, with savings shown as **ranges** on flat input.

---

## 2. Findings

### 2.1 Internal contradictions (quoted by section / decision ID)

| # | Contradiction | Where | Tag |
|---|---|---|---|
| C1 | **Pipeline 3 vs D-PRICING.** §2: Pipeline 3 is "same as 1/2 but on the committed/effective basis (SP/RI ↔ SP/RI), never crossed". But a Standard RI can only change size "within the same instance family and generation"; AWS says you "can't modify a Reserved Instance from T2 to M2 or from T2 to T3". An EC2 Instance SP covers "one family in one region". Move a covered `m5` to `m7i` and its current effective rate no longer exists, so the twin's "effective" price can only be (a) OD, which crosses bases, or (b) a hypothetical new commitment, which is an invented rate and conflicts with `amortized_fallback`'s "no rate invented". The Database SP covers "Gen 7 and newer instances only", so a gen bump can **gain** commitment eligibility it didn't have. Only Compute SP (and Convertible RI via exchange) carries over. | §2, D-PRICING, §10 "Reuse the od_basis policy wholesale" | [VERIFIED https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/ri-modifying.html, 2026-12-09; https://aws.amazon.com/savingsplans/faq/, 2026-12-09; https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/reserved-instances-types.html, 2026-12-09] + [INFERENCE] |
| C2 | **D-IDEMPOTENT vs reality and D-FRESHNESS.** "Already gp3, already m7g → already optimal". gp3a exists, and AWS guidance says >1.5 TiB or >250 GiB unused → gp3a. m8g and Graviton5 m9g exist. So "already optimal" is a function of *today's* rule set, not a fixed property. D-FRESHNESS ("notice new generations") guarantees re-nagging next month, which D-IDEMPOTENT forbids. | D-IDEMPOTENT, D-FRESHNESS, §8.5 | [VERIFIED https://docs.aws.amazon.com/ebs/latest/userguide/general-purpose.html, 2026-12-09; https://aws.amazon.com/about-aws/whats-new/2026/06/ec2-m9g-m9gd-instances-graviton5-processors-available, 2026-12-09] |
| C3 | **D-FRESHNESS vs D-PRICING-TRUTH.** D-FRESHNESS: "rates sourced from the AWS Price List API, not a hand-maintained table". D-PRICING-TRUTH: "the official page wins over catalog… Pin rates with the source URL in a comment", which is a hand-maintained table. AWS confirms that the pricing page wins over the price list file. Two sources of truth, and no rule for which one the engine reads at runtime. | D-FRESHNESS, D-PRICING-TRUTH, §12 | [VERIFIED https://docs.aws.amazon.com/awsaccountbilling/latest/aboutv2/price-changes.html, 2026-12-09] |
| C4 | **gp2→gp3 confidence.** §4 says effort `none`. The Appendix B comment says `AUTOMATIC  # just do it (gp2 -> gp3)`. Appendix D says `default_confidence: "automatic"`. Part 3 #1 (working position) says `safe` on flat input. Three places, two answers. | §4, App. B, App. D, Part 3 #1 | [INFERENCE] |
| C5 | **Effort scale vs AWS's own tool.** The blueprint gives gp2→gp3 `none`, gen bump `low` and Graviton `medium`. Cost Optimization Hub gives EBS upgrade Low, EC2 upgrade without hypervisor change Medium (with change High), and Graviton High / Very high. Finance will see our numbers next to AWS's and conclude we understate effort. | §4, App. B, App. D | [VERIFIED https://docs.aws.amazon.com/cost-management/latest/userguide/coh-optimization-strategies.html, 2026-12-09] |
| C6 | **D-GATE vs D-CONFIDENCE.** "A candidate is either a valid twin or it is not emitted." Yet `NEEDS_REVIEW  # Graviton, anything workload-dependent` is emitted. If validity depends on the workload, it wasn't proven, so the gate is soft. Either needs-review twins are "valid" (and the label is cosmetic) or the gate lets unproven twins through. Also, cur-web's PERFECT/EQUIVALENT/COMPROMISE tiering (Part 2) is a graded scheme the blueprint says it borrows, which sits awkwardly with "gate, not score". | §3.1, D-GATE, D-CONFIDENCE, App. B | [INFERENCE] |
| C7 | **Arch rule, two versions.** §3 says `arch` "must match source unless arch_compatible=true" (both directions). The stub's `arch_gate_ok` returns `True` for ARM→x86 with a comment that it is "not gated here". | §3, App. B | [INFERENCE] |
| C8 | **D-ENGINE vs §9 and §3.** D-ENGINE: "If built standalone and 'unified later', unification never happens cleanly". §3: `aws_to_gcp` refactored "LATER… Until then it stays in cur-web". §9 step 5 does exactly what D-ENGINE says fails. | D-ENGINE, §3, §9 | [INFERENCE] |
| C9 | **"Almost the entire pipeline is reused" vs Part 2.** §1: "The only new work is pointing the candidate generator at AWS targets". §10: the sizer "IS the twin-finder core. Swap GCP family tables". Part 2 says the sizer is an 11.8k-line GCP-coupled file and the plan is a *new* generator. Also, cur-web's Mapping, Review and Outlier-triage phases are LLM sub-agents, so "reuse the pipeline" and "deterministic v1" can't both hold for phases 2, 3 and 5. | §1, §10, Part 2 | [INFERENCE] |
| C10 | **Pipeline 1 is undefined.** "Global cheapest valid twin (ignores availability)". Pricing is "region-keyed" (§1). A twin not offered in the region has no price there, so P1 must take a price from another region, and that is the cross-region move §7 says is advisory only. | §2, §7 | [INFERENCE] |
| C11 | **Statuses are per resource, but there are three pipelines.** D-COVERAGE has one status per resource. A row can be `optimized` in P1, `passthrough(not offered in region)` in P2 and "commitment stranded" in P3. The §7 column set has one `status` column. | D-COVERAGE, §7 | [INFERENCE] |
| C12 | **D-NOISE vs D-COVERAGE.** Rows "filtered" by the threshold must still be counted in the 100%. There is no status for "twin exists, saving below threshold". The anchor has both `absolute_usd_per_month: 1.0` and `percent_of_current: 0.5`, and AND/OR is undefined. | D-NOISE, D-COVERAGE, App. D | [INFERENCE] |
| C13 | **D-ANCHORS `compute` vs `display`.** If `compute=false`, what status do rows of that dimension get? Is the run's total savings computed over displayed or computed dimensions? If gp2→gp3 is computed but not displayed, does the headline include it? Different answers make two reports of the same bill disagree. | D-ANCHORS, App. D | [INFERENCE] |
| C14 | **Effort enum covers cases that are never recommended.** `HIGH = "high"  # region move, cross-engine`. Region moves are "advisory, not a recommendation" (§7) and RDS twins "stay within the same engine" (§8.3). Meanwhile Redis OSS → Valkey **is** a cross-engine move that AWS documents as zero-downtime in-place. | App. B, §7, §8.3 | [VERIFIED https://aws.amazon.com/elasticache/pricing/, 2026-12-09] + [INFERENCE] |
| C15 | **Free-text proof vs inherited policy.** Part 2 says the customer-facing note text "must never be read to make decisions — decisions use structured fields". Yet `perf_equivalence_basis: str`, `caveats: list[str]` and `addback_components: list[str]` are free text, and the "proof" (§0, §3) is a sentence. | App. B, Part 2 | [INFERENCE] |
| C16 | **Provenance layering.** `Twin` carries `pricing_basis`, `priced_as_of`, `source_pricing_url`, but the docstring says "Ranking by price happens downstream", so the generator does not price. Defaults are `""`, which means "never emit a number without its provenance" (§12) is violated silently by default. | App. B, §5, §12 | [INFERENCE] |
| C17 | **`od_basis` enum drift.** Appendix C lists `reconstructed`. Part 2 / cur-web uses `reconstructed_resolved`. Small, but it is exactly what breaks a "reuse wholesale" port. | App. C, Part 2 | [INFERENCE] |
| C18 | **`arch` source.** Appendix C maps `arch` to `product/processorArchitecture`. The verified product-column docs show only "32-bit"/"64-bit" sample values, not x86 vs Arm. Arch must come from an instance-type table (cur-web `ec2-instance-types.json` has `arch`). | App. C | [VERIFIED https://docs.aws.amazon.com/cur/latest/userguide/product-columns.html, 2026-12-09] |

### 2.2 Appendix C, field by field, against the flat 6-column CSV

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
| `sp_ri_discount_pct` | none | **No** | Appendix C says "Per-SP/RI granularity, NOT bill-wide avg", which flat input cannot give. Only portfolio defaults are left (`0.38/0.52/0.30/0.70` from cur-web config). Those are UNVERIFIED assumptions, not AWS facts, and must be labelled as such on every Pipeline-3 number. |
| `arch` | instance-type table lookup | Yes, when an instance type parses | Not `processorArchitecture` (C18). Needs an `unknown` value for rows without an instance type. |
| `arch_compatible` | **nothing** | **No** | See 2.5. On flat input there is not even a resource to attach the assertion to. |
| `vcpus`, `memory_gb` | instance-type table | Yes | The table must be refreshed for m8*/m9g (D-FRESHNESS). |
| `attached_storage` | instance-type table | Partial | cur-web's `ec2-instance-types.json` has "vcpus, ram_gb, arch, chip" and **no storage** (Part 2). CUR `product/storage` has it ("1 x 900 NVMe SSD", "EBS Only"), so the table must be extended. [VERIFIED https://docs.aws.amazon.com/cur/latest/userguide/product-columns.html, 2026-12-09] |
| `baseline_iops`, `baseline_throughput` | none | **No (EBS)** | gp2 IOPS is 3/GiB **per volume**. An aggregate GB-month gives no volume count or size distribution. |
| `engine` | parse RDS usage type / description | Partial | RDS usage-type and operation engine codes are only third-party sourced, so UNVERIFIED (per `_verified-so-far`). **Engine version** is absent from both flat CSV and the product columns, yet Graviton RDS eligibility depends on minimum minor versions. Extended Support usage rows imply an old major version only. [VERIFIED https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/Concepts.DBInstanceClass.Support.html, 2026-12-09] |
| `license` | description text ("Windows", "RHEL", "SQL Std") | Partial | The operation codes (`RunInstances:0002`, `:0800` BYOL…) are not in the flat CSV, and BYOL vs license-included is ambiguous from text. [VERIFIED https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/billing-info-fields.html, 2026-12-09] |
| `is_workload` | classifier | Yes | A boolean is too coarse. Needs the not-a-resource bucket (tax, support, credit, refund, Marketplace, data transfer). |
| *(missing)* | — | — | `tenancy`, `period_start/end`, `account_id`, `currency`, `usage_unit`, `grain`, `data_richness`, `source_row_refs` (for the reconciliation audit), `commitment_scope` (family-locked vs flexible). |

### 2.3 §6 decisions, one by one, against flat input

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

### 2.4 Where "deterministic v1, no LLM" breaks or hides judgement

1. **"Performs the same" across vendors, generations and SMT is a judgement table.** "Same vCPU/mem" is not a performance claim. On Intel and (most) AMD, a vCPU is a hyperthread; on Graviton it is a physical core. Some AMD generations change this (UNVERIFIED which). Intel→AMD at the same architecture can lose ISA extensions or vendor-specific accelerators and change ISV licensing. Someone has to write `equivalence_class(source) → allowed twins` by hand. That's fine, but it is curated data with an owner and a version, not a derivation. [INFERENCE]
2. **Twin preference order.** For `m5.xlarge`, valid x86 twins include m6i/m6a/m7i/m7a/m8i/m8a and `-flex` variants. When the cheapest is an *older* AMD (m6a) or a `flex` variant with different CPU behaviour (UNVERIFIED specifics), is that the rec? Deterministic code needs an explicit, written tie-break (e.g. exclude flex; prefer same vendor; at most N generations ahead; cheapest among those). Otherwise the "cheapest" rule picks something an engineer will reject. [OPINION]
3. **Description and usage-type parsing.** Deterministic but brittle (AWS warns). cur-web's LLM mappers presumably absorbed unknown strings; v1 must route every unparsed row to `passthrough(unclassified)`. 100% reconciliation still holds, but the *optimized share* depends on rule coverage, so track it as a KPI. [INFERENCE]
4. **Losing cur-web Phase 3 (Review) and Phase 5 (Outlier triage).** Those LLM phases are the safety net that catches bad picks. Without them, the replacement must be a golden-fixture corpus (synthetic, not customer data) + catalog cross-checks + a "rejected candidates" audit trail. [INFERENCE]
5. **Price List SKU selection.** One instance type has several SKUs (OS, license, tenancy, preinstalled software, `capacitystatus` Used/Unused/Allocated). Picking "the" OD price is a deterministic filter that must be specified per resource type. [VERIFIED https://docs.aws.amazon.com/cur/latest/userguide/product-columns.html, 2026-12-09] + [INFERENCE]
6. **gp2→gp3 provisioning level.** Match gp2 baseline? gp2 burst? gp3 default? AWS's own page "gives no guidance on what IOPS/throughput to provision" (verified note). Whatever is chosen is a policy, and it must be stated in the provenance. [VERIFIED https://docs.aws.amazon.com/ebs/latest/userguide/general-purpose.html, 2026-12-09]
7. **"Pricing page wins" is a manual duty.** Verifying the catalog against pages cannot be deterministic runtime behaviour. It needs a scheduled human or offline check and a pinned override table (C3).

### 2.5 Risks in each D-* decision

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

### 2.6 gp2→gp3 is not "always cheaper at equal-or-better perf" (worked example)

Uses the **example** rates on the EBS pricing page ("in a region that charges"), so treat the absolute numbers as illustrative and the *shape* as the finding. [VERIFIED https://aws.amazon.com/ebs/pricing, 2026-12-09; https://docs.aws.amazon.com/ebs/latest/userguide/general-purpose.html, 2026-12-09]
Inputs: gp2 $0.10/GB-mo; gp3 $0.08/GB-mo, $0.005/IOPS-mo above 3,000, throughput $0.06/MB/s-mo above 125 (the pricing page; other AWS pages say **$0.04**, conflict unresolved). gp2 = 3 IOPS/GiB (max 16,000), throughput 250 MiB/s at ≥334 GiB.

| gp2 size | gp2 $/mo | gp3 matched to gp2 baseline (IOPS + throughput) | Saving | [INFERENCE] |
|---|---|---|---|---|
| 100 GiB | 10.00 | 8.00 + ~0.18 (128 MiB/s) | ~18% | |
| 350 GiB | 35.00 | 28.00 + 7.50 (250 MiB/s) = 35.50 | **−1.4% (gp3 costs more)** | break-even 375 GiB @ $0.06, 250 GiB @ $0.04 |
| 2,000 GiB | 200.00 | 160 + 15 (6,000 IOPS) + 7.50 = 182.50 | 8.75% | |
| 5,334 GiB | 533.40 | 426.72 + 65 (16,000 IOPS) + 7.50 = 499.22 | 6.4% | |

The 20% headline holds only if you **don't** provision gp3 to gp2's throughput and IOPS. In the 334–375 GiB band, matching costs more. On flat input the volume-size mix is unknown, so the honest output is a **range**: `[saving with full matching (unknown mix → conservative), 20% × gp2 GB-mo $]`. Adding gp3a makes "gp3 is the target" wrong for large or mostly-empty volumes. For RDS, gp3 has fixed 3,000/125 below 400 GiB (MySQL/PG; Oracle 200 GiB) and striping changes at the threshold, so `effort=none` for RDS storage is not established. [VERIFIED https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/CHAP_Storage.html, 2026-12-09]

### 2.7 Missing decisions

| # | Missing decision | Why it matters | Tag |
|---|---|---|---|
| M1 | **Time grain and partial months.** Flat CSV has no date. CUR can be hourly/daily/monthly. Part 2's scope rule: "never ask the user to pick a month". So is the output "$ over the input period" or "$/month"? How do you normalise multi-month files? | Every savings figure carries a unit. | [VERIFIED https://docs.aws.amazon.com/cur/latest/userguide/table-dictionary-cur2.html, 2026-12-09] + [INFERENCE] |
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

### 2.8 Interface stub (Appendix B) defects

| # | Defect | Fix direction | Tag |
|---|---|---|---|
| S1 | `generate_candidates → list[Twin]`: `[]` means already-optimal **or** no rule **or** all gated out **or** unsupported service **or** anchor off. Part 2's policy is that the reason is stamped by "the mapper that knows why". The generator knows, but the return type throws it away, and the caller would have to re-derive it, which is a parallel reason-stamping mechanism (forbidden). | Return a `CandidateResult{status, passthrough_reason(enum), twins, rejected[]}`. | [INFERENCE] |
| S2 | `Twin` has no `unit_price`, `quantity`, `total_cost`, `region`, `sku`, `rule_id`, `rule_version`, `catalog_version`, `addback_cost`. Bundle add-back has names but no $. | Split `Twin` (generator, price-free) from `PricedTwin` (pricing engine, carries all provenance). | [INFERENCE] |
| S3 | `arch_gate_ok` lets ARM→x86 through ungated, contradicting §3 (C7). ARM→x86 is a rebuild of equal effort. | Symmetric gate: any arch change requires assertion. | [INFERENCE] |
| S4 | `Arch` has no `UNKNOWN` (rows without an instance type) and no way to express Mac families (UNVERIFIED how CUR labels them). `arch_compatible: bool|None` carries no provenance (who, when, scope). | Add `UNKNOWN`; make the assertion an object. | [INFERENCE] |
| S5 | Confidence and effort defaults are hard-coded in enum comments (`AUTOMATIC  # gp2 -> gp3`, `MEDIUM # Graviton`), contradicting Part 3 #1 (flat → safe) and COH (C4, C5). | Compute from (rule, data_richness); keep defaults only in the anchor/rule data. | [INFERENCE] |
| S6 | Filter order: step 3 "capability equivalence" runs before step 4 "bundle re-add", so `r5d → r6i + EBS` is rejected at step 3 for missing local disk before it can be re-added. | Either bundle-compose before the capability check, or declare local-NVMe = passthrough in v1. | [INFERENCE] |
| S7 | `perf_equivalence_basis: str`, `caveats: list[str]` are free text (C15). | Structured: `{rule_id, compared: {vcpu: (src, tgt), …}, unchecked: [...]}` (reuse `meets_or_exceeds`'s "unchecked" concept); caveat codes as an enum; render text at report time only. | [INFERENCE] |
| S8 | `resource` is untyped; no context param (catalog, region availability, assumption set, anchors), so implementations will reach for globals and determinism suffers. | `generate_candidates(resource, ctx)`. | [OPINION] |
| S9 | Provenance defaults `""` (C16). | Required fields; validation gate rejects empties. | [INFERENCE] |
| S10 | No notion of *one chosen* twin vs alternatives (M11). | Ranking output marks `chosen` per pipeline. | [INFERENCE] |

---

## 3. Impact on the plan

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
| **§1 / §10 reuse claims** | **Overclaimed** (C9). Replace "This IS the twin-finder core" with Part 2's "new small generator, borrow leaves". |
| **Part 3 #5 build order** | **Confirmed**, with two changes: (1) the vertical slice should run P1/P2 on OD only; P3 waits for the C1 redesign. (2) Before step 1, add a "flat-vs-CUR same-month" fixture (see Demo). |
| **OPEN-COMMITMENT-MODELING** | **Interacts with C1/M12**: the flag must be computed *after* the twin choice, on the twin's family. Otherwise you flag an RI for a box you're telling them to leave. |

---

## 4. Brainstorm (ranked by credibility risk: highest first)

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

## 5. Five riskiest assumptions (each with a cheap test)

| # | Assumption | Why risky | Cheap test (≤1 day, no customer data) |
|---|---|---|---|
| R1 | **The flat CSV's `Cost ($)` has a knowable, consistent basis that can be compared to catalog OD twin prices** (D-PRICING holds on the most common input). | The basis (unblended/amortized/net) isn't in the file; SP coverage may be invisible; the description rate may not equal the catalog rate; no date column. | In a sandbox account with one small SP or RI, export the same month as the flat CE CSV *and* CUR 2.0. Join on (region, usage type). Check which CUR cost column `Cost ($)` equals, and whether the description rate == `pricing_public_on_demand_rate` == the Price List rate. |
| R2 | **A newer generation at the same vCPU/mem is cheaper and "performs the same"** (§4 easy tier). | Newer is not always cheaper per hour (UNVERIFIED for specific pairs, e.g. m6i→m7i). Cross-vendor and SMT differences. | Script over the Price List bulk files for ~10 regions: for every (family N, size) → (N+1, N+2, AMD, Graviton) pair, compute the % where the twin is cheaper in the same region and OS. Output a matrix; any pair <100% cheaper becomes a catalog-driven rule, not an assumption. |
| R3 | **Pipeline 3 can show a discounted twin "on the same basis"** as the current committed row. | Standard RIs and EC2 Instance SPs are family-locked; Database SP is Gen 7+ only; a twin either strands or gains coverage (C1, M12). | Paper exercise on 3 synthetic CUR rows (Compute SP-covered m5, EC2-Instance-SP-covered m5, standard-RI-covered m5). Have Harsh/Prashant compute P3 by hand per the current spec. If the three hand results disagree, the spec is under-defined. |
| R4 | **gp2→gp3 is safe and saving from aggregate GB-months** (`automatic`/`none` per App. B/D). | Matched gp3 is costlier for 334–375 GiB volumes and saves only ~6–9% on large ones (2.6). gp3a is now better for large/empty volumes. The throughput rate itself is in conflict ($0.06 vs $0.04). | Take a size histogram from any sandbox or public-sample CUR with resource IDs, run the matched-cost formula per volume, and compare with the naive 20%. Resolve the $0.04/$0.06 conflict against the regional pricing page (Track B). |
| R5 | **`arch_compatible` will be supplied, so Graviton produces recommendations.** | No input path exists (M4). Flat input has no resource to attach it to. Default unknown → $0. The "biggest savings" tier may ship empty. | Before building: mock the report with a "Graviton potential (gated, not counted)" column and show it to 2–3 prospective users. Ask "would you fill in this per-account/per-group sheet?" Count yeses. If <2/3, Graviton is v2, or it needs inference (Compute Optimizer export ingestion). |

Runner-up: R6, that description and usage-type parsing stays stable enough for deterministic rules. Test: diff the descriptions of the same usage types across 3 Price List versions.

---

## 6. Smallest end-to-end demo that convinces finance and engineering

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

## 7. Open questions for Harsh/Prashant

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

## 8. Sources (all retrieved 2026-12-09)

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

## Digest — 5 most important findings

1. Pipeline 3 as written contradicts D-PRICING: family-locked Standard RIs and EC2 Instance SPs don't follow a gen bump or Graviton move. Redesign P3 with stranded-commitment cost as a negative line.
2. The flat 6-column CSV breaks per-resource assumptions: no date, account, unit, cost basis or volume sizes. Add `grain`/`data_richness`, make confidence depend on it, and show flat savings as ranges.
3. gp2→gp3 is not "always cheaper at equal perf". Matched gp3 is break-even or costlier around 334–375 GiB and saves ~6–9% on large volumes. gp3a, m8*/m9g make "already optimal" perishable (D-IDEMPOTENT vs D-FRESHNESS).
4. The interface stub loses passthrough reasons (`[]`), has no price fields, gates ARM→x86 asymmetrically, and uses free-text "proofs". Return a typed result with rejected candidates.
5. Graviton ships at $0 until an `arch_compatible` input path is decided. Determinism needs curated, versioned equivalence and twin-preference tables, and effort labels aligned with AWS's own Cost Optimization Hub.

## Independent verification notes (2026-12-09)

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

# Independent verification report (2026-12-09)

Checked 65 claims: 52 confirmed, 8 wrong, 5 could not confirm. Sources are official AWS pages fetched via WebFetch (stored copies, stamps 2026-10 to 2026-12-09); no shell curl. 'Confirmed' for EC2 prices means read from AWS's own pricing JSON (publication 2026-12-08T22:57:38Z).

## 1. gp2 -> gp3 recomputation (us-east-1)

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

## 2. Everything checked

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

## 3. Cross-file consistency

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

