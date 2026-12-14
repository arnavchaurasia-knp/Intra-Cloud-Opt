"""Cross-lineage floor (research note L1): lineages are never ordered by generation, so a target in another lineage must not fall below the
source on the adapter-curated era and frequency class; an unknown value rejects. Run on the toy adapter: no provider vocabulary."""
import unittest

from adapters.acme.catalog import all_available, build_catalog
from core.sweep.sweep import RejectKind, sweep
from tests.core.helpers import vm_usage

CAT, AV = build_catalog(), all_available()


def run(src):
    return sweep(vm_usage(src), CAT, AV)


def rej(res, name):
    return next(x for x in res.rejected if x.offer_ref == name)


class CrossLineage(unittest.TestCase):
    def test_a_cheaper_target_of_an_older_era_waits_for_the_customer_and_is_not_ranked(self):
        r = run("boulder")
        x = rej(r, "ash")
        self.assertEqual((x.gate, x.reason.split(":")[0], x.kind), ("era.rank", "ERA_DOWNGRADE", RejectKind.NEEDS_ASSERTION))
        self.assertIn("per_core_speed_lower_ok", x.reason)
        self.assertNotIn("ash", {c.offer_ref for c in r.ranked})
        self.assertGreater(x.potential_saving.amount, 0)               # shown as a gated potential, never counted

    def test_the_customers_assertion_lifts_the_downgrade_at_needs_review(self):
        r = sweep(vm_usage("boulder", assertions={"per_core_speed_lower_ok"}), CAT, AV)
        c = next(c for c in r.ranked if c.offer_ref == "ash")
        self.assertEqual(c.confidence, "needs-review")
        self.assertIn(("era.rank", "lifted"), {(k.dim, k.result) for k in c.checks})

    def test_an_unknown_era_is_not_liftable(self):
        r = sweep(vm_usage("boulder", assertions={"per_core_speed_lower_ok"}), CAT, AV)
        self.assertNotIn("mist", {c.offer_ref for c in r.ranked})
        self.assertEqual(rej(r, "mist").reason, "ERA_UNKNOWN")

    def test_an_equal_or_newer_era_in_another_lineage_passes_with_the_checks_recorded(self):
        c = next(c for c in run("boulder").ranked if c.offer_ref == "pebble")
        self.assertIn(("era.rank", "pass"), {(k.dim, k.result) for k in c.checks})
        self.assertIn(("cpu.freq_class", "pass"), {(k.dim, k.result) for k in c.checks})

    def test_a_missing_era_is_unknown_so_gated_not_recommended(self):
        r = run("boulder")
        x = rej(r, "mist")
        self.assertEqual((x.reason, x.kind), ("ERA_UNKNOWN", RejectKind.UNKNOWN))
        self.assertGreater(x.potential_saving.amount, 0)               # shown as a gated potential, never counted
        self.assertNotIn("mist", {c.offer_ref for c in r.ranked})

    def test_a_high_frequency_source_never_moves_to_a_standard_frequency_lineage(self):
        r = run("zephyr")
        for name in ("pebble", "cobble", "boulder"):
            x = rej(r, name)
            self.assertEqual((x.gate, x.reason.split(":")[0], x.kind), ("cpu.freq_class", "FREQ_CLASS_DOWNGRADE", RejectKind.NEEDS_ASSERTION), name)
        self.assertEqual(r.ranked, ())
        lifted = sweep(vm_usage("zephyr", assertions={"per_core_speed_lower_ok"}), CAT, AV)
        self.assertTrue(lifted.ranked)                                  # the customer accepted a lower clock class

    def test_a_standard_source_may_move_up_to_high_frequency(self):
        self.assertNotIn("zephyr", {x.offer_ref for x in run("boulder").rejected})   # valid (dearer, so not ranked); never rejected for frequency
        self.assertNotIn("FREQ_CLASS_DOWNGRADE", {x.reason for x in run("boulder").rejected})

    def test_within_one_lineage_the_generation_rule_still_decides(self):
        x = rej(run("boulder"), "relic")
        self.assertEqual((x.gate, x.reason), ("lineage.rank", "step down within the lineage"))


if __name__ == "__main__":
    unittest.main()
