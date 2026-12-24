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


class ColdTiering(Base):
    """Owner decision 2026-12-14: cold-data tiering is an UPPER BOUND, customer-confirmed, on its own line, never the headline."""
    def std(self, cost="23.00", gb="1000", region="US East (N. Virginia)", ut="TimedStorage-ByteHrs",
            desc="$0.023 per GB - first 50 TB / month of storage used"):
        return ["Amazon Simple Storage Service", region, ut, desc, gb, cost]

    def test_standard_storage_gets_a_ceiling_on_its_own_line_and_never_the_headline(self):
        rep = self.flat([self.std()])
        r = self.by(rep)["F01"]
        want = (D("23.00") * (1 - self.rate("s3_storage/sia") / self.rate("s3_storage/standard"))).quantize(D("0.01"))      # 23.00 x (1 - 0.0125 / 0.023)
        self.assertEqual((r.status, r.lever, r.upper_bound, r.confirm_key), ("gated", "s3_cold_tiering", True, "s3_data_infrequently_accessed"))
        self.assertEqual(r.potential_saving.amount.quantize(D("0.01")), want)
        self.assertEqual((rep.headline_low.amount, rep.potential.amount, rep.potential_upper.amount.quantize(D("0.01"))), (0, 0, want))
        self.assertIn("UPPER BOUND", r.provenance)

    def test_the_assertion_moves_it_to_the_confirmed_upper_line_not_to_the_confirmed_subtotal(self):
        from core.assertions.store import Assertion
        f = self.tmp / "asserted.csv"
        f.write_text(HDR + ",".join(f'"{c}"' for c in self.std()) + "\n")
        rep = pipeline.run(f, self.cat, self.anchors, assertions=[Assertion("s3_data_infrequently_accessed", True, "all")], scope={})
        self.assertEqual((rep.headline_low.amount, rep.confirmed.amount, rep.potential_upper.amount), (0, 0, 0))
        self.assertGreater(rep.confirmed_upper.amount, 0)

    def test_text_and_html_say_upper_bound(self):
        from core.report import report as rpt
        rep = self.flat([self.std()])
        self.assertIn("UPPER BOUND", rpt.render_text(rep))
        self.assertIn("a ceiling", rpt.render_html(rep))

    def test_only_standard_storage_is_a_candidate(self):
        for ut, desc in (("TimedStorage-SIA-ByteHrs", "$0.0125 per GB-Month of storage used in Standard-Infrequent Access"),
                         ("TimedStorage-GIR-ByteHrs", "$0.004 per GB-Month of storage used in Glacier Instant Retrieval"),
                         ("TimedStorage-RRS-ByteHrs", "$0.024 per GB - first 1 TB / month of storage used - Reduced Redundancy Storage"),
                         ("TagStorage-TagHrs", "$0.01 per 10,000 tags per month"),
                         ("Requests-Tier1", "$0.005 per 1,000 PUT, COPY, POST, or LIST requests")):
            self.assertEqual(self.by(self.flat([self.std(ut=ut, desc=desc)]))["F01"].lever == "s3_cold_tiering", False, ut)

    def test_console_and_label_wording_is_recognised_and_a_region_without_rates_is_not_claimed(self):
        self.assertEqual(self.by(self.flat([["Amazon Simple Storage Service", "Asia Pacific (Mumbai)", "APS3-TimedStorage-ByteHrs",
                                             "GB-Mo of Storage in Standard", "1000", "25.00"]]))["F01"].lever, "s3_cold_tiering")
        self.assertEqual(self.by(self.flat([["Amazon Simple Storage Service", "Asia Pacific (Tokyo)", "APN1-TimedStorage-ByteHrs",
                                             "GB-Mo of Storage in Standard", "1000", "25.00"]]))["F01"].lever, "")          # no Tokyo rates in this snapshot

    def test_per_bucket_cur_lines_each_get_a_ceiling(self):
        rep = self.cur([cur_line(1, "TimedStorage-ByteHrs", B1, 1000, "23.00"), cur_line(2, "TimedStorage-ByteHrs", B2, 2000, "46.00")])
        self.assertEqual({r.lever for r in rep.rows}, {"s3_cold_tiering"})
        self.assertEqual(rep.potential_upper.amount.quantize(D("0.01")), D("31.50"))                                   # 69.00 x (1 - 0.0125 / 0.023)


