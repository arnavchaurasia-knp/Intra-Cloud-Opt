"""S3 levers (Reduced Redundancy above Standard, retrieval-heavy infrequent access) and idle NAT gateways. Rates from the S3 Price List slices; CUR rows by hand."""
import csv
import shutil
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from adapters.aws import pipeline
from adapters.aws.catalog import managed as mcat
from core.anchors import load_anchors

ROOT = Path(__file__).resolve().parents[2]
MX = ROOT / "tests" / "fixtures" / "catalog_slice" / "managed"
CUR = ROOT / "tests" / "corpus" / "synthetic_month" / "fixture_cur2.csv"
D = Decimal
HDR = "Service,Region,Custom Usage Type,Description,Usage Quantity,Cost ($)\n"
B1, B2, B3 = "arn:aws:s3:::cold-ish", "arn:aws:s3:::busy-archive", "arn:aws:s3:::deep"
NAT1, NAT2 = "arn:aws:ec2:us-east-1:111122223333:natgateway/nat-0idle", "arn:aws:ec2:us-east-1:111122223333:natgateway/nat-0busy"


def cur_line(i, ut, rid, qty, cost, svc="AmazonS3", desc="", line_type="Usage"):
    return {"identity_line_item_id": f"L{i}", "line_item_line_item_type": line_type, "line_item_product_code": svc, "line_item_usage_type": ut,
            "line_item_resource_id": rid, "line_item_usage_amount": str(qty), "line_item_unblended_cost": str(cost),
            "pricing_public_on_demand_cost": str(cost), "line_item_line_item_description": desc, "product_region_code": "us-east-1",
            "line_item_usage_start_date": "2026-11-01T00:00:00Z", "line_item_usage_end_date": "2026-12-01T00:00:00Z",
            "bill_billing_period_start_date": "2026-11-01T00:00:00Z"}


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        mcat.build_snapshot({("AmazonS3", "us-east-1"): MX / "s3-us-east-1.csv", ("AmazonS3", "ap-south-1"): MX / "s3-ap-south-1.csv"},
                            {"AmazonS3": "20261210175531"}, cls.tmp / "m.duckdb")
        cls.cat = mcat.load_catalog(cls.tmp / "m.duckdb")
        cls.anchors = load_anchors(pipeline.ANCHORS)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, True)

    def rate(self, ref, region="us-east-1"):
        return self.cat.get(ref, region).meters[0].rate.amount

    def cur(self, rows):
        f = self.tmp / f"c{len(list(self.tmp.iterdir()))}.csv"
        hdr = next(csv.reader(open(CUR)))
        with open(f, "w", newline="") as out:
            w = csv.DictWriter(out, fieldnames=hdr)
            w.writeheader()
            w.writerows(rows)
        return pipeline.run(f, self.cat, self.anchors, scope={})

    def flat(self, rows):
        f = self.tmp / f"f{len(list(self.tmp.iterdir()))}.csv"
        f.write_text(HDR + "".join(",".join(f'"{c}"' for c in r) + "\n" for r in rows))
        return pipeline.run(f, self.cat, self.anchors, scope={})

    def by(self, rep):
        return {r.row_id: r for r in rep.rows}


class Rates(Base):
    def test_storage_class_rates_come_from_the_price_list(self):
        self.assertEqual((self.rate("s3_storage/standard"), self.rate("s3_storage/rrs"), self.rate("s3_storage/sia")), (D("0.023"), D("0.024"), D("0.0125")))
        self.assertEqual((self.rate("s3_retrieval/sia"), self.rate("s3_retrieval/gir")), (D("0.01"), D("0.03")))
        self.assertEqual(self.rate("s3_storage/standard", "ap-south-1"), D("0.025"))        # the first tier of the storage row, per region


class Rrs(Base):
    def test_where_rrs_is_dearer_than_standard_the_gap_is_a_headline_saving(self):
        rep = self.flat([["Amazon Simple Storage Service", "US East (N. Virginia)", "TimedStorage-RRS-ByteHrs",
                          "$0.024 per GB - first 1 TB / month of storage used - Reduced Redundancy Storage", "1000", "24.00"]])
        r = self.by(rep)["F01"]
        self.assertEqual((r.status, r.lever, r.effort), ("optimized", "s3_rrs_to_standard", "high"))
        self.assertEqual(r.saving_low.amount.quantize(D("0.01")), D("1.00"))        # 24.00 x (1 - 0.023 / 0.024)

    def test_where_rrs_is_cheaper_than_standard_nothing_is_claimed(self):
        rep = self.flat([["Amazon Simple Storage Service", "Asia Pacific (Mumbai)", "APS3-TimedStorage-RRS-ByteHrs",
                          "$0.024 per GB - first 1 TB / month of storage used - Reduced Redundancy Storage", "1000", "24.00"]])
        self.assertEqual(self.by(rep)["F01"].lever, "")
        self.assertEqual(rep.headline_low.amount, 0)


