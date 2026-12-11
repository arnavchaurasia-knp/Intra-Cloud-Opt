"""Route detection stage 1b (GATE): (source, mode, target) against the adapters' supported-routes table.
A stop here is a clear reason, never a failure halfway through ingest."""
from __future__ import annotations

from pathlib import Path
from typing import Iterable

from core.route.sniff import Signature, sniff
from core.schema.route_record import (GateOutcome, GateResult, Mode, RouteRecord, SniffConfidence, SniffResult,
                                      SupportedRoutes, UNKNOWN_SOURCE, UserIntent)


def gate(s: SniffResult, intent: UserIntent, routes: SupportedRoutes) -> tuple[GateResult, str | None]:
    mode = intent.mode
    if s.source_cloud == UNKNOWN_SOURCE:
        out = GateOutcome.AMBIGUOUS_SOURCE if s.conflicting_evidence else GateOutcome.UNKNOWN_SOURCE
        why = ("markers from more than one source: " + ", ".join(s.conflicting_evidence)) if s.conflicting_evidence \
            else "no known bill signature matched (format: %s); not guessing" % s.input_format.value
        return GateResult(out, mode, "", why), None
    target = intent.target_cloud or (s.source_cloud if mode is Mode.OPTIMIZE else "")
    if mode is Mode.OPTIMIZE and target != s.source_cloud:
        return GateResult(GateOutcome.INVALID_TARGET, mode, target, "optimize keeps the source cloud"), None
    if not target:
        return GateResult(GateOutcome.MISSING_INTENT, mode, "", "migrate needs a target"), None
    adapter = routes.get((s.source_cloud, target))
    if adapter is None:
        return GateResult(GateOutcome.UNSUPPORTED_ROUTE, mode, target,
                          f"{s.source_cloud} to {target} ({mode.value}) is not supported by this engine yet"), None
    if not s.shape_ingestible:
        return GateResult(GateOutcome.UNSUPPORTED_SHAPE, mode, target, s.shape_note or "document has no usage lines"), None
    return GateResult(GateOutcome.PROCEED, mode, target, "supported route"), adapter


def route(path: Path, signatures: Iterable[Signature], routes: SupportedRoutes,
          intent: UserIntent = UserIntent()) -> RouteRecord:
    s = sniff(path, signatures)
    g, adapter = gate(s, intent, routes)
    return RouteRecord(s, g, adapter=adapter)
