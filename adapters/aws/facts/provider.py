"""EC2 fact provider (WP2c): maps the facts files onto core ontology dimensions. Facts only; no twin lists (D-SWEEP).

Every value comes from the stamped files next to this one (AWS instance-type pages, burstable credit tables). A value the
files do not carry is simply absent, and the gates then treat it as UNKNOWN (no recommendation, shown as gated potential).

  cpu.isa / cpu.vendor     family facts (NOT the Price List's processor-architecture column, which says "64-bit" for Arm)
  cpu.logical / mem.gib    per-size spec table
  cpu.physical_cores       per-size spec table (cores)
  cpu.sustained_fraction   1.0 for always-on; burstable = baseline utilisation per vCPU (credit table); "-flex" = 0.95
                           (rules table, flex_handling: full performance 95% of the time)
  lineage.id / .rank       "<vendor>/<isa>/<class letter>/<intent>" and the generation digit. The digit is a speed proxy
                           ONLY inside one lineage (same vendor, ISA, class and intent); core never reads a name.
  virt.platform            "xen" or "nitro" (Nitro versions are one platform; the driver caveat is separate)
  net.baseline_gbps / io.bandwidth_mbps / io.iops_baseline   spec table baselines
  class.intent             family intent (general, compute, memory, storage, accelerated, hpc, high_frequency)
  local_disk.gib           instance-store capacity, 0 when the type has none
  era.rank                 per-core speed era for the cross-lineage floor: the generation digit, except the cited overrides in
                           rules/era_rank_overrides.yaml (AMD 5th-generation Zen 1 / Zen 2 families, T families)
  cpu.freq_class           "high" for families with the z option (AWS naming rule: z = high CPU frequency), else "standard";
                           a z family is also its own intent, so it never twins with a standard-frequency family by intent alone
"""
from __future__ import annotations

import csv
import re
from decimal import Decimal
from functools import lru_cache
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
FLEX_SUSTAINED = Decimal("0.95")          # rules table flex_handling; verified: false, so used only as a directional gate
_STORE = re.compile(r"(\d+)\s*x\s*([\d,.]+)\s*(GB|TB)", re.I)


def _num(s: str | None) -> Decimal | None:
    s = (s or "").strip().replace(",", "")
    try:
        return Decimal(s) if s else None
    except Exception:
        return None


def _store_gib(s: str | None) -> Decimal | None:
    m = _STORE.search(s or "")
    if not m:
        return None
    gb = Decimal(m.group(1)) * Decimal(m.group(2).replace(",", ""))
    return gb * (Decimal(1000) if m.group(3).upper() == "TB" else Decimal(1))


@lru_cache(maxsize=1)
def _tables():
    fam = yaml.safe_load((HERE / "ec2_family_facts.draft.yaml").read_text())["families"]
    with open(HERE / "ec2_instance_specs.draft.csv", newline="") as f:
        specs = {r["instance_type"]: r for r in csv.DictReader(l for l in f if not l.startswith("#"))}
    with open(HERE / "ec2_burstable_credits.draft.csv", newline="") as f:
        credits = {r["instance_type"]: r for r in csv.DictReader(l for l in f if not l.startswith("#"))}
    return fam, specs, credits


@lru_cache(maxsize=1)
def _era_overrides() -> dict:
    return yaml.safe_load((HERE.parent / "rules" / "era_rank_overrides.yaml").read_text())["era_rank_overrides"]


_NAME = re.compile(r"^([a-z]+)(\d+)([a-z-]*)$")


def freq_class(family: str) -> str:
    """AWS naming page: the letter z means high CPU frequency (a leading z is the z1d class itself)."""
    m = _NAME.match(family)
    if not m:
        return "standard"
    suffix = m.group(3).split("-flex")[0]
    return "high" if m.group(1) == "z" or "z" in suffix else "standard"


def family_of(instance_type: str) -> str:
    return instance_type.split(".", 1)[0]


def vm_caps(instance_type: str) -> dict:
    """Capability facts for one instance type, keyed by ontology dimension. Missing facts are omitted."""
    fam_t, spec_t, credit_t = _tables()
    fam, spec = fam_t.get(family_of(instance_type)), spec_t.get(instance_type)
    if fam is None or spec is None:
        return {}
    caps: dict = {"cpu.isa": fam["arch"], "cpu.vendor": fam["vendor"], "class.intent": fam["intent"],
                  "virt.platform": "xen" if fam["hypervisor"] == "xen" else "nitro"}
    for dim, key in (("cpu.logical", "vcpus"), ("cpu.physical_cores", "cores"), ("mem.gib", "memory_gib"),
                     ("net.baseline_gbps", "net_baseline_gbps"), ("io.bandwidth_mbps", "ebs_bw_base_mbps"),
                     ("io.iops_baseline", "ebs_iops_base")):
        v = _num(spec.get(key))
        if v is not None:
            caps[dim] = v
    caps["local_disk.gib"] = _store_gib(spec.get("store_volumes")) or Decimal(0) if not fam["local_storage"] \
        else _store_gib(spec.get("store_volumes"))                      # None (unknown) when it has storage of unknown size
    if caps["local_disk.gib"] is None:
        del caps["local_disk.gib"]
    fc = freq_class(family_of(instance_type))
    caps["cpu.freq_class"] = fc
    if fc == "high":
        caps["class.intent"] = "high_frequency"                 # a z family is its own intent (L1 note)
    cls = re.match(r"^([a-z]+)(\d+)", family_of(instance_type))
    if cls and fam.get("generation") is not None:
        caps["lineage.id"] = f"{fam['vendor']}/{fam['arch']}/{cls.group(1)}/{caps['class.intent']}"
        caps["lineage.rank"] = Decimal(fam["generation"])
        ov = _era_overrides().get(family_of(instance_type))
        caps["era.rank"] = Decimal(str(ov["era_rank"])) if ov else Decimal(fam["generation"])
    cr = credit_t.get(instance_type)
    if cr is not None:
        caps["cpu.sustained_fraction"] = Decimal(cr["baseline_util_pct_per_vcpu"]) / 100
    elif fam["burstable"]:
        pass                                                           # burstable, no credit row: unknown, never assumed
    elif family_of(instance_type).endswith("-flex"):
        caps["cpu.sustained_fraction"] = FLEX_SUSTAINED
    else:
        caps["cpu.sustained_fraction"] = Decimal(1)
    return caps


def previous_generation(instance_type: str) -> bool | None:
    fam = _tables()[0].get(family_of(instance_type))
    return None if fam is None else bool(fam["previous_generation"])
