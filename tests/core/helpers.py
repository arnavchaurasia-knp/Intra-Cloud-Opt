from decimal import Decimal

from adapters.acme.catalog import CURRENCY, REGION
from core.money import Money
from core.schema.resource_usage import CostSplit, DataRichness, ResourceUsage

PLAIN = {"os": "plain", "licence": "none", "tenancy": "shared"}


def vm_usage(offer_ref="boulder", variant=PLAIN, assertions=frozenset(), extra_meters=None, key="vm-1",
             public_list=None, richness=DataRichness.L3_RESOURCES, currency=CURRENCY, evidence=frozenset(),
             assumptions=()):
    q = {"time_hours": Decimal(720)}
    q.update(extra_meters or {})
    return ResourceUsage(key, key, "compute.vm", REGION, offer_ref, dict(variant), q,
                         CostSplit(unblended=Money(Decimal(0), currency),
                                   public_list=None if public_list is None else Money(Decimal(public_list), currency)),
                         richness, assertions=frozenset(assertions), evidence_signals=frozenset(evidence),
                         assumptions=tuple(assumptions))


def block_usage(size=500, iops=1500, tput=250, key="vol-1", richness=DataRichness.L3_RESOURCES):
    return ResourceUsage(key, key, "storage.block", REGION, "legacy_vol", {},
                         {"capacity_gib_month": Decimal(size)},
                         CostSplit(unblended=Money(Decimal(0), CURRENCY)), richness,
                         capacity=Decimal(size),
                         capabilities={"blk.iops": Decimal(iops), "blk.throughput_mibps": Decimal(tput)})
