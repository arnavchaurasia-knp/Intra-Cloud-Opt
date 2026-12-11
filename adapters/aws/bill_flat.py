"""Flat 6-column bill (the PDF loader's output shape) -> neutral rows. Input guard for it lives here too.

Header: Service, Region, Custom Usage Type, Description, Usage Quantity, Cost ($)  (column order varies; matched by name).
Cost basis of this shape is gross before EDP and credits (AGENTS.md 14.8): recorded, never overwritten.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from core.coverage import Bucket

FLAT_HEADER = {"service", "region", "custom usage type", "usage quantity", "cost ($)"}
# Locations of the regions the catalog snapshot loads. Unknown location -> the row is not priced (A-REGION: no guess).
REGION_BY_LOCATION = {"US East (N. Virginia)": "us-east-1", "Asia Pacific (Singapore)": "ap-southeast-1",
                      "us-east-1": "us-east-1", "ap-southeast-1": "ap-southeast-1"}


@dataclass(frozen=True)
class FlatRow:
    row_id: str
    service: str
    region_raw: str
    usage_type: str
    description: str
    quantity: Decimal
    cost: Decimal


def sniff(path: Path) -> bool:
    with open(path, newline="", encoding="utf-8-sig") as f:
        head = next(csv.reader(f), [])
    return FLAT_HEADER <= {h.strip().lower() for h in head}


def parse(path: Path) -> list[FlatRow]:
    rows = []
    with open(path, newline="", encoding="utf-8-sig") as f:
        for i, r in enumerate(csv.DictReader(f), start=1):
            r = {k.strip().lower(): (v or "").strip() for k, v in r.items()}
            rows.append(FlatRow(f"F{i:02d}", r["service"], r["region"], r["custom usage type"], r.get("description", ""),
                                Decimal(r["usage quantity"] or "0"), Decimal(r["cost ($)"] or "0")))
    return rows


_NETWORK = ("DataTransfer", "NatGateway", "PublicIPv4", "LoadBalancer", "VpcEndpoint")
_USAGE = ("TimedStorage", "Requests", "DataProcessing", "CW:", "Lambda-", "Request")
_NO_TWIN_SERVICES = ("Relational Database", "ElastiCache")


def bucket_for(r: FlatRow) -> tuple[Bucket, str]:
    """Coarse bucket decode (D-COVERAGE). Anything not recognised is UNCLASSIFIED, loudly, never guessed."""
    ut, svc = r.usage_type, r.service
    if not ut:
        if r.cost < 0:
            return Bucket.ADJUSTMENTS, "adjustment"
        if "tax" in r.description.lower():
            return Bucket.NOT_A_RESOURCE, "tax"
        return Bucket.UNCLASSIFIED, "unrecognized_usage_type"
    if "Savings Plans" in svc or ut.startswith("ComputeSP") or "SavingsPlanNegation" in r.description:
        return Bucket.COMMITMENT_LEDGER, "commitment_ledger"
    if ut.startswith(("SoftwareUsage", "Dollar")) or "Support" in svc:
        return Bucket.NOT_A_RESOURCE, "not_a_resource"
    if ut.startswith(_NETWORK):
        return Bucket.NETWORK_TRANSFER, "architecture_dependent"
    if ut.startswith(_USAGE):
        return Bucket.USAGE_PRICED, "usage_priced"
    if any(s in svc for s in _NO_TWIN_SERVICES):
        return Bucket.NO_TWIN_YET, "no_rule_yet"
    if "EBS:Snapshot" in ut:
        return Bucket.NO_TWIN_YET, "no_rule_yet"
    if ut.startswith(("BoxUsage", "CPUCredits", "SpotUsage", "HeavyUsage")):
        return Bucket.NO_TWIN_YET, "aws:compute_facts_not_mapped_yet"
    if "EBS:VolumeUsage" in ut:
        return Bucket.TWINNABLE, ""
    return Bucket.UNCLASSIFIED, "unrecognized_usage_type"
