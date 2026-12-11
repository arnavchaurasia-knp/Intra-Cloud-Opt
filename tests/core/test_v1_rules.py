"""One test per rule of the v1 build prompt that core can check (the rest need an adapter)."""
import dataclasses
import unittest
from decimal import Decimal
from pathlib import Path

from adapters.acme.catalog import CURRENCY, REGION, all_available, build_catalog
from core.anchors import load_anchors
from core.coverage import Bucket, CoverageRow, ReconciliationError, reconcile
from core.effort import EFFORT, EffortAttrs, derive_effort
from core.money import Money
from core.schema.offer import Meter
from core.schema.resource_usage import CommitmentFollows
from core.sweep.sweep import PassthroughReason, RejectKind, Status, sweep
from tests.core.helpers import PLAIN, block_usage, vm_usage

CAT, AV = build_catalog(), all_available()
ROOT = Path(__file__).resolve().parents[2]


def eur(x):
    return Money(Decimal(x), CURRENCY)


class Rule1And2GatesAndUnknown(unittest.TestCase):
    def test_a_lower_dimension_is_dropped_never_ranked_lower(self):
        r = sweep(vm_usage(), CAT, AV)
        ranked = {c.offer_ref for c in r.ranked}
        for dropped in ("quartz", "granite", "mica", "relic", "turbo", "flutter"):
            self.assertNotIn(dropped, ranked)

    def test_unknown_fact_is_gated_potential_not_a_recommendation(self):
        r = sweep(vm_usage(), CAT, AV)
        spore = next(x for x in r.rejected if x.offer_ref == "spore")
        self.assertEqual(spore.kind, RejectKind.UNKNOWN)
        self.assertNotIn("spore", {c.offer_ref for c in r.ranked})
        self.assertGreater(spore.potential_saving.amount, 0)       # shown, but only as display-only potential

    def test_a_final_failure_has_no_potential(self):
        r = sweep(vm_usage(), CAT, AV)
        quartz = next(x for x in r.rejected if x.offer_ref == "quartz")
        self.assertEqual((quartz.kind, quartz.potential), (RejectKind.FAILED, None))


class Rule3SameOrHigherOnly(unittest.TestCase):
    def test_same_cloud_is_exact_on_cpu_and_memory(self):
        r = sweep(vm_usage(), CAT, AV)
        self.assertNotIn("sand", {c.offer_ref for c in r.ranked})   # more of both is not a like-for-like twin

    def test_thread_to_core_is_fine_core_to_thread_is_not(self):
        thread_src = dataclasses.replace(CAT.get("mica", REGION))     # 4 threads on 2 cores
        cat = dataclasses.replace(CAT, offers=CAT.offers + (dataclasses.replace(thread_src, offer_ref="mica_src"),))
        down = sweep(vm_usage("boulder"), cat, AV)
        self.assertEqual(next(x for x in down.rejected if x.offer_ref == "mica").gate, "cpu.physical_cores")
        up = sweep(vm_usage("mica_src"), cat, AV)                     # onto 4 real cores: allowed
        self.assertIn("boulder", {c.offer_ref for c in up.ranked} | {x.offer_ref for x in up.rejected})
        self.assertNotEqual(next((x.gate for x in up.rejected if x.offer_ref == "boulder"), None), "cpu.physical_cores")


class Rule4PriceDecides(unittest.TestCase):
    def test_a_newer_rank_is_not_recommended_when_it_is_dearer(self):
        r = sweep(vm_usage(), CAT, AV)
        self.assertNotIn("slate", {c.offer_ref for c in r.ranked})    # rank 3, dearer than the source

    def test_an_older_rank_inside_the_lineage_is_never_a_twin_however_cheap(self):
        r = sweep(vm_usage(), CAT, AV)
        self.assertEqual(next(x for x in r.rejected if x.offer_ref == "relic").gate, "lineage.rank")


class Rule5NoStoredTwinLists(unittest.TestCase):
    def test_a_brand_new_offer_is_picked_up_with_no_table_edit(self):
        base = CAT.get("pebble", REGION)
        newcomer = dataclasses.replace(base, offer_ref="zenith",
                                       meters=(Meter("time_hours", eur("0.06")),))     # cheaper than everything
        cat = dataclasses.replace(CAT, offers=CAT.offers + (newcomer,))
        self.assertEqual(sweep(vm_usage(), cat, AV).best.offer_ref, "zenith")


class Rule7And8Determinism(unittest.TestCase):
    def test_same_input_same_snapshot_byte_identical(self):
        a, b = sweep(vm_usage(public_list="200"), CAT, AV), sweep(vm_usage(public_list="200"), CAT, AV)
        self.assertEqual(repr(a), repr(b))

    def test_catalog_order_does_not_change_the_answer(self):
        rev = dataclasses.replace(CAT, offers=tuple(reversed(CAT.offers)))
        self.assertEqual(repr(sweep(vm_usage(), CAT, AV)), repr(sweep(vm_usage(), rev, AV)))


class Rule9Provenance(unittest.TestCase):
    def test_assumption_ids_travel_with_the_result(self):
        r = sweep(vm_usage(assumptions=("A-HOURS", "A-OS")), CAT, AV)
        self.assertEqual(r.assumptions, ("A-HOURS", "A-OS"))
        self.assertEqual(r.catalog_snapshot_id, "acme-2026-12-10")
        self.assertTrue(r.best.checks)                                  # the facts compared are listed


