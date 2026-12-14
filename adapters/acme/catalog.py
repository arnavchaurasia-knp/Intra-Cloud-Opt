"""`acme`: a fictional, deliberately awkward provider used only to keep core honest (D-AGNOSTIC).

Awkward on purpose: prices in EUR; memory in MB; per-MINUTE billing; storage priced per decimal TB;
region ids like `zone_alpha`; family names with no generation digit; an ISA that no real fixture uses.
Every translation to the core's canonical units happens here, never in core.
"""
from __future__ import annotations

from decimal import Decimal

from core.money import Money
from core.schema.offer import Catalog, Dial, Meter, Offer
from core.sweep.sweep import Availability

CURRENCY = "EUR"
REGION = "zone_alpha"
GIB_PER_DECIMAL_TB = Decimal(10) ** 12 / Decimal(1024) ** 3
MINUTES_PER_HOUR = Decimal(60)


def _eur(x: str) -> Money:
    return Money(Decimal(x), CURRENCY)


# name, vcpu, mem_mb, isa, vendor, intent, sustained, lineage, rank, eur_per_minute, os, licence, overrides
# `lineage` None = the toy publishes no lineage fact for that family (unknown).
_VM_ROWS = [
    ("boulder",     4, 16384, "x64",     "orbit", "general",    "1.0", "orbit_gen",   1, "0.0050", "plain", "none", {}),   # the usual source
    ("cobble",      4, 16384, "x64",     "orbit", "general",    "1.0", "orbit_gen",   2, "0.0040", "plain", "none", {}),
    ("pebble",      4, 16384, "x64",     "delta", "general",    "1.0", "delta_gen",   2, "0.0035", "plain", "none", {}),   # other vendor, same ISA
    ("gravel",      4, 16384, "riscv64", "orbit", "general",    "1.0", "riscv_gen",   1, "0.0030", "plain", "none", {}),   # needs the ISA assertion
    ("sand",        8, 32768, "x64",     "orbit", "general",    "1.0", "orbit_gen",   2, "0.0033", "plain", "none", {"cpu.physical_cores": 8}),  # bigger: only for `fit`
    ("turbo",       4, 16384, "x64",     "orbit", "fast_clock", "1.0", "orbit_fast",  2, "0.0017", "plain", "none", {}),   # different intent
    ("relic",       4, 16384, "x64",     "orbit", "general",    "1.0", "orbit_gen",   0, "0.0020", "plain", "none", {}),   # older rank, same lineage: a step down
    ("flutter",     4, 16384, "x64",     "orbit", "general",    "0.2", "orbit_gen",   1, "0.0013", "plain", "none", {}),   # burstable member of the same lineage
    ("boulder_win", 4, 16384, "x64",     "orbit", "general",    "1.0", "orbit_gen",   1, "0.0092", "win",   "none", {}),
    ("cobble_win",  4, 16384, "x64",     "orbit", "general",    "1.0", "orbit_gen",   2, "0.0067", "win",   "none", {}),
    ("slate",       4, 16384, "x64",     "orbit", "general",    "1.0", "orbit_gen",   3, "0.0060", "plain", "none", {}),   # newest, but dearer: price decides, not rank
    ("quartz",      4, 16384, "x64",     "orbit", "general",    "1.0", "orbit_gen",   2, "0.0025", "plain", "none", {"net.baseline_gbps": Decimal("2.5")}),   # cheap, less network
    ("granite",     4, 16384, "x64",     "orbit", "general",    "1.0", "orbit_gen",   2, "0.0026", "plain", "none", {"io.bandwidth_mbps": Decimal(500)}),    # cheap, less storage bandwidth
    ("mica",        4, 16384, "x64",     "orbit", "general",    "1.0", "orbit_gen",   2, "0.0027", "plain", "none", {"cpu.physical_cores": Decimal(2)}),     # 4 threads on 2 cores
    ("spore",       4, 16384, "x64",     "orbit", "general",    "1.0", None,          None, "0.0028", "plain", "none", {}),   # no lineage fact published
    ("marble",      4, 16384, "x64",     "orbit", "general",    "1.0", "orbit_gen",   2, "0.0045", "plain", "none", {"virt.platform": "hv_b"}),   # needs an image/driver change
    ("boulder_byo", 4, 16384, "x64",     "orbit", "general",    "1.0", "orbit_gen",   2, "0.0010", "plain", "byol", {}),   # other licence: never a twin
    # cross-lineage floor (era and frequency class are adapter facts; lineages themselves are never ordered by core)
    ("ash",         4, 16384, "x64",     "delta", "general",    "1.0", "ash_gen",     1, "0.0010", "plain", "none", {"era.rank": Decimal("0.5")}),   # cheap but an older era: rejected
    ("zephyr",      4, 16384, "x64",     "orbit", "general",    "1.0", "zeph_gen",    1, "0.0090", "plain", "none", {"cpu.freq_class": "high"}),     # the high-frequency source
    ("mist",        4, 16384, "x64",     "delta", "general",    "1.0", "mist_gen",    1, "0.0011", "plain", "none", {"era.rank": None}),             # no era published: unknown
]


