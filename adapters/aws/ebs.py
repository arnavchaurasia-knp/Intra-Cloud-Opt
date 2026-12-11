"""EBS block-storage adapter pieces (appendix K2): gp2 performance model, matching policies, usage-type decode.

Formulas: https://docs.aws.amazon.com/ebs/latest/userguide/general-purpose.html (K2 facts F1-F3, checked 2026-12-10).
The band edges (6, 170, 250, 334 GiB) are NOT constants here: they fall out of these formulas and the catalog rates.
"""
from __future__ import annotations

import math
import re
from decimal import Decimal
from enum import Enum

from core.coverage import Bucket

# usage-type suffix -> catalog offer_ref (the Price List "Volume API Name")
VOLUME_SUFFIX = {"gp2": "gp2", "gp3": "gp3"}
_STEM = re.compile(r"^(?:[A-Z0-9]+-)?EBS:VolumeUsage(?:\.(.*))?$")


class Policy(str, Enum):
    PEAK = "peak"              # meet gp2 burst ceilings (default, K2 section 0)
    SUSTAINED = "sustained"    # meet gp2 baseline only
    BASELINE = "baseline"      # gp3's included baseline only; never `automatic`


def gp2_perf(size_gib: Decimal, policy: Policy) -> tuple[Decimal, Decimal]:
    """(iops, throughput MiB/s) a gp2 volume of this size delivers under the matching policy."""
    s = Decimal(size_gib)
    base = min(max(3 * s, Decimal(100)), Decimal(16000))
    peak_iops = Decimal(3000) if (s < 1000 and base < 3000) else base
    t_cap = Decimal(128) if s <= 170 else Decimal(250)
    t_sust = min(t_cap, base / 4)               # 256 KiB I/O: MiB/s = IOPS / 4
    if policy is Policy.PEAK:
        return peak_iops, t_cap
    if policy is Policy.SUSTAINED:
        return base, Decimal(math.ceil(t_sust))
    return Decimal(0), Decimal(0)


def decode_volume_usage(usage_type: str) -> tuple[str | None, str]:
    """-> (offer_ref or None, reason). None means a volume line this slice does not model."""
    m = _STEM.match(usage_type or "")
    if not m:
        return None, "not_a_volume_usage_line"
    suffix = m.group(1) or ""
    ref = VOLUME_SUFFIX.get(suffix)
    return (ref, "") if ref else (None, f"aws:volume_type_not_modelled:{suffix or 'magnetic'}")


_DESC_VOL = re.compile(r"\((gp2|gp3)\)\s*provisioned storage", re.I)


def decode_volume_description(description: str) -> tuple[str | None, str]:
    """Console PDFs have no usage type; the price description names the volume type
    ("... General Purpose (gp3) provisioned storage ..."). Anything else is not modelled."""
    m = _DESC_VOL.search(description or "")
    if m:
        return m.group(1).lower(), ""
    return None, "aws:volume_type_not_modelled:from_description"
