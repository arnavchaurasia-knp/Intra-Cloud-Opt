"""Usage-type region prefix -> AWS region code (e.g. "APS3-EBS:VolumeUsage.gp3" -> ap-south-1).

Ported from cur-web `scripts/region_prefix.py`, keeping only the AWS side. Only prefixes whose meaning is certain
are decoded; an uncertain or unknown prefix gives None, never a guess (A-REGION: no hard-coded fallback).
Not decoded on purpose: APS4 and APS6, because cur-web's own table and the public docs disagree on which is
Melbourne and which is Jakarta. Add them once confirmed on a real bill.
"""
from __future__ import annotations

import re

PREFIX_TO_REGION = {
    "use1": "us-east-1", "use2": "us-east-2", "usw1": "us-west-1", "usw2": "us-west-2",
    "euw1": "eu-west-1", "euw2": "eu-west-2", "euw3": "eu-west-3", "eun1": "eu-north-1", "euc1": "eu-central-1",
    "euc2": "eu-central-2", "eus1": "eu-south-1", "eus2": "eu-south-2",
    "aps1": "ap-southeast-1", "aps2": "ap-southeast-2", "aps3": "ap-south-1", "aps5": "ap-south-2",
    "apn1": "ap-northeast-1", "apn2": "ap-northeast-2", "apn3": "ap-northeast-3", "ape1": "ap-east-1",
    "cac1": "ca-central-1", "can1": "ca-central-1", "can2": "ca-west-1", "sae1": "sa-east-1",
    "mec1": "me-central-1", "mes1": "me-south-1", "ilc1": "il-central-1", "afs1": "af-south-1", "mxc1": "mx-central-1",
}
_PREFIX = re.compile(r"^([A-Za-z]{2,4}\d{1,2})-")


def region_from_usage_type(usage_type: str | None) -> str | None:
    m = _PREFIX.match(usage_type or "")
    return PREFIX_TO_REGION.get(m.group(1).lower()) if m else None


def strip_region_prefix(usage_type: str) -> str:
    """The usage type without its region prefix, but only when that prefix is a recognised region."""
    m = _PREFIX.match(usage_type or "")
    return usage_type[m.end():] if m and m.group(1).lower() in PREFIX_TO_REGION else usage_type
