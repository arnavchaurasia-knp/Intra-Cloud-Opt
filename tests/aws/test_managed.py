"""Managed instances (RDS / Aurora, ElastiCache, OpenSearch): catalog, decode, and the same generic sweep. Offline slices of the real
us-east-1 Price List files."""
import shutil
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from adapters.aws import managed, pipeline
from adapters.aws.catalog import loader, managed as mcat
from core.anchors import load_anchors
from core.assertions.store import Assertion
from core.schema.offer import Catalog

ROOT = Path(__file__).resolve().parents[2]
FX = ROOT / "tests" / "fixtures" / "catalog_slice"
MX = FX / "managed"
HDR = "Service,Region,Custom Usage Type,Description,Usage Quantity,Cost ($)\n"
D = Decimal
USE1 = "US East (N. Virginia)"
RDS, CACHE, ES = "Amazon Relational Database Service", "Amazon ElastiCache", "Amazon OpenSearch Service"
VERSIONS = {"AmazonRDS": "20261211215908", "AmazonElastiCache": "20261210175511", "AmazonES": "20261210175508"}


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        loader.build_snapshot({"us-east-1": FX / "us-east-1.csv"}, cls.tmp / "e.duckdb", "20261209231659", {}, ROOT / "adapters/aws/catalog/overrides.json")
        mcat.build_snapshot({("AmazonRDS", "us-east-1"): MX / "rds-us-east-1.csv", ("AmazonElastiCache", "us-east-1"): MX / "cache-us-east-1.csv",
                             ("AmazonES", "us-east-1"): MX / "es-us-east-1.csv"}, VERSIONS, cls.tmp / "m.duckdb")
        cls.cat = Catalog.merge(loader.load_catalog(cls.tmp / "e.duckdb"), mcat.load_catalog(cls.tmp / "m.duckdb"))
        cls.anchors = load_anchors(pipeline.ANCHORS)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, True)

    def bill(self, rows, assertions=()):
        f = self.tmp / f"b{len(list(self.tmp.iterdir()))}.csv"
        f.write_text(HDR + "".join(",".join(f'"{c}"' for c in r) + "\n" for r in rows))
        return pipeline.run(f, self.cat, self.anchors, assertions=list(assertions), scope={})

    def rate(self, ref):
        return self.cat.get(ref, "us-east-1").meters[0].rate.amount

    def row(self, line, **kw):
        return {r.row_id: r for r in self.bill([line], **kw).rows}["F01"]


class Catalog_(Base):
    def test_vcpu_and_memory_are_the_price_lists_own_and_facts_come_from_the_hardware_family(self):
        o = self.cat.get("cache.m5.large/redis", "us-east-1")
        self.assertEqual((o.caps["cpu.logical"], o.caps["mem.gib"]), (D(2), D("6.38")))       # a node reserves memory: not the EC2 8 GiB
        self.assertEqual((o.caps["cpu.isa"], o.caps["lineage.rank"]), ("x86_64", D(5)))
        db = self.cat.get("db.m6g.large/postgresql/none/single_az/none", "us-east-1")
        self.assertEqual((db.caps["cpu.isa"], db.variant["engine"]), ("arm64", "postgresql"))

    def test_only_on_demand_instance_hours_with_a_known_licence_are_loaded(self):
        refs = {o.offer_ref for o in self.cat.offers if o.service_class == "managed.db"}
        self.assertIn("db.m5.large/sql_server/standard/single_az/included", refs)
        self.assertTrue(all(r.count("/") in (4, 5) for r in refs))      # 5 = an Aurora I/O-Optimized offer, its own config

    def test_a_catalog_merge_keeps_every_snapshot_id(self):
        self.assertIn("+aws-managed-", self.cat.snapshot_id)


