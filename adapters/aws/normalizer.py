"""AWS product normaliser: product code / product name -> canonical service key.

Ported deliberately from cur-web `scripts/aws_normalizer.py` : same resolution order and the same
alias rules, minus the DuckDB stamping step. Pure functions; data in adapters/aws/data/.
Order: 1. product code (closed AWS set, stable across bill vintages), 2. free-text name via aliases (longest alias
first; aliases of 4 characters or fewer match on word boundaries only: "ecs" must not match "secrets").
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

DATA = Path(__file__).resolve().parent / "data"
_PDF_SUFFIX_RE = re.compile(
    r"\s+(APS\d+|USE\d+|USW\d+|EUC\d+|EUW\d+|APN\d+|APSE\d+|APE\d+|MEC\d+|SAE\d+|Global|global|EU|US|AP|SA|ME|AF)\b.*$",
    re.IGNORECASE)
_STRIP_PREFIX_RE = re.compile(r"^(amazon|aws)\s*", re.IGNORECASE)


@lru_cache(maxsize=1)
def _tables():
    aliases = json.loads((DATA / "aws-aliases.json").read_text())["aliases"]
    codes = {str(k).lower(): v for k, v in json.loads((DATA / "aws-product-codes.json").read_text())["codes"].items()}
    for k, v in aliases.items():
        codes[k.strip().lower()] = v
    by_len = sorted(aliases.items(), key=lambda kv: -len(kv[0]))
    short = {a: re.compile(r"\b" + re.escape(a) + r"\b") for a, _ in by_len if len(a) <= 4}
    return aliases, codes, by_len, short


def canonical_from_code(product_code: str | None) -> str | None:
    return _tables()[1].get(product_code.strip().lower()) if product_code else None


# The ported alias table keeps cur-web's finer keys. Here an RDS engine-named product page is still RDS: the twin path and the levers
# test for "rds", so "Amazon Relational Database Service for MySQL Community Edition" must not fall outside them.
_FOLD = {"rds_mysql_community_edition": "rds"}


def canonical_service(product: str | None, product_code: str | None = None) -> str | None:
    """Canonical service key, or None when unknown (never a guess: the caller buckets it as unclassified)."""
    key = _canonical_raw(product, product_code)
    return _FOLD.get(key, key)


def _canonical_raw(product: str | None, product_code: str | None = None) -> str | None:
    by_code = canonical_from_code(product_code)
    if by_code is not None:
        return by_code
    if not product:
        return None
    aliases, _codes, by_len, short = _tables()
    if "fargate" in product.lower():
        return "fargate"
    norm = _STRIP_PREFIX_RE.sub("", _PDF_SUFFIX_RE.sub("", product.strip())).lower().strip()
    if norm in aliases:
        return aliases[norm]
    full = product.lower()
    for alias, key in by_len:
        rx = short.get(alias)
        if rx is not None:
            if rx.search(full):
                return key
        elif alias in full:
            return key
    return None
