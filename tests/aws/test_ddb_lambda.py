"""DynamoDB table class (both directions, per table, CUR) and Lambda on Arm, with rates read from the Price List. Offline slices of the real us-east-1 files."""
import csv
import shutil
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from adapters.aws import pipeline
from adapters.aws.catalog import managed as mcat
from core.anchors import load_anchors
from core.assertions.store import Assertion

ROOT = Path(__file__).resolve().parents[2]
MX = ROOT / "tests" / "fixtures" / "catalog_slice" / "managed"
CUR = ROOT / "tests" / "corpus" / "synthetic_month" / "fixture_cur2.csv"
D = Decimal
HDR = "Service,Region,Custom Usage Type,Description,Usage Quantity,Cost ($)\n"
T1 = "arn:aws:dynamodb:us-east-1:111122223333:table/orders"
T2 = "arn:aws:dynamodb:us-east-1:111122223333:table/hot"
T3 = "arn:aws:dynamodb:us-east-1:111122223333:table/ia-but-busy"


def cur_line(i, ut, rid, qty, cost, svc="AmazonDynamoDB", line_type="Usage", desc=""):
    return {"identity_line_item_id": f"L{i}", "line_item_line_item_type": line_type, "line_item_product_code": svc, "line_item_usage_type": ut,
            "line_item_resource_id": rid, "line_item_usage_amount": str(qty), "line_item_unblended_cost": str(cost),
            "pricing_public_on_demand_cost": str(cost), "line_item_line_item_description": desc, "product_region_code": "us-east-1",
            "line_item_usage_start_date": "2026-11-01T00:00:00Z", "line_item_usage_end_date": "2026-12-01T00:00:00Z",
            "bill_billing_period_start_date": "2026-11-01T00:00:00Z"}


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        mcat.build_snapshot({("AmazonDynamoDB", "us-east-1"): MX / "ddb-us-east-1.csv", ("AWSLambda", "us-east-1"): MX / "lambda-us-east-1.csv"},
                            {"AmazonDynamoDB": "20261210175451", "AWSLambda": "20261210235912"}, cls.tmp / "m.duckdb")
        cls.cat = mcat.load_catalog(cls.tmp / "m.duckdb")
        cls.anchors = load_anchors(pipeline.ANCHORS)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, True)

    def rate(self, ref):
        return self.cat.get(ref, "us-east-1").meters[0].rate.amount

    def cur(self, rows, assertions=()):
        f = self.tmp / f"c{len(list(self.tmp.iterdir()))}.csv"
        hdr = next(csv.reader(open(CUR)))
        with open(f, "w", newline="") as out:
            w = csv.DictWriter(out, fieldnames=hdr)
            w.writeheader()
            w.writerows(rows)
        return pipeline.run(f, self.cat, self.anchors, assertions=list(assertions), scope={})

    def flat(self, rows, assertions=()):
        f = self.tmp / f"f{len(list(self.tmp.iterdir()))}.csv"
        f.write_text(HDR + "".join(",".join(f'"{c}"' for c in r) + "\n" for r in rows))
        return pipeline.run(f, self.cat, self.anchors, assertions=list(assertions), scope={})


class Rates(Base):
    def test_the_price_list_ratios_the_levers_read(self):
        self.assertEqual(self.rate("ddb_storage/ia") / self.rate("ddb_storage/standard"), D("0.4"))             # IA storage is 60% cheaper
        for k in ("read", "write", "rcu", "wcu", "replwrite"):
            r = self.rate(f"ddb_{k}/ia") / self.rate(f"ddb_{k}/standard")
            self.assertTrue(D("1.2") < r < D("1.3"), k)                                                           # IA requests cost about 25% more
        self.assertAlmostEqual(float(self.rate("lambda_duration/arm") / self.rate("lambda_duration/x86")), 0.8, places=4)
        self.assertAlmostEqual(float(self.rate("lambda_provisioned/arm") / self.rate("lambda_provisioned/x86")), 0.8, places=4)

    def test_in_us_east_1_the_ia_prefix_is_not_mistaken_for_a_region_prefix(self):
        self.assertEqual(self.rate("ddb_storage/standard"), D("0.25"))        # a regression: IA-TimedStorage once read as the Standard row