class Decode(unittest.TestCase):
    def test_cur_usage_types_and_abbreviated_sizes(self):
        d = managed.decode("rds", "APS3-InstanceUsage:db.m5.16xl", "$0.1 per db.m5.16xlarge Single-AZ instance hour (or partial hour) running MariaDB")
        self.assertEqual((d.offer_ref, d.itype), ("db.m5.16xlarge/mariadb/none/single_az/none", "db.m5.16xlarge"))
        d = managed.decode("rds", "Multi-AZUsage:db.m6g.large", "$0.3 per db.m6g.large Multi-AZ instance hour (or partial hour) running PostgreSQL")
        self.assertEqual(d.offer_ref, "db.m6g.large/postgresql/none/multi_az/none")

    def test_console_text_with_no_usage_type(self):
        d = managed.decode("rds", "", "RDS db.t4g.small Multi-AZ instance hour (or partial hour) running MariaDB")
        self.assertEqual(d.offer_ref, "db.t4g.small/mariadb/none/multi_az/none")
        d = managed.decode("rds", "", "db.m5.8xlarge Single-AZ instance hour (or partial hour) running SQL Server SE (LI)")
        self.assertEqual(d.offer_ref, "db.m5.8xlarge/sql_server/standard/single_az/included")
        d = managed.decode("elasticache", "", "Gen Purpose M5.2xlarge node hour running Redis")
        self.assertEqual(d.offer_ref, "cache.m5.2xlarge/redis")
        d = managed.decode("opensearch", "", "$0.192 per r5.large.search instance hour (or partial hour) - APS3")
        self.assertEqual(d.offer_ref, "r5.large.search")

    def test_other_charges_and_unowned_licences_are_named_never_twinned(self):
        for svc, ut, desc in (
                ("rds", "APS3-HeavyUsage:db.r8g.large", "APS3-HeavyUsage:db.r8g.large (Hrs)"),
                ("rds", "", "hour per vCPU running RDS Extended Support for MySQL 5.7 in Year 3"),
                ("rds", "", "Aurora Capacity Unit hour running Aurora PostgreSQL Serverless v2"),
                ("elasticache", "APS3-ExtendedSupportYr1_Yr2-NodeUsage:cache.m5.large", "$0.13 per Hr for ExtendedSupport"),
                ("opensearch", "", "USD 0.132 hourly fee per AmazonOpenSearchService, r5.large.search instance")):
            self.assertIsInstance(managed.decode(svc, ut, desc), str, desc)
        r = managed.decode("rds", "", "db.m5.large Single-AZ instance hour (or partial hour) running Oracle EE (BYOL)")
        self.assertTrue(r.startswith("aws:managed_engine_or_licence_not_modelled"))


