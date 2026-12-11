"""Canonical ResourceUsage (neutral form of the locked IR, D-IR-LOCK + D-AGNOSTIC).

Only the fields the sweep needs today; the rest of the locked shape is added as ingest lands.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from enum import Enum
from typing import Any, Mapping

from core.coverage import Bucket
from core.money import Money


class DataRichness(str, Enum):
    L0_AGGREGATE = "L0_aggregate"
    L1_LINE = "L1_line"
    L2_ATTRIBUTES = "L2_attributes"
    L3_RESOURCES = "L3_resources"
    L4_UTILISATION = "L4_utilisation"      # v2


class OdBasis(str, Enum):
    """How the CURRENT on-demand figure was obtained (D-PRICING)."""
    PUBLIC_OD = "public_od"                       # read from the bill's own public on-demand column
    RECONSTRUCTED = "reconstructed"               # rebuilt from usage and a catalog rate
    AMORTIZED_FALLBACK = "amortized_fallback"
    UNKNOWN = "unknown"


class CommitmentFollows(str, Enum):
    """Hook for the later discounted-basis pipeline. Always UNKNOWN in v1; nothing computes it."""
    UNKNOWN = "unknown"
    FOLLOWS = "follows"
    STRANDS = "strands"


class AccountView(str, Enum):
    """Recorded in v1 only; the later discounted-basis pipeline needs a payer view."""
    PAYER = "payer"
    MEMBER = "member"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class CostSplit:
    """Every cost basis is kept (hook for the later discounted-basis pipeline), even though v1 prices on the list basis only."""
    unblended: Money | None = None
    amortized: Money | None = None
    net: Money | None = None
    public_list: Money | None = None


@dataclass(frozen=True)
class ResourceUsage:
    source_row_id: str
    resource_key: str
    service_class: str
    region_ref: str
    offer_ref: str
    variant: Mapping[str, str]                 # os / licence / tenancy as resolved by the adapter
    meter_quantities: Mapping[str, Decimal]    # canonical meter kind -> quantity
    cost: CostSplit
    data_richness: DataRichness
    periods: Decimal = Decimal(1)              # billing periods covered (dial charges scale by this)
    capacity: Decimal | None = None            # size, for parametric offers
    capabilities: Mapping[str, Any] = field(default_factory=dict)   # overrides/adds to the source offer's caps
    assertions: frozenset[str] = frozenset()   # customer assertions, e.g. {"isa_compatible"}
    evidence_signals: frozenset[str] = frozenset()
    account_view: AccountView = AccountView.UNKNOWN
    source_shape: str = "unknown"                # which input shape the row came from (adapter-defined)
    cost_basis_of_input: str = "unknown"         # e.g. gross_pre_edp for flat / PDF input
    od_basis: OdBasis = OdBasis.UNKNOWN
    od_basis_evidence: str = ""
    bucket_hint: Bucket = Bucket.TWINNABLE
    is_workload: bool = True
    assumptions: tuple[str, ...] = ()           # assumption ids applied to this row (D-ASSUME), carried to the report
    source_extras: Money | None = None          # billed add-ons that belong to the SOURCE bundle and that a twin does not carry (D-BUNDLE)
    commitment_follows: CommitmentFollows = CommitmentFollows.UNKNOWN
    stranded: Money | None = None               # null, never zero: v1 does no commitment maths
