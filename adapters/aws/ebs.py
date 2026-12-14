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
VOLUME_SUFFIX = {"gp2": "gp2", "gp3": "gp3", "piops": "io1"}      # the io1 usage type is spelled "piops"
# volume types with a named reason instead of a twin: io2 has the highest durability class (a gp3 twin fails that gate) and tiered IOPS rates
NAMED_NO_TWIN = {"io2": "aws:io2_no_equivalent:durability_class_high_and_tiered_rates_not_modelled",
                 "io2a": "aws:io2_no_equivalent:durability_class_high_and_tiered_rates_not_modelled"}
_PERF = re.compile(r"^(?:[A-Z0-9]+-)?EBS:(VolumeP-IOPS|VolumeP-Throughput)(?:\.(.*))?$")
_STEM = re.compile(r"^(?:[A-Z0-9]+-)?EBS:VolumeUsage(?:\.(.*))?$")
_SHORT = re.compile(r"^(?:[A-Z0-9]+-)?(gp2|gp3|io1)-storage$")      # the aligned-export spelling of a volume-storage line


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
    sm = _SHORT.match(usage_type or "")
    if sm:
        return VOLUME_SUFFIX[sm.group(1)] if sm.group(1) in VOLUME_SUFFIX else sm.group(1), ""
    m = _STEM.match(usage_type or "")
    if not m:
        return None, "not_a_volume_usage_line"
    suffix = m.group(1) or ""
    ref = VOLUME_SUFFIX.get(suffix)
    if ref:
        return ref, ""
    return None, NAMED_NO_TWIN.get(suffix.split(".")[0], f"aws:volume_type_not_modelled:{suffix or 'magnetic'}")


def decode_perf_usage(usage_type: str) -> tuple[str, str] | None:
    """A provisioned IOPS or throughput line of a volume -> (volume type or its raw suffix, 'iops' | 'throughput'), else None."""
    m = _PERF.match(usage_type or "")
    if not m:
        return None
    suffix = (m.group(2) or "").split(".")[0]
    return VOLUME_SUFFIX.get(suffix, suffix), "iops" if m.group(1) == "VolumeP-IOPS" else "throughput"


def io1_perf(iops: Decimal, policy: "Policy") -> tuple[Decimal, Decimal]:
    """(iops, throughput MiB/s) an io1 volume provisioned with `iops` delivers. Source: AWS, Provisioned IOPS SSD volumes
    (https://docs.aws.amazon.com/ebs/latest/userguide/provisioned-iops.html, checked 2026-12-14): up to 32,000 IOPS a volume supports
    256 KiB I/O and yields as much as 500 MiB/s (peak at 2,000 IOPS); above 32,000 throughput rises 16 KiB per provisioned IOPS, to
    1,000 MiB/s at 64,000. PEAK is that ceiling; SUSTAINED is the throughput at 16 KiB I/O (the size one IOPS counts for), so it
    never exceeds PEAK. BASELINE asks for no matching."""
    i = Decimal(iops)
    if policy is Policy.BASELINE:
        return Decimal(0), Decimal(0)
    peak = min(i / 4, Decimal(500)) if i <= 32000 else i / 64
    return i, (peak if policy is Policy.PEAK else min(i / 64, peak))


_DESC_VOL = re.compile(r"\((gp2|gp3|io1)\)\s*provisioned storage", re.I)


def decode_volume_description(description: str) -> tuple[str | None, str]:
    """Console PDFs have no usage type; the price description names the volume type
    ("... General Purpose (gp3) provisioned storage ..."). Anything else is not modelled."""
    m = _DESC_VOL.search(description or "")
    if m:
        return m.group(1).lower(), ""
    return None, "aws:volume_type_not_modelled:from_description"


def caveats(src: dict, tgt: dict) -> list[str]:
    """Advisory flags for a block-storage twin (flags, never gates). A bill cannot show whether a volume is shared, but AWS refuses a
    type change to one that cannot be, so the failure is loud and harmless; the flag says so."""
    out = []
    if src.get("blk.multi_attach") == "yes" and tgt.get("blk.multi_attach") == "no":
        out.append("MULTI_ATTACH: gp3 cannot be shared by several instances; if this volume has Multi-Attach enabled, AWS refuses the type change "
                   "(Multi-Attach volumes can only change between io1, io2 and io2a)")
    return out
