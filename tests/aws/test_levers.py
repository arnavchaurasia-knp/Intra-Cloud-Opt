"""AWS levers, customer assertions through the pipeline, the Graviton split, and the gp2 burst band. Offline (us-east-1 slice)."""
import shutil
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from adapters.aws import ebs, pipeline
from adapters.aws.catalog import loader
from core.anchors import Anchor, load_anchors
from core.assertions.store import Assertion
from core.money import Money

ROOT = Path(__file__).resolve().parents[2]
SLICE = ROOT / "tests" / "fixtures" / "catalog_slice" / "us-east-1.csv"
HDR = "Service,Region,Custom Usage Type,Description,Usage Quantity,Cost ($)\n"
D = Decimal
USE1 = "US East (N. Virginia)"
RDS, CACHE, VPC, EC2 = ("Amazon Relational Database Service", "Amazon ElastiCache", "Amazon Virtual Private Cloud",
                        "Amazon Elastic Compute Cloud")


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        loader.build_snapshot({"us-east-1": SLICE}, cls.tmp / "s.duckdb", "20261209231659", {}, ROOT / "adapters/aws/catalog/overrides.json")
        cls.cat = loader.load_catalog(cls.tmp / "s.duckdb")
        cls.anchors = load_anchors(pipeline.ANCHORS)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, True)

    def bill(self, rows, assertions=(), anchors=None):
        f = self.tmp / f"b{len(list(self.tmp.iterdir()))}.csv"
        f.write_text(HDR + "".join(",".join(f'"{c}"' for c in r) + "\n" for r in rows))
        return pipeline.run(f, self.cat, anchors or self.anchors, assertions=list(assertions), scope={})

    @staticmethod
    def by(rep):
        return {r.row_id: r for r in rep.rows}


IDLE = [VPC, USE1, "PublicIPv4:IdleAddress", "$0.005 per Idle public IPv4 address per hour", "730", "3.65"]
EXT = [RDS, USE1, "ExtendedSupport:Yr1-Yr2:PostgreSQL12", "$0.100 per vCPU-hour RDS Extended Support PostgreSQL 12", "1460", "146"]
REDIS = [CACHE, USE1, "NodeUsage:cache.r7g.large", "$0.1752 per Redis OSS cache.r7g.large instance hour", "730", "127.90"]
VALKEY = [CACHE, USE1, "NodeUsage:cache.r7g.large", "$0.1401 per Valkey cache.r7g.large instance hour", "730", "102.27"]


class Levers(Base):
    def test_idle_address_counts_in_the_headline(self):
        r = self.by(self.bill([IDLE]))["F01"]
        self.assertEqual((r.status, r.lever, r.effort), ("optimized", "idle_public_address", "very_low"))
        self.assertEqual(r.saving_low.amount, D("3.65"))

    def test_extended_support_is_a_gated_potential_then_a_confirmed_subtotal(self):
        rep = self.bill([EXT])
        r = self.by(rep)["F01"]
        self.assertEqual((r.status, r.confirm_key, r.potential_saving.amount), ("gated", "engine_upgrade_ok", D("146")))
        self.assertEqual((rep.headline_low.amount, rep.potential.amount), (0, D("146")))
        rep = self.bill([EXT], [Assertion("engine_upgrade_ok", True, "all")])
        self.assertEqual((rep.headline_low.amount, rep.confirmed.amount, rep.potential.amount), (0, D("146"), 0))

    def test_redis_to_valkey_is_20_percent_and_needs_confirmation(self):
        r = self.by(self.bill([REDIS]))["F01"]
        self.assertEqual((r.lever, r.confirm_key), ("cache_engine_switch", "engine_compat_ok"))
        self.assertEqual(r.potential_saving.amount, D("25.58"))
        self.assertEqual(self.by(self.bill([VALKEY]))["F01"].status, "passthrough")           # already on Valkey: nothing to do

    def aurora(self, region=USE1, extra=()):
        mk = lambda ut, d, q, c: [RDS, region, ut, d, q, c]
        return [mk("Aurora:StorageIOUsage", "$0.20 per 1 million Aurora Standard Storage IOs", "1000", "200"),
                mk("Aurora:StorageUsage", "$0.10 per GB-month of Aurora storage", "1000", "100"),
                mk("InstanceUsage:db.r6g.large", "$0.29 per Aurora PostgreSQL, db.r6g.large instance hour", "730", "100"), *extra]

    def test_aurora_io_mode_us_east_counts_when_io_is_the_big_cost(self):
        rep = self.bill(self.aurora())
        r = self.by(rep)["F01"]
        self.assertEqual((r.status, r.lever), ("optimized", "aurora_io_mode"))
        self.assertEqual(r.saving_low.amount, D("45"))        # 400 standard - (100 x 1.3 + 100 x 2.25)
        self.assertEqual(rep.coverage.input_total.amount, D("400"))     # the row set and amounts are untouched

    def test_aurora_io_mode_elsewhere_is_shown_not_counted(self):
        r = self.by(self.bill(self.aurora("Asia Pacific (Mumbai)")))["F01"]
        self.assertEqual((r.status, r.potential_saving.amount), ("gated", D("45")))

    def test_already_io_optimized_and_low_io_do_nothing(self):
        opt = self.aurora(extra=[[RDS, USE1, "InstanceUsageIOOptimized:db.r6g.large", "$0.377 per Aurora I/O-Optimized db.r6g.large instance hour", "1", "1"]])
        self.assertEqual(self.by(self.bill(opt))["F01"].status, "passthrough")
        low = [[RDS, USE1, "Aurora:StorageIOUsage", "$0.20 per 1 million Aurora Standard Storage IOs", "10", "2"],
               [RDS, USE1, "Aurora:StorageUsage", "$0.10 per GB-month of Aurora storage", "1000", "100"],
               [RDS, USE1, "InstanceUsage:db.r6g.large", "$0.29 per Aurora PostgreSQL, db.r6g.large instance hour", "730", "300"]]
        self.assertEqual(self.by(self.bill(low))["F01"].status, "passthrough")

    def test_anchor_off_skips_the_check_and_display_off_hides_it(self):
        off = {**self.anchors, "lever.idle_public_address": Anchor(compute=False, display=True)}
        self.assertEqual(self.by(self.bill([IDLE], anchors=off))["F01"].status, "passthrough")
        hid = {**self.anchors, "lever.idle_public_address": Anchor(compute=True, display=False)}
        self.assertEqual(self.by(self.bill([IDLE], anchors=hid))["F01"].status, "passthrough")

    def test_levers_never_change_the_reconciliation(self):
        rep = self.bill([IDLE, EXT, REDIS])
        self.assertEqual(rep.coverage.input_total.amount, D("277.55"))