class Rule10Coverage(unittest.TestCase):
    ROWS = [CoverageRow("r1", eur("100.00"), Bucket.TWINNABLE, actionable=True),
            CoverageRow("r2", eur("40.00"), Bucket.NOT_A_RESOURCE),
            CoverageRow("r3", eur("-15.00"), Bucket.ADJUSTMENTS),
            CoverageRow("r4", eur("10.00"), Bucket.UNCLASSIFIED)]

    def test_buckets_reconcile_to_the_cent(self):
        c = reconcile(self.ROWS, eur("135.00"))
        self.assertEqual(c.by_bucket[Bucket.ADJUSTMENTS].amount, Decimal("-15.00"))   # signed, never abs()
        self.assertEqual(c.actionable_share, Decimal(100) / Decimal(150))
        self.assertEqual(c.classified_share, Decimal(140) / Decimal(150))

    def test_a_missing_cent_is_an_error_not_a_rounding(self):
        with self.assertRaises(ReconciliationError):
            reconcile(self.ROWS, eur("135.01"))

    def test_a_row_cannot_sit_in_two_buckets(self):
        with self.assertRaises(ReconciliationError):
            reconcile(self.ROWS + [CoverageRow("r1", eur("0"), Bucket.USAGE_PRICED)], eur("135.00"))


class Rule11And12AlreadyOptimalAndZeroRates(unittest.TestCase):
    def test_nothing_to_improve_says_so(self):
        r = sweep(vm_usage("turbo"), CAT, AV)
        self.assertEqual((r.status, r.best), (Status.ALREADY_OPTIMAL, None))

    def test_a_zero_rate_on_the_source_is_a_defect_not_a_saving(self):
        free = dataclasses.replace(CAT.get("boulder", REGION), meters=(Meter("time_hours", eur("0")),))
        cat = dataclasses.replace(CAT, offers=tuple(free if o.offer_ref == "boulder" else o for o in CAT.offers))
        self.assertEqual(sweep(vm_usage(), cat, AV).passthrough_reason, PassthroughReason.ZERO_RATE_DEFECT)

    def test_a_zero_rate_on_a_candidate_is_rejected_not_ranked(self):
        free = dataclasses.replace(CAT.get("pebble", REGION), meters=(Meter("time_hours", eur("0")),))
        cat = dataclasses.replace(CAT, offers=tuple(free if o.offer_ref == "pebble" else o for o in CAT.offers))
        r = sweep(vm_usage(), cat, AV)
        self.assertNotIn("pebble", {c.offer_ref for c in r.ranked})
        self.assertEqual(next(x for x in r.rejected if x.offer_ref == "pebble").gate, "price")


class BurstableDirection(unittest.TestCase):
    def test_always_on_to_burstable_is_rejected(self):
        self.assertEqual(next(x for x in sweep(vm_usage(), CAT, AV).rejected if x.offer_ref == "flutter").gate,
                         "cpu.sustained_fraction")

    def test_burstable_with_no_credit_evidence_is_left_alone(self):
        r = sweep(vm_usage("flutter", extra_meters={"burst_credit_vcpu_hours": Decimal(0)}), CAT, AV)
        self.assertEqual(r.status, Status.ALREADY_OPTIMAL)
        self.assertIn("an upgrade needs evidence", next(x for x in r.rejected if x.offer_ref == "pebble").reason)


class EffortIsDerived(unittest.TestCase):                 # appendix K1
    def test_scale_has_five_levels_and_no_none(self):
        self.assertEqual(EFFORT, ("very_low", "low", "medium", "high", "very_high"))

    def test_floors(self):
        self.assertEqual(derive_effort(EffortAttrs(touches_running=False)), "very_low")
        self.assertEqual(derive_effort(EffortAttrs()), "low")
        self.assertEqual(derive_effort(EffortAttrs(interruption="restart")), "medium")
        self.assertEqual(derive_effort(EffortAttrs(interruption="restart", image_or_driver_change=True)), "high")
        self.assertEqual(derive_effort(EffortAttrs(interruption="restart", customer_rebuild="compat_declared",
                                                   rollback="redeploy")), "high")
        self.assertEqual(derive_effort(EffortAttrs(interruption="restart", customer_rebuild="compat_unknown",
                                                   rollback="redeploy")), "very_high")

    def test_a_platform_change_is_high(self):
        r = sweep(vm_usage(), CAT, AV)
        self.assertEqual({c.offer_ref: c.effort for c in r.ranked}["marble"], "high")


class CommitmentHooksStayOff(unittest.TestCase):
    def test_anchors_exist_and_are_disabled(self):
        anchors = load_anchors(ROOT / "config" / "anchors" / "core_classes.json")
        for k in ("pipeline.discounted_basis", "commitment.purchase_advice"):
            self.assertEqual((anchors[k].compute, anchors[k].display), (False, False))

    def test_commitment_fields_are_unknown_and_null_not_zero(self):
        u = vm_usage()
        self.assertEqual((u.commitment_follows, u.stranded), (CommitmentFollows.UNKNOWN, None))

    def test_prices_are_keyed_by_basis(self):
        offer = CAT.get("boulder", REGION)
        self.assertTrue(all(m.basis == "on_demand" and m.term is None for m in offer.meters))


if __name__ == "__main__":
    unittest.main()
