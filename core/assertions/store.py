"""Customer assertions (appendix K3): one generic record for every confirmation-type lever.

A record says "for this scope, this key is true / false / unknown", with evidence, who and when, and an optional expiry.
Resolution rules (K3):
  * a record that is expired, or not yet in force, is ignored;
  * the MOST SPECIFIC scope that has a record decides (resource > group > region > account > all);
  * at equal scope, false or unknown beats true (a conservative tie-break);
  * only a resolved True lifts a gate. Absent, unknown and false all leave the gate closed.
A fact the bill itself proves (for example an operating system that rules a target out) is decided by the sweep's own
gates before assertions are consulted, so no assertion can lift it.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Mapping

SCOPE_ORDER = ("resource", "group", "region", "account", "all")      # most specific first
TRI = (True, False, None)


@dataclass(frozen=True)
class Assertion:
    key: str
    value: bool | None                  # True / False / None (unknown)
    scope_kind: str                     # one of SCOPE_ORDER
    scope_id: str = "*"                 # ignored for "all"
    evidence: str = ""
    asserted_by: str = ""
    asserted_at: str = ""               # ISO 8601
    expires_at: str = ""                # ISO 8601, empty = no expiry

    def __post_init__(self):
        if self.scope_kind not in SCOPE_ORDER:
            raise ValueError(f"unknown scope kind {self.scope_kind!r}; expected one of {SCOPE_ORDER}")
        if self.value not in TRI:
            raise ValueError("value must be true, false or null (unknown)")


def _t(s: str) -> datetime | None:
    if not s:
        return None
    d = datetime.fromisoformat(s.replace("Z", "+00:00"))
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def in_force(a: Assertion, now: datetime) -> bool:
    start, end = _t(a.asserted_at), _t(a.expires_at)
    return (start is None or start <= now) and (end is None or now < end)


def resolve(records: Iterable[Assertion], key: str, context: Mapping[str, str], now: datetime) -> bool | None:
    """context maps a scope kind to this resource's id in that scope, e.g. {"resource": "i-0abc", "group": "m5", ...}."""
    live = [a for a in records if a.key == key and in_force(a, now)]
    for kind in SCOPE_ORDER:
        here = [a for a in live if a.scope_kind == kind and (kind == "all" or a.scope_id == context.get(kind))]
        if here:
            values = {a.value for a in here}
            if False in values:
                return False
            if None in values:
                return None
            return True
    return None


def asserted_keys(records: list[Assertion], context: Mapping[str, str], now: datetime | None = None) -> frozenset[str]:
    now = now or datetime.now(timezone.utc)
    return frozenset(k for k in {a.key for a in records} if resolve(records, k, context, now) is True)


def load(path: Path | None) -> list[Assertion]:
    if path is None or not Path(path).exists():
        return []
    raw = json.loads(Path(path).read_text())  # NOSONAR: the operator names this path on the command line; using it is the point
    return [Assertion(**r) for r in raw.get("assertions", [])]


def save(path: Path, records: list[Assertion]) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps({"assertions": [r.__dict__ for r in records]}, indent=2))


def add(path: Path, record: Assertion) -> list[Assertion]:
    records = load(path)
    records.append(record)
    save(path, records)
    return records
