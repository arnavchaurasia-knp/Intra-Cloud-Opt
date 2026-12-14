"""Numeric assumption parameters (cur-web pattern): domains, scope precedence, conservative tie-break, expiry, no defaults."""
import tempfile
import unittest
from datetime import datetime, timezone
from decimal import Decimal as D
from pathlib import Path

from core.assume import parameters as P

NOW = datetime(2026, 12, 14, tzinfo=timezone.utc)
CTX = {"resource": "r1", "group": "g1", "region": "x1", "account": "a1"}
REG = {"share": P.Parameter("share", "a share", "share", D(0), D(1), "meaning")}


def V(value, kind="all", sid="*", **kw):
    return P.ParameterValue("share", D(str(value)), kind, sid, **kw)


class Parameters(unittest.TestCase):
    def test_a_value_outside_its_domain_never_reaches_a_lever(self):
        for bad in ("-0.1", "1.01", "abc"):
            with self.assertRaises((ValueError, ArithmeticError)):
                P.validate(REG, "share", bad)
        with self.assertRaises(ValueError):
            P.validate(REG, "nope", "0.5")
        self.assertEqual(P.validate(REG, "share", "0.3"), D("0.3"))

    def test_nothing_is_resolved_when_nothing_was_supplied(self):
        self.assertIsNone(P.resolve([], "share", CTX, NOW))                      # no default exists
        self.assertIsNone(P.resolve([V("0.5", "resource", "other")], "share", CTX, NOW))

    def test_most_specific_scope_wins_and_equal_scope_takes_the_smaller_value(self):
        self.assertEqual(P.resolve([V("0.9"), V("0.2", "region", "x1")], "share", CTX, NOW).value, D("0.2"))
        self.assertEqual(P.resolve([V("0.2", "region", "x1"), V("0.7", "resource", "r1")], "share", CTX, NOW).value, D("0.7"))
        self.assertEqual(P.resolve([V("0.6", "region", "x1"), V("0.4", "region", "x1")], "share", CTX, NOW).value, D("0.4"))

    def test_expired_and_future_values_are_ignored(self):
        self.assertIsNone(P.resolve([V("0.5", expires_at="2026-12-01T00:00:00Z")], "share", CTX, NOW))
        self.assertIsNone(P.resolve([V("0.5", set_at="2027-01-01T00:00:00Z")], "share", CTX, NOW))

    def test_store_validates_round_trips_and_a_missing_file_is_empty(self):
        f = Path(tempfile.mkdtemp()) / "p.json"
        self.assertEqual(P.load(f), [])
        P.add(f, REG, V("0.25", set_by="x", evidence="vpc flow logs"))
        got = P.load(f)
        self.assertEqual((got[0].value, got[0].evidence), (D("0.25"), "vpc flow logs"))
        with self.assertRaises(ValueError):
            P.add(f, REG, V("2"))
        self.assertEqual(len(P.load(f)), 1)                                      # the bad one was not stored

    def test_the_stamp_names_who_when_and_on_what_evidence(self):
        s = P.stamp(V("0.3", "region", "x1", set_by="ops", set_at="2026-12-14T09:00:00Z", evidence="flow logs"))
        self.assertIn("share = 0.3", s)
        for part in ("ops", "2026-12-14", "region:x1", "flow logs"):
            self.assertIn(part, s)

    def test_a_bad_scope_is_refused(self):
        with self.assertRaises(ValueError):
            V("0.5", "planet")


if __name__ == "__main__":
    unittest.main()
