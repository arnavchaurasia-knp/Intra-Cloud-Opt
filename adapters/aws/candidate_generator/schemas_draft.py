#!/usr/bin/env python3
"""G1 — schema DRAFT for the same-cloud candidate generator (item 9).

STATUS: DRAFT, 2026-12-09. Type definitions and enums only. No engine logic, no I/O,
no defaults that invent facts. Nothing here is wired to code yet; it replaces the
original interface stub's `list[Twin]` contract once reviewed.

What changed versus the original interface stub (and why), keyed to research findings:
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
    not the original ResourceUsage draft's `reconstructed` (Track A/E C17 drift; confirm spelling with cur-web)."""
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
    not run as a parallel mechanism (AGENTS.md / cur-web policy). Kind in comment."""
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
