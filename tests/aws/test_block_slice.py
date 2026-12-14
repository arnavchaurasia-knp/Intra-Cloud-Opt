"""Block-storage vertical slice: gp2 perf model, flat bill, sweep, report. Offline (frozen catalog slice)."""
import shutil
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from adapters.aws import bill_flat, ebs, pipeline
from adapters.aws.catalog import loader
from core.anchors import load_anchors
from core.coverage import Bucket
from core.sweep.sweep import Status

ROOT = Path(__file__).resolve().parents[2]
SLICE = ROOT / "tests" / "fixtures" / "catalog_slice" / "us-east-1.csv"
FLAT = ROOT / "tests" / "corpus" / "synthetic_month" / "fixture_flat.csv"
D = Decimal


class Slice(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        loader.build_snapshot({"us-east-1": SLICE}, cls.tmp / "s.duckdb", "20261209231659", {},
                              ROOT / "adapters/aws/catalog/overrides.json")
        cls.cat = loader.load_catalog(cls.tmp / "s.duckdb")
        cls.anchors = load_anchors(pipeline.ANCHORS)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, True)


class Gp2Model(unittest.TestCase):
    def test_documented_points(self):
        P, S = ebs.Policy.PEAK, ebs.Policy.SUSTAINED
        self.assertEqual(ebs.gp2_perf(D(100), P), (D(3000), D(128)))
        self.assertEqual(ebs.gp2_perf(D(200), P), (D(3000), D(250)))
        self.assertEqual(ebs.gp2_perf(D(2000), P), (D(6000), D(250)))
        self.assertEqual(ebs.gp2_perf(D(100000), P), (D(16000), D(250)))       # IOPS cap
        self.assertEqual(ebs.gp2_perf(D(200), S), (D(600), D(150)))
        self.assertEqual(ebs.gp2_perf(D(5), S), (D(100), D(25)))               # minimum 100 IOPS

    def test_decode(self):
        self.assertEqual(ebs.decode_volume_usage("EBS:VolumeUsage.gp2"), ("gp2", ""))
        self.assertEqual(ebs.decode_volume_usage("APS1-EBS:VolumeUsage.gp3")[0], "gp3")
        self.assertIsNone(ebs.decode_volume_usage("EBS:VolumeUsage.gp3a")[0])
        self.assertIsNone(ebs.decode_volume_usage("EBS:SnapshotUsage")[0])


class KnownSizeVolumes(Slice):
    """K2 section 2 table, us-east-1, PEAK policy: derived by the generic sweep, not hand-coded."""
    def saving(self, size, policy=ebs.Policy.PEAK):
        r = pipeline.gp2_volume(self.cat, "us-east-1", size, policy, self.anchors)
        return r, (r.best.saving_ratio if r.best else D(0))

    def test_peak_wins_at_500_with_matched_dials(self):
        r, ratio = self.saving(500)
        self.assertEqual(r.status, Status.OPTIMIZED)
        self.assertEqual(r.best.offer_ref, "gp3")
        self.assertAlmostEqual(float(ratio), 0.10, places=6)                   # 45.00 vs 50.00
        self.assertEqual([a.dim for a in r.best.addbacks], ["blk.throughput_mibps"])
        self.assertEqual(r.best.confidence, "safe")                            # add-back caps below `automatic`

    def test_peak_burst_band_is_not_a_saving(self):
        for size in (3, 171, 200):
            r, _ = self.saving(size)
            self.assertEqual(r.status, Status.ALREADY_OPTIMAL, size)           # gp3 dearer than gp2 when matched to peak

    def test_sustained_never_loses(self):
        for size in (1, 6, 100, 200, 333, 1000, 5334, 16384):
            self.assertGreater(self.saving(size, ebs.Policy.SUSTAINED)[1], D("0.049"), size)

    def test_unknown_facts_never_recommend_hdd(self):
        r, _ = self.saving(500)
        offered = {c.offer_ref for c in r.ranked}
        self.assertNotIn("st1", offered)
        self.assertNotIn("sc1", offered)


def rows_by_id(rep):
    return {r.row_id: r for r in rep.rows}


class FlatBill(Slice):
    def report(self):
        return pipeline.run(FLAT, self.cat, self.anchors)

    def test_reconciles_to_input_total(self):
        rep = self.report()
        self.assertEqual(rep.coverage.input_total.amount, D("1947.06"))
        self.assertEqual(len(rep.rows), 34)
        self.assertEqual(sum((r.amount.amount for r in rep.rows), D(0)), D("1947.06"))

    def test_gp2_is_a_range_and_gp3_is_already_optimal(self):
        rows = {r.row_id: r for r in self.report().rows}
        gp2, gp3 = rows["F09"], rows["F10"]
        self.assertEqual(gp2.status, "optimized")
        self.assertLess(gp2.saving_low.amount, gp2.saving_high.amount)
        self.assertAlmostEqual(float(gp2.saving_high.amount), 49.0, places=2)   # 20% of 245
        self.assertEqual(gp2.saving_low.amount, 0)             # PEAK-safe floor: a 171-250 GiB volume saves nothing, so nothing counts
        self.assertEqual(gp2.confidence, "needs-review")
        self.assertIn("A-SIZE", gp2.provenance)
        self.assertEqual(gp3.status, "already_optimal")

    def test_nothing_unclassified_and_unmodelled_is_named(self):
        rows = {r.row_id: r for r in self.report().rows}
        self.assertTrue(all(r.bucket is not Bucket.UNCLASSIFIED for r in rows.values()))
        self.assertEqual(rows["F12"].reason, "aws:volume_type_not_modelled:gp3a")   # never silently treated as gp3
        self.assertEqual(rows["F08"].status, "optimized")                           # Windows m5.xlarge: now a real compute twin
        self.assertEqual(rows["F06"].reason, "aws:compute_credits")                 # credit line: named, bundled or evidence only

    def test_headline_is_only_provable_rows(self):
        rep = self.report()
        won = [r for r in rep.rows if r.status == "optimized"]
        self.assertEqual(rep.headline_low.amount, sum((r.saving_low.amount for r in won), D(0)))
        self.assertEqual(rep.headline_high.amount, sum((r.saving_high.amount for r in won), D(0)))
        self.assertEqual(rows_by_id(rep)["F09"].status, "optimized")                # the gp2 range is in the headline

    def test_unrecognised_input_stops(self):
        bad = self.tmp / "bad.csv"
        bad.write_text("a,b,c\n1,2,3\n")
        with self.assertRaises(pipeline.InputError):
            pipeline.run(bad, self.cat, self.anchors)

    def test_discounted_line_is_left_out(self):
        f = self.tmp / "disc.csv"
        f.write_text("Service,Region,Custom Usage Type,Description,Usage Quantity,Cost ($)\n"
                     "Amazon Elastic Compute Cloud,US East (N. Virginia),EBS:VolumeUsage.gp2,x,1000,70.00\n")
        row = pipeline.run(f, self.cat, self.anchors).rows[0]
        self.assertEqual(row.status, "passthrough")
        self.assertIn("A-BASIS", row.reason)


if __name__ == "__main__":
    unittest.main()
