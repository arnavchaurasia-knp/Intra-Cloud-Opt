# F1: Verification of CUR tokens and tools (follow-up to the all-tracks research)

Date: 2026-12-09. Scope: Q1, Q2, Q6, Q7, Q8 from the F1 brief. Items already confirmed in `Intra-Cloud-Opt-research-all-tracks.md` are not repeated unless they are re-confirmed or refined here.

Tags: `[VERIFIED url, 2026-12-09]` means an official AWS source fetched today (WebFetch sometimes served a stored copy; the copy's date is noted where it matters). `[INFERENCE]` is reasoning from verified facts. `UNVERIFIED` means no official source was found; any third-party lead is labelled **third-party lead** and is not a citation.

Source-strength note: several answers rest on **AWS sample code** in the AWS-owned GitHub org `aws-solutions-library-samples` (Cloud Intelligence Dashboards, CID). That counts as official under the brief. However, it is AWS's dashboard team's working code, not a documented schema contract. Where an answer rests only on CID code, the URL is the raw GitHub file.

CID files used:
- `CID-proxy` = https://raw.githubusercontent.com/aws-solutions-library-samples/cloud-intelligence-dashboards-framework/main/cid/helpers/cur_proxy.py (the hand-written `cur1to2_mapping` that maps legacy CUR columns to CUR 2.0 expressions)
- `CID-KPI` = https://raw.githubusercontent.com/aws-solutions-library-samples/cloud-intelligence-dashboards-framework/main/cid/builtin/core/data/queries/kpi/kpi_instance_all_view.sql
- `CID-summary` = https://raw.githubusercontent.com/aws-solutions-library-samples/cloud-intelligence-dashboards-framework/main/cid/builtin/core/data/queries/cid/summary_view.sql

---

## Q1. CUR 2.0 `product` map key spellings, and which product fields are top-level columns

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

Impact: the IR mapping table in Track A (lines 92–97 of the all-tracks doc) can replace "`product.database_engine`? (UNVERIFIED)" with `product['database_engine']`, sourced from AWS sample code. The keys `engine_major_version` and `extended_support_pricing_year` in CID-proxy suggest that Extended Support rows carry the engine major version as a product attribute. That would partly close the "engine version is not in CUR" gap for ES rows. `[INFERENCE]`: confirm against a real CUR 2.0 file before relying on it.

---

## Q2. Usage-type and operation tokens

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

## Q6. Source of the 6-column CSV `Service, Region, Custom Usage Type, Description, Usage Quantity, Cost ($)`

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

## Q7. Savings Plans codes: Price List and CUR `savings_plan_offering_type`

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

## Q8. Graviton recommendations when the workload type is unknown; COH "Upgrade → RDS DB instance"

| Item | Answer | Tag | URL |
|---|---|---|---|
| Compute Optimizer, unknown workload | **Still shown, not suppressed.** Migration effort is **Medium** when a workload type "can't be inferred" but a Graviton type is recommended. The other levels: Very low = same CPU architecture; Low = EMR inferred plus Graviton; High = different architecture and no known compatible version of the workload. Graviton recommendations appear when the CPU architecture preference is set to `Graviton (aws-arm64)` ("Current" shows same-vendor/architecture ones). | [VERIFIED https://docs.aws.amazon.com/compute-optimizer/latest/ug/view-ec2-recommendations.html, 2026-12-09] | same |
| Compute Optimizer, inferred types | EMR, Cassandra, Hadoop, Memcached, NGINX, PostgreSQL, Redis, Kafka, SQL Server. Inference can be deactivated. The page says nothing about suppression. | [VERIFIED https://docs.aws.amazon.com/compute-optimizer/latest/ug/inferred-workload-type.html, 2026-12-09] | same |
| Cost Optimization Hub, unknown workload | **Still shown, with higher effort.** "Migrate to Graviton": EC2 instance / ASG *with* a Graviton-compatible inferred workload type = **High**; *without* one = **Very high**; restart Yes, rollback Yes. | [VERIFIED https://docs.aws.amazon.com/cost-management/latest/userguide/coh-optimization-strategies.html, 2026-12-09] | same |
| COH Upgrade → RDS DB instance | **Re-confirmed:** Upgrade / RDS DB instance / All / **Medium** / restart Yes / rollback Yes. Also: Upgrade / RDS DB instance storage / All / Low / No / Yes; Migrate to Graviton / RDS DB instance / All / Medium / Yes / Yes. This closes verification-report item #65 ("could not confirm"). | [VERIFIED same, 2026-12-09] | same |
| Implication | AWS tools rank unknown-compatibility Graviton moves by effort; they do not gate them out. The project's hard gate (`arch_compatible=unknown` means no Graviton twin) is stricter than both AWS tools, and this is now documented, not just "absence in docs". | [INFERENCE] | |

---

## Still unverified (carry forward)

1. Q1: `database_edition` key spelling (CID maps only `edition`); the value sets of `deployment_option` and `memory`; whether `engine_major_version` / `extended_support_pricing_year` are populated on real ES rows. All keys rest on AWS sample code, not the dictionary page, so confirm them against one real CUR 2.0 file.
2. Q2: full RDS ES token format; ElastiCache ES token (no lead at all); RDS `Multi-AZUsage` and `Multi-AZClusterUsage` (third-party only, and the abbreviated `xl` sizes need handling); Aurora I/O-Optimized storage and instance tokens (third-party storage lead only; no instance lead); ElastiCache `NodeUsage` (third-party only); EC2 and RDS `CPUCredits` (third-party only); gp3a/io2a (nothing anywhere); exact Lambda ARM tokens (official only as the `%ARM%` pattern); `CreateDBInstance:00NN` codes.
3. Aurora `StorageUsage`/`StorageIOUsage` rest on an AWS-employee Builder Center post, not AWS docs.
4. Q6: no official tool matches the 6-column shape, so its origin and cost basis remain unknown. Billing Conductor, Migration Evaluator and reseller portals were not checked to column level. The public Pricing Calculator CSV column set is undocumented.
5. Q7: CUR `savings_plan_offering_type` and `line_item_product_code` values for Database SP. The contents of `AWSDatabaseSavingsPlans` / `AWSMachineLearningSavingsPlans` are unread (existence-only probe).

## Third-party leads used (not citations)
- cur.vantage.sh usage-type pages: Multi-AZUsage, Multi-AZClusterUsage, ExtendedSupport:Yr1-Yr2:MySQL5.7, Aurora:StorageIOUsage, Aurora:IO-OptimizedStorageUsage, NodeUsage:cache.*, CPUCredits:t3, CPUCredits:db.t3/db.t4g, Lambda-GB-Second-ARM.
- re:Post article on RDS ES costs (authorship not stated; LIKE '%ExtendedSupport%').
- dev.classmethod.jp gp3a posts (no tokens found).


---

# F2 — Price List value verification (Q3, Q4, Q5)

Retrieved 2026-12-09. Official AWS sources only. Builds on Track B §2.1 and Track C §2.5 of `Intra-Cloud-Opt-research-all-tracks.md`. Items already confirmed there are only referenced here.

## How the data was obtained (routes)

| Route | Result |
|---|---|
| (1) Price List bulk API: `pricing.us-east-1.amazonaws.com/offers/v1.0/aws/index.json`, `AmazonEC2/current/region_index.json`, `AmazonRDS/current/us-east-1/index.csv`, `AmazonEC2/current/us-east-1/index.csv` | **FAILED.** WebFetch returned "[binary data]" (the JSON indexes and the RDS CSV) or a client error (the EC2 CSV, which is multi-GB). No usagetype rows could be read. |
| (2a) Static JSON loaded by the EBS pricing page: `https://b0.p.awsstatic.com/pricing/2.0/meteredUnitMaps/ec2/USD/current/ebs.json` | **WORKED.** Manifest: `serviceId` ec2, `source` ebs, published 2026-12-07T19:42:34Z, index `plc-ec2-usd-20261207194234`. The file holds about 711k characters and was read in seven 100k-character windows. Each region maps either a descriptive key (for example `"Provisioned Throughput gp3 per GiBps mo"`) or an opaque hash key to `{rateCode (SKU.offerTermCode.rateCode), price}`. It has **no** usagetype or unit fields; the unit is only in the descriptive key text. |
| (2b) Static JSON for RDS storage: `https://b0.p.awsstatic.com/pricing/2.0/meteredUnitMaps/rds/USD/current/rds-storage.json` | **WORKED.** Manifest: `source` rds-storage, published 2026-12-02T14:22:57Z. WebFetch served a copy stored on 2026-12-04. Keys are engine-agnostic (for example `"Database Storage Single AZ General Purpose-GP3"`). |
| (2c) `rds-postgresql-ondemand.json` (same path) | Exists, published 2026-12-08, but holds instance-hour rates only; none of its 16 set names mention Extended Support. Guessed names (`rds-postgresql-storage`, `rds-mysql-storage`, `rds-extended-support`, `rds-postgresql-extended-support`, `rds-mysql-extended-support`, `rds-extendedsupport`, `rds-extended-support-ondemand`, `rds-postgresql-general-purpose-storage`, `rds-postgresql-gp3-storage`) all returned **404**. |
| (3) Official pricing pages and docs | The EBS, RDS MySQL, RDS PostgreSQL and Aurora pricing pages render their rate tables with JavaScript; WebFetch sees only worked examples. Release-calendar docs worked (Q5). |
| (4) Pricing Calculator definitions | Not attempted beyond (2). The JSON in (2) is the same "plc" price-list-catalog data the calculator and pricing pages use. |

---

## Q3. us-east-1 list values

Route 2a = `ebs.json`, route 2b = `rds-storage.json`. "Hash" means the entry sits under an opaque key, so it is not labelled in the file.

### EBS (AmazonEC2)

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

### RDS (MySQL / PostgreSQL / MariaDB): storage, us-east-1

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

### RDS Extended Support rates (per vCPU-hour)

| Item | Value | Tag |
|---|---|---|
| RDS MySQL 8.0, us-east-1, year 1–2 / year 3 | not obtained | **UNVERIFIED**. The pricing-page tables are JavaScript-collapsed; no static ES JSON was found (all guessed names 404); the docs ES charges page gives no rates. |
| RDS PostgreSQL 13, us-east-1, year 1–2 / year 3 | not obtained | **UNVERIFIED**, same reasons |
| Only published examples (all $0.100 → $0.200) | MySQL 5.7, Ohio: $0.100 (2024-03-01 to 2026-02-28), then $0.200. PostgreSQL 12, Ohio: $0.100 (2025-03-01 to 2027-02-28), then $0.200. PostgreSQL 11, N. Virginia, year 1: $0.100 (db.r5.large, 2 vCPU = $0.200/hr). Aurora PostgreSQL 12, Ohio: $0.100 then $0.200. | [VERIFIED https://aws.amazon.com/rds/mysql/pricing/ ; https://aws.amazon.com/rds/postgresql/pricing/ ; https://aws.amazon.com/rds/aurora/pricing/, 2026-12-09] |
| MySQL 5.7 (RDS and Aurora v2), after the extension to 2029-06-30 | stays at the year-3 price through 2029-06-30; no year-4 price | [VERIFIED https://aws.amazon.com/about-aws/whats-new/2026/06/rds-mysql-es-extension, 2026-12-09] |
| Region dependence | Pricing pages say ES rates depend on Region and calendar date. Example: the EU sovereign cloud page lists PostgreSQL 12 at €0.858137 → €1.716274. | [VERIFIED https://www.aws.eu/rds/postgresql/pricing/, 2026-12-09] |

[INFERENCE, not a value] Every published example uses $0.100 / $0.200 for US regions, so the MySQL 8.0 and PG 13 US rates are probably the same. The engine should not hard-code this; ES lines are already priced in the bill (Track C).

---

## Q4. Per-region gp3 / gp2 table (from ebs.json, route 2a)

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

### Verdict: "$0.06 per MiB/s-month anywhere?"

- **No parent AWS Region charges exactly $0.06.** Among the 11 requested regions, the range is $0.040 (US East/West) to $0.076 (São Paulo, which is **above** $0.06).
- **Exactly $0.06 does exist, but only in US Local Zones.** These are priced at 61.44 per GiBps-mo = $0.06/MiB/s-mo, with gp3 at $0.12/GB-mo: Atlanta, Chicago, Dallas, Houston, Miami, Minneapolis, Las Vegas (gp3 IOPS $0.0075, gp2 $0.15), Denver, Portland, and New York City (hash key only). [VERIFIED ebs.json, 2026-12-09]
- Other zones above $0.06: Colombia (Bogotá) 62.3616 → $0.0609; Greece (Athens) $0.072, Turkey (Istanbul) $0.0696 and Vietnam (Hanoi) $0.0672. The last three are published in a different unit (see traps).
- So the pricing page's "$0.06" example is a real rate, the US Local Zone rate, and **not** the us-east-1 rate. us-east-1 is $0.04, which confirms Track B.

---

## Q5. Aurora Extended Support dates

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

## Price List unit traps the engine must handle

1. **gp3 throughput is published per GiBps-month** (key `Provisioned Throughput gp3 per GiBps mo`, us-east-1 = 40.96). Divide by 1,024 to get $/MiB/s-month. Reading 40.96 as $/MiBps overstates cost 1,024×. This confirms the claim from re:Post/AWS Support with official JSON. [VERIFIED ebs.json]
2. **Mixed units under the same key.** In some Local Zones (Greece/Athens 0.072, Turkey/Istanbul 0.0696, Vietnam/Hanoi 0.0672) the value under the *same* "per GiBps mo" key is evidently already per MiBps: dividing by 1,024 would give about $0.00007, and each value is exactly 0.5 × that zone's gp3 $/GB. [VERIFIED values; INFERENCE on the unit]. **Gate:** after normalising, require $/MiBps-mo to fall in about [0.3, 0.7] × gp3 $/GB-mo. If the raw value is < 1, treat it as per-MiBps; if it is > 1, divide by 1,024. Otherwise flag `price_unit_anomaly`. Check the Price List `unit` field per SKU and never trust the region-wide label.
3. **RDS throughput is published around $0.08** (no unit in the file), so it is not on the GiBps scale. Do not apply the EC2 ÷1,024 rule to AmazonRDS. RDS unit: UNVERIFIED (probably MiBps-mo).
4. **Per-IO units.** Magnetic I/O is published per single I/O (0.00000005); multiply by 1e6 to get "per million". RDS magnetic `System Operation` is 0.0000001 per I/O.
5. **Duplicate and untyped keys.** gp2 appears both as `Storage General Purpose GB Mo` and `...gp2 GB Mo`, and magnetic both as `Storage Magnetic GB Mo` and `...standard GB Mo`, with the same rate code. Dedupe on SKU/rateCode, not on description.
6. **Unlabelled SKUs.** New products (gp3a/io2a) and Multi-AZ EBS appear only under hash keys in the page JSON. Their values collide exactly with gp3/io2 values (0.08, 0.005, 40.96, 0.125, 0.065), so matching on price alone is ambiguous. Resolve via the Price List `usagetype`/`volumeApiName` attributes only, never by value.
7. **RDS storage is engine-agnostic**, with `-GP3` / `-IO2` / `-Aurora` suffixes; the gp2 key has **no** suffix. Single-AZ and Multi-AZ are separate SKUs (Multi-AZ ≈ 2×, but not always exactly: Cape Town gp3 0.302 vs gp2 0.301).
8. **Local Zones sit beside regions** in the same file with prices about 1.5× (US LZs) and sometimes no gp3 storage key at all. Map the CUR `product/location` exactly; never fall back from a Local Zone to its parent region silently.

## Could not obtain

- Price List bulk files (AmazonEC2/AmazonRDS index.json, region_index.json and per-region CSV): WebFetch returned binary data or a client error. So **no usagetype strings** were verified from the Price List: `EBS:VolumeP-Throughput.gp3`, `EBS:VolumeUsage.*`, `RDS:GP3-Storage`, `RDS:GP2-Storage` and the ExtendedSupport usagetypes all remain UNVERIFIED as Price List values. The static JSON carries no usagetype.
- The Price List `unit` field itself. The GiBps unit is evidenced by the JSON key text and the re:Post answer, not by the `unit` attribute.
- gp3a and io2a us-east-1 rates as labelled values: only unlabelled hash-keyed candidates and unnamed-region page examples.
- RDS Extended Support per-vCPU-hour rates for MySQL 8.0 and PostgreSQL 13 in any region.
- RDS gp3 throughput unit.
- Aurora MySQL v2 "ES enrollment" date as an explicit statement (2024-11-01 is inferred).
- Labelled gp3 throughput key for Sydney (inferred from hash entries).

## Sources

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

# G1-schemas-draft.py

```python
#!/usr/bin/env python3
"""G1 — schema DRAFT for the same-cloud candidate generator (item 9).

STATUS: DRAFT, 2026-12-09. Type definitions and enums only. No engine logic, no I/O,
no defaults that invent facts. Nothing here is wired to code yet; it replaces the
Appendix B stub's `list[Twin]` contract once reviewed.

What changed versus the Appendix B stub (and why), keyed to research findings:
  * generate_candidates returns ONE `CandidateResult` per resource, not `list[Twin]`.
    `[]` conflated already-optimal / no rule / all gated / unsupported / anchor off
    (Track E, defect S1). The status + closed reason enum is stamped by the generator,
    "the mapper that knows why", so no parallel reason-stamping mechanism is needed.
  * Rejected candidates are kept, with the gate that rejected them and a *gated
    potential* in USD that is NEVER part of headline savings (Track E M17, D-GATE).
  * `Twin` (generator output, price-free) is split from `PricedTwin` (pricing engine
    output, carries every number and its provenance) (Track E S2, C16).
  * The free-text `perf_equivalence_basis` becomes a structured `PerfProof` with one
    `DimensionCheck` per dimension (Track E S7; borrows cur-web `meets_or_exceeds`'s
    "unchecked is not failed" idea).
  * Caveats are machine-readable `CaveatCode`s; display text lives in a separate map
    and is output-only (inherited passthrough-reason policy: decisions never read text).
  * Confidence is capped by `DataRichness` (Track A §5: confidence = min(rule, cap)).
  * Pipeline 3 carries `commitment_follows` and a stranded-commitment cost (Track C §2.8,
    §2.9) instead of carrying a discount % across.

Decision IDs referenced in comments: D-GATE, D-BUNDLE, D-PRICING, D-PROVENANCE,
D-COVERAGE, D-IDEMPOTENT, D-CONFIDENCE, D-EFFORT, D-NOISE, D-ANCHORS, D-FRESHNESS,
D-PRICING-TRUTH (AGENTS.md §6).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import Optional

# --------------------------------------------------------------------------------------
# Scalar enums
# --------------------------------------------------------------------------------------


class DataRichness(str, Enum):
    """How much the input can prove (Track A §5). Ordered: L0 < L1 < L2 < L3.

    Cost Optimization Hub / Compute Optimizer have no equivalent: they always run on
    account data + 14 days of CloudWatch. Our scale exists because we run bill-only.
    """
    L0_AGGREGATE = "L0_aggregate"            # PDF / service totals; coverage rows only
    L1_FLAT = "L1_flat"                      # 6-col flat CSV; no resource id, no operation, basis unknown
    L2_CUR = "L2_cur"                        # CUR without resource ids; operation, product attrs, RI/SP columns
    L3_CUR_RESOURCES = "L3_cur_resources"    # CUR + INCLUDE_RESOURCES; per-volume size, per-instance hours


class Confidence(str, Enum):
    """D-CONFIDENCE. Ordered AUTOMATIC > SAFE > NEEDS_REVIEW.

    Effective confidence = min(rule default, DataRichness cap, fact-provenance cap).
    COH has no confidence tier; Compute Optimizer has a 5-level "performance risk"
    (very low .. very high) that measures something else (utilisation headroom).
    """
    AUTOMATIC = "automatic"
    SAFE = "safe"
    NEEDS_REVIEW = "needs-review"


class MigrationEffort(str, Enum):
    """D-EFFORT. Our 4-level scale.

    Cost Optimization Hub uses 6 levels (Very low, Low, Medium, High, Very high, plus
    restart/rollback flags) and rates: EBS upgrade Low; EC2 upgrade without hypervisor
    change Medium, with change High; EC2 Graviton High / Very high; RDS Graviton Medium.
    https://docs.aws.amazon.com/cost-management/latest/userguide/coh-optimization-strategies.html
    Mapping used in G2: COH Very low/Low -> LOW (NONE only for online, no-restart config
    changes), Medium -> MEDIUM, High and Very high -> HIGH. `coh_equivalent` on
    EffortAssessment keeps the finer COH label for display next to AWS numbers.
    """
    NONE = "none"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class CohEffort(str, Enum):
    """COH's own label, carried for display only (never used for decisions)."""
    VERY_LOW = "very_low"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    VERY_HIGH = "very_high"


class Arch(str, Enum):
    """From the instance-type spec table, never from product/processorArchitecture
    (which is only "32-bit"/"64-bit", Track A F19)."""
    X86_64 = "x86_64"
    ARM64 = "arm64"
    UNKNOWN = "unknown"


class TriState(str, Enum):
    """Gate facts are tri-state; UNKNOWN never silently passes (Track E §2.5 D-GATE)."""
    TRUE = "true"
    FALSE = "false"
    UNKNOWN = "unknown"


class Hypervisor(str, Enum):
    XEN = "xen"
    NITRO_V2 = "nitro_v2"
    NITRO_V3 = "nitro_v3"
    NITRO_V4 = "nitro_v4"
    NITRO_V5 = "nitro_v5"
    NITRO_V6 = "nitro_v6"
    UNKNOWN = "unknown"


class SmtSemantics(str, Enum):
    """What one vCPU is. Intel and AMD up to gen 6 (and m5a/c5a/r5a): a hyperthread.
    AMD m7a/m8a, Graviton, t2: a physical core (G2 smt_core_semantics)."""
    VCPU_IS_THREAD = "vcpu_is_thread"
    VCPU_IS_CORE = "vcpu_is_core"
    UNKNOWN = "unknown"


class OdBasis(str, Enum):
    """D-PRICING basis of the CURRENT cost. Names follow cur-web (`reconstructed_resolved`),
    not Appendix C's `reconstructed` (Track A/E C17 drift; confirm spelling with cur-web)."""
    PUBLIC_OD = "public_od"
    RECONSTRUCTED_RESOLVED = "reconstructed_resolved"
    RECONSTRUCTED_DEFAULT = "reconstructed_default"
    AMORTIZED_FALLBACK = "amortized_fallback"


class Pipeline(str, Enum):
    P1_CHEAPEST_VALID = "p1_cheapest_valid"        # cheapest valid twin priced in the SOURCE region (Track E C10 fix)
    P2_AVAILABLE_IN_REGION = "p2_available"        # cheapest valid twin actually offered in-region
    P3_DISCOUNTED = "p3_discounted"                # same, on a committed/effective basis; never crosses bases


# --------------------------------------------------------------------------------------
# CandidateResult status and reasons (D-COVERAGE, D-IDEMPOTENT, D-ANCHORS)
# --------------------------------------------------------------------------------------


class CandidateStatus(str, Enum):
    """Generator-level status. Exactly one per resource. Replaces the stub's `[]`."""
    ALREADY_OPTIMAL = "already_optimal"        # D-IDEMPOTENT: on the target a rule would choose; or no rule target differs
    HAS_VALID_TWINS = "has_valid_twins"        # >=1 twin passed every gate; pricing decides if any is cheaper
    NO_VALID_TWIN = "no_valid_twin"            # a rule applied, every candidate was rejected (see `rejected`)
    PASSTHROUGH = "passthrough"                # out of scope by design; `passthrough_reason` required
    NOT_EVALUATED = "not_evaluated"            # anchor compute=false (D-ANCHORS); counted in coverage, never "optimal"


class PassthroughKind(str, Enum):
    """Mirrors cur-web's reason kinds: every reason is intentional or a defect."""
    INTENTIONAL = "intentional"
    DEFECT = "defect"


class PassthroughReason(str, Enum):
    """Closed enum. DRAFT values; MUST be merged into cur-web's passthrough_reasons.json,
    not run as a parallel mechanism (AGENTS.md / Part 2 policy). Kind in comment."""
    SPOT = "spot"                                       # intentional: Price List excludes Spot
    DEDICATED_TENANCY = "dedicated_tenancy"             # intentional
    DEDICATED_HOST = "dedicated_host"                   # intentional: billed per host
    BARE_METAL = "bare_metal"                           # intentional
    CAPACITY_RESERVATION = "capacity_reservation"       # intentional: ODCR Reservation/UnusedBox rows
    MARKETPLACE_OR_LICENSED_AMI = "marketplace_or_licensed_ami"  # intentional
    MANAGED_FLEET = "managed_fleet"                     # intentional: EMR/EKS MNG/Karpenter/ASG/Beanstalk/Batch
    LOCAL_STORAGE_NO_CLEAN_TWIN = "local_storage_no_clean_twin"  # intentional (§8.2)
    BURSTABLE_SUSTAINED_USE = "burstable_sustained_use"  # intentional: credits > threshold of hours cost
    LICENCE_BUNDLED_UNSPLITTABLE = "licence_bundled_unsplittable"  # intentional (Track C §4)
    ENGINE_UNKNOWN = "engine_unknown"                   # intentional (flat RDS without engine text)
    INSUFFICIENT_DETAIL = "insufficient_detail"         # intentional: L0 rows
    NO_RULE_YET = "no_rule_yet"                         # DEFECT kind: service has no rule set (Track D B2)
    UNRECOGNIZED_USAGE_TYPE = "unrecognized_usage_type" # DEFECT kind: parser could not classify
    NOT_A_RESOURCE = "not_a_resource"                   # intentional: tax/support/credit/fees (Track D B5-B7)
    UNCLASSIFIED = "unclassified"                       # DEFECT fallback


class RejectionGate(str, Enum):
    """Which gate dropped a candidate (D-GATE). Arch gates are evaluated first."""
    ARCH_UNKNOWN = "arch_unknown"                       # arch_compatible is UNKNOWN (default) for a cross-arch target
    ARCH_INCOMPATIBLE = "arch_incompatible"             # asserted/derived false (e.g. Windows or SQL Server op code)
    OS_NOT_SUPPORTED_ON_TARGET = "os_not_supported_on_target"  # e.g. AL2 kernel 4.14 on Graviton5
    ENGINE = "engine"                                   # managed DB engine differs / not offered on class
    ENGINE_VERSION_UNKNOWN = "engine_version_unknown"   # version-gated class, version not on the bill
    ENGINE_VERSION_BELOW_MIN = "engine_version_below_min"
    LICENSE = "license"                                 # e.g. Oracle LI on db.m7i/r7i (BYOL-only at all sizes)
    EDITION = "edition"
    DEPLOYMENT_OPTION = "deployment_option"             # Single-AZ / Multi-AZ / Multi-AZ cluster must match
    CAPABILITY_BELOW = "capability_below"               # any required PerfProof dimension BELOW
    CAPABILITY_UNCHECKABLE = "capability_uncheckable"   # required dimension UNCHECKED and rule says reject-on-unknown
    LOCAL_STORAGE = "local_storage"                     # target drops/shrinks instance store
    HYPERVISOR = "hypervisor"                           # e.g. driver prerequisite unprovable and rule says reject
    FLEX_NOT_AUTO_TWIN = "flex_not_auto_twin"           # G2 flex_handling
    GENERATION_DOWNGRADE = "generation_downgrade"       # G2 tie_break_policy: target gen < source gen
    TARGET_SIZE_NOT_OFFERED = "target_size_not_offered" # family lacks the size (e.g. flex > 16xlarge)
    DATA_RICHNESS_TOO_LOW = "data_richness_too_low"     # rule.required_data_richness not met
    COMMITMENT_STRANDS = "commitment_strands"           # only when the run policy forbids stranding twins (default: price it, don't drop)
    NOT_OFFERED_IN_REGION = "not_offered_in_region"     # P2 only; P1 may still list it
    TENANCY = "tenancy"
    ANCHOR_DISABLED = "anchor_disabled"                 # target belongs to an anchor with compute=false


# --------------------------------------------------------------------------------------
# Caveats: code is the decision input; text is display-only
# --------------------------------------------------------------------------------------


class CaveatCode(str, Enum):
    # EBS
    BURST_THROUGHPUT_NOT_MATCHED = "burst_throughput_not_matched"      # gp2 170-334 GiB burst to 250 MiB/s
    BURST_IOPS_NOT_MATCHED = "burst_iops_not_matched"                  # gp2 <1 TiB burst to 3,000 IOPS (RDS: striped burst)
    FLAT_BILL_AGGREGATE = "flat_bill_aggregate"                        # savings are a band over unknown volume mix
    ELASTIC_VOLUMES_OPTIMIZING_WINDOW = "elastic_volumes_optimizing_window"
    VOLUME_MODIFICATION_LIMIT = "volume_modification_limit"            # 4 per rolling 24 h
    GP3A_ADVISORY = "gp3a_advisory"                                    # gp3a may beat gp3; needs stored bytes
    RDS_STRIPING_THRESHOLD = "rds_striping_threshold"
    # EC2 compute
    LOCAL_NVME_REPLACED_BY_EBS = "local_nvme_replaced_by_ebs"          # D-BUNDLE add-back; latency/IOPS not equal
    EPHEMERAL_TO_PERSISTENT = "ephemeral_to_persistent"
    NO_SMT_VCPU_SEMANTICS = "no_smt_vcpu_semantics"                    # source/target vCPU = core vs thread
    CORE_TO_THREAD_VCPU = "core_to_thread_vcpu"                        # fewer physical cores at equal vCPU (t2 exception)
    FLEX_REDUCED_BASELINE = "flex_reduced_baseline"                    # half EBS/network baseline; full CPU 95% of time
    ENA_DRIVER_MIN_VERSION = "ena_driver_min_version"                  # Nitro v5+: Linux ENA >= 2.2.9g
    NVME_DRIVER_REQUIRED = "nvme_driver_required"
    XEN_TO_NITRO = "xen_to_nitro"
    NITRO_MAJOR_JUMP = "nitro_major_jump"                              # source <= v4 to target v5/v6, AMI age unknown
    GRAVITON5_KERNEL_MIN = "graviton5_kernel_min"                      # AL2 kernel 4.14 unsupported
    CROSS_VENDOR_X86 = "cross_vendor_x86"                              # Intel<->AMD: ISA extensions / ISV licensing
    NETWORK_BASELINE_NON_NUMERIC = "network_baseline_non_numeric"      # Xen "Moderate"/"High" sources
    T_CREDITS_CARRIED_UNCHANGED = "t_credits_carried_unchanged"
    T_CREDIT_RATE_HIGHER_ON_TARGET = "t_credit_rate_higher_on_target"
    MANAGED_FLEET_SUSPECTED = "managed_fleet_suspected"
    NEWER_GEN_NOT_CHEAPER = "newer_gen_not_cheaper"                    # explains already-optimal on price
    # Commitments (Pipeline 3)
    RI_NOT_TRANSFERABLE = "ri_not_transferable"
    RI_RESELLABLE_MARKETPLACE = "ri_resellable_marketplace"
    RI_EXCHANGEABLE_CONVERTIBLE = "ri_exchangeable_convertible"
    EC2_INSTANCE_SP_FAMILY_LOCKED = "ec2_instance_sp_family_locked"
    DATABASE_SP_NEWLY_ELIGIBLE = "database_sp_newly_eligible"
    LICENCE_NOT_DISCOUNTABLE = "licence_not_discountable"
    PORTFOLIO_DEFAULT_DISCOUNT = "portfolio_default_discount"          # P3 rate from assumptions, not the bill
    # Managed DB
    ENGINE_MIN_VERSION = "engine_min_version"
    EXTENDED_SUPPORT_ACTIVE = "extended_support_active"
    UNBUNDLED_SQLSERVER_LICENCE = "unbundled_sqlserver_licence"
    SMT_OFF_BY_DEFAULT = "smt_off_by_default"                          # RDS SQL Server 7th/8th gen >= 2xl
    ENGINE_CHANGE_MINIMAL_DOWNTIME = "engine_change_minimal_downtime"  # Redis OSS -> Valkey
    # Data / provenance
    DESCRIPTION_PARSED = "description_parsed"                          # fact came from Description text (L1)
    PRICE_DRIFT_BILL_VS_CATALOG = "price_drift_bill_vs_catalog"        # bill period price != priced_as_of price
    COST_BASIS_UNKNOWN = "cost_basis_unknown"                          # flat CSV Cost ($) basis


# Display text, OUTPUT ONLY. Engine code must never read this map. Placeholders are
# filled from Caveat.params at render time. Draft wording; not exhaustive.
CAVEAT_DISPLAY_TEXT: dict[CaveatCode, str] = {
    CaveatCode.BURST_THROUGHPUT_NOT_MATCHED:
        "gp2 volumes of 170-334 GiB can burst to 250 MiB/s; gp3 is provisioned to the sustained level.",
    CaveatCode.FLAT_BILL_AGGREGATE:
        "Bill has no per-volume sizes; saving shown as a range over every possible size mix.",
    CaveatCode.LOCAL_NVME_REPLACED_BY_EBS:
        "Local NVMe replaced by EBS ({size_gb} GiB); EBS latency and IOPS are not equal to local NVMe.",
    CaveatCode.NO_SMT_VCPU_SEMANTICS:
        "Source and target count vCPUs differently (thread vs physical core).",
    CaveatCode.FLEX_REDUCED_BASELINE:
        "Flex instances have about half the EBS and network baseline and full CPU 95% of the time.",
    CaveatCode.ENA_DRIVER_MIN_VERSION:
        "Target is Nitro {nitro_version}; requires Linux ENA driver >= {ena_min} on the AMI.",
    CaveatCode.XEN_TO_NITRO:
        "Xen to Nitro move: AMI needs ENA and NVMe drivers before the instance type can change.",
    CaveatCode.RI_NOT_TRANSFERABLE:
        "Reservation {arn} does not follow the twin; it stays billed until {end_date}.",
    CaveatCode.EXTENDED_SUPPORT_ACTIVE:
        "Engine is in paid Extended Support; the upgrade is a separate action.",
}


@dataclass(frozen=True)
class Caveat:
    code: CaveatCode
    params: dict[str, str] = field(default_factory=dict)   # values for display placeholders; also structured data


# --------------------------------------------------------------------------------------
# Identity of a target and external assertions
# --------------------------------------------------------------------------------------


class ResourceKind(str, Enum):
    EC2_INSTANCE = "ec2_instance"
    EBS_VOLUME = "ebs_volume"
    RDS_INSTANCE = "rds_instance"
    RDS_STORAGE = "rds_storage"
    AURORA_CLUSTER_STORAGE_CONFIG = "aurora_cluster_storage_config"
    ELASTICACHE_NODE = "elasticache_node"


@dataclass(frozen=True)
class TargetRef:
    """What a twin points at. Exactly one of instance_type / volume_type / storage_config is set."""
    resource_kind: ResourceKind
    region: str                                  # region code, e.g. "us-east-1"
    instance_type: Optional[str] = None          # "m6a.xlarge", "db.r8g.large", "cache.r7g.large"
    volume_type: Optional[str] = None            # "gp3"
    storage_config: Optional[str] = None         # "aurora_io_optimized"
    engine: Optional[str] = None                 # managed services only; twin keeps or changes engine explicitly
    os_licence_key: Optional[str] = None         # operation code family the SKU must match (e.g. "RunInstances:0002")


class AssertionScope(str, Enum):
    RESOURCE = "resource"
    TAG = "tag"
    ACCOUNT = "account"
    USAGE_TYPE_GROUP = "usage_type_group"   # flat input: no resource to attach to (Track E M4)
    PORTFOLIO = "portfolio"


@dataclass(frozen=True)
class ArchCompatibleAssertion:
    """D-GATE §3.1. The bill can only ever produce FALSE (Windows / SQL Server op codes);
    TRUE must be customer-asserted (Track B §4). Gate applies symmetrically x86<->arm64
    (Track E S3)."""
    value: TriState
    scope: AssertionScope
    scope_key: str                              # resource id, tag k=v, account id, ...
    source: str                                 # "bill_operation_code" | "customer_sheet" | ...
    asserted_by: Optional[str] = None
    asserted_on: Optional[date] = None
    expires_on: Optional[date] = None


# --------------------------------------------------------------------------------------
# Structured perf proof (replaces free-text perf_equivalence_basis)
# --------------------------------------------------------------------------------------


class PerfDimension(str, Enum):
    VCPU = "vcpu"
    PHYSICAL_CORES = "physical_cores"
    SMT = "smt"                                  # exact-match style: thread vs core semantics
    MEMORY_GIB = "memory_gib"
    ARCH = "arch"                                # exact match unless assertion lifts it
    BASELINE_IOPS = "baseline_iops"              # EBS volume, or instance EBS IOPS baseline
    THROUGHPUT_MIBPS = "throughput_mibps"        # EBS volume throughput
    NETWORK_BASELINE_GBPS = "network_baseline_gbps"
    EBS_BANDWIDTH_BASELINE_MBPS = "ebs_bandwidth_baseline_mbps"
    EBS_IOPS_BASELINE = "ebs_iops_baseline"      # instance-level EBS IOPS baseline
    LOCAL_STORAGE = "local_storage"              # count x size x media; compared as a sub-record
    BURSTABLE = "burstable"                      # exact match
    CPU_SUSTAINED = "cpu_sustained"              # flex "95% of the time" is BELOW a non-flex source
    ENGINE = "engine"
    ENGINE_VERSION = "engine_version"
    LICENCE = "licence"
    DEPLOYMENT_OPTION = "deployment_option"
    DURABILITY = "durability"                    # io1 -> io2


class CheckResult(str, Enum):
    EQUAL = "equal"
    EXCEEDS = "exceeds"
    BELOW = "below"
    UNCHECKED = "unchecked"     # fact missing on either side; never silently a pass (rule says reject or cap)


class FactSource(str, Enum):
    SPEC_TABLE = "spec_table"            # instance-type table built from the Price List + docs
    PRICE_LIST = "price_list"
    CUR_PRODUCT_COLUMN = "cur_product_column"
    CUR_RESOURCE_ROW = "cur_resource_row"  # L3 per-resource facts (volume size, provisioned IOPS)
    DESCRIPTION_TEXT = "description_text"  # L1 only; caps confidence
    CUSTOMER_ASSERTION = "customer_assertion"
    DOC_PAGE = "doc_page"                  # pinned value from an official page (with URL)


@dataclass(frozen=True)
class DimensionCheck:
    dimension: PerfDimension
    result: CheckResult
    source_value: Optional[str]          # string so "1 x 150 NVMe SSD", "8.0.32", "4.1" all fit; unit below
    target_value: Optional[str]
    unit: Optional[str] = None           # "GiB", "Gbps", "Mbps", "IOPS", "MiB/s", None for categorical
    required: bool = True                # False = informational; BELOW does not reject (must still be shown)
    source_fact: FactSource = FactSource.SPEC_TABLE
    target_fact: FactSource = FactSource.SPEC_TABLE
    authority_url: Optional[str] = None  # where the spec value is documented


@dataclass(frozen=True)
class PerfProof:
    """Structured equivalence proof (D-PROVENANCE). An emitted Twin's proof has no
    required check that is BELOW; UNCHECKED required checks are allowed only if the
    rule's condition says `on_unknown=cap_confidence` (then confidence is capped)."""
    rule_id: str
    rule_version: str
    checks: tuple[DimensionCheck, ...]
    spec_table_version: str              # version of the instance-type/volume spec table used
    data_richness: DataRichness


# --------------------------------------------------------------------------------------
# Twin (generator output, price-free) and rejected candidates
# --------------------------------------------------------------------------------------


class TwinKind(str, Enum):
    """Grouping used by G2 and by the tie-break policy."""
    SAME_VENDOR_GEN_BUMP = "same_vendor_gen_bump"
    SAME_VENDOR_SAME_GEN_VARIANT = "same_vendor_same_gen_variant"   # e.g. m5 -> m5n is not a saving twin; kept for symmetry
    CROSS_VENDOR_X86 = "cross_vendor_x86"
    CROSS_ARCH_GATED = "cross_arch_gated"                           # x86 <-> Graviton
    LOCAL_STORAGE_VARIANT = "local_storage_variant"                 # d/i family with >= instance store
    EBS_ONLY_WITH_ADDBACK = "ebs_only_with_addback"                 # D-BUNDLE; never above needs-review
    VOLUME_TYPE_CHANGE = "volume_type_change"                       # gp2 -> gp3, io1 -> io2
    ENGINE_CHANGE = "engine_change"                                 # Redis OSS -> Valkey only
    STORAGE_CONFIG_CHANGE = "storage_config_change"                 # Aurora I/O-Optimized


class AddbackKind(str, Enum):
    """D-BUNDLE: any capability the source had that the twin must re-add (not only storage)."""
    EBS_VOLUME = "ebs_volume"
    EBS_PROVISIONED_IOPS = "ebs_provisioned_iops"
    EBS_PROVISIONED_THROUGHPUT = "ebs_provisioned_throughput"
    CPU_CREDITS = "cpu_credits"                       # T-family surplus credits carried at target rate
    LICENCE = "licence"                               # unbundled SQL Server per vCPU-hour, etc.
    EBS_OPTIMIZED_FEE = "ebs_optimized_fee"


@dataclass(frozen=True)
class AddbackRequirement:
    """What must be re-added and how much; priced later as a PriceComponent."""
    kind: AddbackKind
    quantity: Decimal
    unit: str                                         # "GiB-Mo", "IOPS-Mo", "MiBps-Mo", "vCPU-Hours"
    reason: CaveatCode
    discountable: bool = True                         # False for licences (Track C §2.2)


@dataclass(frozen=True)
class EffortAssessment:
    effort: MigrationEffort
    coh_equivalent: Optional[CohEffort] = None        # display beside AWS's own label
    requires_restart: Optional[bool] = None
    rollback_possible: Optional[bool] = None


@dataclass(frozen=True)
class ConfidenceAssessment:
    """D-CONFIDENCE: keep the inputs, not only the result, so the cap is explainable."""
    effective: Confidence
    rule_default: Confidence
    richness_cap: Confidence
    fact_cap: Optional[Confidence] = None             # e.g. DESCRIPTION_TEXT facts cap at needs-review
    capped_by: tuple[str, ...] = ()                   # e.g. ("data_richness:L1_flat", "dimension:physical_cores")


@dataclass(frozen=True)
class Twin:
    """A VALID candidate (passed every gate). Price-free: pricing is PricedTwin."""
    target: TargetRef
    kind: TwinKind
    arch: Arch
    generation_delta: Optional[int]                   # target gen - source gen (EC2/RDS/ElastiCache); None for volumes
    same_vendor: Optional[bool]
    perf_proof: PerfProof
    effort: EffortAssessment
    confidence: ConfidenceAssessment
    caveats: tuple[Caveat, ...] = ()
    addbacks: tuple[AddbackRequirement, ...] = ()     # D-BUNDLE
    anchor_id: str = ""                               # D-ANCHORS: which dimension produced this twin
    rule_id: str = ""
    rule_version: str = ""


@dataclass(frozen=True)
class GatedPotential:
    """What a rejected candidate *might* save. Display-only, NEVER in headline savings
    (D-GATE; Track D §8 "N candidates blocked: arch unknown")."""
    potential_usd_low: Decimal
    potential_usd_high: Decimal
    basis: OdBasis
    priced_as_of: date
    period: str                                       # "input_period" | "per_month_730h"


class UnlockAction(str, Enum):
    """What would turn this rejection into a twin; drives the 'tell us more' upsell."""
    ASSERT_ARCH_COMPATIBLE = "assert_arch_compatible"
    ASSERT_ENGINE_VERSION = "assert_engine_version"
    SUPPLY_CUR_WITH_RESOURCES = "supply_cur_with_resources"
    ENABLE_ANCHOR = "enable_anchor"
    NONE = "none"                                     # permanent rejection (e.g. Windows on Graviton)


@dataclass(frozen=True)
class RejectedCandidate:
    target: TargetRef
    gate: RejectionGate
    failed_checks: tuple[DimensionCheck, ...] = ()    # the BELOW/UNCHECKED checks that decided it
    unlock: UnlockAction = UnlockAction.NONE
    potential: Optional[GatedPotential] = None        # filled by pricing; None until priced
    rule_id: str = ""


@dataclass(frozen=True)
class CandidateResult:
    """Return type of generate_candidates(resource, ctx). One per resource_key.

    Invariants (validated by a gate, not here):
      * status == HAS_VALID_TWINS  <=> len(twins) >= 1
      * status == PASSTHROUGH      <=> passthrough_reason is not None
      * status == NO_VALID_TWIN    =>  len(rejected) >= 1
      * status == NOT_EVALUATED    =>  anchors_disabled non-empty; twins and rejected empty
      * ALREADY_OPTIMAL is a generator fact (already on the rule's target set's best member,
        e.g. gp3 with no matching rule). "Valid twins exist but none cheaper" is decided by
        pricing and lives in PipelineOutcome.ALREADY_OPTIMAL_ON_PRICE (D-IDEMPOTENT).
    """
    resource_key: str
    status: CandidateStatus
    data_richness: DataRichness
    rule_set_version: str                             # D-IDEMPOTENT: re-nag only when this changes
    twins: tuple[Twin, ...] = ()
    rejected: tuple[RejectedCandidate, ...] = ()
    passthrough_reason: Optional[PassthroughReason] = None
    passthrough_kind: Optional[PassthroughKind] = None
    anchors_evaluated: tuple[str, ...] = ()
    anchors_disabled: tuple[str, ...] = ()
    caveats: tuple[Caveat, ...] = ()                  # resource-level (e.g. COST_BASIS_UNKNOWN)


# --------------------------------------------------------------------------------------
# Pricing output: PricedTwin (D-PRICING, D-PROVENANCE, D-BUNDLE)
# --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class PriceProvenance:
    """Attached when the number is produced (D-PROVENANCE), never defaulted to ""."""
    offer_code: str                                   # "AmazonEC2", "AmazonRDS", "ComputeSavingsPlans", ...
    price_list_version: str                           # offer file version id
    publication_date: datetime                        # offer file publicationDate
    priced_as_of: date                                # run's pricing date
    sku: Optional[str]
    rate_code: Optional[str]
    source_url: str                                   # official page backing the rate (D-PRICING-TRUTH)
    unit_published: str                               # as published, e.g. "GiBps-mo"
    unit_normalized: str                              # as used, e.g. "MiBps-mo" (gp3 throughput: divide by 1024)
    override_id: Optional[str] = None                 # pinned override row that won over the catalog, if any
    verified: bool = True                             # False => number shown with an UNVERIFIED badge


@dataclass(frozen=True)
class PriceComponent:
    """One priced piece of a bundle: the twin itself, or an add-back."""
    label: str                                        # machine key, e.g. "instance", "addback:ebs_volume"
    addback: Optional[AddbackKind]
    quantity: Decimal
    unit: str
    unit_price_usd: Decimal
    total_usd: Decimal
    discountable: bool
    provenance: PriceProvenance


class CommitmentKind(str, Enum):
    NONE = "none"                                     # on-demand
    COMPUTE_SP = "compute_sp"
    EC2_INSTANCE_SP = "ec2_instance_sp"
    DATABASE_SP = "database_sp"
    EC2_STANDARD_RI = "ec2_standard_ri"
    EC2_CONVERTIBLE_RI = "ec2_convertible_ri"
    RDS_RI = "rds_ri"
    ELASTICACHE_RI = "elasticache_ri"


class DiscountRateSource(str, Enum):
    PRICE_LIST_RATE = "price_list_rate"               # Track C option B (adopted)
    OBSERVED_ROW_PCT = "observed_row_pct"             # option A; fallback only, labelled
    PORTFOLIO_DEFAULT = "portfolio_default"           # option C; flat input
    NOT_APPLICABLE = "not_applicable"


@dataclass(frozen=True)
class BasisLabel:
    """Structured Pipeline basis; the display string is rendered from these fields."""
    pipeline: Pipeline
    commitment_kind: CommitmentKind
    term_years: Optional[int] = None                  # 1 | 3
    payment_option: Optional[str] = None              # "no_upfront" | "partial_upfront" | "all_upfront"
    commitment_arn: Optional[str] = None
    commitment_end: Optional[date] = None
    rate_source: DiscountRateSource = DiscountRateSource.NOT_APPLICABLE
    od_basis_of_current: Optional[OdBasis] = None     # D-PRICING: basis of the current-side number


class CommitmentFollows(str, Enum):
    """Does the current commitment keep discounting the twin? (Track C §2.8 matrix)"""
    FOLLOWS = "follows"                               # Compute SP; Database SP when twin is Gen 7+
    STRANDED_RESELLABLE = "stranded_resellable"       # EC2 Standard RI, Marketplace-eligible
    STRANDED = "stranded"                             # EC2 Instance SP, RDS RI, ElastiCache RI (other family)
    EXCHANGEABLE = "exchangeable"                     # EC2 Convertible RI (true-up)
    NOT_COVERED = "not_covered"                       # current usage is OD; nothing to follow
    UNKNOWN = "unknown"                               # flat input / member-account CUR


class SavingsShape(str, Enum):
    POINT = "point"
    RANGE = "range"                                   # data richness forces a band (gp2->gp3 on flat bill)


@dataclass(frozen=True)
class Savings:
    """Always low <= high; POINT means low == high. Never summed across pipelines (Track E M11)."""
    shape: SavingsShape
    low_usd: Decimal
    high_usd: Decimal
    low_pct: Optional[Decimal] = None
    high_pct: Optional[Decimal] = None
    period: str = "input_period"                      # or "per_month_730h"; one per run, stated in header
    band_reason: Optional[CaveatCode] = None          # e.g. FLAT_BILL_AGGREGATE


class PipelineOutcome(str, Enum):
    """Per-pipeline status (Track E C11): a row can differ across P1/P2/P3."""
    OPTIMIZED = "optimized"
    OPTIMIZED_BELOW_THRESHOLD = "optimized_below_threshold"   # D-NOISE: counted, collapsed, not in headline
    ALREADY_OPTIMAL_ON_PRICE = "already_optimal_on_price"     # valid twins exist; none cheaper (D-IDEMPOTENT)
    NO_TWIN_OFFERED_IN_REGION = "no_twin_offered_in_region"   # P2
    BASIS_NOT_COMPUTABLE = "basis_not_computable"             # P3 on Spot / unknown basis
    COMMITMENT_STRANDED_NET_LOSS = "commitment_stranded_net_loss"


@dataclass(frozen=True)
class PipelinePrice:
    pipeline: Pipeline
    basis: BasisLabel
    outcome: PipelineOutcome
    current_cost_usd: Decimal                         # same basis as twin side, same period
    current_components: tuple[PriceComponent, ...]
    twin_components: tuple[PriceComponent, ...]       # twin + every add-back (D-BUNDLE)
    twin_total_usd: Decimal
    savings: Savings
    chosen: bool = False                              # one chosen twin per resource per pipeline
    offered_in_region: Optional[bool] = None          # P2 evidence (DescribeInstanceTypeOfferings or offer file)
    commitment_follows: CommitmentFollows = CommitmentFollows.NOT_COVERED
    stranded_commitment_usd: Decimal = Decimal("0")   # cost that keeps billing until commitment end
    stranded_until: Optional[date] = None
    newly_eligible_commitment: Optional[CommitmentKind] = None
    caveats: tuple[Caveat, ...] = ()


@dataclass(frozen=True)
class PricedTwin:
    """Pricing engine output for one Twin. P1/P2 always on public OD; P3 per BasisLabel.
    Headline savings = sum of `chosen` rows per pipeline, never across pipelines."""
    twin: Twin
    resource_key: str
    p1: Optional[PipelinePrice]
    p2: Optional[PipelinePrice]
    p3: Optional[PipelinePrice]
    rank_key: tuple[str, ...] = ()                    # the tie-break tuple actually used (G2 tie_break_policy)


# --------------------------------------------------------------------------------------
# Rule records for adapters/aws/rules/ (D-FRESHNESS, D-PRICING-TRUTH)
# --------------------------------------------------------------------------------------


class OnUnknown(str, Enum):
    """What a condition does when its fact is UNKNOWN. No silent pass exists."""
    REJECT = "reject"
    CAP_CONFIDENCE = "cap_confidence"     # emit with confidence capped at `cap_to`
    PASSTHROUGH = "passthrough"           # whole resource goes to passthrough with `passthrough_reason`


class ConditionOp(str, Enum):
    EQ = "eq"
    NE = "ne"
    IN = "in"
    NOT_IN = "not_in"
    GE = "ge"                             # target >= source for numeric dimensions
    LE = "le"
    IS_TRUE = "is_true"
    MATCHES = "matches"                   # regex on a raw string (usage type, operation)


@dataclass(frozen=True)
class Condition:
    fact: str                             # dotted path: "resource.os", "target.network_baseline_gbps", "resource.arch_compatible"
    op: ConditionOp
    value: Optional[str] = None           # literal or "source.<fact>" for relative comparisons
    on_unknown: OnUnknown = OnUnknown.REJECT
    cap_to: Optional[Confidence] = None   # used when on_unknown == CAP_CONFIDENCE
    rejection_gate: Optional[RejectionGate] = None
    passthrough_reason: Optional[PassthroughReason] = None


@dataclass(frozen=True)
class Selector:
    """Matches sources or targets. Empty tuple = no constraint on that field."""
    resource_kind: ResourceKind
    families: tuple[str, ...] = ()        # "m5", "db.r6g", "gp2"
    family_groups: tuple[str, ...] = ()   # names of G2 twin groups, e.g. "m5.twins.cross_vendor_x86"
    sizes: tuple[str, ...] = ()
    usage_type_codes: tuple[str, ...] = ()  # "BoxUsage", "EBS:VolumeUsage.gp2"
    operation_codes: tuple[str, ...] = ()
    engines: tuple[str, ...] = ()
    licence_models: tuple[str, ...] = ()
    tenancy: tuple[str, ...] = ()


@dataclass(frozen=True)
class RuleRecord:
    """One row in adapters/aws/rules/*.yaml. Rules are data, versioned, with an owner;
    the generator only interprets them (Track E §2.4: equivalence is curated data)."""
    id: str                               # "C2" / "ec2.intel_gen_bump" ; stable
    version: str                          # bump on any semantic change => rule_set_version changes
    anchor_id: str                        # D-ANCHORS registry id, e.g. "ec2_generation_bump"
    source: Selector
    target: Selector
    twin_kind: TwinKind
    conditions: tuple[Condition, ...]
    required_data_richness: DataRichness  # below this => RejectedCandidate(DATA_RICHNESS_TOO_LOW)
    default_effort: MigrationEffort
    coh_effort: Optional[CohEffort]
    default_confidence: Confidence
    # confidence = min(default_confidence, confidence_cap_by_richness[richness]); a missing
    # key means the rule does not run at that level. Track A §5 baseline caps:
    #   L0: no twins; L1: SAFE; L2: SAFE; L3: AUTOMATIC.
    confidence_cap_by_richness: dict[DataRichness, Confidence]
    required_dimensions: tuple[PerfDimension, ...]   # BELOW on any => CAPABILITY_BELOW
    informational_dimensions: tuple[PerfDimension, ...] = ()
    caveat_codes: tuple[CaveatCode, ...] = ()
    addback_kinds: tuple[AddbackKind, ...] = ()
    authority_urls: tuple[str, ...] = ()  # official AWS pages backing equivalence and gates
    pricing_urls: tuple[str, ...] = ()    # official pricing pages (D-PRICING-TRUTH)
    verified_on: Optional[date] = None
    verified: bool = False                # False => rule may run only with confidence NEEDS_REVIEW
    price_list_attributes: tuple[str, ...] = ()  # e.g. ("instanceType","operatingSystem","tenancy",
                                                 #  "preInstalledSw","licenseModel","capacitystatus")
    owner: str = ""
    notes_code: tuple[CaveatCode, ...] = ()      # machine-readable notes; prose lives in docs only

```

---

# G2-ec2-equivalence-table.yaml

```yaml
# G2 - EC2 like-for-like equivalence table (DRAFT, item 10)
# Status: DRAFT 2026-12-09. Design artifact, not loaded by any engine yet.
# Companion notes: G2-ec2-equivalence-notes.md. Types: G1-schemas-draft.py.
#
# Reading rules
# - This table says WHICH families may be compared. It never says which is cheaper:
#   price decides at run time from the Price List (D-PRICING-TRUTH, D-FRESHNESS).
#   Same-size newer Intel and Graviton generations cost the same or MORE per hour
#   (m5 = m6i 0.192 < m7i 0.2016 < m8i 0.21168; m6g < m7g < m8g < m9g).
# - Size-level specs (vCPU, memory, cores, network/EBS baselines, instance store) come
#   from the spec table at run time; values quoted here are xlarge evidence only.
# - verified: true  = every fact in the row was read on an official AWS page on
#   2026-12-09 (stored copies 2026-12-02..2026-12-09). Anything else is verified: false
#   or marked UNVERIFIED inline.
# - generation = the digit in the family name (m5 -> 5, m6g -> 6, t2 -> 2). Graviton
#   gens: 6 = Graviton2, 7 = Graviton3, 8 = Graviton4, 9 = Graviton5.
# - ref_price: us-east-1 Linux On-Demand $/h, xlarge (T family: medium; local-disk
#   rows: xlarge). Informational, for reviewers; the engine must never read it.

schema_version: "0.1-draft"
generated_on: "2026-12-09"
status: DRAFT

urls:
  gp: &gp "https://docs.aws.amazon.com/ec2/latest/instancetypes/gp.html"
  co: &co "https://docs.aws.amazon.com/ec2/latest/instancetypes/co.html"
  mo: &mo "https://docs.aws.amazon.com/ec2/latest/instancetypes/mo.html"
  so: &so "https://docs.aws.amazon.com/ec2/latest/instancetypes/so.html"
  pg: &pg "https://docs.aws.amazon.com/ec2/latest/instancetypes/pg.html"
  nitro: &nitro "https://docs.aws.amazon.com/ec2/latest/instancetypes/ec2-nitro-instances.html"
  resize: &resize "https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/resize-limitations.html"
  od_pricing: &od_pricing "https://aws.amazon.com/ec2/pricing/on-demand/"
  od_json: &od_json "https://b0.p.awsstatic.com/pricing/2.0/meteredUnitMaps/ec2/USD/current/ec2-ondemand-without-sec-sel/US%20East%20(N.%20Virginia)/Linux/index.json"
  graviton_os: &graviton_os "https://aws.github.io/graviton/os.html"
  graviton_guide: &graviton_guide "https://aws.github.io/graviton/transition-guide.html"
  m8i_blog: &m8i_blog "https://aws.amazon.com/blogs/aws/new-general-purpose-amazon-ec2-m8i-and-m8i-flex-instances-are-now-available"
  m8a_blog: &m8a_blog "https://aws.amazon.com/blogs/aws/new-general-purpose-amazon-ec2-m8a-instances-are-now-available"
  unlimited: &unlimited "https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/burstable-performance-instances-unlimited-mode-concepts.html"
  coh: &coh "https://docs.aws.amazon.com/cost-management/latest/userguide/coh-optimization-strategies.html"
  billing_usage: &billing_usage "https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/ec2-billing-usage-reports.html"
  billing_fields: &billing_fields "https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/billing-info-fields.html"
  product_columns: &product_columns "https://docs.aws.amazon.com/cur/latest/userguide/product-columns.html"
  ebs_pricing: &ebs_pricing "https://aws.amazon.com/ebs/pricing/"

reference_prices:
  source_url: *od_json
  source_note: "Official AWS static pricing JSON behind the On-Demand page; publication 2026-12-08T22:57:38Z. Undocumented endpoint: cross-check only, pin from the Price List."
  region: us-east-1
  os: Linux
  verified: true

# --------------------------------------------------------------------------------------
# Defaults applied to every row unless the row overrides them
# --------------------------------------------------------------------------------------
defaults:
  # Conditions every EC2 twin must pass (Condition records in G1). Arch gate first (D-GATE).
  conditions:
    - {fact: target.arch, op: eq, value: source.arch, on_unknown: reject, gate: ARCH_UNKNOWN, unless: cross_arch_gated}
    - {fact: target.vcpu, op: eq, value: source.vcpu, on_unknown: reject, gate: CAPABILITY_BELOW}
    - {fact: target.memory_gib, op: ge, value: source.memory_gib, on_unknown: reject, gate: CAPABILITY_BELOW}
    - {fact: target.physical_cores, op: ge, value: source.physical_cores, on_unknown: reject, gate: CAPABILITY_BELOW}
    - {fact: target.network_baseline_gbps, op: ge, value: source.network_baseline_gbps, on_unknown: cap_confidence, cap_to: needs-review, gate: CAPABILITY_BELOW}
    - {fact: target.ebs_bandwidth_baseline_mbps, op: ge, value: source.ebs_bandwidth_baseline_mbps, on_unknown: cap_confidence, cap_to: needs-review, gate: CAPABILITY_BELOW}
    - {fact: target.ebs_iops_baseline, op: ge, value: source.ebs_iops_baseline, on_unknown: cap_confidence, cap_to: needs-review, gate: CAPABILITY_BELOW}
    - {fact: target.local_storage, op: ge, value: source.local_storage, on_unknown: reject, gate: LOCAL_STORAGE}
    - {fact: target.burstable, op: eq, value: source.burstable, on_unknown: reject, gate: CAPABILITY_BELOW}
    - {fact: target.generation, op: ge, value: source.generation, on_unknown: reject, gate: GENERATION_DOWNGRADE}
    - {fact: target.size, op: in, value: price_list.sizes(target.family, source.region), on_unknown: reject, gate: TARGET_SIZE_NOT_OFFERED}
    - {fact: price_list.sku(target, source.os_licence, source.tenancy), op: is_true, on_unknown: reject, gate: NOT_OFFERED_IN_REGION}
  # Twin groups: effort/confidence defaults (rows may override). COH labels from *coh.
  twin_groups:
    same_vendor_gen_bump:
      effort: medium            # COH "Upgrade EC2, no hypervisor change" = Medium
      coh_effort: medium
      confidence: safe
      caveats_if: {target_nitro_ge_v5_and_source_le_v4: [ENA_DRIVER_MIN_VERSION, NITRO_MAJOR_JUMP], target_is_graviton5: [GRAVITON5_KERNEL_MIN]}
    cross_vendor_x86:
      effort: medium
      coh_effort: medium
      confidence: needs-review  # Intel<->AMD: ISA extensions and ISV licensing are not on the bill
      caveats: [CROSS_VENDOR_X86]
      caveats_if: {target_nitro_ge_v5_and_source_le_v4: [ENA_DRIVER_MIN_VERSION, NITRO_MAJOR_JUMP]}
    cross_arch_gated:
      effort: high              # COH "Migrate to Graviton" = High (compatible inferred workload) / Very high
      coh_effort: high
      confidence: needs-review  # never above needs-review, even with assertion (AGENTS.md §4, D-CONFIDENCE)
      gate:
        - {fact: resource.arch_compatible, op: is_true, on_unknown: reject, gate: ARCH_UNKNOWN, unlock: ASSERT_ARCH_COMPATIBLE}
        - {fact: resource.operation_code, op: not_in, value: [":0002", ":0800", ":0004", ":0100", ":0200", ":0006", ":0102", ":0202", ":0014", ":0110", ":0210"], on_unknown: reject, gate: ARCH_INCOMPATIBLE, note: "Windows, Windows BYOL, SQL Server codes; Windows unsupported on Graviton"}
        - {fact: resource.os, op: in, value: graviton_supported_os, on_unknown: reject, gate: OS_NOT_SUPPORTED_ON_TARGET}
      symmetric: true           # arm64 -> x86 is gated the same way (Track E S3)
      source_url: [*graviton_os, *graviton_guide, *billing_fields]
    local_storage_variant:
      effort: medium
      coh_effort: medium
      confidence: needs-review
      caveats: []
    ebs_only_with_addback:
      enabled_by_default: false # anchor ec2_local_storage_addback (proposed) compute=false
      effort: high
      confidence: needs-review
      caveats: [LOCAL_NVME_REPLACED_BY_EBS, EPHEMERAL_TO_PERSISTENT]
  xen_source_override:
    effort: high                # COH "Upgrade EC2 with hypervisor change" = High
    coh_effort: high
    caveats: [XEN_TO_NITRO, NVME_DRIVER_REQUIRED, ENA_DRIVER_MIN_VERSION]
    source_url: [*resize, *nitro, *coh]
  # Confidence caps by data richness (Track A §5). effective = min(group/row, cap).
  confidence_cap_by_richness:
    L0_aggregate: null          # no EC2 twins
    L1_flat: safe               # only Linux shared-tenancy BoxUsage with parseable Description; else needs-review
    L2_cur: safe
    L3_cur_resources: safe      # EC2 never reaches automatic in v1 (no utilisation data)
  required_dimensions: [arch, vcpu, physical_cores, memory_gib, burstable, local_storage, cpu_sustained]
  capped_dimensions: [network_baseline_gbps, ebs_bandwidth_baseline_mbps, ebs_iops_baseline]
  price_list_attributes: [instanceType, instanceFamily, vcpu, memory, physicalCores, processorArchitecture, physicalProcessor, storage, networkPerformance, dedicatedEbsThroughput, operatingSystem, tenancy, preInstalledSw, licenseModel, capacitystatus, currentGeneration, location, usagetype, operation]
  price_list_sku_filter: {capacitystatus: Used, tenancy: Shared, preInstalledSw: NA, operatingSystem: "from operation code", licenseModel: "from operation code"}
  graviton_supported_os:
    values: [al2023, al2, ubuntu_20_04, ubuntu_22_04, ubuntu_24_04, ubuntu_pro_22_04, sles_15_sp2_plus, rhel_8_2_plus, alma_8_4_plus, rocky_8_4_plus, centos_stream_9, debian_10_12, freebsd_13_5_14_2_14_3, alpine, flatcar]
    notes: "AL2 EOL 2026-06-30; Graviton5 does not support AL2 kernel 4.14. Windows: all versions unsupported."
    source_url: *graviton_os
    verified: true

# --------------------------------------------------------------------------------------
# Policy blocks
# --------------------------------------------------------------------------------------
policies:

  flex_handling:
    rule: "A -flex family is NEVER an automatic twin of a non-flex source. Candidates are rejected with FLEX_NOT_AUTO_TWIN and kept in `rejected` (gated potential shown, never counted)."
    why:
      - code: CPU_SUSTAINED_BELOW
        fact: "Flex reaches full CPU performance 95 percent of the time; a non-flex source is 100 percent. Dimension cpu_sustained is BELOW."
        source_url: *m8i_blog
        verified: true
      - code: BASELINES_HALVED
        fact: "m7i-flex.xlarge network 0.781 Gbps, EBS 625 Mbps, 3,600 IOPS vs m7i.xlarge 1.562 / 1,250 / 6,000; m8i-flex.xlarge 0.937 / 630 / 3,600 vs m8i 1.875 / 1,250 / 6,000; r8i-flex.xlarge network 0.937 vs r8i 1.875 Gbps."
        source_url: [*gp, *mo]
        verified: true
      - code: SIZE_CAP
        fact: "Flex tops out at 16xlarge (stated for M8i-flex). Max size of c7i-flex / c8i-flex / r8i-flex: UNVERIFIED; use the Price List size set."
        source_url: *m8i_blog
        verified: partial
      - code: SMALL_PRICE_GAP
        fact: "Flex is priced about 5% below non-flex (m7i-flex 0.19152 vs m7i 0.2016; m8i-flex 0.2011 vs m8i 0.21168). Note c7i-flex 0.16958 is below c5 0.17 and r8i-flex 0.26394 below r7i 0.2646, so flex WOULD win on price if allowed: that is exactly why it is gated."
        source_url: [*m8i_blog, *od_json]
        verified: true
    flex_source:
      flex_to_flex: allowed        # same semantics (e.g. m7i-flex -> m8i-flex); same_vendor_gen_bump
      flex_to_non_flex: allowed    # target EXCEEDS on cpu_sustained and baselines
    opt_in:
      anchor_id: ec2_flex_variant  # proposed new anchor; compute=false, display=false by default
      when_enabled: "emit non-flex -> flex as twin_kind same_vendor_gen_bump, confidence needs-review (cap), caveat FLEX_REDUCED_BASELINE; cpu_sustained and network/EBS baselines become informational dimensions for this anchor only"
      note: "No v1 input (bill only) can show that a workload tolerates 95% CPU or half the I/O baseline, so this never rises above needs-review."

  smt_core_semantics:
    definitions:
      vcpu_is_thread: "1 vCPU = 1 hyperthread; physical_cores = vcpu / 2 (Intel all gens listed; AMD m5a/c5a/r5a and 6th gen m6a/c6a/r6a; t3/t3a)."
      vcpu_is_core: "1 vCPU = 1 physical core (threads per core = 1): all Graviton; AMD 7th and 8th gen (m7a/c7a/r7a, m8a/c8a/r8a); t2 (per AWS table)."
    evidence:
      - {fact: "xlarge threads-per-core 2: m5, m5a, m5d, m5n, m6a, m6i, m7i, m7i-flex, m8i, m8i-flex, t3, t3a; 1: m7a, m8a, m7g, m8g, m9g, t2, t4g", source_url: *gp, verified: true}
      - {fact: "xlarge threads-per-core 2: c5, c5a, c5n, c6i, c6a, c7i, c8i; 1: c6g, c7a, c7g, c8a, c8g, c9g", source_url: *co, verified: true}
      - {fact: "xlarge threads-per-core 2: r5, r5a, r5n, r6i, r6a, r7i, r8i, r8i-flex; 1: r6g, r7a, r7g, r8a, r8g, r9g", source_url: *mo, verified: true}
      - {fact: "m4/c4/r4 threads per core not shown on the previous-generation page", source_url: *pg, verified: false, assumed: vcpu_is_thread}
    rule:
      vcpu: "EQUAL required (like-for-like; no rightsizing in v1)."
      physical_cores: "Required, target >= source."
      thread_source_to_core_target: "Valid. physical_cores EXCEEDS (e.g. m5 -> m7a, x86 -> Graviton). Caveat NO_SMT_VCPU_SEMANTICS (informational)."
      core_source_to_thread_target: "REJECTED with CAPABILITY_BELOW on physical_cores (e.g. m7a -> m6i halves real cores at equal vCPU). This also blocks m7a -> m6a/m6i 'savings' that are really a halving of cores."
      exceptions:
        - family: t2
          treatment: needs-review
          caveat: CORE_TO_THREAD_VCPU
          why: "Burstable instances sell a per-vCPU baseline (credits), not sustained cores; t2 is Xen and its common successors t3/t3a are SMT. Rejecting would leave every t2 row without a twin. Kept visible and capped."
          verified: false   # rationale is OPINION; the cores fact itself is verified on *gp
    out_of_scope: "RDS SQL Server 7th/8th gen disables SMT by default from 2xlarge (Track C); handled in the RDS table, not here."

  tie_break_policy:
    principle: "Price decides, gates first. Generation is NEVER a proxy for cheaper."
    inputs_pinned: [rule_set_version, spec_table_version, price_list_version]   # same inputs => byte-identical choice
    steps:
      - "1. Gate every candidate (arch first). Survivors = V. Rejected keep gate + gated potential."
      - "2. Price each twin in V at public On-Demand in the SOURCE region, same OS/licence/tenancy SKU filter, bundle total incl. add-backs (D-BUNDLE). Price current at the same catalog version (not the billed rate) so price drift is not reported as savings."
      - "3. C = twins in V with bundle total strictly below current catalog total."
      - "4. If C is empty: outcome ALREADY_OPTIMAL_ON_PRICE for that pipeline; V listed as alternatives, not counted; caveat NEWER_GEN_NOT_CHEAPER when V has newer gens."
      - "5. p_min = cheapest in C. Tie set T = twins in C with price <= p_min * (1 + tie_tolerance_pct/100)."
      - "6. Order T by: (a) same vendor as source first; (b) smallest generation delta (delta >= 0 always, see generation_downgrade); (c) lowest effort; (d) highest effective confidence; (e) lexical instance type. First = chosen."
      - "7. If saving of chosen < D-NOISE threshold: outcome OPTIMIZED_BELOW_THRESHOLD (counted in coverage, excluded from headline)."
    tie_tolerance_pct: 1.0
    tie_tolerance_note: "Measured from p_min only (not pairwise), so the tie set is well defined. 1% keeps e.g. c5a 0.154 and c6a 0.153 in one set. Tunable; changing it bumps rule_set_version."
    two_generations_ahead: "Allowed. There is no max generation distance. If the cheapest valid twin (outside the tie set) is 2+ gens ahead it is chosen; it carries ENA_DRIVER_MIN_VERSION / NITRO_MAJOR_JUMP when the target is Nitro v5+ and the source is Nitro <= v4 or Xen. Effort is not raised for distance alone (COH does not either); a Xen source is already high."
    generation_downgrade: "Never. Target generation < source generation is rejected (GENERATION_DOWNGRADE) because per-core speed is not a checked dimension, so 'same vCPU and memory' would hide a performance loss (e.g. m7i -> m6a)."
    no_twin_cheaper: "Row is already-optimal for that pipeline (D-IDEMPOTENT). Under the same rule_set_version and price_list_version the row is never re-nagged; a new family or price change re-opens it with the rule version in the provenance."
    pipeline_2: "Walk C in the step-6 order extended to all of C (price ascending, then a-e) until a twin is offered in-region; none offered => NO_TWIN_OFFERED_IN_REGION. Never fall back to a twin that is not cheaper than current."
    pipeline_1: "Twin must have a SKU in the source region's offer file (no cross-region pricing; region moves are the advisory anchor cheapest_by_region). Launchability (DescribeInstanceTypeOfferings) is ignored in P1 only."
    pipeline_3: "Same order on the P3 basis; stranded-commitment cost is added to the twin side, so a twin that strands an EC2 Instance SP can lose on P3 while winning on P1."
    newer_gen_price_evidence:
      source_url: *od_json
      verified: true
      xlarge_us_east_1_linux:
        intel_m: {m4: 0.2000, m5: 0.192, m6i: 0.192, m7i: 0.2016, m8i: 0.21168}
        amd_m: {m5a: 0.172, m6a: 0.1728, m7a: 0.23184, m8a: 0.24344}
        graviton_m: {m6g: 0.154, m7g: 0.1632, m8g: 0.17952, m9g: 0.19568}
        intel_c: {c4: 0.199, c5: 0.170, c6i: 0.170, c7i: 0.1785, c8i: 0.18742}
        amd_c: {c5a: 0.154, c6a: 0.153, c7a: 0.20528, c8a: 0.21554}
        graviton_c: {c6g: 0.136, c7g: 0.145, c8g: 0.15952, c9g: 0.17388}
        intel_r: {r4: 0.266, r5: 0.252, r6i: 0.252, r7i: 0.2646, r8i: 0.27784}
        amd_r: {r5a: 0.226, r6a: 0.2268, r7a: 0.3043, r8a: 0.31952}
        graviton_r: {r6g: 0.2016, r7g: 0.2142, r8g: 0.23564, r9g: 0.25684}
        t_medium: {t2: 0.0464, t3: 0.0416, t3a: 0.0376, t4g: 0.0336, t8i: 0.04992, t9g: 0.04166}
      reading: "Within a vendor, gen N+1 is equal or dearer at the same size in every class. AMD 5th gen is cheaper than AMD 6th for M and R. Savings come from previous-gen exits, Intel->AMD, t3->t3a, and gated Graviton."

  exclusions:
    - id: local_nvme
      applies_to: "families with instance store (storage != 'EBS Only'): *d, i*, d*, *gd, *id"
      detect: "spec table attached_storage; Price List attribute storage; CUR product/storage"
      default: {status: passthrough, reason: local_storage_no_clean_twin}
      allowed: "local_storage_variant twins (same arch, count x size x media >= source) at needs-review; EBS add-back only via the ebs_only_with_addback anchor (off)"
      why: "Worked add-backs (Track B §3.6) cost more than the source (i3 +14% before IOPS, d3 +25%) and never match NVMe latency; ephemeral vs persistent semantics change."
      source_url: [*so, *ebs_pricing]
      verified: true
    - id: t_family_unlimited
      applies_to: [t2, t3, t3a, t4g, t8i, t9g]
      detect: "CPU-credit usage lines (usage type string UNVERIFIED; expected CPUCredits:<family>); per-instance join only at L3"
      default: "twin instance-hours only; carry credit charges as add-back at the TARGET family's credit rate"
      passthrough_when: "credit cost > 50% of instance-hour cost for the family/resource (reason burstable_sustained_use); at L1/L2 the ratio is computed per family+region"
      credit_rates_usd_per_vcpu_hour: {t2: 0.05, t3: 0.05, t3a: UNVERIFIED, t4g: 0.04, t8i: 0.06, t9g: 0.05}
      notes: "T3/T3a/T4g/T8i/T9g launch in Unlimited by default; T8i/T9g credits cost more than T3/T4g, so a bump can raise the credit line (caveat T_CREDIT_RATE_HIGHER_ON_TARGET)."
      source_url: [*unlimited, *od_pricing]
      verified: partial
    - id: spot
      detect: "usage type <region>-SpotUsage:<type>; operation suffix :SV###"
      default: {status: passthrough, reason: spot}
      why: "Price List excludes Spot; no catalog basis for a Spot twin."
      source_url: [*billing_usage, *product_columns]
      verified: true
    - id: marketplace_or_licensed_ami
      detect: "Marketplace product line accompanying the instance (non-AWS legal entity), or preInstalledSw != NA, or licenseModel = bring-your-own-license on a licensed OS"
      default: {status: passthrough, reason: marketplace_or_licensed_ami}
      why: "Software fee may be per instance type or absent for the twin (incl. arm64); Price List excludes Marketplace."
      not_excluded: "Licence-included Windows/RHEL/SUSE/SQL Server via AWS (operation codes) are priced with the matching SKU; Windows/SQL codes block arm64."
      source_url: [*product_columns, *billing_fields]
      verified: partial   # exclusion rationale is INFERENCE; the attribute names are verified
    - id: dedicated_tenancy
      detect: "usage type DedicatedUsage / DedicatedRes / UnusedDed; product tenancy = Dedicated"
      default: {status: passthrough, reason: dedicated_tenancy}
      source_url: [*billing_usage, *product_columns]
      verified: true
    - id: dedicated_host
      detect: "HostUsage:<host-type>, ReservedHostUsage:, HostBoxUsage:; tenancy = Host"
      default: {status: passthrough, reason: dedicated_host}
      source_url: *billing_usage
      verified: true
    - id: bare_metal
      detect: "size token metal or metal-<n>xl (e.g. BoxUsage:m5.metal)"
      default: {status: passthrough, reason: bare_metal}
      why: "No hypervisor layer to keep equal; host-level licensing; i3.metal is Nitro while i3 is Xen."
      source_url: [*billing_usage, *so]
      verified: true
    - id: capacity_reservation
      detect: "usage types Reservation:, UnusedBox:, DedicatedRes:, UnusedDed:"
      default: {status: passthrough, reason: capacity_reservation}
      source_url: *billing_usage
      verified: true
    - id: managed_fleet
      detect: "L3 tags such as aws:elasticmapreduce:*, eks:nodegroup-name, aws:autoscaling:groupName, karpenter.sh/*, elasticbeanstalk:*; EMR per-instance surcharge lines"
      default: {status: passthrough, reason: managed_fleet}
      below_L3: "cannot detect; every EC2 twin at L1/L2 carries caveat MANAGED_FLEET_SUSPECTED"
      why: "Instance type is not one knob in EMR/EKS/Karpenter/ASG mixed policies; EMR adds per-type surcharges (D-BUNDLE)."
      verified: false     # tag key spellings not verified today
    - id: previous_gen_not_listed
      detect: "family not in this table (e.g. m3, c3, r3, x1, p2, g3, mac*, u-*)"
      default: {status: passthrough, reason: no_rule_yet}
      verified: true

# --------------------------------------------------------------------------------------
# Source families
# Row keys: vendor, arch, class, generation, hypervisor, smt, local_storage, burstable,
#   previous_generation, ref_price, twins{group: [families]}, excluded[{target, reason}],
#   override{effort, confidence, caveats}, conditions (extra), expected (us-east-1, xlarge,
#   informational), source_url, verified.
# --------------------------------------------------------------------------------------
families:

  # ---------------- M: general purpose ----------------
  m4:
    vendor: intel
    arch: x86_64
    class: M
    generation: 4
    hypervisor: xen
    smt: vcpu_is_thread
    smt_verified: false
    local_storage: false
    burstable: false
    previous_generation: true
    ref_price: 0.2000
    override: {use: xen_source_override, caveats_extra: [NETWORK_BASELINE_NON_NUMERIC]}
    twins:
      same_vendor_gen_bump: [m5, m6i, m7i, m8i]
      cross_vendor_x86: [m5a, m6a, m7a, m8a]
      cross_arch_gated: [m6g, m7g, m8g, m9g]
    excluded:
      - {target: [m7i-flex, m8i-flex], reason: FLEX_NOT_AUTO_TWIN}
    open_checks:
      - {fact: "m4 EBS-optimized dedicated bandwidth per size vs m5a (m5a is below m5)", verified: false}
    expected: "m5a -14% / m6a -13.6% (tie set; m5a nearer gen if EBS check passes); m5 -4%; effort high (Xen)"
    source_url: [*pg, *gp, *od_json]
    verified: partial   # hypervisor verified on *pg; smt assumed

  m5:
    vendor: intel
    arch: x86_64
    class: M
    generation: 5
    hypervisor: nitro_v2
    smt: vcpu_is_thread
    local_storage: false
    burstable: false
    previous_generation: false
    ref_price: 0.192
    twins:
      same_vendor_gen_bump: [m6i, m7i, m8i]
      cross_vendor_x86: [m6a, m7a, m8a]
      cross_arch_gated: [m6g, m7g, m8g, m9g]
    excluded:
      - {target: m5a, reason: CAPABILITY_BELOW, detail: "m5a.xlarge EBS baseline 1,085 Mbps / 6,000 IOPS (burst 2,880 / 16,000) vs m5.xlarge 1,150 Mbps / 6,000 (burst 4,750 / 18,750)", source_url: *gp, verified: true}
      - {target: m5n, reason: NOT_A_SAVING_VARIANT, detail: "network-enhanced variant, priced above m5 (0.238)"}
      - {target: [m7i-flex, m8i-flex], reason: FLEX_NOT_AUTO_TWIN}
    expected: "m6a cheapest valid x86 (-10%, needs-review cross-vendor); m6i equal price (not a saving); m6g -19.8% gated"
    source_url: [*gp, *od_json]
    verified: true

  m5a:
    vendor: amd
    arch: x86_64
    class: M
    generation: 5
    hypervisor: nitro_v2
    smt: vcpu_is_thread
    local_storage: false
    burstable: false
    previous_generation: false
    ref_price: 0.172
    twins:
      same_vendor_gen_bump: [m6a, m7a, m8a]
      cross_vendor_x86: [m5, m6i, m7i, m8i]
      cross_arch_gated: [m6g, m7g, m8g, m9g]
    excluded:
      - {target: [m7i-flex, m8i-flex], reason: FLEX_NOT_AUTO_TWIN}
    expected: "already-optimal on x86 (m6a 0.1728 is dearer); m6g -10.5% gated"
    source_url: [*gp, *od_json]
    verified: true

  m5n:
    vendor: intel
    arch: x86_64
    class: M
    generation: 5
    hypervisor: nitro_v3
    smt: vcpu_is_thread
    local_storage: false
    burstable: false
    previous_generation: false
    ref_price: 0.238
    network_enhanced: true
    twins:
      same_vendor_gen_bump: [m6in, m8in]
      cross_vendor_x86: []
      cross_arch_gated: []
    excluded:
      - {target: [m5, m6i, m7i, m8i, m6a, m7a, m8a, m6g, m7g, m8g, m9g], reason: CAPABILITY_BELOW, detail: "network baseline: m5n.xlarge 4.1 Gbps vs m6i/m6a 1.562, m9g 2.1, m6g 1.25; m6in/m8in 6.25", source_url: *gp, verified: true}
    conditions:
      - {fact: target.network_baseline_gbps, op: ge, value: source.network_baseline_gbps, on_unknown: reject, gate: CAPABILITY_BELOW, note: "hard gate for n-variants (overrides the default cap)"}
    expected: "m6in / m8in prices not fetched today; likely already-optimal or small saving"
    source_url: [*gp, *od_json]
    verified: true

  m5d:
    vendor: intel
    arch: x86_64
    class: M
    generation: 5
    hypervisor: nitro_v2
    smt: vcpu_is_thread
    local_storage: {xlarge: "1 x 150 NVMe SSD"}
    burstable: false
    previous_generation: false
    ref_price: 0.226
    default_status: {status: passthrough, reason: local_storage_no_clean_twin}
    twins:
      local_storage_variant: [m6id, m8id]
      cross_arch_gated_local: [m7gd]
      ebs_only_with_addback: [m6i, m6a]
    excluded:
      - {target: [m6i, m7i, m8i, m6a, m7a, m8a], reason: LOCAL_STORAGE, detail: "EBS-only; only via ebs_only_with_addback anchor (off)"}
    expected: "m6id +5% (not a saving); m7gd -5.5% gated; m6i + gp3 150 GiB -7.8% but not equivalent (Track B §3.6)"
    source_url: [*gp, *od_json]
    verified: partial   # m5d 1x150 from the pricing JSON storage field; m6id/m8id/m7gd sizes per size UNVERIFIED

  m6i:
    vendor: intel
    arch: x86_64
    class: M
    generation: 6
    hypervisor: nitro_v4
    smt: vcpu_is_thread
    local_storage: false
    burstable: false
    previous_generation: false
    ref_price: 0.192
    twins:
      same_vendor_gen_bump: [m7i, m8i]
      cross_vendor_x86: [m6a, m7a, m8a]
      cross_arch_gated: [m6g, m7g, m8g, m9g]
    excluded:
      - {target: [m5, m5a], reason: GENERATION_DOWNGRADE}
      - {target: [m7i-flex, m8i-flex], reason: FLEX_NOT_AUTO_TWIN}
    expected: "m6a -10% (needs-review); m6g -19.8% gated"
    source_url: [*gp, *od_json]
    verified: true

  m6a:
    vendor: amd
    arch: x86_64
    class: M
    generation: 6
    hypervisor: nitro_v4
    smt: vcpu_is_thread
    local_storage: false
    burstable: false
    previous_generation: false
    ref_price: 0.1728
    twins:
      same_vendor_gen_bump: [m7a, m8a]
      cross_vendor_x86: [m6i, m7i, m8i]
      cross_arch_gated: [m6g, m7g, m8g, m9g]
    excluded:
      - {target: m5a, reason: GENERATION_DOWNGRADE}
      - {target: [m7i-flex, m8i-flex], reason: FLEX_NOT_AUTO_TWIN}
    expected: "already-optimal on x86; m6g -10.9% gated"
    source_url: [*gp, *od_json]
    verified: true

  m6g:
    vendor: aws_graviton
    arch: arm64
    class: M
    generation: 6
    hypervisor: nitro_v2
    smt: vcpu_is_core
    local_storage: false
    burstable: false
    previous_generation: false
    ref_price: 0.154
    twins:
      same_vendor_gen_bump: [m7g, m8g, m9g]
      cross_arch_gated: [m7a, m8a]
    excluded:
      - {target: [m6i, m7i, m8i, m6a], reason: CAPABILITY_BELOW, detail: "core -> thread: physical cores halve at equal vCPU"}
    expected: "already-optimal (m7g +6%, m8g +16.6%, m9g +27%)"
    source_url: [*gp, *od_json]
    verified: true

  m7i:
    vendor: intel
    arch: x86_64
    class: M
    generation: 7
    hypervisor: nitro_v4
    smt: vcpu_is_thread
    local_storage: false
    burstable: false
    previous_generation: false
    ref_price: 0.2016
    twins:
      same_vendor_gen_bump: [m8i]
      cross_vendor_x86: [m7a, m8a]
      cross_arch_gated: [m7g, m8g, m9g]
    excluded:
      - {target: [m6i, m6a, m5, m5a], reason: GENERATION_DOWNGRADE, detail: "m6a (0.1728) and m6i (0.192) are cheaper but older"}
      - {target: [m7i-flex, m8i-flex], reason: FLEX_NOT_AUTO_TWIN}
    expected: "already-optimal on x86; m7g -19% / m8g -11% gated"
    source_url: [*gp, *od_json]
    verified: true

  m7i-flex:
    vendor: intel
    arch: x86_64
    class: M
    generation: 7
    flex: true
    hypervisor: nitro_v4
    smt: vcpu_is_thread
    local_storage: false
    burstable: false
    previous_generation: false
    ref_price: 0.19152
    twins:
      same_vendor_gen_bump: [m8i-flex, m7i, m8i]
      cross_vendor_x86: [m7a, m8a]
      cross_arch_gated: [m7g, m8g, m9g]
    expected: "already-optimal on x86 (m8i-flex 0.2011); m7g -14.8% gated"
    source_url: [*gp, *m8i_blog, *od_json]
    verified: true

  m7a:
    vendor: amd
    arch: x86_64
    class: M
    generation: 7
    hypervisor: nitro_v4
    smt: vcpu_is_core
    local_storage: false
    burstable: false
    previous_generation: false
    ref_price: 0.23184
    twins:
      same_vendor_gen_bump: [m8a]
      cross_vendor_x86: []
      cross_arch_gated: [m7g, m8g, m9g]
    excluded:
      - {target: [m7i, m8i, m7i-flex, m8i-flex], reason: CAPABILITY_BELOW, detail: "core -> thread: m7a.xlarge 4 cores vs m7i.xlarge 2 cores"}
      - {target: [m6a, m6i], reason: GENERATION_DOWNGRADE}
    expected: "already-optimal on x86; m7g -29.6% gated"
    source_url: [*gp, *m8a_blog, *od_json]
    verified: true

  m7g:
    vendor: aws_graviton
    arch: arm64
    class: M
    generation: 7
    hypervisor: nitro_v4
    smt: vcpu_is_core
    local_storage: false
    burstable: false
    previous_generation: false
    ref_price: 0.1632
    twins:
      same_vendor_gen_bump: [m8g, m9g]
      cross_arch_gated: [m7a, m8a]
    excluded:
      - {target: m6g, reason: GENERATION_DOWNGRADE}
    expected: "already-optimal"
    source_url: [*gp, *od_json]
    verified: true

  m8i:
    vendor: intel
    arch: x86_64
    class: M
    generation: 8
    hypervisor: nitro_v6
    smt: vcpu_is_thread
    local_storage: false
    burstable: false
    previous_generation: false
    ref_price: 0.21168
    twins:
      same_vendor_gen_bump: []
      cross_vendor_x86: [m8a]
      cross_arch_gated: [m8g, m9g]
    excluded:
      - {target: m8i-flex, reason: FLEX_NOT_AUTO_TWIN, detail: "0.2011, -5%"}
      - {target: [m7i, m6i, m7a, m6a], reason: GENERATION_DOWNGRADE}
    expected: "already-optimal on x86; m8g -15.2% gated"
    source_url: [*gp, *od_json]
    verified: true

  m8i-flex:
    {vendor: intel, arch: x86_64, class: M, generation: 8, flex: true, hypervisor: nitro_v6, smt: vcpu_is_thread, local_storage: false, burstable: false, previous_generation: false, ref_price: 0.2011,
     twins: {same_vendor_gen_bump: [m8i], cross_vendor_x86: [m8a], cross_arch_gated: [m8g, m9g]},
     expected: "already-optimal on x86; m8g -10.7% gated", source_url: [*gp, *od_json], verified: true}

  m8a:
    vendor: amd
    arch: x86_64
    class: M
    generation: 8
    hypervisor: nitro_v6
    smt: vcpu_is_core
    local_storage: false
    burstable: false
    previous_generation: false
    ref_price: 0.24344
    twins:
      same_vendor_gen_bump: []
      cross_vendor_x86: []
      cross_arch_gated: [m8g, m9g]
    excluded:
      - {target: [m8i, m8i-flex], reason: CAPABILITY_BELOW, detail: "core -> thread"}
    expected: "already-optimal on x86; m8g -26.3% gated"
    source_url: [*gp, *m8a_blog, *od_json]
    verified: true

  m8g:
    {vendor: aws_graviton, arch: arm64, class: M, generation: 8, hypervisor: nitro_v5, smt: vcpu_is_core, local_storage: false, burstable: false, previous_generation: false, ref_price: 0.17952,
     twins: {same_vendor_gen_bump: [m9g], cross_arch_gated: [m8a]},
     excluded: [{target: [m6g, m7g], reason: GENERATION_DOWNGRADE}],
     expected: "already-optimal", source_url: [*gp, *od_json], verified: true}

  m9g:
    {vendor: aws_graviton, arch: arm64, class: M, generation: 9, hypervisor: nitro_v6, smt: vcpu_is_core, local_storage: false, burstable: false, previous_generation: false, ref_price: 0.19568,
     twins: {same_vendor_gen_bump: [], cross_arch_gated: []},
     excluded: [{target: [m6g, m7g, m8g], reason: GENERATION_DOWNGRADE}],
     expected: "already-optimal (no rule target; status already_optimal)", source_url: [*gp, *od_json], verified: true}

  # ---------------- C: compute optimized ----------------
  c4:
    vendor: intel
    arch: x86_64
    class: C
    generation: 4
    hypervisor: xen
    smt: vcpu_is_thread
    smt_verified: false
    local_storage: false
    burstable: false
    previous_generation: true
    ref_price: 0.199
    override: {use: xen_source_override, caveats_extra: [NETWORK_BASELINE_NON_NUMERIC]}
    twins:
      same_vendor_gen_bump: [c5, c6i, c7i, c8i]
      cross_vendor_x86: [c5a, c6a, c7a, c8a]
      cross_arch_gated: [c6g, c7g, c8g, c9g]
    excluded:
      - {target: [c7i-flex, c8i-flex], reason: FLEX_NOT_AUTO_TWIN}
    notes: "c4.xlarge 7.5 GiB vs 8 GiB targets: memory EXCEEDS."
    expected: "c6a/c5a about -23% (tie set; c5a chosen if its EBS baseline passes); c5 -14.6%; effort high (Xen)"
    source_url: [*pg, *co, *od_json]
    verified: partial   # hypervisor verified on *pg; smt assumed

  c5:
    vendor: intel
    arch: x86_64
    class: C
    generation: 5
    hypervisor: nitro_v2
    smt: vcpu_is_thread
    local_storage: false
    burstable: false
    previous_generation: false
    ref_price: 0.170
    twins:
      same_vendor_gen_bump: [c6i, c7i, c8i]
      cross_vendor_x86: [c5a, c6a, c7a, c8a]
      cross_arch_gated: [c6g, c7g, c8g, c9g]
    excluded:
      - {target: [c7i-flex, c8i-flex], reason: FLEX_NOT_AUTO_TWIN, detail: "c7i-flex 0.16958 is below c5 0.17"}
      - {target: c5n, reason: NOT_A_SAVING_VARIANT}
    open_checks:
      - {fact: "c5a EBS baseline vs c5 (m5a is BELOW m5; same may hold for C)", verified: false}
    expected: "c6a -10% / c5a -9.4% (tie set); c6i equal price; c6g -20% gated"
    source_url: [*co, *od_json]
    verified: true

  c5a:
    {vendor: amd, arch: x86_64, class: C, generation: 5, hypervisor: nitro_v2, smt: vcpu_is_thread, local_storage: false, burstable: false, previous_generation: false, ref_price: 0.154,
     twins: {same_vendor_gen_bump: [c6a, c7a, c8a], cross_vendor_x86: [c5, c6i, c7i, c8i], cross_arch_gated: [c6g, c7g, c8g, c9g]},
     excluded: [{target: [c7i-flex, c8i-flex], reason: FLEX_NOT_AUTO_TWIN}],
     expected: "c6a -0.6%: below any sensible D-NOISE threshold => optimized_below_threshold; c6g -11.7% gated", source_url: [*co, *od_json], verified: true}

  c5n:
    vendor: intel
    arch: x86_64
    class: C
    generation: 5
    hypervisor: nitro_v3
    smt: vcpu_is_thread
    local_storage: false
    burstable: false
    previous_generation: false
    ref_price: 0.216
    network_enhanced: true
    twins:
      same_vendor_gen_bump: [c6in, c8ine]
      cross_arch_gated: [c6gn, c7gn]
    excluded:
      - {target: [c5, c6i, c7i, c8i, c6a, c7a, c8a, c6g, c7g, c8g, c9g], reason: CAPABILITY_BELOW, detail: "network baseline below an n-variant (runtime spec check; c5n values not fetched today)"}
    conditions:
      - {fact: target.network_baseline_gbps, op: ge, value: source.network_baseline_gbps, on_unknown: reject, gate: CAPABILITY_BELOW}
    source_url: [*co, *od_json]
    verified: partial   # c6in and c8ine existence/hypervisor UNVERIFIED today; c6gn (Nitro v4) and c7gn (Nitro v5) verified

  c5d:
    {vendor: intel, arch: x86_64, class: C, generation: 5, hypervisor: nitro_v2, smt: vcpu_is_thread, local_storage: true, burstable: false, previous_generation: false, ref_price: 0.192,
     default_status: {status: passthrough, reason: local_storage_no_clean_twin},
     twins: {local_storage_variant: [c6id], cross_arch_gated_local: [c6gd, c7gd, c8gd], ebs_only_with_addback: [c6i, c6a]},
     notes: "instance-store sizes per size UNVERIFIED today", source_url: [*co, *od_json], verified: partial}

  c6i:
    {vendor: intel, arch: x86_64, class: C, generation: 6, hypervisor: nitro_v4, smt: vcpu_is_thread, local_storage: false, burstable: false, previous_generation: false, ref_price: 0.170,
     twins: {same_vendor_gen_bump: [c7i, c8i], cross_vendor_x86: [c6a, c7a, c8a], cross_arch_gated: [c6g, c7g, c8g, c9g]},
     excluded: [{target: [c5, c5a], reason: GENERATION_DOWNGRADE}, {target: [c7i-flex, c8i-flex], reason: FLEX_NOT_AUTO_TWIN}],
     expected: "c6a -10%; c6g -20% gated", source_url: [*co, *od_json], verified: true}

  c6a:
    {vendor: amd, arch: x86_64, class: C, generation: 6, hypervisor: nitro_v4, smt: vcpu_is_thread, local_storage: false, burstable: false, previous_generation: false, ref_price: 0.153,
     twins: {same_vendor_gen_bump: [c7a, c8a], cross_vendor_x86: [c6i, c7i, c8i], cross_arch_gated: [c6g, c7g, c8g, c9g]},
     excluded: [{target: [c5a, c5], reason: GENERATION_DOWNGRADE}, {target: [c7i-flex, c8i-flex], reason: FLEX_NOT_AUTO_TWIN}],
     expected: "already-optimal on x86; c6g -11.1% gated", source_url: [*co, *od_json], verified: true}

  c6g:
    {vendor: aws_graviton, arch: arm64, class: C, generation: 6, hypervisor: nitro_v2, smt: vcpu_is_core, local_storage: false, burstable: false, previous_generation: false, ref_price: 0.136,
     twins: {same_vendor_gen_bump: [c7g, c8g, c9g], cross_arch_gated: [c7a, c8a]},
     excluded: [{target: [c6i, c7i, c8i, c6a], reason: CAPABILITY_BELOW, detail: "core -> thread"}],
     expected: "already-optimal", source_url: [*co, *od_json], verified: true}

  c7i:
    {vendor: intel, arch: x86_64, class: C, generation: 7, hypervisor: nitro_v4, smt: vcpu_is_thread, local_storage: false, burstable: false, previous_generation: false, ref_price: 0.1785,
     twins: {same_vendor_gen_bump: [c8i], cross_vendor_x86: [c7a, c8a], cross_arch_gated: [c7g, c8g, c9g]},
     excluded: [{target: [c6i, c6a, c5, c5a], reason: GENERATION_DOWNGRADE}, {target: [c7i-flex, c8i-flex], reason: FLEX_NOT_AUTO_TWIN, detail: "c7i-flex 0.16958, -5%"}],
     expected: "already-optimal on x86; c7g -18.8% gated", source_url: [*co, *od_json], verified: true}

  c7i-flex:
    {vendor: intel, arch: x86_64, class: C, generation: 7, flex: true, hypervisor: nitro_v4, smt: vcpu_is_thread, local_storage: false, burstable: false, previous_generation: false, ref_price: 0.16958,
     twins: {same_vendor_gen_bump: [c8i-flex, c7i, c8i], cross_vendor_x86: [c7a, c8a], cross_arch_gated: [c7g, c8g, c9g]},
     expected: "already-optimal on x86; c7g -14.5% gated", source_url: [*co, *od_json], verified: true}

  c7a:
    {vendor: amd, arch: x86_64, class: C, generation: 7, hypervisor: nitro_v4, smt: vcpu_is_core, local_storage: false, burstable: false, previous_generation: false, ref_price: 0.20528,
     twins: {same_vendor_gen_bump: [c8a], cross_vendor_x86: [], cross_arch_gated: [c7g, c8g, c9g]},
     excluded: [{target: [c7i, c8i, c7i-flex, c8i-flex], reason: CAPABILITY_BELOW, detail: "core -> thread"}, {target: [c6a, c6i], reason: GENERATION_DOWNGRADE}],
     expected: "already-optimal on x86; c7g -29.4% gated", source_url: [*co, *od_json], verified: true}

  c7g:
    {vendor: aws_graviton, arch: arm64, class: C, generation: 7, hypervisor: nitro_v4, smt: vcpu_is_core, local_storage: false, burstable: false, previous_generation: false, ref_price: 0.145,
     twins: {same_vendor_gen_bump: [c8g, c9g], cross_arch_gated: [c7a, c8a]},
     excluded: [{target: c6g, reason: GENERATION_DOWNGRADE}],
     expected: "already-optimal", source_url: [*co, *od_json], verified: true}

  c8i:
    {vendor: intel, arch: x86_64, class: C, generation: 8, hypervisor: nitro_v6, smt: vcpu_is_thread, local_storage: false, burstable: false, previous_generation: false, ref_price: 0.18742,
     twins: {same_vendor_gen_bump: [], cross_vendor_x86: [c8a], cross_arch_gated: [c8g, c9g]},
     excluded: [{target: c8i-flex, reason: FLEX_NOT_AUTO_TWIN, detail: "0.17804, -5%"}, {target: [c7i, c6i, c7a, c6a], reason: GENERATION_DOWNGRADE}],
     expected: "already-optimal on x86; c8g -14.9% gated", source_url: [*co, *od_json], verified: true}

  c8i-flex:
    {vendor: intel, arch: x86_64, class: C, generation: 8, flex: true, hypervisor: nitro_v6, smt: vcpu_is_thread, local_storage: false, burstable: false, previous_generation: false, ref_price: 0.17804,
     twins: {same_vendor_gen_bump: [c8i], cross_vendor_x86: [c8a], cross_arch_gated: [c8g, c9g]},
     expected: "already-optimal on x86; c8g -10.4% gated", source_url: [*co, *od_json], verified: true}

  c8a:
    {vendor: amd, arch: x86_64, class: C, generation: 8, hypervisor: nitro_v6, smt: vcpu_is_core, local_storage: false, burstable: false, previous_generation: false, ref_price: 0.21554,
     twins: {same_vendor_gen_bump: [], cross_vendor_x86: [], cross_arch_gated: [c8g, c9g]},
     excluded: [{target: [c8i, c8i-flex], reason: CAPABILITY_BELOW, detail: "core -> thread"}],
     expected: "already-optimal on x86; c8g -26% gated", source_url: [*co, *od_json], verified: true}

  c8g:
    {vendor: aws_graviton, arch: arm64, class: C, generation: 8, hypervisor: nitro_v5, smt: vcpu_is_core, local_storage: false, burstable: false, previous_generation: false, ref_price: 0.15952,
     twins: {same_vendor_gen_bump: [c9g], cross_arch_gated: [c8a]},
     excluded: [{target: [c6g, c7g], reason: GENERATION_DOWNGRADE}],
     expected: "already-optimal", source_url: [*co, *od_json], verified: true}

  c9g:
    {vendor: aws_graviton, arch: arm64, class: C, generation: 9, hypervisor: nitro_v6, smt: vcpu_is_core, local_storage: false, burstable: false, previous_generation: false, ref_price: 0.17388,
     twins: {same_vendor_gen_bump: [], cross_arch_gated: []},
     expected: "already-optimal", source_url: [*co, *od_json], verified: true}

  # ---------------- R: memory optimized ----------------
  r4:
    {vendor: intel, arch: x86_64, class: R, generation: 4, hypervisor: xen, smt: vcpu_is_thread, smt_verified: false, local_storage: false, burstable: false, previous_generation: true, ref_price: 0.266,
     override: {use: xen_source_override, caveats_extra: [NETWORK_BASELINE_NON_NUMERIC]},
     twins: {same_vendor_gen_bump: [r5, r6i, r7i, r8i], cross_vendor_x86: [r5a, r6a, r7a, r8a], cross_arch_gated: [r6g, r7g, r8g, r9g]},
     excluded: [{target: r8i-flex, reason: FLEX_NOT_AUTO_TWIN}],
     notes: "r4.xlarge 30.5 GiB vs 32 GiB targets: memory EXCEEDS.",
     expected: "r5a/r6a about -15% (tie set); r5/r6i -5.3%; effort high (Xen)", source_url: [*pg, *mo, *od_json], verified: partial}

  r5:
    {vendor: intel, arch: x86_64, class: R, generation: 5, hypervisor: nitro_v2, smt: vcpu_is_thread, local_storage: false, burstable: false, previous_generation: false, ref_price: 0.252,
     twins: {same_vendor_gen_bump: [r6i, r7i, r8i], cross_vendor_x86: [r5a, r6a, r7a, r8a], cross_arch_gated: [r6g, r7g, r8g, r9g]},
     excluded: [{target: r8i-flex, reason: FLEX_NOT_AUTO_TWIN}, {target: r5n, reason: NOT_A_SAVING_VARIANT}],
     open_checks: [{fact: "r5a EBS baseline vs r5 (m5a is BELOW m5)", verified: false}],
     expected: "r5a -10.3% / r6a -10% (tie set; r5a chosen only if EBS baseline passes); r6i equal price; r6g -20% gated",
     source_url: [*mo, *od_json], verified: true}

  r5a:
    {vendor: amd, arch: x86_64, class: R, generation: 5, hypervisor: nitro_v2, smt: vcpu_is_thread, local_storage: false, burstable: false, previous_generation: false, ref_price: 0.226,
     twins: {same_vendor_gen_bump: [r6a, r7a, r8a], cross_vendor_x86: [r5, r6i, r7i, r8i], cross_arch_gated: [r6g, r7g, r8g, r9g]},
     excluded: [{target: r8i-flex, reason: FLEX_NOT_AUTO_TWIN}],
     expected: "already-optimal on x86 (r6a 0.2268 dearer); r6g -10.8% gated", source_url: [*mo, *od_json], verified: true}

  r5n:
    {vendor: intel, arch: x86_64, class: R, generation: 5, hypervisor: nitro_v3, smt: vcpu_is_thread, local_storage: false, burstable: false, previous_generation: false, ref_price: 0.298, network_enhanced: true,
     twins: {same_vendor_gen_bump: [r6in, r8in], cross_arch_gated: []},
     excluded: [{target: [r5, r6i, r7i, r8i, r6a, r7a, r8a, r6g, r7g, r8g, r9g], reason: CAPABILITY_BELOW, detail: "network baseline below an n-variant (runtime check)"}],
     conditions: [{fact: target.network_baseline_gbps, op: ge, value: source.network_baseline_gbps, on_unknown: reject, gate: CAPABILITY_BELOW}],
     source_url: [*mo, *od_json], verified: partial}   # r6in/r8in hypervisor and prices not fetched today

  r5d:
    {vendor: intel, arch: x86_64, class: R, generation: 5, hypervisor: nitro_v2, smt: vcpu_is_thread, local_storage: true, burstable: false, previous_generation: false, ref_price: 0.288,
     default_status: {status: passthrough, reason: local_storage_no_clean_twin},
     twins: {local_storage_variant: [r6id, r8id], cross_arch_gated_local: [r6gd, r7gd, r8gd], ebs_only_with_addback: [r6i, r6a]},
     notes: "r5d/r6id/r8id instance-store sizes UNVERIFIED today", source_url: [*mo, *od_json], verified: partial}

  r6i:
    {vendor: intel, arch: x86_64, class: R, generation: 6, hypervisor: nitro_v4, smt: vcpu_is_thread, local_storage: false, burstable: false, previous_generation: false, ref_price: 0.252,
     twins: {same_vendor_gen_bump: [r7i, r8i], cross_vendor_x86: [r6a, r7a, r8a], cross_arch_gated: [r6g, r7g, r8g, r9g]},
     excluded: [{target: [r5, r5a], reason: GENERATION_DOWNGRADE}, {target: r8i-flex, reason: FLEX_NOT_AUTO_TWIN}],
     expected: "r6a -10%; r6g -20% gated", source_url: [*mo, *od_json], verified: true}

  r6a:
    {vendor: amd, arch: x86_64, class: R, generation: 6, hypervisor: nitro_v4, smt: vcpu_is_thread, local_storage: false, burstable: false, previous_generation: false, ref_price: 0.2268,
     twins: {same_vendor_gen_bump: [r7a, r8a], cross_vendor_x86: [r6i, r7i, r8i], cross_arch_gated: [r6g, r7g, r8g, r9g]},
     excluded: [{target: [r5a, r5], reason: GENERATION_DOWNGRADE}, {target: r8i-flex, reason: FLEX_NOT_AUTO_TWIN}],
     expected: "already-optimal on x86; r6g -11.1% gated", source_url: [*mo, *od_json], verified: true}

  r6g:
    {vendor: aws_graviton, arch: arm64, class: R, generation: 6, hypervisor: nitro_v2, smt: vcpu_is_core, local_storage: false, burstable: false, previous_generation: false, ref_price: 0.2016,
     twins: {same_vendor_gen_bump: [r7g, r8g, r9g], cross_arch_gated: [r7a, r8a]},
     excluded: [{target: [r6i, r7i, r8i, r6a], reason: CAPABILITY_BELOW, detail: "core -> thread"}],
     expected: "already-optimal", source_url: [*mo, *od_json], verified: true}

  r7i:
    {vendor: intel, arch: x86_64, class: R, generation: 7, hypervisor: nitro_v4, smt: vcpu_is_thread, local_storage: false, burstable: false, previous_generation: false, ref_price: 0.2646,
     twins: {same_vendor_gen_bump: [r8i], cross_vendor_x86: [r7a, r8a], cross_arch_gated: [r7g, r8g, r9g]},
     excluded: [{target: [r6i, r6a, r5, r5a], reason: GENERATION_DOWNGRADE}, {target: r8i-flex, reason: FLEX_NOT_AUTO_TWIN, detail: "0.26394, -0.25%"}],
     notes: "No r7i-flex family exists in the memory-optimized table.",
     expected: "already-optimal on x86; r7g -19% gated", source_url: [*mo, *od_json], verified: true}

  r7a:
    {vendor: amd, arch: x86_64, class: R, generation: 7, hypervisor: nitro_v4, smt: vcpu_is_core, local_storage: false, burstable: false, previous_generation: false, ref_price: 0.3043,
     twins: {same_vendor_gen_bump: [r8a], cross_vendor_x86: [], cross_arch_gated: [r7g, r8g, r9g]},
     excluded: [{target: [r7i, r8i, r8i-flex], reason: CAPABILITY_BELOW, detail: "core -> thread"}, {target: [r6a, r6i], reason: GENERATION_DOWNGRADE}],
     expected: "already-optimal on x86; r7g -29.6% gated", source_url: [*mo, *od_json], verified: true}

  r7g:
    {vendor: aws_graviton, arch: arm64, class: R, generation: 7, hypervisor: nitro_v4, smt: vcpu_is_core, local_storage: false, burstable: false, previous_generation: false, ref_price: 0.2142,
     twins: {same_vendor_gen_bump: [r8g, r9g], cross_arch_gated: [r7a, r8a]},
     excluded: [{target: r6g, reason: GENERATION_DOWNGRADE}],
     expected: "already-optimal", source_url: [*mo, *od_json], verified: true}

  r8i:
    {vendor: intel, arch: x86_64, class: R, generation: 8, hypervisor: nitro_v6, smt: vcpu_is_thread, local_storage: false, burstable: false, previous_generation: false, ref_price: 0.27784,
     twins: {same_vendor_gen_bump: [], cross_vendor_x86: [r8a], cross_arch_gated: [r8g, r9g]},
     excluded: [{target: r8i-flex, reason: FLEX_NOT_AUTO_TWIN, detail: "0.26394, -5%"}, {target: [r7i, r6i, r7a, r6a], reason: GENERATION_DOWNGRADE}],
     expected: "already-optimal on x86; r8g -15.2% gated", source_url: [*mo, *od_json], verified: true}

  r8i-flex:
    {vendor: intel, arch: x86_64, class: R, generation: 8, flex: true, hypervisor: nitro_v6, smt: vcpu_is_thread, local_storage: false, burstable: false, previous_generation: false, ref_price: 0.26394,
     twins: {same_vendor_gen_bump: [r8i], cross_vendor_x86: [r8a], cross_arch_gated: [r8g, r9g]},
     expected: "already-optimal on x86; r8g -10.7% gated", source_url: [*mo, *od_json], verified: true}

  r8a:
    {vendor: amd, arch: x86_64, class: R, generation: 8, hypervisor: nitro_v6, smt: vcpu_is_core, local_storage: false, burstable: false, previous_generation: false, ref_price: 0.31952,
     twins: {same_vendor_gen_bump: [], cross_vendor_x86: [], cross_arch_gated: [r8g, r9g]},
     excluded: [{target: [r8i, r8i-flex], reason: CAPABILITY_BELOW, detail: "core -> thread"}],
     expected: "already-optimal on x86; r8g -26.3% gated", source_url: [*mo, *od_json], verified: true}

  r8g:
    {vendor: aws_graviton, arch: arm64, class: R, generation: 8, hypervisor: nitro_v5, smt: vcpu_is_core, local_storage: false, burstable: false, previous_generation: false, ref_price: 0.23564,
     twins: {same_vendor_gen_bump: [r9g], cross_arch_gated: [r8a]},
     excluded: [{target: [r6g, r7g], reason: GENERATION_DOWNGRADE}],
     expected: "already-optimal", source_url: [*mo, *od_json], verified: true}

  r9g:
    {vendor: aws_graviton, arch: arm64, class: R, generation: 9, hypervisor: nitro_v6, smt: vcpu_is_core, local_storage: false, burstable: false, previous_generation: false, ref_price: 0.25684,
     twins: {same_vendor_gen_bump: [], cross_arch_gated: []},
     expected: "already-optimal", source_url: [*mo, *od_json], verified: true}

  # ---------------- T: burstable (see policies.exclusions.t_family_unlimited) ----------------
  t2:
    vendor: intel
    arch: x86_64
    class: T
    generation: 2
    hypervisor: xen
    smt: vcpu_is_core          # gp.html: t2.xlarge 4 cores x 1 thread
    local_storage: false
    burstable: true
    previous_generation: unknown   # t2 is on the current gp.html page, not pg.html; read currentGeneration from the Price List
    ref_price: 0.0464
    override: {use: xen_source_override, core_to_thread_exception: needs-review, caveats_extra: [CORE_TO_THREAD_VCPU, NETWORK_BASELINE_NON_NUMERIC, T_CREDITS_CARRIED_UNCHANGED]}
    twins:
      same_vendor_gen_bump: [t3, t8i]
      cross_vendor_x86: [t3a]
      cross_arch_gated: [t4g, t9g]
    notes: "t2.medium network 'Low to Moderate' (non-numeric). Default credit mode of t2 not verified today."
    expected: "t3a -19% / t3 -10% (needs-review via core->thread exception); t4g -27.6% gated"
    source_url: [*gp, *unlimited, *od_json]
    verified: partial

  t3:
    {vendor: intel, arch: x86_64, class: T, generation: 3, hypervisor: nitro_v2, smt: vcpu_is_thread, local_storage: false, burstable: true, previous_generation: false, ref_price: 0.0416,
     override: {caveats_extra: [T_CREDITS_CARRIED_UNCHANGED]},
     twins: {same_vendor_gen_bump: [t8i], cross_vendor_x86: [t3a], cross_arch_gated: [t4g, t9g]},
     notes: "t3/t3a/t4g medium network 0.256/5.0 Gbps (equal). t8i credit $0.06 vs t3 $0.05.",
     expected: "t3a -9.6% (needs-review); t4g -19% gated", source_url: [*gp, *unlimited, *od_json], verified: true}

  t3a:
    {vendor: amd, arch: x86_64, class: T, generation: 3, hypervisor: nitro_v2, smt: vcpu_is_thread, local_storage: false, burstable: true, previous_generation: false, ref_price: 0.0376,
     override: {caveats_extra: [T_CREDITS_CARRIED_UNCHANGED]},
     twins: {same_vendor_gen_bump: [], cross_vendor_x86: [t3, t8i], cross_arch_gated: [t4g, t9g]},
     notes: "T3a unlimited credit price UNVERIFIED.",
     expected: "already-optimal on x86; t4g -10.6% gated", source_url: [*gp, *od_json], verified: partial}

  t4g:
    {vendor: aws_graviton, arch: arm64, class: T, generation: 4, hypervisor: nitro_v2, smt: vcpu_is_core, local_storage: false, burstable: true, previous_generation: false, ref_price: 0.0336,
     override: {caveats_extra: [T_CREDITS_CARRIED_UNCHANGED]},
     twins: {same_vendor_gen_bump: [t9g], cross_arch_gated: []},
     excluded: [{target: [t3, t3a], reason: CAPABILITY_BELOW, detail: "core -> thread (no T exception for non-Xen sources)"}, {target: t8i, reason: CAPABILITY_BELOW, detail: "t8i threads per core not fetched; treated as thread until the spec table says otherwise", verified: false}],
     expected: "already-optimal (t9g +24%, credits $0.05 vs $0.04)", source_url: [*gp, *unlimited, *od_json], verified: true}

  # ---------------- Local-disk families (policies.exclusions.local_nvme) ----------------
  i3:
    {vendor: intel, arch: x86_64, class: I, generation: 3, hypervisor: xen, hypervisor_note: "i3.metal is Nitro", smt: vcpu_is_thread, smt_verified: false, local_storage: {xlarge: "1 x 950 NVMe SSD"}, burstable: false, previous_generation: false, ref_price: 0.312,
     default_status: {status: passthrough, reason: local_storage_no_clean_twin},
     override: {use: xen_source_override},
     twins: {local_storage_variant: [i7i], cross_arch_gated_local: [i4g, i8g], ebs_only_with_addback: [r6i]},
     excluded: [{target: i4i, reason: LOCAL_STORAGE, detail: "i4i.xlarge 1 x 937 < i3.xlarge 1 x 950 (strict >=); also +10% price"}],
     expected: "passthrough; r6i + gp3 950 GiB >= +14% before IOPS (Track B §3.6)",
     source_url: [*so, *od_json], verified: partial}   # i7i per-size store not fetched

  i4i:
    {vendor: intel, arch: x86_64, class: I, generation: 4, hypervisor: nitro_v4, smt: vcpu_is_thread, smt_verified: false, local_storage: {xlarge: "1 x 937 NVMe SSD"}, burstable: false, previous_generation: false, ref_price: 0.343,
     default_status: {status: passthrough, reason: local_storage_no_clean_twin},
     twins: {local_storage_variant: [i7i], cross_arch_gated_local: [i8g, i4g]},
     expected: "passthrough; i8g 0.3432 not cheaper; i7i 0.3775 dearer", source_url: [*so, *od_json], verified: partial}

  d3:
    {vendor: intel, arch: x86_64, class: D, generation: 3, hypervisor: nitro_v3, smt: vcpu_is_thread, smt_verified: false, local_storage: {xlarge: "3 x 1980 GB NVMe HDD"}, burstable: false, previous_generation: false, ref_price: 0.499,
     default_status: {status: passthrough, reason: local_storage_no_clean_twin},
     twins: {local_storage_variant: [], ebs_only_with_addback: [r6i]},
     excluded: [{target: d3en, reason: LOCAL_STORAGE, detail: "different vCPU/storage shape; not a same-size twin (UNVERIFIED per size)", verified: false}],
     notes: "Track B used 3 x 2000 HDD; the storage-optimized page says 3 x 1980 GB NVMe HDD.",
     expected: "passthrough; r6i + st1 6,000 GiB +25% (Track B §3.6)", source_url: [*so, *od_json], verified: true}

# --------------------------------------------------------------------------------------
# Target-only families (appear as twins above; not sources in v1)
# --------------------------------------------------------------------------------------
target_only_families:
  m6in:  {vendor: intel, arch: x86_64, class: M, generation: 6, hypervisor: UNVERIFIED, network_xlarge: "6.25 / 30.0 Gbps", ebs_xlarge: "3125 / 25000 Mbps, 12500 / 100000 IOPS", source_url: *gp, verified: partial}
  m8in:  {vendor: intel, arch: x86_64, class: M, generation: 8, hypervisor: UNVERIFIED, network_xlarge: "6.25 / 30.0 Gbps", ebs_xlarge: "1250 / 10000 Mbps, 6000 / 40000 IOPS", source_url: *gp, verified: partial}
  m6id:  {vendor: intel, arch: x86_64, class: M, generation: 6, hypervisor: nitro_v4, local_storage: {xlarge: "1 x 237 NVMe SSD"}, ref_price: 0.2373, source_url: [*gp, *od_json], verified: true}
  m8id:  {vendor: intel, arch: x86_64, class: M, generation: 8, hypervisor: UNVERIFIED, local_storage: UNVERIFIED, source_url: *gp, verified: false}
  m7gd:  {vendor: aws_graviton, arch: arm64, class: M, generation: 7, hypervisor: UNVERIFIED, local_storage: {xlarge: "1 x 237 NVMe SSD"}, ref_price: 0.2136, source_url: [*gp, *od_json], verified: partial}
  c6in:  {vendor: intel, arch: x86_64, class: C, generation: 6, hypervisor: UNVERIFIED, source_url: *co, verified: false}
  c8ine: {vendor: intel, arch: x86_64, class: C, generation: 8, hypervisor: UNVERIFIED, note: "C8ine named in the lead notes (GA 2026-04); exact family name and specs not re-fetched", source_url: *co, verified: false}
  c6gn:  {vendor: aws_graviton, arch: arm64, class: C, generation: 6, hypervisor: nitro_v4, source_url: *co, verified: true}
  c7gn:  {vendor: aws_graviton, arch: arm64, class: C, generation: 7, hypervisor: nitro_v5, source_url: *co, verified: true}
  c6id:  {vendor: intel, arch: x86_64, class: C, generation: 6, hypervisor: nitro_v4, source_url: *co, verified: true}
  c6gd:  {vendor: aws_graviton, arch: arm64, class: C, generation: 6, hypervisor: nitro_v2, source_url: *co, verified: true}
  c7gd:  {vendor: aws_graviton, arch: arm64, class: C, generation: 7, hypervisor: nitro_v4, source_url: *co, verified: true}
  c8gd:  {vendor: aws_graviton, arch: arm64, class: C, generation: 8, hypervisor: nitro_v5, source_url: *co, verified: true}
  r6in:  {vendor: intel, arch: x86_64, class: R, generation: 6, hypervisor: UNVERIFIED, source_url: *mo, verified: false}
  r8in:  {vendor: intel, arch: x86_64, class: R, generation: 8, hypervisor: UNVERIFIED, note: "R8in named in the lead notes (GA 2026-04)", source_url: *mo, verified: false}
  r6id:  {vendor: intel, arch: x86_64, class: R, generation: 6, hypervisor: nitro_v4, source_url: *mo, verified: true}
  r8id:  {vendor: intel, arch: x86_64, class: R, generation: 8, hypervisor: UNVERIFIED, source_url: *mo, verified: false}
  r6gd:  {vendor: aws_graviton, arch: arm64, class: R, generation: 6, hypervisor: nitro_v2, source_url: *mo, verified: true}
  r7gd:  {vendor: aws_graviton, arch: arm64, class: R, generation: 7, hypervisor: nitro_v4, source_url: *mo, verified: true}
  r8gd:  {vendor: aws_graviton, arch: arm64, class: R, generation: 8, hypervisor: nitro_v5, source_url: *mo, verified: true}
  t8i:   {vendor: intel, arch: x86_64, class: T, generation: 8, hypervisor: nitro_v6, burstable: true, ref_price_medium: 0.04992, credit_usd_per_vcpu_hour: 0.06, smt: UNVERIFIED, source_url: [*gp, *od_pricing, *od_json], verified: partial}
  t9g:   {vendor: aws_graviton, arch: arm64, class: T, generation: 9, hypervisor: nitro_v6, burstable: true, ref_price_medium: 0.04166, credit_usd_per_vcpu_hour: 0.05, smt: vcpu_is_core, source_url: [*gp, *od_pricing, *od_json], verified: true}
  i4g:   {vendor: aws_graviton, arch: arm64, class: I, generation: 4, hypervisor: nitro_v4, source_url: *so, verified: true}
  i7i:   {vendor: intel, arch: x86_64, class: I, generation: 7, hypervisor: nitro_v4, ref_price: 0.3775, local_storage: UNVERIFIED, source_url: [*so, *od_json], verified: partial}
  i8g:   {vendor: aws_graviton, arch: arm64, class: I, generation: 8, hypervisor: nitro_v5, ref_price: 0.3432, local_storage: {xlarge: "1 x 937 NVMe SSD"}, source_url: [*so, *od_json], verified: true}
  d3en:  {vendor: intel, arch: x86_64, class: D, generation: 3, hypervisor: nitro_v3, source_url: *so, verified: true}

```

---

# G2: EC2 equivalence table, companion notes (DRAFT, 2026-12-09)

Files: `G2-ec2-equivalence-table.yaml` (data) and `G1-schemas-draft.py` (types it refers to).

## What the table is

- It lists which families a source may be compared with, grouped by kind: same-vendor generation bump, cross-vendor x86, cross-arch (gated), local-storage variant, EBS add-back (anchor off). It also lists known exclusions with reason codes.
- It never says which family is cheaper. The engine ranks by Price List price at run time. Same-size newer Intel and Graviton generations cost the same or more per hour in every class, and AMD 5th gen is cheaper than AMD 6th for M and R (`policies.tie_break_policy.newer_gen_price_evidence`).
- Size-level specs (cores, memory, network/EBS baselines, instance store) come from the spec table. The xlarge values quoted in the YAML are evidence, not inputs.

## Main design choices

1. **Price decides, gates first.** Ranking: cheapest valid bundle. Inside a 1% tie set, the order is same vendor, then nearest generation, then lowest effort, then highest confidence, then lexical. There is no maximum generation distance.
2. **No generation downgrades.** Per-core speed is not a checked dimension, so a move like m7i to m6a would hide a performance loss. That is why m7i, m8i, m7a, m8a and every Graviton row end up already-optimal on x86.
3. **Physical cores is a required dimension.** Thread to core is valid (the target exceeds the source). Core to thread is rejected. The one exception is t2 (Xen, shown as 1 thread per core), which is allowed at needs-review.
4. **Flex is never an automatic twin of non-flex.** Sustained CPU is BELOW the source (95%) and the network/EBS baselines are halved. Flex would otherwise win on price, e.g. c7i-flex 0.16958 < c5 0.17. It is available only through an opt-in anchor, at needs-review.
5. **Network-enhanced sources (m5n/c5n/r5n) hard-gate on network baseline.** Only n-variants (m6in/m8in, c6in, r6in/r8in) or gated c6gn/c7gn qualify.
6. **Effort follows Cost Optimization Hub, not AGENTS.md.** Nitro to Nitro is medium, Xen to Nitro is high, Graviton is high. The COH label is carried for display. This contradicts the blueprint's `low` for generation bumps and needs a central decision.
7. **Cross-vendor x86 (Intel to AMD) is needs-review.** That is where most x86 savings sit (m5/m6i to m6a, r5/r6i to r6a, t3 to t3a, about 10%). Instruction-set extensions and ISV licensing are not visible on a bill.
8. **Confidence for EC2 never reaches automatic in v1**, at any data-richness level, because there is no utilisation data.

## Findings made while building it (new today, verified)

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

## Rows marked unverified or partial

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

## Open decisions for the leads

1. Effort scale: keep the COH alignment used here, or the blueprint's `low` for generation bumps?
2. Cross-vendor x86 at needs-review: acceptable, given it carries most of the x86 savings?
3. Should the t2 core-to-thread exception stay, or should t2 go to passthrough?
4. Tie tolerance (1%) and its interaction with the D-NOISE threshold. For example, c5a to c6a saves 0.6%.
5. Should Intel↔AMD switches sit under `ec2_generation_bump` or a new `ec2_vendor_switch` anchor? Should flex get the proposed `ec2_flex_variant` anchor?


---

# H1 — Pipeline 3 by hand: three commitment-covered m5.xlarge rows

Date: 2026-12-09. Design artifact, not engine code. Applies the Pipeline 3 redesign from Track C §2.8–2.9 and Track E C1/M12 (`commitment_follows` stamp, stranded-commitment cost, mandatory portfolio pass) to three synthetic rows.

> **Commitment rates in this file are ILLUSTRATIVE, not AWS prices.** I could not get an official per-instance Savings Plan or RI rate:
> - https://aws.amazon.com/savingsplans/compute-pricing/ — the static text has no rate values; the tables load separately. Stored copy 2026-12-08.
> - https://aws.amazon.com/ec2/pricing/reserved-instances/pricing/ — only the "up to 72% / 66%" headlines and the volume-discount tiers. Stored copy 2026-12-07.
> - A guessed awsstatic Savings Plans JSON path returned HTTP 404.
> - Web search found only third-party rate sites, which don't count as official.
>
> So every discounted figure below is computed **symbolically** first and then evaluated with placeholder discounts. The placeholders are the cur-web portfolio defaults quoted in the brief. They are config values, not AWS facts (Track E Q11). Before anyone pins a rate: pull `terms.savingsPlan[].rates[].discountedRate` from the Savings Plans offer file, and `Reserved` terms from the AmazonEC2 offer file (field names verified: https://docs.aws.amazon.com/awsaccountbilling/latest/aboutv2/reading-service-price-list-file-for-savings-plans.html).

## 0. Inputs

### 0.1 Verified On-Demand rates (us-east-1, Linux, shared tenancy, $/h)

Source: AWS's official pricing JSON behind the EC2 On-Demand page, publication 2026-12-08T22:57:38Z: https://b0.p.awsstatic.com/pricing/2.0/meteredUnitMaps/ec2/USD/current/ec2-ondemand-without-sec-sel/US%20East%20(N.%20Virginia)/Linux/index.json. These are Track B §3.2 values, all confirmed in the independent verification report.

| Symbol | Type | $/h | Role |
|---|---|---|---|
| `OD_m5` | m5.xlarge | 0.192 | source |
| `OD_m6i` | m6i.xlarge | 0.192 | same-vendor twin |
| `OD_m7i` | m7i.xlarge | 0.2016 | same-vendor twin |
| `OD_m6a` | m6a.xlarge | 0.1728 | AMD twin (vendor switch) |
| `OD_m7g` | m7g.xlarge | 0.1632 | Graviton twin. `arch_compatible=true` is **assumed for the arithmetic only** |

`H` = 730 hours per month. This is the AWS calculator convention (Track B), not the length of a real calendar month.

### 0.2 Verified commitment rules (official pages, fetched for the research 2026-12-09)

| Rule | Source |
|---|---|
| Compute SP applies across families, regions and OS, so it **follows** a twin | https://aws.amazon.com/savingsplans/faq/ |
| EC2 Instance SP covers **one family in one region** | same |
| A Standard RI can't be modified across family or generation | https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/ri-modifying.html |
| Application order is RI → EC2 Instance SP → Compute SP, highest savings % first. **The hourly commitment does not carry over.** | https://docs.aws.amazon.com/savingsplans/latest/userguide/sp-applying.html |
| Regional RIs are size-flexible within a family (Linux, shared tenancy) | https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/apply_ri.html |
| RI Marketplace is EC2 Standard only: ≥1 month left, 30 days active, 12% fee on upfront | https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/ri-market-general.html |
| In CUR, SP-covered usage `unblended_cost` = OD equivalent. `savings_plan_savings_plan_effective_cost` = actual charge. The negation is grouped per ARN/hour, not per resource. | https://docs.aws.amazon.com/cur/latest/userguide/cur-sp.html |

### 0.3 ILLUSTRATIVE commitment parameters (not AWS prices)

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

### 0.4 OD basis for reference (Pipelines 1/2; same for all three rows)

`ΔOD = (OD_m5 − OD_twin) × 730`. Positive means a saving.

| Twin | Arithmetic | ΔOD $/mo |
|---|---|---|
| m6i | (0.192 − 0.192) × 730 | **0.000** (already-optimal on same vendor) |
| m7i | (0.192 − 0.2016) × 730 | **−7.008** (costs more; never chosen) |
| m6a | (0.192 − 0.1728) × 730 | **+14.016** |
| m7g | (0.192 − 0.1632) × 730 | **+21.024** (gated unless arch asserted) |

Label: `basis=public_od | od_source=awsstatic ec2-ondemand 2026-12-08T22:57:38Z | priced_as_of=2026-12-09 | hours=730`.

## 1. The redesign, in one paragraph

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

## 2. Row (a): m5.xlarge covered by a Compute Savings Plan

`commitment_follows = follows` for all four twins (Compute SP is family-, region- and OS-agnostic).

### 2.1 Per-row rate level (Track C option B)

Twin SP rate = `OD_twin × (1 − d_C)`. Using one `d_C` for all twins is the ILLUSTRATIVE simplification.

| Twin | Twin SP rate $/h | × 730 | Row-level Δ vs 98.112 |
|---|---|---|---|
| m6i | 0.192 × 0.70 = 0.13440 | 98.1120 | **0.0000** |
| m7i | 0.2016 × 0.70 = 0.14112 | 103.0176 | **−4.9056** |
| m6a | 0.1728 × 0.70 = 0.12096 | 88.3008 | **+9.8112** |
| m7g | 0.1632 × 0.70 = 0.11424 | 83.3952 | **+14.7168** |

### 2.2 Portfolio pass (fixed hourly commitment `C_a = 0.1344`)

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

### 2.3 Re-commit at `end`

Valid only after 2027-06-01: twin Compute SP rate × 730 = the 2.1 column.
- m6a: $88.30/mo, saving **$9.81/mo** vs a re-commit on m5.
- m7g: $83.40/mo, saving **$14.72/mo** vs a re-commit on m5.

### 2.4 Labels

- m6a row: `basis=compute_sp | term=1yr | payment=no_upfront | region=any | arn=…c0de | arn_end=2027-06-01 | twin_status=follows | twin_rate_source=ILLUSTRATIVE(d_C=0.30) | portfolio_state=ISO|ABS | od_source=awsstatic 2026-12-08T22:57:38Z | priced_as_of=2026-12-09`
- m7g row: the same label, plus `arch_compatible=asserted(assumed-for-arithmetic)`.

**Finding (a):** the per-row number (+9.81 for m6a) is **neither** realised answer: 0 if ISO, 14.02 if ABS.
- With full absorption at a uniform discount, the realised discounted saving equals the **OD-basis** saving.
- With no absorption it is zero until expiry.
- The per-row SP-rate saving is only the right number at re-commit time.

---

## 3. Row (b): m5.xlarge covered by an EC2 Instance Savings Plan (m5, us-east-1)

`commitment_follows = strands` for **all four twins**. Every one is outside the m5 family, including m6i, the "free" twin on OD basis.

### 3.1 Per-row rate level

The twin can't use this plan, so its "discounted" rate **today** is its OD rate (`disc_twin_as_committed`). A twin EC2 Instance SP rate exists only as a re-commit: `OD_twin × (1 − d_I)`.

### 3.2 Portfolio pass (fixed `C_b = 0.1248 $/h` = $91.104/mo)

Stranded hourly commitment if nothing absorbs it: **0.1248 $/h**. Stranded commitment to `end` = 0.1248 × 4,368 = **$545.13**. That is the negative line M12 asks for.

| Twin | ISO: new cost = C_b·730 + OD_twin·730 | Δ vs 91.104 | ABS: other m5 OD absorbs the whole C_b (covers exactly one m5.xlarge-hour per hour, avoiding 0.192 × 730 = 140.16 of OD) | Δ |
|---|---|---|---|---|
| m6i | 91.104 + 140.160 = 231.264 | **−140.160** | 140.16 − 140.16 | **0.000** |
| m7i | 91.104 + 147.168 = 238.272 | **−147.168** | 140.16 − 147.168 | **−7.008** |
| m6a | 91.104 + 126.144 = 217.248 | **−126.144** | 140.16 − 126.144 | **+14.016** |
| m7g | 91.104 + 119.136 = 210.240 | **−119.136** | 140.16 − 119.136 | **+21.024** |

### 3.3 Re-commit at `end`

Valid only after 2027-06-01. An EC2 Instance SP on the twin family, `(C_b − OD_twin·0.65) × 730`:

| Twin | Arithmetic | Δ $/mo |
|---|---|---|
| m6i | (0.1248 − 0.1248) × 730 | 0.00 |
| m7i | (0.1248 − 0.13104) × 730 | −4.56 |
| m6a | (0.1248 − 0.11232) × 730 | **+9.11** |
| m7g | (0.1248 − 0.10608) × 730 | **+13.67** |

### 3.4 Labels and flags

- Label: `basis=ec2_instance_sp | family=m5 | region=us-east-1 | term=1yr | payment=no_upfront | arn_end=2027-06-01 | twin_status=stranded | stranded_usd_per_hr=0.1248 | stranded_usd_to_end=545.13 | twin_rate_source=OD(as_committed); ILLUSTRATIVE(d_I=0.35)(recommit) | portfolio_state=ISO|ABS`
- Flags (structured): `commitment_strands{arn, type=ec2_instance_sp, end=2027-06-01, usd_per_hr=0.1248}`.

**Finding (b):** moving off the family *now* costs **$119–147/mo more** in ISO, the opposite sign of the OD headline.
- In ABS the result collapses to ΔOD again.
- The honest recommendation is "**move at or after 2027-06-01**". Alternatively, move only if other m5 usage ≥ 1 m5.xlarge-equivalent will keep the plan full.

---

## 4. Row (c): m5.xlarge covered by a Standard RI (regional, 1-yr, No Upfront)

`commitment_follows = strands` for all twins, because a Standard RI can't change family or generation. Size flexibility within m5 (Linux, shared tenancy, regional) still lets **any m5 size** absorb it.

### 4.1 CUR shape today

- `DiscountedUsage` BoxUsage:m5.xlarge: 730 h, unblended **$0.00**, `reservation_effective_cost` = 86.8992.
- `RIFee` (`HeavyUsage:m5.xlarge`): unblended 86.8992. `reservation_unused_recurring_fee` = 0.

### 4.2 Portfolio pass (fixed `C_c = 0.11904 $/h` = $86.8992/mo)

After the move, `RIFee` is unchanged but `unused_recurring_fee` = 86.8992 (ISO). Stranded to `end` = 0.11904 × 4,368 = **$519.97**.

| Twin | ISO Δ = −OD_twin × 730 | ABS Δ (another m5.xlarge-equivalent absorbs the RI) |
|---|---|---|
| m6i | **−140.160** | **0.000** |
| m7i | **−147.168** | **−7.008** |
| m6a | **−126.144** | **+14.016** |
| m7g | **−119.136** | **+21.024** |

### 4.3 Re-commit at `end`

`(C_c − OD_twin·0.62) × 730`:

| Twin | Arithmetic | Δ $/mo |
|---|---|---|
| m6i | (0.11904 − 0.11904) × 730 | 0 |
| m7i | (0.11904 − 0.124992) × 730 | −4.35 |
| m6a | (0.11904 − 0.107136) × 730 | **+8.69** |
| m7g | (0.11904 − 0.101184) × 730 | **+13.03** |

### 4.4 Extra exits that (b) doesn't have

- **Resale** on the RI Marketplace (EC2 Standard only, subject to the verified conditions). Whether a **No Upfront** RI can be listed is UNVERIFIED. Any proceeds are a sale, not a saving, so they are reported separately.
- **Convertible** RIs would be `exchangeable` (same region, equal-or-higher value, term unchanged). Not this row.

### 4.5 Labels and flags

- Label: `basis=standard_ri | scope=regional | family=m5 | os=linux | tenancy=shared | term=1yr | payment=no_upfront | arn_end=2027-06-01 | twin_status=stranded | stranded_usd_to_end=519.97 | ri_resellable=UNVERIFIED(no_upfront) | twin_rate_source=OD(as_committed); ILLUSTRATIVE(d_R=0.38)(recommit) | portfolio_state=ISO|ABS`

**Cascade (c+a):** RIs apply first.
- If the absorbing m5 was previously covered by a Compute SP, the freed RI now covers it. That frees Compute SP dollars, which then look for their own absorber.
- The pass must therefore run all ARNs together in AWS order, not one ARN at a time.

---

## 5. Summary ($/mo; positive = saving)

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

## 6. Where it breaks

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

# H2 — Synthetic "same month, two shapes" fixture

Date: 2026-12-09. Design artifact, not engine code. Everything here is **synthetic**:
- account IDs `111122223333` (payer and member) and `444455556666` (member);
- invented resource IDs (`i-0f1e2d3c4b5a6000N`, `vol-0a1b2c3d4e5f6000N`, …);
- invented SP ARN, Marketplace product code and descriptions.

No customer data was used or consulted. This is the fixture Track E §6 asks for, plus the Pipeline-3 context from H1 and the coverage buckets from H3.

## 1. Files

| File | What |
|---|---|
| `fixture/fixture_flat.csv` | 34 rows. Columns exactly `Service,Region,Custom Usage Type,Description,Usage Quantity,Cost ($)` |
| `fixture/fixture_cur2.csv` | 38 rows. CUR 2.0 snake_case, monthly granularity, with resource IDs (INCLUDE_RESOURCES on) |
| `fixture/fixture_expected.csv` | 72 rows: one per flat row (`shape=flat`) and one per CUR row (`shape=cur`) |
| `H2-fixture-design.md` | this document |

The generator and verifier were throwaway scripts kept in `/tmp/fixture_build/`, outside the fixture directory, and run with `python3 -I`. They are not deliverables.

## 2. Conventions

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

## 3. Rates used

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

## 4. Row catalogue (flat row ← CUR rows)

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

## 5. Decision policy encoded in `fixture_expected.csv`

### 5.1 Statuses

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

### 5.2 Twin policy (fixture assumptions)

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

### 5.3 Caveat codes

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

### 5.4 Columns of `fixture_expected.csv`

`shape, row_ref, maps_to_flat, service, usage_type, cost_usd, coverage_bucket, status, status_reason, chosen_twin, savings_kind (range|point|none), expected_od_savings_low, expected_od_savings_high, gated_twin, gated_potential_usd, confidence, effort, caveat_codes, data_richness (L1_flat | L3_cur_resources)`

On CUR rows low = high (a point). On flat F09, low < high.

## 6. Verification result (run 2026-12-09, `python3 -I /tmp/fixture_build/verify.py`)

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

## 7. Known limitations of the fixture

- The flat file's real provenance and cost basis are unknown (Track A F23/F24). The fixture *defines* flat = unblended aggregation by (service, region, usage type, description). A real export could hide the negation or merge differently.
- All usage is monthly and steady (730 h), so partial-hour commitment effects (H1 §6.5) can't appear.
- There are no RI rows; H1 row (c) covers RIs on paper. A second fixture variant should add `DiscountedUsage` + `RIFee`.
- There is no `net_*` column and no discount map. The Discount line is the "manual discount compatibility" form (Track A F14). Per H3 §3, a net-column variant must not also carry Discount lines.
- RDS, ElastiCache, NAT, data-transfer, S3, CloudWatch and Lambda-request rows use ILLUSTRATIVE rates. They are all passthrough or gated, so no headline savings depend on them except the RDS ES row, whose rate is verified as a composite.


---

# fixture/fixture_flat.csv

```csv
Service,Region,Custom Usage Type,Description,Usage Quantity,Cost ($)
Amazon Elastic Compute Cloud,US East (N. Virginia),BoxUsage:m5.xlarge,$0.192 per On Demand Linux m5.xlarge Instance Hour,1460,280.32
Amazon Elastic Compute Cloud,US East (N. Virginia),BoxUsage:m5.xlarge,SavingsPlanNegation used by AccountId : 111122223333 and UsageSku : SYNTHSKU0001,-730,-140.16
Savings Plans for AWS Compute usage,Global,ComputeSP:1yrNoUpfront,1 year No Upfront Compute Savings Plan (synthetic description),730,98.11
Amazon Elastic Compute Cloud,US East (N. Virginia),BoxUsage:m6g.xlarge,$0.154 per On Demand Linux m6g.xlarge Instance Hour,730,112.42
Amazon Elastic Compute Cloud,US East (N. Virginia),BoxUsage:t3.medium,$0.0416 per On Demand Linux t3.medium Instance Hour,730,30.37
Amazon Elastic Compute Cloud,US East (N. Virginia),CPUCredits:t3,$0.05 per vCPU-Hour of T3 CPU Credits (synthetic description),120,6.00
Amazon Elastic Compute Cloud,US East (N. Virginia),BoxUsage:m5d.xlarge,$0.226 per On Demand Linux m5d.xlarge Instance Hour,730,164.98
Amazon Elastic Compute Cloud,US East (N. Virginia),BoxUsage:m5.xlarge,$0.376 per On Demand Windows m5.xlarge Instance Hour,730,274.48
Amazon Elastic Compute Cloud,US East (N. Virginia),EBS:VolumeUsage.gp2,$0.10 per GB-month of General Purpose SSD (gp2) provisioned storage - US East (Northern Virginia),2450,245.00
Amazon Elastic Compute Cloud,US East (N. Virginia),EBS:VolumeUsage.gp3,$0.08 per GB-month of General Purpose (gp3) provisioned storage - US East (Northern Virginia),500,40.00
Amazon Elastic Compute Cloud,US East (N. Virginia),EBS:SnapshotUsage,$0.05 per GB-Month of snapshot data stored - US East (Northern Virginia),500,25.00
Amazon Elastic Compute Cloud,US East (N. Virginia),EBS:VolumeUsage.gp3a,Synthetic adaptive-volume storage line (usage-type string invented; real code UNVERIFIED),400,32.00
Amazon Relational Database Service,US East (N. Virginia),InstanceUsage:db.m5.large,$0.178 per RDS db.m5.large Single-AZ instance hour (or partial hour) running PostgreSQL (synthetic; rate ILLUSTRATIVE),730,129.94
Amazon Relational Database Service,US East (N. Virginia),ExtendedSupport:Yr1-Yr2:PostgreSQL12,$0.100 per vCPU-hour RDS Extended Support PostgreSQL 12 Year 1-2 (synthetic description),1460,146.00
Amazon Relational Database Service,US East (N. Virginia),RDS:GP2-Storage,$0.115 per GB-month of provisioned GP2 storage running PostgreSQL (synthetic; rate ILLUSTRATIVE),200,23.00
Amazon ElastiCache,US East (N. Virginia),NodeUsage:cache.r7g.large,$0.1752 per Redis OSS cache.r7g.large node-hour (synthetic description),730,127.90
Amazon Elastic Compute Cloud,US East (N. Virginia),NatGateway-Hours,$0.045 per NAT Gateway Hour,730,32.85
Amazon Elastic Compute Cloud,US East (N. Virginia),NatGateway-Bytes,$0.045 per GB Data Processed by NAT Gateways,500,22.50
AWS Data Transfer,US East (N. Virginia),DataTransfer-Out-Bytes,$0.090 per GB - first 10 TB / month data transfer out beyond the global free tier (synthetic),1000,90.00
AWS Data Transfer,US East (N. Virginia),DataTransfer-Regional-Bytes,$0.010 per GB - regional data transfer - in/out/between EC2 AZs or using elastic IPs or ELB (synthetic),2000,20.00
Amazon Virtual Private Cloud,US East (N. Virginia),PublicIPv4:InUseAddress,$0.005 per In-use public IPv4 address per hour,1460,7.30
Amazon Virtual Private Cloud,US East (N. Virginia),PublicIPv4:IdleAddress,$0.005 per Idle public IPv4 address per hour,730,3.65
Amazon Simple Storage Service,US East (N. Virginia),TimedStorage-ByteHrs,$0.023 per GB - first 50 TB / month of storage used (synthetic; rate ILLUSTRATIVE),1000,23.00
Amazon Simple Storage Service,US East (N. Virginia),Requests-Tier1,"$0.005 per 1,000 PUT, COPY, POST, or LIST requests (synthetic; rate ILLUSTRATIVE)",1000000,5.00
AmazonCloudWatch,US East (N. Virginia),DataProcessing-Bytes,$0.50 per GB custom log data ingested (synthetic),20,10.00
AmazonCloudWatch,US East (N. Virginia),CW:MetricMonitorUsage,"$0.30 per metric-month - first 10,000 metrics (synthetic; rate ILLUSTRATIVE)",10,3.00
AWS Lambda,US East (N. Virginia),Lambda-GB-Second,AWS Lambda - Total Compute - US East (Northern Virginia) (synthetic),1200000,20.00
AWS Lambda,US East (N. Virginia),Request,AWS Lambda - Total Requests (synthetic; rate ILLUSTRATIVE),2000000,0.40
AWS Support (Business),Global,Dollar,AWS Support (Business) monthly charge (synthetic amount),1,100.00
Example SaaS Listing (synthetic Marketplace product),Global,SoftwareUsage:Subscription,Example SaaS Listing monthly subscription (synthetic),1,29.00
Amazon Elastic Compute Cloud,Global,,Tax for product code AmazonEC2 (synthetic),0,45.00
Amazon Relational Database Service,Global,,Tax for product code AmazonRDS (synthetic),0,10.00
Amazon Elastic Compute Cloud,Global,,AWS Promotional Credit (synthetic),0,-50.00
Amazon Elastic Compute Cloud,Global,,Synthetic negotiated program discount (illustrates an EDP/private-rate style Discount line),0,-20.00

```

---

# fixture/fixture_cur2.csv

```csv
identity_line_item_id,bill_billing_period_start_date,bill_payer_account_id,bill_billing_entity,line_item_usage_account_id,line_item_line_item_type,line_item_usage_start_date,line_item_usage_end_date,line_item_product_code,line_item_usage_type,line_item_operation,line_item_resource_id,line_item_usage_amount,line_item_unblended_rate,line_item_unblended_cost,line_item_line_item_description,line_item_currency_code,pricing_public_on_demand_cost,pricing_public_on_demand_rate,pricing_term,pricing_unit,product_instance_type,product_instance_family,product_region_code,product,savings_plan_savings_plan_a_r_n,savings_plan_savings_plan_rate,savings_plan_savings_plan_effective_cost,savings_plan_offering_type,savings_plan_purchase_term,savings_plan_payment_option,savings_plan_total_commitment_to_date,savings_plan_used_commitment,savings_plan_end_time,reservation_reservation_a_r_n,reservation_effective_cost
C01,2026-11-01T00:00:00Z,111122223333,AWS,111122223333,Usage,2026-11-01T00:00:00Z,2026-12-01T00:00:00Z,AmazonEC2,BoxUsage:m5.xlarge,RunInstances,i-0f1e2d3c4b5a60001,730,0.192,140.16,$0.192 per On Demand Linux m5.xlarge Instance Hour,USD,140.16,0.192,OnDemand,Hrs,m5.xlarge,m5,us-east-1,"{""operating_system"":""Linux"",""tenancy"":""Shared"",""vcpu"":""4"",""memory"":""16 GiB""}",,,,,,,,,,,
C02,2026-11-01T00:00:00Z,111122223333,AWS,111122223333,SavingsPlanCoveredUsage,2026-11-01T00:00:00Z,2026-12-01T00:00:00Z,AmazonEC2,BoxUsage:m5.xlarge,RunInstances,i-0f1e2d3c4b5a60002,730,0.192,140.16,$0.192 per On Demand Linux m5.xlarge Instance Hour,USD,140.16,0.192,OnDemand,Hrs,m5.xlarge,m5,us-east-1,"{""operating_system"":""Linux"",""tenancy"":""Shared"",""vcpu"":""4"",""memory"":""16 GiB""}",arn:aws:savingsplans::111122223333:savingsplan/00000000-0000-0000-0000-00000000c0de,0.1344,98.11,ComputeSavingsPlans,1yr,No Upfront,,,2027-06-01T00:00:00Z,,
C03,2026-11-01T00:00:00Z,111122223333,AWS,111122223333,SavingsPlanNegation,2026-11-01T00:00:00Z,2026-12-01T00:00:00Z,AmazonEC2,BoxUsage:m5.xlarge,RunInstances,,-730,,-140.16,SavingsPlanNegation used by AccountId : 111122223333 and UsageSku : SYNTHSKU0001,USD,,,,Hrs,m5.xlarge,m5,us-east-1,{},arn:aws:savingsplans::111122223333:savingsplan/00000000-0000-0000-0000-00000000c0de,,,ComputeSavingsPlans,,,,,,,
C04,2026-11-01T00:00:00Z,111122223333,AWS,111122223333,SavingsPlanRecurringFee,2026-11-01T00:00:00Z,2026-12-01T00:00:00Z,ComputeSavingsPlans,ComputeSP:1yrNoUpfront,,,730,0.1344,98.11,1 year No Upfront Compute Savings Plan (synthetic description),USD,,,,Hrs,,,,{},arn:aws:savingsplans::111122223333:savingsplan/00000000-0000-0000-0000-00000000c0de,,,ComputeSavingsPlans,1yr,No Upfront,98.11,98.11,2027-06-01T00:00:00Z,,
C05,2026-11-01T00:00:00Z,111122223333,AWS,111122223333,Usage,2026-11-01T00:00:00Z,2026-12-01T00:00:00Z,AmazonEC2,BoxUsage:m6g.xlarge,RunInstances,i-0f1e2d3c4b5a60003,730,0.154,112.42,$0.154 per On Demand Linux m6g.xlarge Instance Hour,USD,112.42,0.154,OnDemand,Hrs,m6g.xlarge,m6g,us-east-1,"{""operating_system"":""Linux"",""tenancy"":""Shared""}",,,,,,,,,,,
C06,2026-11-01T00:00:00Z,111122223333,AWS,111122223333,Usage,2026-11-01T00:00:00Z,2026-12-01T00:00:00Z,AmazonEC2,BoxUsage:t3.medium,RunInstances,i-0f1e2d3c4b5a60004,730,0.0416,30.37,$0.0416 per On Demand Linux t3.medium Instance Hour,USD,30.37,0.0416,OnDemand,Hrs,t3.medium,t3,us-east-1,"{""operating_system"":""Linux"",""tenancy"":""Shared""}",,,,,,,,,,,
C07,2026-11-01T00:00:00Z,111122223333,AWS,111122223333,Usage,2026-11-01T00:00:00Z,2026-12-01T00:00:00Z,AmazonEC2,CPUCredits:t3,RunInstances,i-0f1e2d3c4b5a60004,120,0.05,6.00,$0.05 per vCPU-Hour of T3 CPU Credits (synthetic description),USD,6.00,0.05,OnDemand,vCPU-Hours,t3.medium,t3,us-east-1,{},,,,,,,,,,,
C08,2026-11-01T00:00:00Z,111122223333,AWS,111122223333,Usage,2026-11-01T00:00:00Z,2026-12-01T00:00:00Z,AmazonEC2,BoxUsage:m5d.xlarge,RunInstances,i-0f1e2d3c4b5a60005,730,0.226,164.98,$0.226 per On Demand Linux m5d.xlarge Instance Hour,USD,164.98,0.226,OnDemand,Hrs,m5d.xlarge,m5d,us-east-1,"{""operating_system"":""Linux"",""tenancy"":""Shared"",""storage"":""1 x 150 NVMe SSD""}",,,,,,,,,,,
C09,2026-11-01T00:00:00Z,111122223333,AWS,444455556666,Usage,2026-11-01T00:00:00Z,2026-12-01T00:00:00Z,AmazonEC2,BoxUsage:m5.xlarge,RunInstances:0002,i-0f1e2d3c4b5a60006,730,0.376,274.48,$0.376 per On Demand Windows m5.xlarge Instance Hour,USD,274.48,0.376,OnDemand,Hrs,m5.xlarge,m5,us-east-1,"{""operating_system"":""Windows"",""tenancy"":""Shared"",""license_model"":""License included""}",,,,,,,,,,,
C10,2026-11-01T00:00:00Z,111122223333,AWS,111122223333,Usage,2026-11-01T00:00:00Z,2026-12-01T00:00:00Z,AmazonEC2,EBS:VolumeUsage.gp2,CreateVolume-Gp2,vol-0a1b2c3d4e5f60001,100,0.1,10.00,$0.10 per GB-month of General Purpose SSD (gp2) provisioned storage - US East (Northern Virginia),USD,10.00,0.1,OnDemand,GB-Mo,,,us-east-1,"{""volume_api_name"":""gp2""}",,,,,,,,,,,
C11,2026-11-01T00:00:00Z,111122223333,AWS,111122223333,Usage,2026-11-01T00:00:00Z,2026-12-01T00:00:00Z,AmazonEC2,EBS:VolumeUsage.gp2,CreateVolume-Gp2,vol-0a1b2c3d4e5f60002,350,0.1,35.00,$0.10 per GB-month of General Purpose SSD (gp2) provisioned storage - US East (Northern Virginia),USD,35.00,0.1,OnDemand,GB-Mo,,,us-east-1,"{""volume_api_name"":""gp2""}",,,,,,,,,,,
C12,2026-11-01T00:00:00Z,111122223333,AWS,444455556666,Usage,2026-11-01T00:00:00Z,2026-12-01T00:00:00Z,AmazonEC2,EBS:VolumeUsage.gp2,CreateVolume-Gp2,vol-0a1b2c3d4e5f60003,2000,0.1,200.00,$0.10 per GB-month of General Purpose SSD (gp2) provisioned storage - US East (Northern Virginia),USD,200.00,0.1,OnDemand,GB-Mo,,,us-east-1,"{""volume_api_name"":""gp2""}",,,,,,,,,,,
C13,2026-11-01T00:00:00Z,111122223333,AWS,111122223333,Usage,2026-11-01T00:00:00Z,2026-12-01T00:00:00Z,AmazonEC2,EBS:VolumeUsage.gp3,CreateVolume-Gp3,vol-0a1b2c3d4e5f60004,500,0.08,40.00,$0.08 per GB-month of General Purpose (gp3) provisioned storage - US East (Northern Virginia),USD,40.00,0.08,OnDemand,GB-Mo,,,us-east-1,"{""volume_api_name"":""gp3""}",,,,,,,,,,,
C14,2026-11-01T00:00:00Z,111122223333,AWS,111122223333,Usage,2026-11-01T00:00:00Z,2026-12-01T00:00:00Z,AmazonEC2,EBS:SnapshotUsage,CreateSnapshot,snap-0a1b2c3d4e5f60001,300,0.05,15.00,$0.05 per GB-Month of snapshot data stored - US East (Northern Virginia),USD,15.00,0.05,OnDemand,GB-Mo,,,us-east-1,{},,,,,,,,,,,
C15,2026-11-01T00:00:00Z,111122223333,AWS,444455556666,Usage,2026-11-01T00:00:00Z,2026-12-01T00:00:00Z,AmazonEC2,EBS:SnapshotUsage,CreateSnapshot,snap-0a1b2c3d4e5f60002,200,0.05,10.00,$0.05 per GB-Month of snapshot data stored - US East (Northern Virginia),USD,10.00,0.05,OnDemand,GB-Mo,,,us-east-1,{},,,,,,,,,,,
C16,2026-11-01T00:00:00Z,111122223333,AWS,111122223333,Usage,2026-11-01T00:00:00Z,2026-12-01T00:00:00Z,AmazonEC2,EBS:VolumeUsage.gp3a,CreateVolume-Gp3a,vol-0a1b2c3d4e5f60005,400,0.08,32.00,Synthetic adaptive-volume storage line (usage-type string invented; real code UNVERIFIED),USD,32.00,0.08,OnDemand,GB-Mo,,,us-east-1,{},,,,,,,,,,,
C17,2026-11-01T00:00:00Z,111122223333,AWS,111122223333,Usage,2026-11-01T00:00:00Z,2026-12-01T00:00:00Z,AmazonRDS,InstanceUsage:db.m5.large,CreateDBInstance:0014,arn:aws:rds:us-east-1:111122223333:db:synthetic-pg-1,730,0.178,129.94,$0.178 per RDS db.m5.large Single-AZ instance hour (or partial hour) running PostgreSQL (synthetic; rate ILLUSTRATIVE),USD,129.94,0.178,OnDemand,Hrs,db.m5.large,db.m5,us-east-1,"{""database_engine"":""PostgreSQL"",""deployment_option"":""Single-AZ""}",,,,,,,,,,,
C18,2026-11-01T00:00:00Z,111122223333,AWS,111122223333,Usage,2026-11-01T00:00:00Z,2026-12-01T00:00:00Z,AmazonRDS,ExtendedSupport:Yr1-Yr2:PostgreSQL12,CreateDBInstance:0014,arn:aws:rds:us-east-1:111122223333:db:synthetic-pg-1,1460,0.1,146.00,$0.100 per vCPU-hour RDS Extended Support PostgreSQL 12 Year 1-2 (synthetic description),USD,146.00,0.1,OnDemand,vCPU-Hours,db.m5.large,,us-east-1,{},,,,,,,,,,,
C19,2026-11-01T00:00:00Z,111122223333,AWS,111122223333,Usage,2026-11-01T00:00:00Z,2026-12-01T00:00:00Z,AmazonRDS,RDS:GP2-Storage,CreateDBInstance:0014,arn:aws:rds:us-east-1:111122223333:db:synthetic-pg-1,200,0.115,23.00,$0.115 per GB-month of provisioned GP2 storage running PostgreSQL (synthetic; rate ILLUSTRATIVE),USD,23.00,0.115,OnDemand,GB-Mo,,,us-east-1,{},,,,,,,,,,,
C20,2026-11-01T00:00:00Z,111122223333,AWS,111122223333,Usage,2026-11-01T00:00:00Z,2026-12-01T00:00:00Z,AmazonElastiCache,NodeUsage:cache.r7g.large,CreateCacheCluster:0002,arn:aws:elasticache:us-east-1:111122223333:cluster:synthetic-redis-001,730,0.1752,127.90,$0.1752 per Redis OSS cache.r7g.large node-hour (synthetic description),USD,127.90,0.1752,OnDemand,NodeHour,cache.r7g.large,,us-east-1,"{""cache_engine"":""Redis""}",,,,,,,,,,,
C21,2026-11-01T00:00:00Z,111122223333,AWS,111122223333,Usage,2026-11-01T00:00:00Z,2026-12-01T00:00:00Z,AmazonEC2,NatGateway-Hours,NatGateway,arn:aws:ec2:us-east-1:111122223333:natgateway/nat-0a1b2c3d4e5f60001,730,0.045,32.85,$0.045 per NAT Gateway Hour,USD,32.85,0.045,OnDemand,Hrs,,,us-east-1,{},,,,,,,,,,,
C22,2026-11-01T00:00:00Z,111122223333,AWS,111122223333,Usage,2026-11-01T00:00:00Z,2026-12-01T00:00:00Z,AmazonEC2,NatGateway-Bytes,NatGateway,arn:aws:ec2:us-east-1:111122223333:natgateway/nat-0a1b2c3d4e5f60001,500,0.045,22.50,$0.045 per GB Data Processed by NAT Gateways,USD,22.50,0.045,OnDemand,GB,,,us-east-1,{},,,,,,,,,,,
C23,2026-11-01T00:00:00Z,111122223333,AWS,111122223333,Usage,2026-11-01T00:00:00Z,2026-12-01T00:00:00Z,AWSDataTransfer,DataTransfer-Out-Bytes,RunInstances,,1000,0.09,90.00,$0.090 per GB - first 10 TB / month data transfer out beyond the global free tier (synthetic),USD,90.00,0.09,OnDemand,GB,,,us-east-1,{},,,,,,,,,,,
C24,2026-11-01T00:00:00Z,111122223333,AWS,444455556666,Usage,2026-11-01T00:00:00Z,2026-12-01T00:00:00Z,AWSDataTransfer,DataTransfer-Regional-Bytes,InterZone-In,,2000,0.01,20.00,$0.010 per GB - regional data transfer - in/out/between EC2 AZs or using elastic IPs or ELB (synthetic),USD,20.00,0.01,OnDemand,GB,,,us-east-1,{},,,,,,,,,,,
C25,2026-11-01T00:00:00Z,111122223333,AWS,111122223333,Usage,2026-11-01T00:00:00Z,2026-12-01T00:00:00Z,AmazonVPC,PublicIPv4:InUseAddress,AssociateAddressVPC,arn:aws:ec2:us-east-1:111122223333:ipv4pool-ec2/synthetic-1,1460,0.005,7.30,$0.005 per In-use public IPv4 address per hour,USD,7.30,0.005,OnDemand,Hrs,,,us-east-1,{},,,,,,,,,,,
C26,2026-11-01T00:00:00Z,111122223333,AWS,111122223333,Usage,2026-11-01T00:00:00Z,2026-12-01T00:00:00Z,AmazonVPC,PublicIPv4:IdleAddress,AllocateAddressVPC,arn:aws:ec2:us-east-1:111122223333:ipv4pool-ec2/synthetic-2,730,0.005,3.65,$0.005 per Idle public IPv4 address per hour,USD,3.65,0.005,OnDemand,Hrs,,,us-east-1,{},,,,,,,,,,,
C27,2026-11-01T00:00:00Z,111122223333,AWS,111122223333,Usage,2026-11-01T00:00:00Z,2026-12-01T00:00:00Z,AmazonS3,TimedStorage-ByteHrs,StandardStorage,synthetic-demo-bucket-logs,1000,0.023,23.00,$0.023 per GB - first 50 TB / month of storage used (synthetic; rate ILLUSTRATIVE),USD,23.00,0.023,OnDemand,GB-Mo,,,us-east-1,{},,,,,,,,,,,
C28,2026-11-01T00:00:00Z,111122223333,AWS,111122223333,Usage,2026-11-01T00:00:00Z,2026-12-01T00:00:00Z,AmazonS3,Requests-Tier1,PutObject,synthetic-demo-bucket-logs,1000000,5e-06,5.00,"$0.005 per 1,000 PUT, COPY, POST, or LIST requests (synthetic; rate ILLUSTRATIVE)",USD,5.00,5e-06,OnDemand,Requests,,,us-east-1,{},,,,,,,,,,,
C29,2026-11-01T00:00:00Z,111122223333,AWS,111122223333,Usage,2026-11-01T00:00:00Z,2026-12-01T00:00:00Z,AmazonCloudWatch,DataProcessing-Bytes,PutLogEvents,arn:aws:logs:us-east-1:111122223333:log-group:/synthetic/app,20,0.5,10.00,$0.50 per GB custom log data ingested (synthetic),USD,10.00,0.5,OnDemand,GB,,,us-east-1,{},,,,,,,,,,,
C30,2026-11-01T00:00:00Z,111122223333,AWS,111122223333,Usage,2026-11-01T00:00:00Z,2026-12-01T00:00:00Z,AmazonCloudWatch,CW:MetricMonitorUsage,MetricStorage,,10,0.3,3.00,"$0.30 per metric-month - first 10,000 metrics (synthetic; rate ILLUSTRATIVE)",USD,3.00,0.3,OnDemand,Metrics,,,us-east-1,{},,,,,,,,,,,
C31,2026-11-01T00:00:00Z,111122223333,AWS,111122223333,Usage,2026-11-01T00:00:00Z,2026-12-01T00:00:00Z,AWSLambda,Lambda-GB-Second,Invoke,arn:aws:lambda:us-east-1:111122223333:function:synthetic-fn,1200000,1.66667e-05,20.00,AWS Lambda - Total Compute - US East (Northern Virginia) (synthetic),USD,20.00,1.66667e-05,OnDemand,Lambda-GB-Second,,,us-east-1,{},,,,,,,,,,,
C32,2026-11-01T00:00:00Z,111122223333,AWS,111122223333,Usage,2026-11-01T00:00:00Z,2026-12-01T00:00:00Z,AWSLambda,Request,Invoke,arn:aws:lambda:us-east-1:111122223333:function:synthetic-fn,2000000,2e-07,0.40,AWS Lambda - Total Requests (synthetic; rate ILLUSTRATIVE),USD,0.40,2e-07,OnDemand,Requests,,,us-east-1,{},,,,,,,,,,,
C33,2026-11-01T00:00:00Z,111122223333,AWS,111122223333,Fee,2026-11-01T00:00:00Z,2026-12-01T00:00:00Z,AWSSupportBusiness,Dollar,,,1,,100.00,AWS Support (Business) monthly charge (synthetic amount),USD,,,,,,,,{},,,,,,,,,,,
C34,2026-11-01T00:00:00Z,111122223333,AWS Marketplace,111122223333,Usage,2026-11-01T00:00:00Z,2026-12-01T00:00:00Z,prod-synthexample01,SoftwareUsage:Subscription,,,1,,29.00,Example SaaS Listing monthly subscription (synthetic),USD,,,,Units,,,,{},,,,,,,,,,,
C35,2026-11-01T00:00:00Z,111122223333,AWS,111122223333,Tax,2026-11-01T00:00:00Z,2026-12-01T00:00:00Z,AmazonEC2,,,,0,,45.00,Tax for product code AmazonEC2 (synthetic),USD,,,,,,,,{},,,,,,,,,,,
C36,2026-11-01T00:00:00Z,111122223333,AWS,111122223333,Tax,2026-11-01T00:00:00Z,2026-12-01T00:00:00Z,AmazonRDS,,,,0,,10.00,Tax for product code AmazonRDS (synthetic),USD,,,,,,,,{},,,,,,,,,,,
C37,2026-11-01T00:00:00Z,111122223333,AWS,111122223333,Credit,2026-11-01T00:00:00Z,2026-12-01T00:00:00Z,AmazonEC2,,,,0,,-50.00,AWS Promotional Credit (synthetic),USD,,,,,,,,{},,,,,,,,,,,
C38,2026-11-01T00:00:00Z,111122223333,AWS,111122223333,Discount,2026-11-01T00:00:00Z,2026-12-01T00:00:00Z,AmazonEC2,,,,0,,-20.00,Synthetic negotiated program discount (illustrates an EDP/private-rate style Discount line),USD,,,,,,,,{},,,,,,,,,,,

```

---

# fixture/fixture_expected.csv

```csv
shape,row_ref,maps_to_flat,service,usage_type,cost_usd,coverage_bucket,status,status_reason,chosen_twin,savings_kind,expected_od_savings_low,expected_od_savings_high,gated_twin,gated_potential_usd,confidence,effort,caveat_codes,data_richness
flat,F01,F01,Amazon Elastic Compute Cloud,BoxUsage:m5.xlarge,280.32,twinnable,optimized,,m6a.xlarge,point,28.032,28.032,m6g.xlarge,55.48,safe,medium,VENDOR_SWITCH_AMD;NITRO_V2_TO_V4_DRIVERS;OS_FROM_DESCRIPTION;FLAT_COVERAGE_INVISIBLE,L1_flat
flat,F02,F02,Amazon Elastic Compute Cloud,BoxUsage:m5.xlarge,-140.16,commitment_ledger,passthrough,commitment_ledger,,none,,,,,,,NEGATION_NOT_ATTRIBUTABLE,L1_flat
flat,F03,F03,Savings Plans for AWS Compute usage,ComputeSP:1yrNoUpfront,98.11,commitment_ledger,passthrough,commitment_ledger,,none,,,,,,,RATE_ILLUSTRATIVE_COMMITMENT,L1_flat
flat,F04,F04,Amazon Elastic Compute Cloud,BoxUsage:m6g.xlarge,112.42,twinnable,already-optimal,,,point,0.0,0.0,,,safe,,,L1_flat
flat,F05,F05,Amazon Elastic Compute Cloud,BoxUsage:t3.medium,30.37,twinnable,optimized,,t3a.medium,point,2.92,2.92,t4g.medium,5.84,needs-review,medium,VENDOR_SWITCH_AMD;BURSTABLE_CREDITS_CARRIED;CREDITS_NOT_JOINABLE_FLAT;OS_FROM_DESCRIPTION,L1_flat
flat,F06,F06,Amazon Elastic Compute Cloud,CPUCredits:t3,6.00,twinnable,passthrough,burstable_credit_addback,,point,0.0,0.0,,,,,BURSTABLE_CREDITS_CARRIED;T3A_CREDIT_RATE_UNVERIFIED;USAGE_TYPE_UNVERIFIED,L1_flat
flat,F07,F07,Amazon Elastic Compute Cloud,BoxUsage:m5d.xlarge,164.98,twinnable,already-optimal,bundle,,point,0.0,0.0,m7gd.xlarge,9.052,safe,,LOCAL_NVME_BUNDLE;ARCH_UNKNOWN_GRAVITON_GATED,L1_flat
flat,F08,F08,Amazon Elastic Compute Cloud,BoxUsage:m5.xlarge,274.48,twinnable,optimized,,m6a.xlarge,point,14.016,14.016,,,needs-review,medium,VENDOR_SWITCH_AMD;NITRO_V2_TO_V4_DRIVERS;WINDOWS_NO_GRAVITON;OS_FROM_DESCRIPTION,L1_flat
flat,F09,F09,Amazon Elastic Compute Cloud,EBS:VolumeUsage.gp2,245.00,twinnable,optimized,,gp3 (matched to gp2 sustained IOPS/throughput),range,12.005,49.0,,,safe,low,FLAT_SIZE_UNKNOWN_RANGE,L1_flat
flat,F10,F10,Amazon Elastic Compute Cloud,EBS:VolumeUsage.gp3,40.00,twinnable,already-optimal,,,point,0.0,0.0,,,safe,,GP3A_ADVISORY,L1_flat
flat,F11,F11,Amazon Elastic Compute Cloud,EBS:SnapshotUsage,25.00,no_twin_yet,passthrough,no_rule_yet,,none,,,,,,,SNAPSHOT_ARCHIVE_ADVISORY,L1_flat
flat,F12,F12,Amazon Elastic Compute Cloud,EBS:VolumeUsage.gp3a,32.00,unclassified,passthrough,unrecognized_usage_type,,none,,,,,,,UNKNOWN_USAGE_TYPE;RATE_ILLUSTRATIVE,L1_flat
flat,F13,F13,Amazon Relational Database Service,InstanceUsage:db.m5.large,129.94,twinnable,passthrough,dimension_disabled,,none,,,,,,,ANCHOR_DISABLED;ENGINE_VERSION_GATE;RATE_ILLUSTRATIVE,L1_flat
flat,F14,F14,Amazon Relational Database Service,ExtendedSupport:Yr1-Yr2:PostgreSQL12,146.00,twinnable,optimized,,PostgreSQL major-version upgrade (target >=15),point,146.0,146.0,,,needs-review,medium,ES_MAJOR_UPGRADE_REQUIRED;USAGE_TYPE_UNVERIFIED;ES_RATE_REGION_NOTE,L1_flat
flat,F15,F15,Amazon Relational Database Service,RDS:GP2-Storage,23.00,twinnable,gated,twin_rate_unverified,,none,,,RDS gp3,,,,RATE_UNVERIFIED;RATE_ILLUSTRATIVE;USAGE_TYPE_UNVERIFIED,L1_flat
flat,F16,F16,Amazon ElastiCache,NodeUsage:cache.r7g.large,127.90,twinnable,gated,engine_change_needs_assertion,,none,,,Valkey cache.r7g.large,25.5792,,,ENGINE_CHANGE_VALKEY;ANCHOR_DISABLED;USAGE_TYPE_UNVERIFIED,L1_flat
flat,F17,F17,Amazon Elastic Compute Cloud,NatGateway-Hours,32.85,network_transfer,passthrough,architecture_dependent,,none,,,,,,,NAT_ENDPOINT_ADVISORY;RATE_ILLUSTRATIVE,L1_flat
flat,F18,F18,Amazon Elastic Compute Cloud,NatGateway-Bytes,22.50,network_transfer,passthrough,architecture_dependent,,none,,,,,,,NAT_ENDPOINT_ADVISORY;RATE_ILLUSTRATIVE,L1_flat
flat,F19,F19,AWS Data Transfer,DataTransfer-Out-Bytes,90.00,network_transfer,passthrough,architecture_dependent,,none,,,,,,,RATE_ILLUSTRATIVE,L1_flat
flat,F20,F20,AWS Data Transfer,DataTransfer-Regional-Bytes,20.00,network_transfer,passthrough,architecture_dependent,,none,,,,,,,RATE_ILLUSTRATIVE,L1_flat
flat,F21,F21,Amazon Virtual Private Cloud,PublicIPv4:InUseAddress,7.30,network_transfer,passthrough,architecture_dependent,,none,,,,,,,USAGE_TYPE_UNVERIFIED,L1_flat
flat,F22,F22,Amazon Virtual Private Cloud,PublicIPv4:IdleAddress,3.65,network_transfer,passthrough,architecture_dependent,,none,,,,,,,IDLE_IPV4_ADVISORY;USAGE_TYPE_UNVERIFIED,L1_flat
flat,F23,F23,Amazon Simple Storage Service,TimedStorage-ByteHrs,23.00,usage_priced,passthrough,usage_priced,,none,,,,,,,RATE_ILLUSTRATIVE;S3_CLASS_ADVISORY,L1_flat
flat,F24,F24,Amazon Simple Storage Service,Requests-Tier1,5.00,usage_priced,passthrough,usage_priced,,none,,,,,,,RATE_ILLUSTRATIVE,L1_flat
flat,F25,F25,AmazonCloudWatch,DataProcessing-Bytes,10.00,usage_priced,passthrough,usage_priced,,none,,,,,,,RATE_ILLUSTRATIVE;LOG_CLASS_ADVISORY,L1_flat
flat,F26,F26,AmazonCloudWatch,CW:MetricMonitorUsage,3.00,usage_priced,passthrough,usage_priced,,none,,,,,,,RATE_ILLUSTRATIVE,L1_flat
flat,F27,F27,AWS Lambda,Lambda-GB-Second,20.00,usage_priced,passthrough,usage_priced,,none,,,,,,,LAMBDA_ARM64_ADVISORY_GATED,L1_flat
flat,F28,F28,AWS Lambda,Request,0.40,usage_priced,passthrough,usage_priced,,none,,,,,,,RATE_ILLUSTRATIVE;BELOW_NOISE_THRESHOLD,L1_flat
flat,F29,F29,AWS Support (Business),Dollar,100.00,not_a_resource,passthrough,not_a_resource,,none,,,,,,,AMOUNT_SYNTHETIC,L1_flat
flat,F30,F30,Example SaaS Listing (synthetic Marketplace product),SoftwareUsage:Subscription,29.00,not_a_resource,passthrough,marketplace,,none,,,,,,,AMOUNT_SYNTHETIC,L1_flat
flat,F31,F31,Amazon Elastic Compute Cloud,,45.00,not_a_resource,passthrough,tax,,none,,,,,,,AMOUNT_SYNTHETIC,L1_flat
flat,F32,F32,Amazon Relational Database Service,,10.00,not_a_resource,passthrough,tax,,none,,,,,,,AMOUNT_SYNTHETIC,L1_flat
flat,F33,F33,Amazon Elastic Compute Cloud,,-50.00,adjustments,passthrough,adjustment,,none,,,,,,,AMOUNT_SYNTHETIC;CREDIT_NOT_ALLOCATED,L1_flat
flat,F34,F34,Amazon Elastic Compute Cloud,,-20.00,adjustments,passthrough,adjustment,,none,,,,,,,AMOUNT_SYNTHETIC;DISCOUNT_NOT_APPLIED_TO_TWIN,L1_flat
cur,C01,F01,Amazon Elastic Compute Cloud,BoxUsage:m5.xlarge,140.16,twinnable,optimized,,m6a.xlarge,point,14.016,14.016,m6g.xlarge,27.74,safe,medium,VENDOR_SWITCH_AMD;NITRO_V2_TO_V4_DRIVERS,L3_cur_resources
cur,C02,F01,Amazon Elastic Compute Cloud,BoxUsage:m5.xlarge,140.16,twinnable,optimized,,m6a.xlarge,point,14.016,14.016,m6g.xlarge,27.74,safe,medium,VENDOR_SWITCH_AMD;NITRO_V2_TO_V4_DRIVERS;COMMITMENT_COVERED_P3_PENDING;RATE_ILLUSTRATIVE_COMMITMENT,L3_cur_resources
cur,C03,F02,Amazon Elastic Compute Cloud,BoxUsage:m5.xlarge,-140.16,commitment_ledger,passthrough,commitment_ledger,,none,,,,,,,NEGATION_NOT_ATTRIBUTABLE,L3_cur_resources
cur,C04,F03,Savings Plans for AWS Compute usage,ComputeSP:1yrNoUpfront,98.11,commitment_ledger,passthrough,commitment_ledger,,none,,,,,,,RATE_ILLUSTRATIVE_COMMITMENT,L3_cur_resources
cur,C05,F04,Amazon Elastic Compute Cloud,BoxUsage:m6g.xlarge,112.42,twinnable,already-optimal,,,point,0.0,0.0,,,safe,,,L3_cur_resources
cur,C06,F05,Amazon Elastic Compute Cloud,BoxUsage:t3.medium,30.37,twinnable,optimized,,t3a.medium,point,2.92,2.92,t4g.medium,5.84,safe,medium,VENDOR_SWITCH_AMD;BURSTABLE_CREDITS_CARRIED,L3_cur_resources
cur,C07,F06,Amazon Elastic Compute Cloud,CPUCredits:t3,6.00,twinnable,passthrough,burstable_credit_addback,,point,0.0,0.0,,,,,BURSTABLE_CREDITS_CARRIED;T3A_CREDIT_RATE_UNVERIFIED;USAGE_TYPE_UNVERIFIED,L3_cur_resources
cur,C08,F07,Amazon Elastic Compute Cloud,BoxUsage:m5d.xlarge,164.98,twinnable,already-optimal,bundle,,point,0.0,0.0,m7gd.xlarge,9.052,safe,,LOCAL_NVME_BUNDLE;ARCH_UNKNOWN_GRAVITON_GATED,L3_cur_resources
cur,C09,F08,Amazon Elastic Compute Cloud,BoxUsage:m5.xlarge,274.48,twinnable,optimized,,m6a.xlarge,point,14.016,14.016,,,safe,medium,VENDOR_SWITCH_AMD;NITRO_V2_TO_V4_DRIVERS;WINDOWS_NO_GRAVITON,L3_cur_resources
cur,C10,F09,Amazon Elastic Compute Cloud,EBS:VolumeUsage.gp2,10.00,twinnable,optimized,,gp3 (matched to gp2 sustained IOPS/throughput),point,1.88,1.88,,,automatic,low,GP2_PERF_MATCHED,L3_cur_resources
cur,C11,F09,Amazon Elastic Compute Cloud,EBS:VolumeUsage.gp2,35.00,twinnable,optimized,,gp3 (matched to gp2 sustained IOPS/throughput),point,2.0,2.0,,,automatic,low,GP2_PERF_MATCHED,L3_cur_resources
cur,C12,F09,Amazon Elastic Compute Cloud,EBS:VolumeUsage.gp2,200.00,twinnable,optimized,,gp3 (matched to gp2 sustained IOPS/throughput),point,20.0,20.0,,,automatic,low,GP2_PERF_MATCHED,L3_cur_resources
cur,C13,F10,Amazon Elastic Compute Cloud,EBS:VolumeUsage.gp3,40.00,twinnable,already-optimal,,,point,0.0,0.0,,,safe,,GP3A_ADVISORY,L3_cur_resources
cur,C14,F11,Amazon Elastic Compute Cloud,EBS:SnapshotUsage,15.00,no_twin_yet,passthrough,no_rule_yet,,none,,,,,,,SNAPSHOT_ARCHIVE_ADVISORY,L3_cur_resources
cur,C15,F11,Amazon Elastic Compute Cloud,EBS:SnapshotUsage,10.00,no_twin_yet,passthrough,no_rule_yet,,none,,,,,,,SNAPSHOT_ARCHIVE_ADVISORY,L3_cur_resources
cur,C16,F12,Amazon Elastic Compute Cloud,EBS:VolumeUsage.gp3a,32.00,unclassified,passthrough,unrecognized_usage_type,,none,,,,,,,UNKNOWN_USAGE_TYPE;RATE_ILLUSTRATIVE,L3_cur_resources
cur,C17,F13,Amazon Relational Database Service,InstanceUsage:db.m5.large,129.94,twinnable,passthrough,dimension_disabled,,none,,,,,,,ANCHOR_DISABLED;ENGINE_VERSION_GATE;RATE_ILLUSTRATIVE,L3_cur_resources
cur,C18,F14,Amazon Relational Database Service,ExtendedSupport:Yr1-Yr2:PostgreSQL12,146.00,twinnable,optimized,,PostgreSQL major-version upgrade (target >=15),point,146.0,146.0,,,needs-review,medium,ES_MAJOR_UPGRADE_REQUIRED;USAGE_TYPE_UNVERIFIED;ES_RATE_REGION_NOTE,L3_cur_resources
cur,C19,F15,Amazon Relational Database Service,RDS:GP2-Storage,23.00,twinnable,gated,twin_rate_unverified,,none,,,RDS gp3,,,,RATE_UNVERIFIED;RATE_ILLUSTRATIVE;USAGE_TYPE_UNVERIFIED,L3_cur_resources
cur,C20,F16,Amazon ElastiCache,NodeUsage:cache.r7g.large,127.90,twinnable,gated,engine_change_needs_assertion,,none,,,Valkey cache.r7g.large,25.5792,,,ENGINE_CHANGE_VALKEY;ANCHOR_DISABLED;USAGE_TYPE_UNVERIFIED,L3_cur_resources
cur,C21,F17,Amazon Elastic Compute Cloud,NatGateway-Hours,32.85,network_transfer,passthrough,architecture_dependent,,none,,,,,,,NAT_ENDPOINT_ADVISORY;RATE_ILLUSTRATIVE,L3_cur_resources
cur,C22,F18,Amazon Elastic Compute Cloud,NatGateway-Bytes,22.50,network_transfer,passthrough,architecture_dependent,,none,,,,,,,NAT_ENDPOINT_ADVISORY;RATE_ILLUSTRATIVE,L3_cur_resources
cur,C23,F19,AWS Data Transfer,DataTransfer-Out-Bytes,90.00,network_transfer,passthrough,architecture_dependent,,none,,,,,,,RATE_ILLUSTRATIVE,L3_cur_resources
cur,C24,F20,AWS Data Transfer,DataTransfer-Regional-Bytes,20.00,network_transfer,passthrough,architecture_dependent,,none,,,,,,,RATE_ILLUSTRATIVE,L3_cur_resources
cur,C25,F21,Amazon Virtual Private Cloud,PublicIPv4:InUseAddress,7.30,network_transfer,passthrough,architecture_dependent,,none,,,,,,,USAGE_TYPE_UNVERIFIED,L3_cur_resources
cur,C26,F22,Amazon Virtual Private Cloud,PublicIPv4:IdleAddress,3.65,network_transfer,passthrough,architecture_dependent,,none,,,,,,,IDLE_IPV4_ADVISORY;USAGE_TYPE_UNVERIFIED,L3_cur_resources
cur,C27,F23,Amazon Simple Storage Service,TimedStorage-ByteHrs,23.00,usage_priced,passthrough,usage_priced,,none,,,,,,,RATE_ILLUSTRATIVE;S3_CLASS_ADVISORY,L3_cur_resources
cur,C28,F24,Amazon Simple Storage Service,Requests-Tier1,5.00,usage_priced,passthrough,usage_priced,,none,,,,,,,RATE_ILLUSTRATIVE,L3_cur_resources
cur,C29,F25,AmazonCloudWatch,DataProcessing-Bytes,10.00,usage_priced,passthrough,usage_priced,,none,,,,,,,RATE_ILLUSTRATIVE;LOG_CLASS_ADVISORY,L3_cur_resources
cur,C30,F26,AmazonCloudWatch,CW:MetricMonitorUsage,3.00,usage_priced,passthrough,usage_priced,,none,,,,,,,RATE_ILLUSTRATIVE,L3_cur_resources
cur,C31,F27,AWS Lambda,Lambda-GB-Second,20.00,usage_priced,passthrough,usage_priced,,none,,,,,,,LAMBDA_ARM64_ADVISORY_GATED,L3_cur_resources
cur,C32,F28,AWS Lambda,Request,0.40,usage_priced,passthrough,usage_priced,,none,,,,,,,RATE_ILLUSTRATIVE;BELOW_NOISE_THRESHOLD,L3_cur_resources
cur,C33,F29,AWS Support (Business),Dollar,100.00,not_a_resource,passthrough,not_a_resource,,none,,,,,,,AMOUNT_SYNTHETIC,L3_cur_resources
cur,C34,F30,Example SaaS Listing (synthetic Marketplace product),SoftwareUsage:Subscription,29.00,not_a_resource,passthrough,marketplace,,none,,,,,,,AMOUNT_SYNTHETIC,L3_cur_resources
cur,C35,F31,Amazon Elastic Compute Cloud,,45.00,not_a_resource,passthrough,tax,,none,,,,,,,AMOUNT_SYNTHETIC,L3_cur_resources
cur,C36,F32,Amazon Relational Database Service,,10.00,not_a_resource,passthrough,tax,,none,,,,,,,AMOUNT_SYNTHETIC,L3_cur_resources
cur,C37,F33,Amazon Elastic Compute Cloud,,-50.00,adjustments,passthrough,adjustment,,none,,,,,,,AMOUNT_SYNTHETIC;CREDIT_NOT_ALLOCATED,L3_cur_resources
cur,C38,F34,Amazon Elastic Compute Cloud,,-20.00,adjustments,passthrough,adjustment,,none,,,,,,,AMOUNT_SYNTHETIC;DISCOUNT_NOT_APPLIED_TO_TWIN,L3_cur_resources

```

---

# H3 — Coverage taxonomy (D-COVERAGE / OPEN-COVERAGE-GAPS)

Date: 2026-12-09. Design proposal, not engine code. This builds on Track D §5.2 (8 buckets, two axes: *bucket* = what kind of line, *status* = what we claim) and Track A §4 (the official amortized-cost recipe per line-item type). It is applied to the H2 fixture in §6.

## 1. The enum (definition only)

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

## 2. Sign rules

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

## 3. Cost basis for reconciliation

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

## 4. Mapping: CUR line-item type → bucket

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

### 4.1 Usage / DiscountedUsage / SavingsPlanCoveredUsage, by service family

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

## 5. Buckets → blueprint statuses and coverage measures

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

All passthrough reasons belong in the **existing closed passthrough-reason enum**, each with `kind ∈ {intentional, defect}`. They are not a parallel mechanism (cur-web policy, brief Part 2):
- `no_rule_yet`, `unrecognized_usage_type` and `unclassified` are `defect`;
- the rest are `intentional`.

`gated` is not a new status in that enum. It is `passthrough` + a gate reason + a display-only `gated_potential_usd`.

## 6. Applied to the H2 fixture (billed_gross basis; flat = `flat_as_exported`, defined as unblended in H2)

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

## 7. Open points

- The real line-item type for Support charges, and whether Marketplace usage always carries `bill_billing_entity = "AWS Marketplace"`, are UNVERIFIED. Check both against a real CUR 2.0 file.
- Should RDS/ElastiCache Extended Support get its own "avoidable fees" bucket instead of `TWINNABLE`/optimized? (Track C open question.) This proposal keeps it in `TWINNABLE` because it is a bill-provable action with a rule and a saving.
- Under `billed_net`, the synthetic EDP row makes reconciliation exact. Per-row twin savings remain at gross list prices, and that must be printed (`DISCOUNT_NOT_APPLIED_TO_TWIN`).
- Free-tier $0 lines are bucketed by family like any other line. They don't affect $ but do count in row counts.


---

