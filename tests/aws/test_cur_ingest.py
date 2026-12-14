"""CUR ingest: normaliser, region prefix, shape guard, per-volume exact savings, hourly aggregation."""
import csv
import unittest
from decimal import Decimal
from pathlib import Path

from adapters.aws import bill_cur, pipeline
from adapters.aws.bill import BillLine, Shape
from adapters.aws.classify import classify
from adapters.aws.normalizer import canonical_service
from adapters.aws.region import region_from_usage_type, strip_region_prefix
from core.coverage import Bucket
from tests.aws.test_block_slice import Slice

ROOT = Path(__file__).resolve().parents[2]
CUR = ROOT / "tests" / "corpus" / "synthetic_month" / "fixture_cur2.csv"
LEGACY = ROOT / "tests" / "fixtures" / "route_sniff" / "aws_cur_legacy.csv"


def line(**kw):
    base = dict(row_id="x", shape=Shape.CUR, service="", product_code=None, usage_type="", line_type="Usage",
                region_raw="", resource_id="", quantity=Decimal(0), unit="", cost=Decimal(1), public_od=None, description="")
    base.update(kw)
    return BillLine(**base)


class Normaliser(unittest.TestCase):
    def test_code_first_then_name(self):
        self.assertEqual(canonical_service(None, "AmazonEC2"), "ec2")
        self.assertEqual(canonical_service("Amazon Elastic Compute Cloud"), "ec2")
        self.assertEqual(canonical_service("Amazon Relational Database Service"), "rds")
        self.assertIsNone(canonical_service("Totally Unknown Thing"))

    def test_short_alias_needs_word_boundary(self):
        self.assertNotEqual(canonical_service("AWS Secrets Manager"), "ecs")

    def test_region_prefix(self):
        self.assertEqual(region_from_usage_type("APS3-EBS:VolumeUsage.gp3"), "ap-south-1")
        self.assertEqual(region_from_usage_type("EBS:VolumeUsage.gp3"), None)
        self.assertIsNone(region_from_usage_type("APS4-EBS:VolumeUsage.gp3"))      # ambiguous prefix: not guessed
        self.assertEqual(strip_region_prefix("USE1-BoxUsage:m5.xlarge"), "BoxUsage:m5.xlarge")
        self.assertEqual(strip_region_prefix("APS4-BoxUsage:m5.xlarge"), "APS4-BoxUsage:m5.xlarge")


class Classify(unittest.TestCase):
    def test_line_type_beats_product(self):
        self.assertEqual(classify(line(line_type="SavingsPlanNegation", product_code="AmazonEC2", usage_type="BoxUsage:m5.xlarge"))[0],
                         Bucket.COMMITMENT_LEDGER)
        self.assertEqual(classify(line(line_type="Credit", product_code="AmazonEC2", usage_type=""))[0], Bucket.ADJUSTMENTS)
        self.assertEqual(classify(line(line_type="Tax", product_code="AmazonEC2", usage_type=""))[0], Bucket.NOT_A_RESOURCE)

    def test_prefixed_usage_types_and_unknowns(self):
        self.assertEqual(classify(line(product_code="AmazonEC2", usage_type="APS3-EBS:VolumeUsage.gp2"))[0], Bucket.TWINNABLE)
        self.assertEqual(classify(line(product_code="AmazonEC2", usage_type="APS3-NatGateway-Bytes"))[0], Bucket.NETWORK_TRANSFER)
        self.assertEqual(classify(line(product_code="NoSuchCode9", usage_type="Foo"))[0], Bucket.UNCLASSIFIED)


class Shapes(unittest.TestCase):
    def test_cur2_and_legacy_headers(self):
        self.assertTrue(bill_cur.sniff(CUR))
        self.assertTrue(bill_cur.sniff(LEGACY))
        self.assertEqual(bill_cur.norm_header("lineItem/UnblendedCost"), "line_item_unblended_cost")
        self.assertEqual(bill_cur.norm_header("pricing/publicOnDemandCost"), "pricing_public_on_demand_cost")