class InfrequentAccess(Base):
    def bucket(self, rid, cls, gb, retrieved_gb, i=1):
        st = {"SIA": ("TimedStorage-SIA-ByteHrs", "0.0125", "Retrieval-SIA", "0.01"), "GIR": ("TimedStorage-GIR-ByteHrs", "0.004", "Retrieval-GIR", "0.03")}[cls]
        return [cur_line(i, st[0], rid, gb, D(gb) * D(st[1])), cur_line(i + 1, st[2], rid, retrieved_gb, D(retrieved_gb) * D(st[3]))]

    def test_a_bucket_retrieved_so_often_that_standard_is_cheaper_is_told_to_move_back(self):
        rep = self.cur(self.bucket(B1, "SIA", 1000, 3000))
        r = self.by(rep)["L1"]
        self.assertEqual((r.status, r.lever), ("optimized", "s3_ia_retrieval_heavy"))
        # current 12.50 + 30.00 = 42.50; the same 1,000 GB on Standard = 23.00
        self.assertEqual(r.saving_low.amount.quantize(D("0.01")), D("19.50"))
        self.assertEqual(self.by(rep)["L2"].lever, "")                       # the retrieval row keeps its amount; the finding sits on the storage row
        self.assertEqual(rep.coverage.input_total.amount, D("42.50"))

    def test_a_lightly_retrieved_bucket_is_left_alone(self):
        rep = self.cur(self.bucket(B2, "SIA", 1000, 100))                   # 12.50 + 1.00 = 13.50 < 23.00
        self.assertEqual(rep.headline_low.amount, 0)

    def test_glacier_instant_retrieval_that_is_cheaper_than_standard_stays(self):
        rep = self.cur(self.bucket(B3, "GIR", 5000, 1000))                  # 20.00 + 30.00 = 50.00 against 115.00 on Standard
        self.assertEqual(rep.headline_low.amount, 0)

    def test_very_heavy_glacier_instant_retrieval_is_caught_too(self):
        rep = self.cur(self.bucket(B3, "GIR", 100, 2000))                   # 0.40 + 60.00 against 2.30 on Standard
        self.assertEqual(self.by(rep)["L1"].saving_low.amount.quantize(D("0.01")), D("58.10"))

    def test_flat_input_has_no_bucket_detail_so_no_claim(self):
        rep = self.flat([["Amazon Simple Storage Service", "US East (N. Virginia)", "TimedStorage-SIA-ByteHrs", "GB-Month of storage used in Standard-Infrequent Access", "1000", "12.5"],
                         ["Amazon Simple Storage Service", "US East (N. Virginia)", "Retrieval-SIA", "per GB retrieved in Standard-Infrequent Access", "3000", "30"]])
        self.assertEqual(rep.headline_low.amount, 0)


class NatGateway(Base):
    def lines(self):
        return [cur_line(1, "NatGateway-Hours", NAT1, 720, "32.40", svc="AmazonEC2"), cur_line(2, "NatGateway-Bytes", NAT1, "0.2", "0.01", svc="AmazonEC2"),
                cur_line(3, "NatGateway-Hours", NAT2, 720, "32.40", svc="AmazonEC2"), cur_line(4, "NatGateway-Bytes", NAT2, 500, "22.50", svc="AmazonEC2")]

    def test_a_gateway_that_processed_no_traffic_is_a_headline_saving_of_its_hours(self):
        rep = self.cur(self.lines())
        r = self.by(rep)["L1"]
        self.assertEqual((r.status, r.lever), ("optimized", "nat_gateway_idle"))
        self.assertEqual(r.saving_low.amount, D("32.40"))
        self.assertTrue(any("standby" in c for c in r.caveats))
        self.assertEqual(rep.headline_low.amount, D("32.40"))                # only the idle one

    def test_a_gateway_with_traffic_and_a_gateway_with_no_bytes_line_are_handled_apart(self):
        rep = self.cur(self.lines())
        self.assertEqual(self.by(rep)["L3"].lever, "")
        only_hours = self.cur([cur_line(1, "NatGateway-Hours", NAT1, 720, "32.40", svc="AmazonEC2")])
        self.assertEqual(only_hours.headline_low.amount, D("32.40"))         # no bytes line at all means none processed

    def test_flat_input_has_no_per_gateway_detail_so_no_claim(self):
        rep = self.flat([["Amazon Elastic Compute Cloud", "US East (N. Virginia)", "NatGateway-Hours", "$0.045 per NAT Gateway Hour", "720", "32.40"]])
        self.assertEqual(rep.headline_low.amount, 0)


if __name__ == "__main__":
    unittest.main()
