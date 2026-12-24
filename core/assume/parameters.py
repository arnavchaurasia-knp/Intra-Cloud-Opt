"""Numeric assumption parameters (the cur-web pattern: a registry of keys with legal domains, values supplied per job, every use stamped).

A bill measures volumes but not where traffic goes or how often data is read. Where a lever needs such a fact as a NUMBER (a share, a fraction), it
reads it from here. There is NO default: a parameter nobody has supplied produces no figure at all, because a default would be a guess shown as a
number. A supplied value carries who set it, when, on what evidence, and an optional expiry, and the report names it on every row that used it.

Resolution mirrors customer assertions (K3): the most specific scope wins (resource > group > region > account > all); at equal scope the SMALLER
value wins, which is the conservative choice for a saving that grows with the value; expired or not-yet-in-force records are ignored.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Iterable, Mapping

from core.assertions.store import SCOPE_ORDER, in_force


@dataclass(frozen=True)
class Parameter:
    id: str
    label: str
    unit: str                       # "share", "fraction", ...
    minimum: Decimal
    maximum: Decimal
    meaning: str                    # what exactly the number means, so two people cannot read it differently


@dataclass(frozen=True)
class ParameterValue:
    key: str
    value: Decimal
    scope_kind: str = "all"
    scope_id: str = "*"
    evidence: str = ""              # how the value was obtained (a measurement, a customer statement, an estimate)
    set_by: str = ""
    set_at: str = ""                # ISO 8601
    expires_at: str = ""

    def __post_init__(self):
        if self.scope_kind not in SCOPE_ORDER:
            raise ValueError(f"unknown scope kind {self.scope_kind!r}; expected one of {SCOPE_ORDER}")

    # in_force() reads these two names from an assertion-shaped record
    @property
    def asserted_at(self) -> str:
        return self.set_at


def validate(registry: Mapping[str, Parameter], key: str, value) -> Decimal:
    if key not in registry:
        raise ValueError(f"unknown parameter {key!r}")
    p, v = registry[key], Decimal(str(value))
    if not (p.minimum <= v <= p.maximum):
        raise ValueError(f"{key} must be between {p.minimum} and {p.maximum} ({p.unit}); got {v}")
    return v


def resolve(values: Iterable[ParameterValue], key: str, context: Mapping[str, str], now: datetime) -> ParameterValue | None:
    live = [v for v in values if v.key == key and in_force(v, now)]
    for kind in SCOPE_ORDER:
        here = [v for v in live if v.scope_kind == kind and (kind == "all" or v.scope_id == context.get(kind))]
        if here:
            return min(here, key=lambda v: v.value)
    return None


def load(path: Path | None) -> list[ParameterValue]:
    if path is None or not Path(path).exists():
        return []
    return [ParameterValue(**{**r, "value": Decimal(str(r["value"]))}) for r in json.loads(Path(path).read_text()).get("parameters", [])]  # NOSONAR: the operator names this path on the command line; using it is the point


def save(path: Path, records: list[ParameterValue]) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps({"parameters": [{**r.__dict__, "value": str(r.value)} for r in records]}, indent=2))


def add(path: Path, registry: Mapping[str, Parameter], record: ParameterValue) -> list[ParameterValue]:
    """Validates against the domain BEFORE storing: an out-of-range value never reaches a lever."""
    validate(registry, record.key, record.value)
    records = load(path)
    records.append(record)
    save(path, records)
    return records


def stamp(v: ParameterValue) -> str:
    """The line a report row carries for a value it used."""
    who = f" by {v.set_by}" if v.set_by else ""
    when = f" on {v.set_at.split('T')[0]}" if v.set_at else ""
    ev = f"; evidence: {v.evidence}" if v.evidence else ""
    return f"assumption {v.key} = {v.value} (set{who}{when}, scope {v.scope_kind}{'' if v.scope_kind == 'all' else ':' + v.scope_id}{ev})"
