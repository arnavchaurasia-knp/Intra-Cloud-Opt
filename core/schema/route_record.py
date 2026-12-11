"""RouteRecord: the output of route detection. DRAFT, neutral (D-AGNOSTIC).

Source and target ids are opaque strings registered by adapters (`UNKNOWN_SOURCE` when nothing matched).
The supported-routes table is owned by the adapters and handed in; core names no provider.

Built in two passes and stamped on the run:
  1. sniff()   before ingest: header/first-KB only -> SniffResult
  2. gate()    user intent + supported-routes table -> GateResult (may stop the run)
  3. resolve() after normalization -> ServiceRoute list

Types only. No I/O, no detection logic, no defaults that invent facts. Unknown stays
unknown; nothing here guesses a cloud.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from enum import Enum
from typing import Optional


SourceId = str                 # an adapter-registered id, e.g. the id of a bill source
UNKNOWN_SOURCE: SourceId = "unknown"


class Mode(str, Enum):
    OPTIMIZE = "optimize"  # same cloud: target_cloud == source_cloud
    MIGRATE = "migrate"    # to another cloud


class InputFormat(str, Enum):
    CSV = "csv"
    GZIP_CSV = "gzip_csv"
    PARQUET = "parquet"
    PDF = "pdf"
    XLSX = "xlsx"
    OTHER = "other"        # recognised as something that is not a tabular bill (image, archive, markup, prose)
    UNKNOWN = "unknown"


class CostBasisHint(str, Enum):
    """Column-name hint only. The flat 6-col CSV stays UNKNOWN until its owner says."""
    UNBLENDED = "unblended"
    AMORTIZED = "amortized"
    NET = "net"
    UNKNOWN = "unknown"


class SniffConfidence(str, Enum):
    HIGH = "high"      # multiple independent markers agree
    MEDIUM = "medium"  # one strong marker
    LOW = "low"        # weak or conflicting markers; do not auto-route
    NONE = "none"      # nothing matched


class GateOutcome(str, Enum):
    PROCEED = "proceed"
    UNSUPPORTED_ROUTE = "unsupported_route"        # a (source, mode, target) the adapters do not support
    UNKNOWN_SOURCE = "unknown_source"              # sniff could not tell; ask a human
    AMBIGUOUS_SOURCE = "ambiguous_source"          # markers from more than one source
    INVALID_TARGET = "invalid_target"              # optimize with target != source, etc.
    MISSING_INTENT = "missing_intent"              # mode/target not supplied where required
    UNSUPPORTED_SHAPE = "unsupported_shape"        # source is known and routable, but this document has no usage lines to optimise


class ServiceSupport(str, Enum):
    SUPPORTED = "supported"
    PASSTHROUGH = "passthrough"  # D-COVERAGE: stays in the report with a reason
    UNSUPPORTED_ROUTE = "unsupported_route"


@dataclass(frozen=True)
class SniffResult:
    """Stage 1. Cheap, deterministic, bytes-only."""
    source_cloud: SourceId
    confidence: SniffConfidence
    evidence: tuple[str, ...]            # adapter-defined markers, e.g. ("column:<name>",)
    conflicting_evidence: tuple[str, ...] = ()  # markers pointing at another source
    input_format: InputFormat = InputFormat.UNKNOWN
    cost_basis_hint: CostBasisHint = CostBasisHint.UNKNOWN
    shape: Optional[str] = None                  # adapter-defined document shape id (None when nothing matched)
    shape_ingestible: bool = True                # False: recognised, but nothing here can be optimised
    shape_note: str = ""                         # display-only reason when not ingestible


@dataclass(frozen=True)
class UserIntent:
    """The only inputs that do not come from the file. Never inferred."""
    mode: Mode = Mode.OPTIMIZE
    target_cloud: Optional[SourceId] = None  # None with OPTIMIZE means "same as source"


@dataclass(frozen=True)
class GateResult:
    outcome: GateOutcome
    mode: Mode
    target_cloud: SourceId
    reason: str  # human-readable, output-only; decisions use `outcome`


@dataclass(frozen=True)
class ServiceRoute:
    """Stage 2, one per normalized service. Sums to 100% of spend (D-COVERAGE)."""
    service: str                          # canonical name from the normalizer
    spend: Decimal
    share_of_bill: Decimal                # 0..1
    cost_basis: CostBasisHint             # D-PRICING: no number without its basis
    support: ServiceSupport
    reason: Optional[str] = None          # required when support != SUPPORTED (D-COVERAGE)

    def __post_init__(self) -> None:
        if self.support is not ServiceSupport.SUPPORTED and not self.reason:
            raise ValueError(f"{self.service}: {self.support.value} requires a reason")


@dataclass(frozen=True)
class RouteRecord:
    sniff: SniffResult
    gate: GateResult
    services: tuple[ServiceRoute, ...] = field(default_factory=tuple)  # empty until resolve
    adapter: Optional[str] = None         # the adapter id the route table selected; set only on PROCEED

    @property
    def source_cloud(self) -> SourceId:
        return self.sniff.source_cloud

    @property
    def target_cloud(self) -> SourceId:
        return self.gate.target_cloud

    @property
    def mode(self) -> Mode:
        return self.gate.mode


# Supported (source, target) pairs and the adapter each selects are owned by the adapters:
# a table of this shape is passed to the gate by the caller (see adapters/<provider>/routes.py).
SupportedRoutes = dict[tuple[SourceId, SourceId], str]