class SuppliedAssumptions(Base):
    """cur-web pattern: a numeric assumption has no default; the lever shows nothing until one is supplied, then names it on the row."""
    def nat_bytes(self):
        return ["Amazon Elastic Compute Cloud", "US East (N. Virginia)", "NatGateway-Bytes", "GB Data Processed by NAT Gateways", "10000", "450.00"]

    def std(self):
        return ["Amazon Simple Storage Service", "US East (N. Virginia)", "TimedStorage-ByteHrs", "$0.023 per GB - first 50 TB / month of storage used", "1000", "23.00"]

    def run_with(self, rows, values):
        f = self.tmp / f"p{len(list(self.tmp.iterdir()))}.csv"
        f.write_text(HDR + "".join(",".join(f'"{c}"' for c in r) + "\n" for r in rows))
        return pipeline.run(f, self.cat, self.anchors, parameters=values, scope={})

    def pv(self, key, value, **kw):
        from core.assume.parameters import ParameterValue
        return ParameterValue(key, D(str(value)), set_by="ops", set_at="2026-12-01T00:00:00Z", evidence="flow-log sample", **kw)

    def test_without_a_value_the_nat_endpoint_lever_shows_nothing(self):
        rep = self.run_with([self.nat_bytes()], [])
        self.assertEqual((self.by(rep)["F01"].lever, rep.confirmed.amount, rep.potential.amount), ("", 0, 0))

    def test_with_a_share_it_is_a_stamped_confirmed_estimate_never_the_headline(self):
        rep = self.run_with([self.nat_bytes()], [self.pv("nat_gateway_endpoint_share", "0.3")])
        r = self.by(rep)["F01"]
        self.assertEqual((r.status, r.lever), ("gated", "nat_gateway_endpoint"))
        self.assertEqual(r.confirmed_saving.amount.quantize(D("0.01")), D("135.00"))               # 450.00 x 0.3
        self.assertEqual((rep.headline_low.amount, rep.confirmed.amount.quantize(D("0.01"))), (0, D("135.00")))
        self.assertIn("assumption nat_gateway_endpoint_share = 0.3", r.provenance)
        self.assertIn("ops", r.provenance)
        self.assertEqual({u.assumption.id for u in rep.assumptions_used}, {"P-NAT-ENDPOINT-SHARE"})

    def test_a_zero_share_claims_nothing_and_scope_narrows_the_value(self):
        self.assertEqual(self.run_with([self.nat_bytes()], [self.pv("nat_gateway_endpoint_share", "0")]).confirmed.amount, 0)
        rep = self.run_with([self.nat_bytes()], [self.pv("nat_gateway_endpoint_share", "0.9"),
                                                 self.pv("nat_gateway_endpoint_share", "0.1", scope_kind="region", scope_id="us-east-1")])
        self.assertEqual(rep.confirmed.amount.quantize(D("0.01")), D("45.00"))                      # the region-scoped value wins

    def test_a_cold_fraction_replaces_the_ceiling_with_an_estimate(self):
        ceiling = self.run_with([self.std()], [])
        self.assertGreater(ceiling.potential_upper.amount, 0)
        rep = self.run_with([self.std()], [self.pv("s3_cold_fraction", "0.4")])
        r = self.by(rep)["F01"]
        self.assertEqual((r.lever, r.upper_bound), ("s3_cold_estimate", False))
        self.assertEqual(rep.potential_upper.amount, 0)                                            # one winner per component: no ceiling beside it
        self.assertEqual(rep.confirmed.amount.quantize(D("0.01")), (ceiling.potential_upper.amount * D("0.4")).quantize(D("0.01")))
        self.assertIn("P-S3-COLD-FRACTION", {u.assumption.id for u in rep.assumptions_used})


if __name__ == "__main__":
    unittest.main()
