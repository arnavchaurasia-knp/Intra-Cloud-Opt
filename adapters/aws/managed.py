"""Managed instance decode (RDS / Aurora, ElastiCache, OpenSearch): what a bill line IS, so the generic sweep can twin it.

Only on-demand instance hours are decoded. Everything else a managed service bills (storage, I/O, backups, Extended Support,
serverless capacity units, reserved fees, Outposts, durability) is a different charge and is named, never twinned.
The engine and licence must be known: an engine or edition that the Price List does not list as an instance-hour offer
(bring-your-own-licence, Oracle, Db2, SQL Server developer editions) gets no twin (A-FACTS: unknown means no twin).
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from adapters.aws.region import strip_region_prefix

_NOT_HOURS = re.compile(r"Extended\s?Support|IOOptimized|I/O-Optimized|Reserved|HeavyUsage|Unused|Outpost|SyncDurability|Serverless|"
                        r"Capacity Unit|OCU|hourly fee|per NIH|Mirror|Proxy|Backup|Snapshot|Storage|IOPS|Transfer", re.I)
_RDS_UT = re.compile(r"^(InstanceUsage|Multi-AZUsage):(db\.[a-z0-9-]+\.[a-z0-9]+)$")
_RDS_DESC = re.compile(r"(db\.[a-z0-9-]+\.[a-z0-9]+)\s+(Single-AZ|Multi-AZ)\s+instance\s+hour[^,]*?\brunning\s+(.+?)\s*$", re.I)
_CACHE_UT = re.compile(r"^NodeUsage:(cache\.[a-z0-9-]+\.[a-z0-9]+)$")
_CACHE_DESC = re.compile(r"\b([a-z]\d[a-z0-9-]*\.[a-z0-9]+)\s+(?:cache\s+)?node[- ]hour[^,]*?\brunning\s+(redis|valkey|memcached)\b", re.I)
_CACHE_ENGINE = re.compile(r"\b(redis|valkey|memcached)\b", re.I)
_SEARCH_UT = re.compile(r"^ESInstance:([a-z0-9-]+\.[a-z0-9]+)$")
_SEARCH_DESC = re.compile(r"\b([a-z]\d[a-z0-9-]*\.[a-z0-9]+\.search)\s+instance\s+hour", re.I)
_EDITION = {"se": "standard", "ee": "enterprise", "web": "web", "exp": "express"}
_OPEN_ENGINES = {"mariadb": "mariadb", "mysql": "mysql", "postgresql": "postgresql", "aurora mysql": "aurora_mysql",
                 "aurora postgresql": "aurora_postgresql"}


@dataclass(frozen=True)
class Decoded:
    service_class: str
    offer_ref: str
    itype: str
    engine: str


def _full_size(itype: str) -> str:
    """Usage types abbreviate large sizes ("db.m5.16xl"); the catalog and the price text spell them out ("db.m5.16xlarge")."""
    return re.sub(r"\.(\d*x)l$", r".\1large", itype)


def _rds_engine(text: str) -> tuple[str, str, str] | None:
    """'MariaDB' | 'SQL Server SE (LI)' | 'Aurora PostgreSQL' -> (engine, edition, licence) in catalog slugs, or None."""
    t = text.strip()
    if t.lower() in _OPEN_ENGINES:
        return _OPEN_ENGINES[t.lower()], "none", "none"
    m = re.fullmatch(r"SQL Server\s+(SE|EE|Web|Exp)\s*\(LI\)", t, re.I)
    if m:
        return "sql_server", _EDITION[m.group(1).lower()], "included"
    return None


def decode(service: str | None, usage_type: str, description: str) -> Decoded | str:
    """service: the canonical service ('rds', 'elasticache', 'opensearch'). A string result is the reason it is not twinned."""
    ut, d = strip_region_prefix(usage_type or ""), description or ""
    if service == "rds":
        m = _RDS_UT.match(ut)
        dm = _RDS_DESC.search(d)
        if m is None and (dm is None or _NOT_HOURS.search(d.split("running")[0])):
            return "aws:managed_not_an_instance_hour"
        if m is None and _NOT_HOURS.search(ut):
            return "aws:managed_not_an_instance_hour"
        if dm is None:                                           # a usage type but no engine text: the bill does not say
            return "aws:managed_engine_unknown"
        itype = _full_size(m.group(2) if m else dm.group(1).lower())
        deployment = "multi_az" if (m.group(1) == "Multi-AZUsage" if m else dm.group(2).lower() == "multi-az") else "single_az"
        eng = _rds_engine(dm.group(3))
        if eng is None:
            return f"aws:managed_engine_or_licence_not_modelled:{dm.group(3).strip().lower()[:40]}"
        engine, edition, licence = eng
        return Decoded("managed.db", f"{itype}/{engine}/{edition}/{deployment}/{licence}", itype, engine)
    if service == "elasticache":
        if _NOT_HOURS.search(f"{ut} {d}"):
            return "aws:managed_not_an_instance_hour"
        m, dm, em = _CACHE_UT.match(ut), _CACHE_DESC.search(d), _CACHE_ENGINE.search(d)
        if m is None and dm is None:
            return "aws:managed_not_an_instance_hour"
        itype = _full_size(m.group(1) if m else f"cache.{dm.group(1).lower()}")
        eng = (em.group(1) if em else dm.group(2) if dm else "").lower()
        if not eng:
            return "aws:managed_engine_unknown"
        return Decoded("managed.cache", f"{itype}/{eng}", itype, eng)
    if service == "opensearch":
        if _NOT_HOURS.search(f"{ut} {d}"):
            return "aws:managed_not_an_instance_hour"
        m, dm = _SEARCH_UT.match(ut), _SEARCH_DESC.search(d)
        if m is None and dm is None:
            return "aws:managed_not_an_instance_hour"
        itype = f"{_full_size(m.group(1))}.search" if m else dm.group(1).lower()
        return Decoded("managed.search", itype, itype, "opensearch")
    return "aws:managed_service_not_modelled"


def caveats(src: dict, tgt: dict) -> list[str]:
    """Advisory flags for a managed twin (flags, never gates). The engine VERSION is not on a bill."""
    out = ["ENGINE_VERSION: the target class must be supported for the engine version in use; confirm before changing"]
    if src.get("cpu.isa") == tgt.get("cpu.isa") and src.get("cpu.vendor") != tgt.get("cpu.vendor"):
        out.append("VENDOR_SWITCH: Intel and AMD parts differ in per-core throughput on some engines; benchmark if latency-sensitive")
    if src.get("cpu.isa") != tgt.get("cpu.isa"):
        out.append("ARCH_CHANGE: the target is " + str(tgt.get("cpu.isa")) + "; engine and extension support must be checked")
    if (src.get("cpu.sustained_fraction") or 1) < 1 <= (tgt.get("cpu.sustained_fraction") or 0):
        out.append("BURSTABLE_TO_ALWAYS_ON: removes CPU-credit throttling")
    return out
