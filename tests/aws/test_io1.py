"""io1 volumes (capacity line + provisioned-IOPS line, one resource id) judged as one bundle against gp3; io2 and gp3-performance lines named;
Intel to AMD stays `safe` (AGENTS.md section 13, D-X86-PARITY). Offline, us-east-1 slice, hand-built CUR rows."""
import csv
import unittest
from decimal import Decimal
from pathlib import Path

from adapters.aws import ebs, pipeline
from core.assertions.store import Assertion
from tests.aws.test_block_slice import Slice

ROOT = Path(__file__).resolve().parents[2]
CUR = ROOT / "tests" / "corpus" / "synthetic_month" / "fixture_cur2.csv"
D = Decimal


def cur_line(i, ut, rid, qty, cost, desc="", unit="GB-Mo"):
    return {"identity_line_item_id": f"L{i}", "line_item_line_item_type": "Usage", "line_item_product_code": "AmazonEC2",
            "line_item_usage_type": ut, "line_item_resource_id": rid, "line_item_usage_amount": str(qty),
            "line_item_unblended_cost": str(cost), "pricing_public_on_demand_cost": str(cost), "pricing_unit": unit,
            "line_item_line_item_description": desc, "product_region_code": "us-east-1",
            "line_item_usage_start_date": "2026-11-01T00:00:00Z", "line_item_usage_end_date": "2026-12-01T00:00:00Z",
            "bill_billing_period_start_date": "2026-11-01T00:00:00Z"}


class Io1(Slice):
    def bill(self, rows, assertions=()):
        f = self.tmp / f"io1-{len(list(self.tmp.iterdir()))}.csv"
        hdr = next(csv.reader(open(CUR)))
        with open(f, "w", newline="") as out:
            w = csv.DictWriter(out, fieldnames=hdr)
            w.writeheader()
            for r in rows:
                w.writerow(r)
        return pipeline.run(f, self.cat, self.anchors, assertions=list(assertions), scope={})

    def volume(self, size, iops, rid="vol-1", start=1):
        cap = D(size) * D("0.125")
        io = D(iops) * D("0.065")
        return [cur_line(start, "EBS:VolumeUsage.piops", rid, size, cap),
                cur_line(start + 1, "EBS:VolumeP-IOPS.piops", rid, iops, io, unit="IOPS-Mo")]

    def by(self, rep):
        return {r.row_id: r for r in rep.rows}


class Model(unittest.TestCase):
    def test_io1_throughput_ceiling_follows_the_published_limits(self):
        P, S = ebs.Policy.PEAK, ebs.Policy.SUSTAINED
        self.assertEqual(ebs.io1_perf(D(2000), P), (D(2000), D(500)))          # peak reached at 2,000 IOPS
        self.assertEqual(ebs.io1_perf(D(1000), P), (D(1000), D(250)))          # 256 KiB per IOPS below that
        self.assertEqual(ebs.io1_perf(D(32000), P), (D(32000), D(500)))
        self.assertEqual(ebs.io1_perf(D(48000), P), (D(48000), D(750)))        # 16 KiB per IOPS above 32,000 (AWS's own example)
        self.assertEqual(ebs.io1_perf(D(64000), P), (D(64000), D(1000)))
        self.assertEqual(ebs.io1_perf(D(3200), S), (D(3200), D(50)))           # the 16 KiB-I/O throughput, never above PEAK
        self.assertEqual(ebs.io1_perf(D(3200), ebs.Policy.BASELINE), (D(0), D(0)))

    def test_decode_names_every_volume_and_performance_line(self):
        self.assertEqual(ebs.decode_volume_usage("EBS:VolumeUsage.piops"), ("io1", ""))
        self.assertTrue(ebs.decode_volume_usage("USE1-EBS:VolumeUsage.io2")[1].startswith("aws:io2_no_equivalent"))
        self.assertEqual(ebs.decode_perf_usage("EBS:VolumeP-IOPS.piops"), ("io1", "iops"))
        self.assertEqual(ebs.decode_perf_usage("APS3-EBS:VolumeP-IOPS.gp3"), ("gp3", "iops"))
        self.assertEqual(ebs.decode_perf_usage("EBS:VolumeP-Throughput.gp3"), ("gp3", "throughput"))
        self.assertIsNone(ebs.decode_perf_usage("EBS:VolumeUsage.gp2"))