class Graviton(Base):
    def line(self):
        r = self.cat.get("m5.xlarge/linux/none", "us-east-1").meters[0].rate.amount
        return [EC2, USE1, "BoxUsage:m5.xlarge", "$x per On Demand Linux m5.xlarge Instance Hour", "730", str((r * 730).quantize(D("0.0001")))]

    def test_arm_twin_is_potential_until_asserted_then_a_separate_subtotal(self):
        rep = self.bill([self.line()])
        r = self.by(rep)["F01"]
        self.assertEqual(r.status, "optimized")
        self.assertGreater(r.potential_saving.amount, 0)
        self.assertEqual(r.confirm_key, "isa_compatible")
        head = rep.headline_low.amount
        rep2 = self.bill([self.line()], [Assertion("isa_compatible", True, "all", evidence="customer sheet", asserted_by="x")])
        r2 = self.by(rep2)["F01"]
        self.assertEqual(rep2.headline_low.amount, head)          # the headline does not move: provable savings only
        self.assertGreater(rep2.confirmed.amount, 0)              # the Arm part is counted on its own
        self.assertEqual(rep2.potential.amount, 0)
        self.assertIn("effort high", r2.provenance)              # rebuild declared: high, not very_high

    def test_a_false_assertion_closes_the_gate(self):
        rep = self.bill([self.line()], [Assertion("isa_compatible", False, "all")])
        self.assertEqual(rep.confirmed.amount, 0)


class BurstBand(Base):
    def row(self, size, burst_not_needed=False):
        cur = self.cat.currency
        res = pipeline.gp2_volume(self.cat, "us-east-1", size, ebs.Policy.PEAK, self.anchors, key="v", cost=D(100))
        res_s = pipeline.gp2_volume(self.cat, "us-east-1", size, ebs.Policy.SUSTAINED, self.anchors, key="v", cost=D(100))
        return pipeline._gp2_row("v", "v", Money(D(100), cur), pipeline.Bucket.TWINNABLE, res, res_s, "prov", burst_not_needed)

    def test_171_to_250_gib_is_needs_data_and_out_of_the_headline(self):
        r = self.row(200)
        self.assertEqual((r.status, r.confirm_key, r.confidence), ("gated", "burst_not_needed", "needs-review"))
        self.assertGreater(r.potential_saving.amount, 0)
        self.assertIsNone(r.saving_low)

    def test_the_second_figure_becomes_confirmed_once_asserted(self):
        r = self.row(200, burst_not_needed=True)
        self.assertGreater(r.confirmed_saving.amount, 0)
        self.assertIsNone(r.potential_saving)

    def test_where_peak_and_sustained_agree_there_is_no_second_figure(self):
        r = self.row(500)
        self.assertEqual(r.status, "optimized")
        self.assertIsNone(r.potential_saving)


if __name__ == "__main__":
    unittest.main()
