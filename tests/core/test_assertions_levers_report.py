"""Core, neutral: assertion precedence (K3), lever placement (D-LEVERS), report subtotals, significance, assumptions, bars."""
import unittest
from datetime import datetime, timezone
from decimal import Decimal

from core.assertions.store import Assertion, asserted_keys, resolve
from core.assume.register import Assumption, Bias, summarize
from core.coverage import Bucket
from core.levers.registry import Finding, Lever, LeverKind, Placement, place
from core.money import Money
from core.report import report as rpt

NOW = datetime(2026, 12, 14, tzinfo=timezone.utc)
CTX = {"resource": "r1", "group": "g1", "region": "x1", "account": "a1"}
D = Decimal


def A(key, value, kind, sid="*", **kw):
    return Assertion(key, value, kind, sid, **kw)


class Assertions(unittest.TestCase):
    def test_absent_and_unknown_do_not_lift(self):
        self.assertIsNone(resolve([], "k", CTX, NOW))
        self.assertEqual(asserted_keys([A("k", None, "all")], CTX, NOW), frozenset())

    def test_most_specific_scope_wins(self):
        recs = [A("k", False, "account", "a1"), A("k", True, "resource", "r1")]
        self.assertIs(resolve(recs, "k", CTX, NOW), True)
        recs = [A("k", True, "all"), A("k", False, "group", "g1")]
        self.assertIs(resolve(recs, "k", CTX, NOW), False)

    def test_false_or_unknown_beats_true_at_equal_scope(self):
        self.assertIs(resolve([A("k", True, "region", "x1"), A("k", False, "region", "x1")], "k", CTX, NOW), False)
        self.assertIsNone(resolve([A("k", True, "region", "x1"), A("k", None, "region", "x1")], "k", CTX, NOW))

    def test_scope_must_match_and_expiry_is_respected(self):
        self.assertIsNone(resolve([A("k", True, "resource", "other")], "k", CTX, NOW))
        self.assertIsNone(resolve([A("k", True, "all", expires_at="2026-12-01T00:00:00Z")], "k", CTX, NOW))
        self.assertIs(resolve([A("k", True, "all", expires_at="2027-01-01T00:00:00Z")], "k", CTX, NOW), True)
        self.assertIsNone(resolve([A("k", True, "all", asserted_at="2027-01-01T00:00:00Z")], "k", CTX, NOW))

    def test_file_store_round_trips_and_a_missing_file_is_empty(self):
        import tempfile
        from pathlib import Path
        from core.assertions import store
        f = Path(tempfile.mkdtemp()) / "a.json"
        self.assertEqual(store.load(f), [])
        store.add(f, A("k", True, "resource", "r1", evidence="sheet", asserted_by="x"))
        store.add(f, A("k", None, "all"))
        got = store.load(f)
        self.assertEqual((len(got), got[0].evidence, got[1].value), (2, "sheet", None))

    def test_bad_scope_is_refused(self):
        with self.assertRaises(ValueError):
            A("k", True, "planet")


LV = {"a": Lever("a", "A", LeverKind.BILL_EVIDENCE, "x", "low"),
      "b": Lever("b", "B", LeverKind.CUSTOMER_CONFIRMATION, "x", "high", confirm_key="ok")}


def F(lever, comp, amount, row="r", verified=True):
    return Finding(lever, row, comp, Money(D(amount), "XXX"), verified=verified)


class Levers(unittest.TestCase):
    def test_one_winner_per_component_others_not_additive(self):
        out = place([F("a", "c", 5), F("b", "c", 9)], LV)
        by = {p.finding.lever_id: p.placement for p in out}
        self.assertEqual(by["b"], Placement.POTENTIAL)          # the bigger finding wins the component
        self.assertEqual(by["a"], Placement.ALTERNATIVE)

    def test_headline_only_without_a_confirm_key_and_when_verified(self):
        self.assertEqual(place([F("a", "c", 5)], LV)[0].placement, Placement.HEADLINE)
        self.assertEqual(place([F("a", "c", 5, verified=False)], LV)[0].placement, Placement.POTENTIAL)

    def test_confirm_key_moves_it_to_its_own_subtotal(self):
        self.assertEqual(place([F("b", "c", 5)], LV)[0].placement, Placement.POTENTIAL)
        self.assertEqual(place([F("b", "c", 5)], LV, {"r": frozenset({"ok"})})[0].placement, Placement.CONFIRMED)
        self.assertEqual(place([F("b", "c", 5, verified=False)], LV, {"r": frozenset({"ok"})})[0].placement, Placement.POTENTIAL)


REG = {"A-1": Assumption("A-1", "a fact", "a default", Bias.OVERSTATES)}


def row(rid, amount, status="passthrough", reason="", **kw):
    return rpt.ReportRow(rid, rid, Money(D(amount), "XXX"), Bucket.TWINNABLE, status, reason, **kw)


class ReportExtensions(unittest.TestCase):
    def build(self, rows, total, **kw):
        return rpt.build(rows, Money(D(total), "XXX"), "snap", "2026-12-14", registry=REG,
                         scope={"significant_saving_share": "0.05", "partial_unpriced_share": "0.10"}, **kw)

    def test_subtotals_are_separate_and_never_in_the_headline(self):
        m = lambda x: Money(D(x), "XXX")
        rep = self.build([row("1", 100, "optimized", saving_low=m(6), saving_high=m(6), confirmed_saving=m(3)),
                          row("2", 100, "gated", potential_saving=m(40), confirm_key="k")], 200)
        self.assertEqual(rep.headline_low.amount, 6)
        self.assertEqual(rep.confirmed.amount, 3)
        self.assertEqual(rep.potential.amount, 40)

    def test_significance_bar(self):
        m = lambda x: Money(D(x), "XXX")
        hit = self.build([row("1", 100, "optimized", saving_low=m(5), saving_high=m(5))], 100)
        miss = self.build([row("1", 100, "optimized", saving_low=m("4.99"), saving_high=m("4.99"))], 100)
        self.assertTrue(hit.significant)
        self.assertFalse(miss.significant)

    def test_assumptions_block_counts_rows_and_refuses_unknown_ids(self):
        rep = self.build([row("1", 10, assumptions=("A-1",)), row("2", 30, assumptions=("A-1",)), row("3", 60)], 100)
        self.assertEqual((rep.assumptions_used[0].rows, rep.assumptions_used[0].amount), (2, 40))
        with self.assertRaises(KeyError):
            summarize([(("A-9",), D(1))], REG)

    def test_partial_run_above_the_bar(self):
        rep = self.build([row("1", 85), row("2", 15, reason="region_unknown")], 100, unresolved_reasons=frozenset({"region_unknown"}))
        self.assertEqual(rep.run_status, "partial")
        self.assertEqual(rep.unpriced_share, D("0.15"))


if __name__ == "__main__":
    unittest.main()
