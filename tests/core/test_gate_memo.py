"""The sweep remembers gate outcomes per distinct source so a large bill is fast. It must never change an answer: a warm memo and a cold one agree,
different quantities and periods still price correctly, and different assertions never share an outcome."""
import dataclasses
import unittest
from decimal import Decimal

from adapters.acme.catalog import all_available, build_catalog
from core.sweep.sweep import GATE_MEMO_SIZE, sweep
from tests.core.helpers import vm_usage

AV = all_available()


def fresh(usage):
    return sweep(usage, build_catalog(), AV)


class GateMemo(unittest.TestCase):
    def test_a_warm_memo_gives_exactly_the_answer_of_a_cold_one(self):
        cat = build_catalog()
        sweep(vm_usage(), cat, AV)                                           # warm it
        for q in ({"time_hours": Decimal(100)}, {"time_hours": Decimal(720)}):
            u = dataclasses.replace(vm_usage(), meter_quantities=q)
            self.assertEqual(sweep(u, cat, AV), fresh(u))

    def test_assertions_and_evidence_are_part_of_the_key(self):
        cat = build_catalog()
        plain = sweep(vm_usage(), cat, AV)
        asserted = sweep(vm_usage(assertions={"isa_compatible"}), cat, AV)
        self.assertEqual(asserted, fresh(vm_usage(assertions={"isa_compatible"})))
        self.assertEqual(sweep(vm_usage(), cat, AV), plain)                  # and the plain one is not polluted by the asserted one
        self.assertNotEqual(plain.ranked, asserted.ranked)

    def test_a_different_source_never_reuses_another_sources_outcomes(self):
        cat = build_catalog()
        a, b = sweep(vm_usage("boulder"), cat, AV), sweep(vm_usage("cobble"), cat, AV)
        self.assertEqual(b, fresh(vm_usage("cobble")))
        self.assertNotEqual(a.rejected, b.rejected)

    def test_the_memo_is_bounded(self):
        cat = build_catalog()
        sweep(vm_usage(), cat, AV)
        self.assertLessEqual(len(cat.__dict__["_gate_memo"]), GATE_MEMO_SIZE)


if __name__ == "__main__":
    unittest.main()