class Aurora(Base):
    """Aurora I/O-Optimized instances, Multi-AZ clusters, serverless and reserved lines, and the I/O-mode lever on the catalog's own rates."""
    def test_catalog_has_io_optimized_offers_as_their_own_config_and_the_rate_offers(self):
        o = self.cat.get("db.r6g.large/aurora_postgresql/none/single_az/none/io_optimized", "us-east-1")
        self.assertEqual(o.variant["config"], "io_optimized")
        self.assertEqual(self.cat.get("db.r6g.large/aurora_postgresql/none/single_az/none", "us-east-1").variant["config"], "standard")
        self.assertIsNotNone(self.cat.get("db.r6g.large/aurora_any/none/single_az/none/io_optimized", "us-east-1"))   # same rate on both engines
        self.assertEqual(self.rate("aurora_storage/aurora_postgresql/io_optimized"), D("0.225"))
        self.assertEqual(self.cat.get("db.m5d.large/postgresql/none/multi_az_cluster/none", "us-east-1").variant["deployment"], "multi_az_cluster")

    def test_decode_io_optimized_cluster_serverless_and_reserved(self):
        d = managed.decode("rds", "APS3-InstanceUsageIOOptimized:db.r8g.xl", "APS3-InstanceUsageIOOptimized:db.r8g.xl (Hrs)")
        self.assertEqual(d.offer_ref, "db.r8g.xlarge/aurora_any/none/single_az/none/io_optimized")      # no engine on the line
        d = managed.decode("rds", "", "USD 0.384 per RDS db.r6g.large IO-optimized Single-AZ instance hour (or partial hour) running Aurora PostgreSQL.")
        self.assertEqual(d.offer_ref, "db.r6g.large/aurora_postgresql/none/single_az/none/io_optimized")
        d = managed.decode("rds", "Multi-AZClusterUsage:db.m5d.large", "$0.585 per RDS db.m5d.large Multi-AZ (two readable standbys) instance hour (or partial hour) running PostgreSQL")
        self.assertEqual(d.offer_ref, "db.m5d.large/postgresql/none/multi_az_cluster/none")
        self.assertEqual(managed.decode("rds", "", "Aurora Capacity Unit hour running Aurora PostgreSQL Serverless v2"), "aws:managed_serverless_capacity")
        self.assertEqual(managed.decode("rds", "APS3-HeavyUsage:db.r8g.large", "APS3-HeavyUsage:db.r8g.large (Hrs)"), "aws:managed_reserved_commitment")

    def test_a_standard_instance_never_twins_with_an_io_optimized_one(self):
        from core.schema.resource_usage import CostSplit, DataRichness, ResourceUsage
        from core.money import Money
        from core.sweep.sweep import sweep, Availability
        ref = "db.r6g.large/aurora_postgresql/none/single_az/none"
        src = self.cat.get(ref, "us-east-1")
        u = ResourceUsage("r", "r:x", "managed.db", "us-east-1", ref, dict(src.variant), {"time_hours": D(730)},
                          CostSplit(unblended=Money(D("190"), "USD")), DataRichness.L1_LINE)
        res = sweep(u, self.cat, lambda a, b: Availability.YES, anchors=self.anchors)
        same_engine = [x for x in res.rejected if x.offer_ref.endswith("aurora_postgresql/none/single_az/none/io_optimized")]
        self.assertTrue(same_engine and all(x.gate == "variant" and "config" in x.reason for x in same_engine))
        self.assertFalse(any(c.offer_ref.endswith("/io_optimized") for c in res.ranked))

    def test_multi_az_cluster_keeps_its_deployment_and_an_arm_twin_waits_for_the_assertion(self):
        ref = "db.m5d.xlarge/postgresql/none/multi_az_cluster/none"
        line = [RDS, USE1, "Multi-AZClusterUsage:db.m5d.xlarge",
                "$x per RDS db.m5d.xlarge Multi-AZ (two readable standbys) instance hour (or partial hour) running PostgreSQL", "730",
                str((self.rate(ref) * 730).quantize(D("0.0001")))]
        rep = self.bill([line], [Assertion("engine_supports_target_class", True, "all")])
        r = {x.row_id: x for x in rep.rows}["F01"]
        self.assertEqual(r.recommended, "db.m6gd.xlarge")
        want = self.rate(ref) - self.rate("db.m6gd.xlarge/postgresql/none/multi_az_cluster/none")
        self.assertEqual(rep.confirmed.amount.quantize(D("0.01")), (want * 730).quantize(D("0.01")))

    def test_serverless_and_reserved_lines_are_named_in_the_report(self):
        r = self.bill([[RDS, USE1, "", "$0.12 per Aurora Capacity Unit hour running Aurora PostgreSQL Serverless v2", "1000", "120"],
                       [RDS, USE1, "HeavyUsage:db.r6g.large", "HeavyUsage:db.r6g.large (Hrs)", "730", "100"]])
        self.assertEqual([x.reason for x in r.rows], ["aws:managed_serverless_capacity", "aws:managed_reserved_commitment"])

    def lines(self, io="200", storage="100", instance="100", acu=None, region=USE1):
        mk = lambda ut, d, q, c: [RDS, region, ut, d, q, c]
        out = [mk("Aurora:StorageIOUsage", "$0.20 per 1 million I/O requests for Aurora PostgreSQL", "1000", io),
               mk("Aurora:StorageUsage", "$0.10 per GB-month of consumed storage for Aurora PostgreSQL", "1000", storage),
               mk("InstanceUsage:db.r6g.large", "$0.26 per RDS db.r6g.large Single-AZ instance hour (or partial hour) running Aurora PostgreSQL", "730", instance)]
        if acu:
            out.append(mk("", "$0.12 per Aurora Capacity Unit hour running Aurora PostgreSQL Serverless v2", "1000", acu))
        return out

    def test_io_mode_lever_reads_the_catalogs_own_ratios_and_says_so(self):
        rep = self.bill(self.lines())
        r = {x.row_id: x for x in rep.rows}["F01"]
        self.assertEqual((r.status, r.lever), ("optimized", "aurora_io_mode"))
        ins, sto = self.rate("db.r6g.large/aurora_postgresql/none/single_az/none/io_optimized") / self.rate("db.r6g.large/aurora_postgresql/none/single_az/none"), \
            self.rate("aurora_storage/aurora_postgresql/io_optimized") / self.rate("aurora_storage/aurora_postgresql/standard")
        self.assertEqual(r.saving_low.amount.quantize(D("0.01")), (D(400) - (D(100) * ins + D(100) * sto)).quantize(D("0.01")))
        self.assertIn("Price List rates", r.provenance)

    def test_serverless_capacity_uses_its_own_ratio(self):
        rep = self.bill(self.lines(acu="120"))
        r = {x.row_id: x for x in rep.rows}["F01"]
        acu = self.rate("aurora_acu/aurora_postgresql/io_optimized") / self.rate("aurora_acu/aurora_postgresql/standard")
        ins = self.rate("db.r6g.large/aurora_postgresql/none/single_az/none/io_optimized") / self.rate("db.r6g.large/aurora_postgresql/none/single_az/none")
        sto = self.rate("aurora_storage/aurora_postgresql/io_optimized") / self.rate("aurora_storage/aurora_postgresql/standard")
        self.assertEqual(r.saving_low.amount.quantize(D("0.01")), (D(520) - (D(100) * ins + D(100) * sto + D(120) * acu)).quantize(D("0.01")))

    def test_a_region_the_catalog_has_no_rates_for_is_shown_not_counted(self):
        rep = self.bill(self.lines(region="Europe (Ireland)"))
        r = {x.row_id: x for x in rep.rows}["F01"]
        self.assertEqual((r.status, r.confirm_key), ("gated", "region_rates_verified"))

    def test_low_io_share_means_no_finding(self):
        r = {x.row_id: x for x in self.bill(self.lines(io="2", instance="300")).rows}["F01"]
        self.assertEqual(r.lever, "")


