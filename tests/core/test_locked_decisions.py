"""Tests that tie the core to the locked decisions in AGENTS.md (sections 3, 6, 12, 13)."""
import json
import unittest
from decimal import Decimal
from pathlib import Path

from adapters.acme.catalog import all_available, build_catalog
from core.anchors import Anchor, load_anchors
from core.ontology.v0 import profile_for
from core.schema.resource_usage import DataRichness
from core.sweep.sweep import RejectKind, Status, sweep
from tests.core.helpers import PLAIN, block_usage, vm_usage

CAT, AV = build_catalog(), all_available()
ROOT = Path(__file__).resolve().parents[2]


class ArchitectureFirst(unittest.TestCase):          # D-GATE, section 3.1
    def test_isa_is_checked_before_variant(self):
        r = sweep(vm_usage("boulder_win", variant=dict(PLAIN, os="win")), CAT, AV)
        gate = {x.offer_ref: x.gate for x in r.rejected}
        self.assertEqual(gate["gravel"], "cpu.isa")       # fails both isa and os; isa is reported
        self.assertEqual(gate["cobble"], "variant")


class CurrentOnDemandFromTheBill(unittest.TestCase):  # D-PRICING (clarified), section 13
    def test_bill_public_on_demand_is_the_current_figure(self):
        r = sweep(vm_usage(public_list="300"), CAT, AV)
        self.assertEqual(r.current.amount, Decimal(300))
        self.assertEqual(r.current_basis, "bill_public_on_demand")
        self.assertEqual(r.catalog_current.amount, Decimal("216.00"))   # drift stays visible
        self.assertEqual(r.pricing_basis, "on_demand")

    def test_saving_is_billed_cost_times_the_snapshot_ratio(self):
        """saving = billed on-demand x (1 - candidate / current), both priced from one snapshot (rule 8)."""
        r = sweep(vm_usage(public_list="150"), CAT, AV)     # catalog says 216.00; the bill says 150
        self.assertEqual(r.current.amount, Decimal(150))    # the billed cost is never overwritten
        self.assertEqual(r.best.saving.amount, Decimal(150) * (1 - Decimal("151.2") / Decimal("216.0")))
        self.assertEqual(r.current_vs_catalog, Decimal(150) / Decimal(216))   # drift stays visible

    def test_constructed_from_catalog_only_when_the_bill_lacks_it(self):
        r = sweep(vm_usage(), CAT, AV)
        self.assertEqual(r.current_basis, "catalog_constructed")

    def test_currency_mismatch_stops_the_row(self):
        r = sweep(vm_usage(public_list="300", currency="XXX"), CAT, AV)
        self.assertEqual(r.passthrough_reason, "currency_mismatch")


class ProvenanceEffortConfidence(unittest.TestCase):  # D-PROVENANCE, D-EFFORT, D-CONFIDENCE
    def test_stamps_on_every_result(self):
        r = sweep(vm_usage(), CAT, AV)
        self.assertEqual((r.catalog_snapshot_id, r.priced_as_of), ("acme-2026-12-10", "2026-12-10"))
        self.assertTrue(r.ontology_version)

    def test_same_isa_swap_is_medium_effort_safe(self):    # restart, same image, rollback in place (K1)
        c = sweep(vm_usage(), CAT, AV).best
        self.assertEqual((c.effort, c.confidence), ("medium", "safe"))

    def test_cross_isa_is_high_effort_when_declared_very_high_when_not(self):
        c = sweep(vm_usage(assertions={"isa_compatible"}), CAT, AV).best
        self.assertEqual((c.offer_ref, c.effort, c.confidence), ("gravel", "high", "needs-review"))
        # without the assertion the twin is not emitted; it shows as a gated potential, not a saving
        r = sweep(vm_usage(), CAT, AV)
        gated = next(x for x in r.rejected if x.offer_ref == "gravel")
        self.assertEqual(gated.kind, RejectKind.NEEDS_ASSERTION)
        self.assertIsNotNone(gated.potential_saving)
        self.assertNotIn("gravel", [c.offer_ref for c in r.ranked])

    def test_addback_means_safe_not_automatic(self):   # the gp2-to-gp3 burst-band rule, expressed generically
        c = sweep(block_usage(), CAT, AV).best
        self.assertEqual((c.effort, c.confidence), ("low", "safe"))

    def test_no_addback_is_automatic_only_with_resource_level_data(self):
        l3 = sweep(block_usage(iops=100, tput=100), CAT, AV).best
        l2 = sweep(block_usage(iops=100, tput=100, richness=DataRichness.L2_ATTRIBUTES), CAT, AV).best
        self.assertEqual((l3.effort, l3.confidence), ("low", "automatic"))   # there is no `none` level
        self.assertEqual(l2.confidence, "safe")            # confidence = min(rule, richness cap)

    def test_aggregate_only_input_gets_no_twins(self):    # D-COVERAGE
        r = sweep(vm_usage(richness=DataRichness.L0_AGGREGATE), CAT, AV)
        self.assertEqual((r.status, r.passthrough_reason), (Status.PASSTHROUGH, "insufficient_detail"))


class Anchors(unittest.TestCase):                      # D-ANCHORS
    def test_every_core_class_has_an_anchor(self):
        anchors = load_anchors(ROOT / "config" / "anchors" / "core_classes.json")
        for cls in ("compute.vm", "storage.block"):
            self.assertIsNotNone(profile_for(cls))
            self.assertIn(cls, anchors)

    def test_compute_and_display_are_independent(self):
        off = {"compute.vm": Anchor(compute=False, display=True)}
        self.assertEqual(sweep(vm_usage(), CAT, AV, anchors=off).passthrough_reason, "anchor_disabled")
        hidden = {"compute.vm": Anchor(compute=True, display=False)}
        r = sweep(vm_usage(), CAT, AV, anchors=hidden)
        self.assertEqual(r.status, Status.OPTIMIZED)
        self.assertFalse(r.display)

    def test_a_class_without_an_anchor_does_not_run(self):
        self.assertEqual(sweep(vm_usage(), CAT, AV, anchors={}).passthrough_reason, "anchor_missing")


if __name__ == "__main__":
    unittest.main()


class ReconcilesToTheCent(unittest.TestCase):
    def test_float_sourced_amounts_summed_in_another_order_still_reconcile(self):
        from decimal import Decimal
        from core.coverage import Bucket, CoverageRow, ReconciliationError, reconcile
        from core.money import Money
        a, b = Decimal("56697.978747144385"), Decimal("0.0000000000000000000000012345")
        rows = [CoverageRow("a", Money(a, "USD"), Bucket.TWINNABLE), CoverageRow("b", Money(b, "USD"), Bucket.USAGE_PRICED)]
        reconcile(rows, Money(a + b + Decimal("1E-26"), "USD"))                         # sub-cent drift: fine
        with self.assertRaises(ReconciliationError):
            reconcile(rows, Money(a + b + Decimal("0.01"), "USD"))                      # a real cent: not fine