class DynamoDb(Base):
    def lines(self):
        return [
            # T1: storage-dominant on Standard -> Standard-IA
            cur_line(1, "TimedStorage-ByteHrs", T1, 1000, "250.00"), cur_line(2, "WriteRequestUnits", T1, 100_000_000, "62.50"),
            cur_line(3, "ReadRequestUnits", T1, 200_000_000, "25.00"),
            # T2: throughput-dominant on Standard -> nothing to do
            cur_line(4, "TimedStorage-ByteHrs", T2, 10, "2.50"), cur_line(5, "WriteRequestUnits", T2, 1_000_000_000, "625.00"),
            cur_line(6, "ReadRequestUnits", T2, 2_000_000_000, "250.00"),
            # T3: on Standard-IA but throughput-dominant -> back to Standard
            cur_line(7, "IA-TimedStorage-ByteHrs", T3, 10, "1.00"), cur_line(8, "IA-WriteRequestUnits", T3, 1_000_000_000, "780.00"),
            cur_line(9, "IA-ReadRequestUnits", T3, 2_000_000_000, "310.00")]

    def test_a_storage_dominant_standard_table_moves_to_ia_and_counts_in_the_headline(self):
        rep = self.cur(self.lines())
        r = {x.row_id: x for x in rep.rows}["L1"]
        self.assertEqual((r.status, r.lever, r.confidence, r.effort), ("optimized", "dynamodb_table_class", "safe", "low"))
        # on Standard-IA: storage 100.00 + writes 78.00 + reads 31.00 = 209.00 against 337.50 billed
        self.assertEqual(r.saving_low.amount.quantize(D("0.01")), D("128.50"))
        self.assertIn("Standard-IA", r.provenance)
        self.assertTrue(any("two table class updates" in c for c in r.caveats))

    def test_a_throughput_dominant_table_is_left_alone(self):
        rep = self.cur(self.lines())
        self.assertEqual({x.row_id: x for x in rep.rows}["L4"].lever, "")
        self.assertEqual({x.row_id: x for x in rep.rows}["L5"].lever, "")

    def test_the_other_direction_is_computed_too(self):
        rep = self.cur(self.lines())
        r = {x.row_id: x for x in rep.rows}["L8"]                              # the largest line of the busy IA table carries the finding
        self.assertEqual(r.lever, "dynamodb_table_class")
        self.assertIn("Standard would cost", r.provenance)
        self.assertEqual(r.saving_low.amount.quantize(D("0.01")), D("213.50"))  # 1,091.00 billed against 877.50 on Standard
        self.assertEqual(rep.headline_low.amount.quantize(D("0.01")), D("342.00"))

    def test_reserved_capacity_and_flat_input_make_no_claim(self):
        rows = self.lines()[:3] + [cur_line(10, "HeavyUsage:ReservedCapacity", T1, 1, "10.00", desc="reserved capacity")]
        self.assertEqual(self.cur(rows).headline_low.amount, 0)
        flat = self.flat([["Amazon DynamoDB", "US East (N. Virginia)", "TimedStorage-ByteHrs", "GB-Month of storage", "1000", "250"]])
        self.assertEqual(flat.headline_low.amount, 0)                          # no per-table detail: the class is a per-table choice


class LambdaArm(Base):
    def x86(self, cost="100.00", ut="Lambda-GB-Second"):
        return ["AWS Lambda", "US East (N. Virginia)", ut, "AWS Lambda - Total Compute - US East (N. Virginia)-Tier-1", "6000000", cost]

    def test_x86_duration_is_a_potential_until_the_customer_confirms_arm_compatibility(self):
        rep = self.flat([self.x86()])
        r = {x.row_id: x for x in rep.rows}["F01"]
        self.assertEqual((r.lever, r.status, r.confirm_key), ("lambda_arm", "gated", "isa_compatible"))
        want = D(100) * (1 - self.rate("lambda_duration/arm") / self.rate("lambda_duration/x86"))
        self.assertEqual(r.potential_saving.amount.quantize(D("0.01")), want.quantize(D("0.01")))     # 20.00
        self.assertEqual((rep.headline_low.amount, rep.potential.amount.quantize(D("0.01"))), (0, D("20.00")))

    def test_asserted_it_becomes_a_separate_confirmed_subtotal_never_the_headline(self):
        rep = self.flat([self.x86()], [Assertion("isa_compatible", True, "all")])
        self.assertEqual((rep.headline_low.amount, rep.confirmed.amount.quantize(D("0.01")), rep.potential.amount), (0, D("20.00"), 0))
        r = {x.row_id: x for x in rep.rows}["F01"]
        self.assertEqual(r.effort, "high")

    def test_arm_lines_requests_and_edge_are_not_touched(self):
        rows = [self.x86(ut="Lambda-GB-Second-ARM", cost="50"), ["AWS Lambda", "US East (N. Virginia)", "Request", "AWS Lambda - Total Requests", "1000000", "0.20"],
                ["AWS Lambda", "US East (N. Virginia)", "Lambda-Edge-GB-Second", "AWS Lambda Edge - Total Compute", "100", "5"]]
        self.assertEqual(self.flat(rows).potential.amount, 0)

    def test_provisioned_concurrency_has_its_own_ratio(self):
        rep = self.flat([["AWS Lambda", "US East (N. Virginia)", "Lambda-Provisioned-GB-Second", "AWS Lambda - Total Compute (Provisioned)", "1000", "40"]])
        want = D(40) * (1 - self.rate("lambda_provisioned/arm") / self.rate("lambda_provisioned/x86"))
        self.assertEqual(rep.potential.amount.quantize(D("0.01")), want.quantize(D("0.01")))

    def test_a_savings_plan_covered_line_is_left_out(self):
        rows = [cur_line(1, "Lambda-GB-Second", "arn:aws:lambda:us-east-1:111122223333:function:f", 1, "30", svc="AWSLambda", line_type="SavingsPlanCoveredUsage")]
        self.assertEqual(self.cur(rows).potential.amount, 0)


if __name__ == "__main__":
    unittest.main()