def _vm(row) -> Offer:
    name, vcpu, mem_mb, isa, vendor, intent, sust, lineage, rank, per_min, os_, licence, over = row
    caps = {
        "cpu.logical": Decimal(vcpu), "cpu.physical_cores": Decimal(vcpu), "cpu.isa": isa, "cpu.vendor": vendor,
        "class.intent": intent, "cpu.sustained_fraction": Decimal(sust),
        "mem.gib": Decimal(mem_mb) / Decimal(1024),   # the toy quotes MB; canonical unit is GiB
        "local_disk.gib": Decimal(0), "io.iops_baseline": Decimal(3000), "io.bandwidth_mbps": Decimal(1000),
        "net.baseline_gbps": Decimal(10), "virt.platform": "hv_a", "cpu.freq_class": "high" if intent == "fast_clock" else "standard",
    }
    if lineage is not None:
        caps["lineage.id"], caps["lineage.rank"] = lineage, Decimal(rank)
        caps["era.rank"] = Decimal(rank)               # the toy's era follows its generation unless a row says otherwise
    caps.update({k: (Decimal(v) if isinstance(v, int) else v) for k, v in over.items()})
    caps = {k: v for k, v in caps.items() if v is not None}
    return Offer(
        offer_ref=name, service_class="compute.vm", region_ref=REGION,
        variant={"os": os_, "licence": licence, "tenancy": "shared"}, caps=caps,
        meters=(Meter("time_hours", Money(Decimal(per_min) * MINUTES_PER_HOUR, CURRENCY)),)
               + ((Meter("burst_credit_vcpu_hours", _eur("0.12")),) if Decimal(sust) < 1 else ()),
    )


def _block() -> list[Offer]:
    def per_gib(tb_rate: str) -> Money:
        return Money(Decimal(tb_rate) / GIB_PER_DECIMAL_TB, CURRENCY)
    return [
        Offer("legacy_vol", "storage.block", REGION, {}, 
              {"blk.latency_class": "standard", "blk.durability_class": "standard"},
              meters=(Meter("capacity_gib_month", per_gib("90")),), capacity_range=(Decimal(1), Decimal(16000))),
        Offer("flex_vol", "storage.block", REGION, {},
              {"blk.latency_class": "standard", "blk.durability_class": "standard",
               "blk.iops": Decimal(100), "blk.throughput_mibps": Decimal(100)},
              meters=(Meter("capacity_gib_month", per_gib("60")),),
              dials=(Dial("blk.iops", Decimal(16000), Decimal(100), _eur("0.004")),
                     Dial("blk.throughput_mibps", Decimal(1000), Decimal(10), _eur("0.03"))),
              capacity_range=(Decimal(1), Decimal(16000))),
        Offer("tape_vol", "storage.block", REGION, {},      # cheap, but slower than the source: a latency gate drops it
              {"blk.latency_class": "high", "blk.durability_class": "standard",
               "blk.iops": Decimal(500), "blk.throughput_mibps": Decimal(500)},
              meters=(Meter("capacity_gib_month", per_gib("20")),), capacity_range=(Decimal(1), Decimal(16000))),
        Offer("mega_vol", "storage.block", REGION, {},
              {"blk.latency_class": "low", "blk.durability_class": "high",
               "blk.iops": Decimal(64000), "blk.throughput_mibps": Decimal(1000)},
              meters=(Meter("capacity_gib_month", per_gib("200")),), capacity_range=(Decimal(1), Decimal(16000))),
    ]


def build_catalog() -> Catalog:
    return Catalog("acme-2026-12-10", "2026-12-10", CURRENCY, tuple([_vm(r) for r in _VM_ROWS] + _block()))


class Availability_:
    """Which offers are actually offered in the toy region (`unknown` is never treated as offered)."""
    def __init__(self, table: dict[str, Availability]):
        self.table = table

    def __call__(self, offer_ref: str, region_ref: str) -> Availability:
        return self.table.get(offer_ref, Availability.UNKNOWN)


def all_available() -> Availability_:
    return Availability_({o.offer_ref: Availability.YES for o in build_catalog().offers})
