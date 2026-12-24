import dataclasses
import unittest
from decimal import Decimal

from adapters.acme.catalog import Availability_, all_available, build_catalog
from core.money import Money
from core.sweep.sweep import Availability, Status, sweep
from tests.core.helpers import PLAIN, block_usage, vm_usage

CAT = build_catalog()
AV = all_available()


def gates(res):
    return {r.offer_ref: r.gate for r in res.rejected}


class VmSweep(unittest.TestCase):
    def test_cheapest_valid_and_every_rejection_names_its_gate(self):
        r = sweep(vm_usage(), CAT, AV)
        self.assertEqual(r.status, Status.OPTIMIZED)
        self.assertEqual([c.offer_ref for c in r.ranked], ["pebble", "cobble", "marble"])
        self.assertEqual(r.best.offer_ref, "pebble")
        self.assertNotIn("slate", [c.offer_ref for c in r.ranked])   # newest family, but dearer: price decides
        g = gates(r)
        self.assertEqual(g["gravel"], "cpu.isa")                 # arch gate first, ISA unknown-compat
        self.assertEqual(g["sand"], "cpu.logical")               # strict: exact vCPU
        self.assertEqual(g["turbo"], "class.intent")             # never compared across intent
        self.assertEqual(g["relic"], "lineage.rank")             # a step down inside one lineage
        self.assertEqual(g["quartz"], "net.baseline_gbps")       # cheaper, but less network
        self.assertEqual(g["granite"], "io.bandwidth_mbps")      # cheaper, but less storage bandwidth
        self.assertEqual(g["mica"], "cpu.physical_cores")        # same threads, half the cores
        self.assertEqual(g["spore"], "lineage.id")               # unknown lineage: not emitted
        self.assertEqual(g["boulder_byo"], "variant")            # a different licence is never a twin
        self.assertEqual(g["flutter"], "cpu.sustained_fraction")  # always-on -> burstable is a downgrade
        self.assertEqual(g["boulder_win"], "variant")
        self.assertEqual(g["cobble_win"], "variant")

    def test_assertion_lifts_isa_gate_and_caps_confidence(self):
        r = sweep(vm_usage(assertions={"isa_compatible"}), CAT, AV)
        self.assertEqual(r.best.offer_ref, "gravel")
        self.assertEqual(r.best.confidence_cap, "needs-review")

    def test_fit_profile_allows_larger_shape_strict_does_not(self):
        strict = sweep(vm_usage(), CAT, AV, "strict")
        fit = sweep(vm_usage(), CAT, AV, "fit")
        self.assertNotIn("sand", [c.offer_ref for c in strict.ranked])
        self.assertEqual(fit.best.offer_ref, "sand")

    def test_burstable_to_always_on_when_credits_are_billed(self):
        u = vm_usage("flutter", extra_meters={"burst_credit_vcpu_hours": Decimal(2880)},
                     evidence={"sustained_use_evidence"})      # set by the adapter from the credit charge on the bill
        r = sweep(u, CAT, AV)
        self.assertEqual(r.status, Status.OPTIMIZED)
        self.assertEqual(r.best.offer_ref, "pebble")
        # without credit charges a burstable box is already the cheapest valid option
        self.assertEqual(sweep(vm_usage("flutter"), CAT, AV).status, Status.ALREADY_OPTIMAL)

    def test_variant_must_match_exactly(self):
        win = dict(PLAIN, os="win")
        r = sweep(vm_usage("boulder_win", variant=win), CAT, AV)
        self.assertEqual([c.offer_ref for c in r.ranked], ["cobble_win"])
        self.assertEqual(gates(r)["cobble"], "variant")

    def test_already_optimal_is_a_real_state(self):
        r = sweep(vm_usage("turbo"), CAT, AV)
        self.assertEqual(r.status, Status.ALREADY_OPTIMAL)
        self.assertIsNone(r.best)

    def test_pipeline2_walks_down_to_an_offered_twin(self):
        av = Availability_({"pebble": Availability.NO, "cobble": Availability.YES})
        r = sweep(vm_usage(), CAT, av)
        self.assertEqual(r.best.offer_ref, "pebble")
        self.assertEqual(r.best_available.offer_ref, "cobble")
        self.assertIsNone(sweep(vm_usage(), CAT, Availability_({})).best_available)   # unknown != offered

    def test_region_is_never_moved(self):
        far = [dataclasses.replace(o, region_ref="zone_beta") if o.offer_ref == "pebble" else o for o in CAT.offers]
        r = sweep(vm_usage(), dataclasses.replace(CAT, offers=tuple(far)), AV)
        self.assertEqual([c.offer_ref for c in r.ranked], ["cobble", "marble"])

    def test_noise_floor_filters_small_wins(self):
        r = sweep(vm_usage(), CAT, AV, noise_floor=Money(Decimal(10000), "EUR"))
        self.assertEqual(r.status, Status.ALREADY_OPTIMAL)

    def test_same_pins_same_answer(self):
        first = sweep(vm_usage(), CAT, AV)
        second = sweep(vm_usage(), CAT, AV)
        self.assertEqual(first, second)

    def test_passthrough_states_carry_a_reason(self):
        u = dataclasses.replace(vm_usage(), service_class="network.unmodelled")
        self.assertEqual(sweep(u, CAT, AV).passthrough_reason, "no_class_profile")
        self.assertEqual(sweep(vm_usage("ghost"), CAT, AV).passthrough_reason, "source_offer_not_in_catalog")


class BlockSweep(unittest.TestCase):
    def test_parametric_addback_is_priced_into_the_bundle(self):
        r = sweep(block_usage(), CAT, AV)
        self.assertEqual(r.best.offer_ref, "flex_vol")
        self.assertEqual({a.dim for a in r.best.addbacks}, {"blk.iops", "blk.throughput_mibps"})
        self.assertEqual(sum(a.cost.amount for a in r.best.addbacks), Decimal("10.100"))
        self.assertLess(r.best.total, r.current)
        self.assertNotIn("mega_vol", [c.offer_ref for c in r.ranked])   # valid but dearer

    def test_addback_can_erase_the_saving(self):
        r = sweep(block_usage(size=100, iops=10000, tput=125), CAT, AV)
        self.assertEqual(r.status, Status.ALREADY_OPTIMAL)

    def test_unreachable_performance_is_rejected_not_scored(self):
        r = sweep(block_usage(iops=20000), CAT, AV)
        self.assertEqual(gates(r)["flex_vol"], "blk.iops")

    def test_size_outside_target_range_is_rejected(self):
        r = sweep(block_usage(size=20000), CAT, AV)
        self.assertEqual(gates(r)["flex_vol"], "size")


if __name__ == "__main__":
    unittest.main()


class StrictProfileShape(unittest.TestCase):
    def test_strict_is_exact_cpu_and_at_least_memory(self):
        from core.ontology.v0 import Op, vm_profile
        ops = {g.dim: g.op for g in vm_profile("strict").gates}
        self.assertEqual(ops["cpu.logical"], Op.EQ)      # vCPU stays exact
        self.assertEqual(ops["mem.gib"], Op.GE)          # D-FLOOR: never less memory, odd sizes (r4, c4) may round up
        fit = {g.dim: g.op for g in vm_profile("fit").gates}
        self.assertEqual((fit["cpu.logical"], fit["mem.gib"]), (Op.GE, Op.GE))