class CurRun(Slice):
    def rep(self, path=CUR):
        return pipeline.run(path, self.cat, self.anchors)

    def test_reconciles_and_matches_fixture_expectations(self):
        rep = self.rep()
        self.assertEqual(rep.coverage.input_total.amount, Decimal("1947.06"))
        rows = {r.row_id: r for r in rep.rows}
        for rid, saving in (("C10", "1.88"), ("C11", "2.00"), ("C12", "20.00")):      # fixture_expected.csv
            self.assertEqual(rows[rid].status, "optimized")
            self.assertEqual(rows[rid].saving_low.amount.quantize(Decimal("0.01")), Decimal(saving), rid)
            self.assertEqual(rows[rid].saving_low, rows[rid].saving_high)            # exact, not a range
        self.assertEqual(rows["C13"].status, "already_optimal")
        self.assertEqual(rows["C01"].saving_low.amount.quantize(Decimal("0.001")), Decimal("14.016"))   # m5 -> m6a, fixture_expected
        self.assertEqual(rows["C02"].reason, "likely_covered(A-PURCHASE)")                               # Savings-Plan covered: out of the headline
        self.assertEqual(rep.headline_low.amount.quantize(Decimal("0.01")), Decimal("55.56"))          # 14.02 + 14.02 compute + 23.88 gp2 + 3.65 idle public address (lever)

    def test_hourly_lines_collapse_to_one_volume_with_its_true_size(self):
        hdr = next(csv.reader(open(CUR)))
        f = self.tmp / "hourly.csv"
        with open(f, "w", newline="") as out:
            w = csv.DictWriter(out, fieldnames=hdr)
            w.writeheader()
            for h in range(24):                       # a 500 GiB gp2 volume seen for one day of November
                w.writerow({"identity_line_item_id": f"H{h}", "bill_billing_period_start_date": "2026-11-01T00:00:00Z",
                            "line_item_line_item_type": "Usage", "line_item_product_code": "AmazonEC2",
                            "line_item_usage_type": "EBS:VolumeUsage.gp2", "line_item_resource_id": "vol-1",
                            "line_item_usage_start_date": f"2026-11-01T{h:02d}:00:00Z",
                            "line_item_usage_end_date": f"2026-11-01T{h:02d}:59:59Z" if False else
                            (f"2026-11-01T{h + 1:02d}:00:00Z" if h < 23 else "2026-11-02T00:00:00Z"),
                            "line_item_usage_amount": str(Decimal(500) / 720), "line_item_unblended_cost": str(Decimal(50) / 720),
                            "pricing_public_on_demand_cost": str(Decimal(50) / 720), "pricing_unit": "GB-Mo",
                            "product_region_code": "us-east-1"})
        rep = self.rep(f)
        self.assertEqual(len(rep.rows), 1)
        r = rep.rows[0]
        self.assertEqual(r.status, "optimized")
        self.assertAlmostEqual(float(r.saving_low.amount) / float(r.amount.amount), 0.10, places=6)   # 500 GiB: 45 vs 50

    def test_unknown_region_prefix_is_not_priced(self):
        hdr = next(csv.reader(open(CUR)))
        f = self.tmp / "aps4.csv"
        with open(f, "w", newline="") as out:
            w = csv.DictWriter(out, fieldnames=hdr)
            w.writeheader()
            w.writerow({"identity_line_item_id": "R1", "line_item_line_item_type": "Usage", "line_item_product_code": "AmazonEC2",
                        "line_item_usage_type": "APS4-EBS:VolumeUsage.gp2", "line_item_resource_id": "vol-9",
                        "line_item_usage_amount": "100", "line_item_unblended_cost": "10"})
        with self.assertRaises(pipeline.InputError):           # the whole bill is unpriced: the run stops (WP4 stop bar)
            self.rep(f)
        rep = pipeline.run(f, self.cat, self.anchors, scope={})   # with the bars off the row itself says why
        self.assertEqual(rep.rows[0].reason, "region_unknown")


if __name__ == "__main__":
    unittest.main()