class Rows(Base):
    def db(self, itype="db.m5.xlarge", engine="PostgreSQL", az="Single-AZ", hours=730, factor=1, ut=None, ref=None, svc=RDS):
        ref = ref or f"{itype}/{engine.lower()}/none/{az.lower().replace('-', '_')}/none"
        cost = (self.rate(ref) * hours * D(str(factor))).quantize(D("0.0001"))
        return [svc, USE1, ut or "", f"{itype} {az} instance hour (or partial hour) running {engine}", str(hours), str(cost)]

    def test_intel_move_with_no_cheaper_intel_twin_is_already_optimal_and_arm_is_a_potential(self):
        r = self.row(self.db())
        self.assertEqual(r.status, "already_optimal")              # the Intel twin costs the same
        self.assertGreater(r.potential_saving.amount, 0)
        self.assertEqual(r.confirm_key, "engine_supports_target_class")
        self.assertIn("A-ENGINE", r.assumptions)

    def test_asserted_arm_move_is_a_confirmed_subtotal_with_medium_effort_and_the_version_caveat(self):
        rep = self.bill([self.db()], [Assertion("engine_supports_target_class", True, "all")])
        r = {x.row_id: x for x in rep.rows}["F01"]
        self.assertEqual((r.status, r.recommended, r.effort), ("gated", "db.m6g.xlarge", "medium"))
        self.assertEqual(rep.headline_low.amount, 0)
        self.assertGreater(rep.confirmed.amount, 0)
        self.assertTrue(any("ENGINE_VERSION" in c for c in r.caveats))
        want = self.rate("db.m5.xlarge/postgresql/none/single_az/none") - self.rate("db.m6g.xlarge/postgresql/none/single_az/none")
        self.assertEqual(rep.confirmed.amount.quantize(D("0.01")), (want * 730).quantize(D("0.01")))

    def test_deployment_and_engine_never_change(self):
        rep = self.bill([self.db(az="Multi-AZ")], [Assertion("engine_supports_target_class", True, "all")])
        self.assertEqual({x.row_id: x for x in rep.rows}["F01"].recommended, "db.m6g.xlarge")      # the Multi-AZ price of the target
        want = self.rate("db.m5.xlarge/postgresql/none/multi_az/none") - self.rate("db.m6g.xlarge/postgresql/none/multi_az/none")
        self.assertEqual(rep.confirmed.amount.quantize(D("0.01")), (want * 730).quantize(D("0.01")))

    def test_licence_included_sql_server_has_no_arm_twin(self):
        r = self.row(self.db(engine="SQL Server SE (LI)", ref="db.m5.xlarge/sql_server/standard/single_az/included"))
        self.assertEqual((r.status, r.potential_saving), ("already_optimal", None))

    def test_burstable_source_needs_bill_evidence_before_an_always_on_twin(self):
        r = self.row(self.db("db.t3.medium"))
        self.assertIsNone(r.saving_low)                             # no CPU-credit evidence on a managed line: no upgrade offered

    def test_a_covered_line_stays_out_of_the_headline(self):
        rep = self.bill([self.db(factor="0.6")], [Assertion("engine_supports_target_class", True, "all")])
        r = {x.row_id: x for x in rep.rows}["F01"]
        self.assertEqual((r.status, r.reason), ("passthrough", "likely_covered(A-PURCHASE)"))
        self.assertEqual((rep.headline_low.amount, rep.confirmed.amount), (0, 0))

    def test_unknown_engine_is_a_named_passthrough(self):
        r = self.row([RDS, USE1, "", "db.m5.large Single-AZ instance hour (or partial hour) running Oracle EE (BYOL)", "730", "400"])
        self.assertTrue(r.reason.startswith("aws:managed_engine_or_licence_not_modelled"))

    def test_search_node_arm_twin(self):
        cost = str((self.rate("r5.xlarge.search") * 730).quantize(D("0.0001")))
        rep = self.bill([[ES, USE1, "", "$0.372 per r5.xlarge.search instance hour (or partial hour) - USE1", "730", cost]],
                        [Assertion("engine_supports_target_class", True, "all")])
        self.assertEqual({x.row_id: x for x in rep.rows}["F01"].recommended, "r6g.xlarge.search")
        self.assertGreater(rep.confirmed.amount, 0)

    def test_redis_to_valkey_uses_the_price_list_rates(self):
        cost = (self.rate("cache.m5.large/redis") * 730).quantize(D("0.0001"))
        r = self.row([CACHE, USE1, "NodeUsage:cache.m5.large", "$0.156 per Gen Purpose M5.large node hour running Redis", "730", str(cost)])
        self.assertEqual(r.lever, "cache_engine_switch")
        want = cost * (1 - self.rate("cache.m5.large/valkey") / self.rate("cache.m5.large/redis"))
        self.assertEqual(r.potential_saving.amount.quantize(D("0.01")), want.quantize(D("0.01")))
        self.assertIn("Price List", r.provenance)


if __name__ == "__main__":
    unittest.main()
