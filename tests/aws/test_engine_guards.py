"""Guards on what reaches a customer: a locked lever never erases a counted saving, a non-USD bill is refused, and a named
assertions or parameters file either takes effect or stops the run."""
import json
import tempfile
import unittest
from decimal import Decimal as D
from pathlib import Path
from unittest import mock

from adapters.aws import bill_cur, bill_pdf, bill_table, pipeline
from core.levers import registry as levers
from core.money import Money
from core.report import report as rpt


def usd(x):
    return Money(D(x), "USD")


class LeverOverCountedSaving(unittest.TestCase):
    LEVER = levers.Lever("cache_engine_switch", "Valkey", levers.LeverKind.__members__[next(iter(levers.LeverKind.__members__))],
                         "a", "low", confirm_key="engine_compat_ok")

    def apply(self, saving, placement):
        base = rpt.ReportRow("F01", "redis", usd("100"), rpt.Bucket.TWINNABLE, "optimized", recommended="cache.r5.large",
                             saving_low=usd("20"), saving_high=usd("20"))
        line = type("L", (), {"resource_id": ""})()
        return pipeline._add_over_counted(base, levers.Finding("cache_engine_switch", "F01", "c", usd(saving)), self.LEVER, placement, line, "why")

    def test_counted_saving_stays_and_only_the_extra_is_offered(self):
        r = self.apply("25", levers.Placement.POTENTIAL)
        self.assertEqual((r.status, r.saving_low, r.recommended), ("optimized", usd("20"), "cache.r5.large"))
        self.assertEqual((r.potential_saving, r.confirm_key), (usd("5"), "engine_compat_ok"))

    def test_confirmed_extra(self):
        r = self.apply("25", levers.Placement.CONFIRMED)
        self.assertEqual((r.status, r.saving_low, r.confirmed_saving), ("optimized", usd("20"), usd("5")))

    def test_smaller_lever_is_only_an_alternative(self):
        r = self.apply("15", levers.Placement.POTENTIAL)
        self.assertEqual((r.saving_low, r.potential_saving, len(r.alternatives)), (usd("20"), None, 1))


class Currency(unittest.TestCase):
    def file(self, text):
        f = Path(tempfile.mkdtemp()) / "b.csv"
        f.write_text(text, encoding="utf-8")
        return f

    def test_cur_in_inr_is_refused(self):
        with self.assertRaisesRegex(bill_cur.CurrencyError, "INR"):
            bill_cur.parse(self.file("identity_line_item_id,line_item_currency_code\nC1,INR\n"))

    def test_table_named_or_marked_in_another_currency_is_refused(self):
        for head, row in ((["description", "cost_inr"], ["x", "1"]), (["description", "cost", "currency"], ["x", "1", "EUR"]),
                          (["description", "cost"], ["x", "₹1"])):
            with self.assertRaises(bill_table.TableError):
                bill_table._require_usd(head, [row])
        bill_table._require_usd(["description", "cost_usd", "currency"], [["x", "1", "USD"]])


class PdfCoveredUsage(unittest.TestCase):
    USAGE = "$0.34 per On Demand Linux c5.2xlarge Instance Hour 1,000 Hrs USD 340.00"

    def parse(self, *body, total="340.00"):
        page = ["Amazon Web Services India Private Limited (1) Total pre-tax USD " + total, "Amazon Elastic Compute Cloud USD 340.00",
                "Asia Pacific (Mumbai) USD 340.00", *body]
        with mock.patch.object(bill_pdf, "_pages", lambda _: [page]):
            return [(l.line_type, l.quantity, l.cost) for l in bill_pdf.parse(Path("x.pdf"))[0] if l.row_id != "P-ADJ"]

    def test_fully_covered_line_is_marked(self):
        got = self.parse(self.USAGE, "c5.2xlarge Linux instance usage covered by Compute Savings Plans 1,000 Hrs (USD 340.00)")
        self.assertEqual(got, [("SavingsPlanCoveredUsage", D("1000"), D("340.00"))])

    def test_partly_covered_line_is_split(self):
        got = self.parse(self.USAGE, "c5.2xlarge Linux instance usage covered by Compute Savings Plans 750 Hrs (USD 255.00)")
        self.assertEqual(got, [("SavingsPlanCoveredUsage", D("750"), D("255.00")), ("Usage", D("250"), D("85.00"))])

    def test_cover_line_with_no_usage_line_stops(self):
        with self.assertRaises(bill_pdf.PdfError):
            self.parse(self.USAGE, "m5.large Linux instance usage covered by Compute Savings Plans 10 Hrs (USD 1.00)")


class FactsFiles(unittest.TestCase):
    def load(self, kind, doc):
        f = Path(tempfile.mkdtemp()) / "f.json"
        f.write_text(json.dumps(doc))
        return pipeline.load_facts(str(f), None) if kind == "assertions" else pipeline.load_facts(None, str(f))

    def test_good_files_load(self):
        self.assertEqual(len(self.load("assertions", {"assertions": [{"key": "isa_compatible", "value": True, "scope_kind": "all"}]})[0]), 1)
        self.assertEqual(len(self.load("parameters", {"parameters": [{"key": "s3_cold_fraction", "value": "0.4"}]})[1]), 1)

    def test_bad_files_stop_the_run(self):
        a = {"key": "isa_compatible", "value": True, "scope_kind": "all"}
        bad = [("assertions", {"assertions": [a | {"key": "isa_compatable"}]}), ("assertions", {"assertion": [a]}),
               ("assertions", {"assertions": [a | {"scope_kind": "group"}]}), ("assertions", {"assertions": [a | {"asserted_at": "2999-01-01"}]}),
               ("parameters", {"parameters": [{"key": "s3_cold_fraction", "value": "40"}]}),
               ("parameters", {"parameters": [{"key": "s3_cold", "value": "0.4"}]})]
        for kind, doc in bad:
            with self.subTest(doc=doc), self.assertRaises(pipeline.InputError):
                self.load(kind, doc)
        with self.assertRaises(pipeline.InputError):
            pipeline.load_facts("/nonexistent.json", None)

    def test_every_lever_confirm_key_is_accepted(self):
        from adapters.aws.levers import LEVERS
        self.assertLessEqual({l.confirm_key for l in LEVERS.values() if l.confirm_key}, pipeline.ASSERTION_KEYS)


if __name__ == "__main__":
    unittest.main()
