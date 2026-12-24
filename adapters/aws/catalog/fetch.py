"""Fetch Price List files, version-pinned, one region at a time. The ONLY network code in the catalog package;
tests never call it. Raw files go to data/raw/ (git-ignored); the manifest records URL, version and SHA-256.
"""
from __future__ import annotations

import json
import urllib.request
from pathlib import Path

from adapters.aws.catalog.loader import OFFER_CODE, read_preamble, sha256_file

BASE = "https://pricing.us-east-1.amazonaws.com"


def region_index(offer: str = OFFER_CODE) -> dict:
    with urllib.request.urlopen(f"{BASE}/offers/v1.0/aws/{offer}/current/region_index.json", timeout=60) as r:
        return json.load(r)


def fetch_region(version: str, region: str, dest_root: Path, offer: str = OFFER_CODE) -> tuple[Path, str]:
    """Download the CSV for one region at a pinned version. Per-region file only; never the all-regions file."""
    url = f"{BASE}/offers/v1.0/aws/{offer}/{version}/{region}/index.csv"
    dest = dest_root / offer / version / region / "index.csv"
    dest.parent.mkdir(parents=True, exist_ok=True)
    urllib.request.urlretrieve(url, dest)
    pre = read_preamble(dest)
    if pre.get("Version") != version:
        raise ValueError(f"{region}: downloaded version {pre.get('Version')}, expected {version}")
    return dest, url