class Rows(Io1):
    def test_500_gib_3000_iops_is_one_bundle_priced_whole_against_gp3(self):
        rep = self.bill(self.volume(500, 3000))
        r = self.by(rep)["L1"]
        self.assertEqual((r.status, r.recommended, r.confidence, r.effort), ("optimized", "gp3", "safe", "low"))
        # io1: 62.50 + 195.00; gp3: 40.00 + throughput 375 x 0.04 = 15.00 (500 MiB/s ceiling, 3,000 IOPS are free)
        self.assertEqual(r.saving_low.amount.quantize(D("0.01")), D("202.50"))
        self.assertEqual(rep.headline_low.amount.quantize(D("0.01")), D("202.50"))        # counted once, on the capacity row
        self.assertIn("throughput_mibps +375", r.provenance)
        self.assertEqual(rep.coverage.input_total.amount, D("257.50"))                    # the IOPS row keeps its amount: reconciles

    def test_the_iops_line_says_where_its_saving_went(self):
        rep = self.bill(self.volume(500, 3000))
        r = self.by(rep)["L2"]
        self.assertEqual((r.status, r.reason), ("passthrough", "bundled_with_volume_row(L1)"))

    def test_the_16kib_throughput_is_a_second_figure_outside_the_headline(self):
        rep = self.bill(self.volume(500, 3000))
        r = self.by(rep)["L1"]
        self.assertEqual((r.confirm_key, r.potential_saving.amount.quantize(D("0.01"))), ("large_io_throughput_unused", D("15.00")))
        asserted = self.bill(self.volume(500, 3000), [Assertion("large_io_throughput_unused", True, "all")])
        self.assertEqual(asserted.confirmed.amount.quantize(D("0.01")), D("15.00"))
        self.assertEqual(asserted.headline_low.amount.quantize(D("0.01")), D("202.50"))

    def test_iops_above_the_gp3_baseline_are_added_back_and_priced(self):
        rep = self.bill(self.volume(1000, 20000))
        r = self.by(rep)["L1"]
        # io1: 125 + 1,300; gp3: 80 + (20,000 - 3,000) x 0.005 = 85 + throughput 375 x 0.04 = 15
        self.assertEqual(r.saving_low.amount.quantize(D("0.01")), D("1245.00"))
        self.assertIn("iops +17,000", r.provenance)

    def test_the_multi_attach_caveat_is_always_shown_and_never_blocks(self):
        r = self.by(self.bill(self.volume(500, 3000)))["L1"]
        self.assertTrue(any("MULTI_ATTACH" in c for c in r.caveats))
        self.assertEqual(r.status, "optimized")

    def test_the_largest_io1_volume_is_matched_at_its_throughput_ceiling(self):
        r = self.by(self.bill(self.volume(1280, 64000)))["L1"]
        # io1: 160 + 4,160; gp3: 102.40 + (64,000 - 3,000) x 0.005 = 305 + (1,000 - 125) x 0.04 = 35
        self.assertEqual(r.saving_low.amount.quantize(D("0.01")), D("3877.60"))
        self.assertIn("throughput up to 1,000 MiB/s", r.provenance)

    def test_missing_iops_line_and_flat_input_are_named_never_guessed(self):
        r = self.by(self.bill([self.volume(500, 3000)[0]]))["L1"]
        self.assertEqual(r.reason, "aws:io1_iops_not_on_bill")
        flat = pipeline.run(ROOT / "tests" / "corpus" / "synthetic_month" / "fixture_flat.csv", self.cat, self.anchors)
        self.assertFalse(any(x.recommended == "gp3" and x.label.endswith("piops") for x in flat.rows))

    def test_io2_and_gp3_performance_lines_are_named(self):
        rows = [cur_line(1, "EBS:VolumeUsage.io2", "vol-2", 100, 12.5), cur_line(2, "EBS:VolumeP-IOPS.io2", "vol-2", 1000, 65, unit="IOPS-Mo"),
                cur_line(3, "EBS:VolumeP-IOPS.gp3", "vol-3", 1000, 5, unit="IOPS-Mo")]
        r = self.by(self.bill(rows))
        self.assertTrue(r["L1"].reason.startswith("aws:io2_no_equivalent"))
        self.assertTrue(r["L2"].reason.startswith("aws:io2_no_equivalent"))
        self.assertEqual(r["L3"].reason, "aws:gp3_provisioned_performance_line:priced_with_its_volume")
        self.assertNotEqual(r["L3"].bucket.value, "unclassified")


class IntelToAmdStaysSafe(unittest.TestCase):
    """AGENTS.md section 13 D-X86-PARITY: Intel to AMD is `safe`, with caveats, never `needs-review`. The cross-lineage floor only removes
    candidates and adds a caveat; the only needs-review path is a per-core downgrade the customer has accepted."""
    def test_intel_to_amd_pair_that_passes_every_gate_is_safe(self):
        from tests.aws.test_compute import Base, REGION
        Base.setUpClass()
        try:
            r = Base().run_sweep("m5.xlarge")
            c = next(x for x in r.ranked if x.offer_ref.startswith("m6a.xlarge"))
            self.assertEqual(c.confidence, "safe")
            self.assertFalse(any(k.result == "lifted" for k in c.checks))
        finally:
            Base.tearDownClass()


if __name__ == "__main__":
    unittest.main()
