"""EC2 compute decode and caveats (adapter side). The sweep itself is core; this only says WHAT a bill line is.

* instance type: from the usage type ("APS3-BoxUsage:m5.xlarge") or, for shapes with no usage type (console PDF, label
  exports), from the price description ("... per On Demand RHEL c5.2xlarge Instance Hour").
* operating system: from that description. Missing = Linux, labelled A-OS, and checked against the implied rate by the caller.
* line kind: on-demand hours are twinnable; spot, reserved-instance usage, dedicated, credits and EBS-optimised lines are not.
"""
from __future__ import annotations

import re
from decimal import Decimal

from adapters.aws.region import strip_region_prefix

_BOX_UT = re.compile(r"^(?:BoxUsage(?::([a-z0-9-]+\.[a-z0-9]+))?|OnDemand:([a-z0-9-]+\.[a-z0-9]+))$")   # "OnDemand:m5.large" is the aligned-export spelling
_DESC = re.compile(r"On Demand\s+(.+?)\s+([a-z0-9-]+\.[a-z0-9]+)\s+Instance Hour", re.I)
_OS_SLUG = {"linux": "linux", "linux/unix": "linux", "windows": "windows", "rhel": "rhel", "suse": "suse",
            "ubuntu pro": "ubuntu_pro", "red hat enterprise linux with ha": "red_hat_enterprise_linux_with_ha"}
_LICENSED = re.compile(r"\bSQL\b|BYOL|with Hybrid", re.I)
_CREDIT_UT = re.compile(r"CPUCredits:([a-z0-9]+)", re.I)
_CREDIT_DESC = re.compile(r"of\s+(T\d+[a-z]*)\s+CPU Credits", re.I)

KINDS = (("spot", r"SpotUsage|Spot Instance|\bSpot\b"), ("reserved", r"HeavyUsage|Reserved|Upfront"),
         ("dedicated", r"DedicatedUsage|Dedicated"), ("credits", r"CPUCredits|CPU Credits"),
         ("ebs_optimized", r"EBSOptimized"), ("unused", r"^Unused|Unused Box"))


def line_kind(probe: str) -> str:
    """box | spot | reserved | dedicated | credits | ebs_optimized | unused | other (probe = usage type + description)."""
    for kind, rx in KINDS:
        if re.search(rx, probe, re.I):
            return kind
    ut = strip_region_prefix(probe.split(" ", 1)[0])
    return "box" if _BOX_UT.match(ut) or _DESC.search(probe) else "other"


def decode_instance(usage_type: str, description: str) -> tuple[str | None, str | None, str]:
    """-> (instance type, os slug or None, reason). None os = the bill does not say (A-OS)."""
    d = _DESC.search(description or "")
    itype = None
    m = _BOX_UT.match(strip_region_prefix(usage_type or ""))
    if m:
        itype = m.group(1) or m.group(2) or "m1.small"   # a bare BoxUsage line is the original m1.small
    elif d:
        itype = d.group(2).lower()
    if itype is None:
        return None, None, "instance_type_unresolved"
    if _LICENSED.search(description or ""):
        return itype, None, "aws:licensed_software_bundle"
    os_slug = None
    if d:
        os_slug = _OS_SLUG.get(d.group(1).strip().lower())
        if os_slug is None:
            return itype, None, f"aws:os_not_modelled:{d.group(1).strip().lower()}"
    return itype, os_slug, ""


def credit_family(usage_type: str, description: str) -> str | None:
    """The burstable family a CPU-credit charge belongs to ('t3', 't3a', ...), from usage type or price text."""
    m = _CREDIT_UT.search(usage_type or "") or _CREDIT_DESC.search(description or "")
    return m.group(1).lower() if m else None


def caveats(src: dict, tgt: dict) -> list[str]:
    """Advisory flags for a twin, derived from the two capability sets (D-X86-PARITY: flags, never gates)."""
    out = []
    if src.get("cpu.isa") == tgt.get("cpu.isa") and src.get("cpu.vendor") != tgt.get("cpu.vendor"):
        out += ["AVX512_PINNED: a workload built for AVX-512 can regress on AMD parts that lack it",
                "ISV_PER_CORE_LICENSING: rare vendor-keyed per-core licensing is not visible on a bill"]
    if src.get("lineage.id") != tgt.get("lineage.id") and src.get("cpu.isa") == tgt.get("cpu.isa"):
        out.append("CROSS_VENDOR_PERF_NOT_PUBLISHED: a rank floor only; no provider benchmark says the two are equal per core")
    if None not in (src.get("era.rank"), tgt.get("era.rank")) and tgt["era.rank"] < src["era.rank"] or \
            (src.get("cpu.freq_class") == "high" and tgt.get("cpu.freq_class") == "standard"):
        out.append("LOWER_PER_CORE_SPEED: the target is an older or lower-clocked core than the source; AWS publishes no parity claim, "
                   "so measure the workload (it can be slower while bursting)")
    if src.get("cpu.isa") != tgt.get("cpu.isa"):
        out.append("ARCH_CHANGE: binaries and images must be rebuilt for " + str(tgt.get("cpu.isa")))
    if src.get("virt.platform") == "xen" and tgt.get("virt.platform") == "nitro":
        out.append("XEN_TO_NITRO: ENA and NVMe drivers required; device names change to /dev/nvme*")
    if (src.get("cpu.sustained_fraction") or 1) < 1 <= (tgt.get("cpu.sustained_fraction") or 0):
        out.append("BURSTABLE_TO_ALWAYS_ON: removes CPU-credit throttling and credit charges")
    if (src.get("local_disk.gib") or 0) > (tgt.get("local_disk.gib") or 0):
        out.append("LOCAL_DISK_TO_EBS: the local NVMe is re-added as network volumes (priced in). Their latency is higher, their IOPS and "
                   "throughput are not matched, and the data must be copied onto them; local disk is ephemeral, a volume is not")
    return out
