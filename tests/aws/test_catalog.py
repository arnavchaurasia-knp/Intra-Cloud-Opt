"""M2: the AWS catalog snapshot. Offline: runs against a frozen slice of the public us-east-1 price file."""
import csv
import hashlib
import json
import shutil
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

import duckdb

from adapters.aws.catalog import loader
from adapters.aws.catalog.cli import ACCEPT
from adapters.aws.catalog.units import UnitError, normalise, throughput_ratio_ok
from core.schema.resource_usage import CostSplit, DataRichness, ResourceUsage
from core.money import Money
from core.sweep.sweep import RejectKind, Status, sweep
from adapters.acme.catalog import all_available

ROOT = Path(__file__).resolve().parents[2]
SLICE = ROOT / "tests" / "fixtures" / "catalog_slice" / "us-east-1.csv"
VERSION = "20261209231659"
EMPTY_OVERRIDES = ROOT / "adapters" / "aws" / "catalog" / "overrides.json"


def build(tmp: Path, src: Path = SLICE, overrides: Path = EMPTY_OVERRIDES, name="s.duckdb"):
    out = tmp / name
    entry = loader.build_snapshot({"us-east-1": src}, out, VERSION, {}, overrides)
    return out, entry


def edited_slice(tmp: Path, edit) -> Path:
    """Copy the slice, letting `edit(row, ix)` change rows (returns the row or None to drop it)."""
    dest = tmp / "edited.csv"
    with open(SLICE, newline="", encoding="utf-8") as f, open(dest, "w", newline="", encoding="utf-8") as out:
        rd, wr = csv.reader(f), csv.writer(out, lineterminator="\n")
        for _ in range(5):
            wr.writerow(next(rd))
        header = next(rd)
        wr.writerow(header)
        ix = {h: i for i, h in enumerate(header)}
        for row in rd:
            row = edit(row, ix)
            if row is not None:
                wr.writerow(row)
    return dest


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)


class FrozenSliceIsPinned(Base):
    def test_slice_matches_its_manifest(self):
        m = json.loads((SLICE.parent / "MANIFEST.json").read_text())
        self.assertEqual(hashlib.sha256(SLICE.read_bytes()).hexdigest(), m["slice_sha256"])
        self.assertEqual((m["price_list_version"], loader.read_preamble(SLICE)["Version"]), (VERSION, VERSION))

    def test_a_file_of_another_version_is_refused(self):
        with self.assertRaises(ValueError):
            loader.build_snapshot({"us-east-1": SLICE}, self.tmp / "x.duckdb", "19990101000000", {}, EMPTY_OVERRIDES)


class Acceptance(Base):
    def test_rates_match_what_was_verified_on_the_pricing_pages(self):
        db, _ = build(self.tmp)
        con = duckdb.connect(str(db), read_only=True)
        for label, ref, role, expected in ACCEPT:
            row = con.execute("select rate from rates where region='us-east-1' and offer_ref=? and role=?", [ref, role]).fetchone()
            self.assertIsNotNone(row, label)
            self.assertEqual(Decimal(row[0]).normalize(), Decimal(expected).normalize(), label)


class Units(Base):
    def test_throughput_is_divided_by_1024_only_when_the_unit_says_gibps(self):
        self.assertEqual(normalise("blk.throughput_mibps", "GiBps-mo", Decimal("40.96"))[0], Decimal("0.04"))
        self.assertEqual(normalise("blk.throughput_mibps", "MiBps-mo", Decimal("0.04"))[0], Decimal("0.04"))

    def test_an_unknown_unit_is_an_error_not_a_guess(self):
        with self.assertRaises(UnitError):
            normalise("blk.throughput_mibps", "TiBps-mo", Decimal(1))
        with self.assertRaises(UnitError):
            normalise("capacity_gib_month", "GB-Hrs", Decimal(1))

    def test_sanity_gate_band(self):
        self.assertTrue(throughput_ratio_ok(Decimal("0.04"), Decimal("0.08")))     # half the per-GiB price
        self.assertFalse(throughput_ratio_ok(Decimal("40.96"), Decimal("0.08")))   # forgot to divide
        self.assertFalse(throughput_ratio_ok(Decimal("0.00004"), Decimal("0.08")))  # divided twice

    def test_a_throughput_unit_that_disagrees_with_the_price_is_quarantined(self):
        def edit(row, ix):
            if row[ix["usageType"]] == "EBS:VolumeP-Throughput.gp3":
                row[ix["Unit"]] = "MiBps-mo"            # label says per MiB/s, value is the per-GiB/s one: 512x too high
            return row
        db, _ = build(self.tmp, edited_slice(self.tmp, edit))
        kinds = {d[1] for d in loader.defects(db)}
        self.assertIn("price_unit_anomaly", kinds)
        gp3 = next(o for o in loader.load_catalog(db).offers if o.offer_ref == "gp3")
        self.assertEqual({d.dim for d in gp3.dials}, {"blk.iops"})              # no throughput dial is offered


class ZeroRatesAreDefects(Base):
    def test_a_zero_rate_on_a_billed_instance_is_a_defect_not_a_free_offer(self):
        def edit(row, ix):
            if row[ix["usageType"]] == "BoxUsage:m5.xlarge" and row[ix["Operating System"]] == "Linux" \
                    and row[ix["Tenancy"]] == "Shared" and row[ix["Pre Installed S/W"]] == "NA" \
                    and row[ix["CapacityStatus"]] == "Used" and row[ix["TermType"]] == "OnDemand":
                row[ix["PricePerUnit"]] = "0.0000000000"
            return row
        db, _ = build(self.tmp, edited_slice(self.tmp, edit))
        self.assertIn(("us-east-1", "zero_rate"), {(d[0], d[1]) for d in loader.defects(db)})
        self.assertNotIn("m5.xlarge/linux/none", {o.offer_ref for o in loader.load_catalog(db).offers})

    def test_the_real_file_has_no_defects(self):
        db, entry = build(self.tmp)
        self.assertEqual(loader.defects(db), [])
        self.assertEqual(entry["counts"]["us-east-1"]["defects"], 0)

    def test_capacity_block_placeholder_rates_are_excluded_not_loaded(self):
        db, _ = build(self.tmp)
        con = duckdb.connect(str(db), read_only=True)
        self.assertGreater(con.execute("select sum(n) from excluded where reason='capacity_block_purchase_option'").fetchone()[0], 0)
        self.assertEqual(con.execute("select count(*) from rates where rate_src='0'").fetchone()[0], 0)
        self.assertIn("p5.4xlarge/linux/none", {o.offer_ref for o in loader.load_catalog(db).offers})   # the real On-Demand row survives


class NothingIsDroppedSilently(Base):
    def test_every_unmodelled_category_is_counted_with_a_reason(self):
        db, _ = build(self.tmp)
        con = duckdb.connect(str(db), read_only=True)
        reasons = {r[0] for r in con.execute("select reason from excluded").fetchall()}
        for expected in ("commitment_term_row", "tenancy_not_shared", "licensed_software_bundle",
                         "capacity_reservation_row", "bare_metal_unmodelled", "az_config_unmodelled",
                         "tiered_rate_unmodelled", "consumed_billing_advisory_only", "per_io_billing_unmodelled"):
            self.assertIn(expected, reasons)

    def test_adaptive_and_multi_az_and_tiered_volumes_are_not_offered(self):
        db, _ = build(self.tmp)
        refs = {o.offer_ref for o in loader.load_catalog(db).offers if o.service_class == "storage.block"}
        self.assertEqual(refs, {"gp2", "gp3", "io1", "st1", "sc1"} & refs)
        for bad in ("gp3a", "io2", "io2a", "standard"):
            self.assertNotIn(bad, refs)


class Overrides(Base):
    def test_overrides_are_empty_by_default(self):
        self.assertEqual(json.loads(EMPTY_OVERRIDES.read_text())["overrides"], [])
        db, _ = build(self.tmp)
        self.assertEqual(duckdb.connect(str(db), read_only=True).execute("select count(*) from overrides_applied").fetchone()[0], 0)

    def test_an_override_wins_and_is_recorded(self):
        ov = self.tmp / "ov.json"
        ov.write_text(json.dumps({"overrides": [{
            "id": "T1", "region": "us-east-1", "usage_type": "EBS:VolumeUsage.gp2", "role": "capacity_gib_month",
            "rate": "0.11", "source_url": "https://example.invalid/page", "source_quote": "test", "checked": "2026-12-10",
            "reason": "test"}]}))
        db, _ = build(self.tmp, overrides=ov)
        con = duckdb.connect(str(db), read_only=True)
        self.assertEqual(con.execute("select rate, override_id from rates where offer_ref='gp2' and role='capacity_gib_month'").fetchone(), ("0.11", "T1"))
        self.assertEqual(con.execute("select rate_before, rate_after from overrides_applied").fetchone(), ("0.1000000000", "0.11"))

    def test_an_incomplete_override_is_refused(self):
        ov = self.tmp / "ov.json"
        ov.write_text(json.dumps({"overrides": [{"id": "T2", "region": "us-east-1"}]}))
        with self.assertRaises(ValueError):
            build(self.tmp, overrides=ov)


class Determinism(Base):
    def test_same_files_same_snapshot_hash(self):
        _, a = build(self.tmp, name="a.duckdb")
        _, b = build(self.tmp, name="b.duckdb")
        self.assertEqual(a["snapshot_hash"], b["snapshot_hash"])

    def test_a_changed_price_changes_the_hash(self):
        def edit(row, ix):
            if row[ix["usageType"]] == "EBS:VolumeUsage.gp2":
                row[ix["PricePerUnit"]] = "0.1100000000"
            return row
        _, a = build(self.tmp, name="a.duckdb")
        _, b = build(self.tmp, edited_slice(self.tmp, edit), name="b.duckdb")
        self.assertNotEqual(a["snapshot_hash"], b["snapshot_hash"])


class IntoTheCore(Base):
    def test_catalog_stamps_and_shapes(self):
        db, entry = build(self.tmp)
        cat = loader.load_catalog(db)
        self.assertEqual((cat.priced_as_of, cat.currency), ("2026-12-09", "USD"))
        self.assertTrue(cat.snapshot_id.startswith(f"aws-pricelist-{VERSION}-"))
        gp3 = cat.get("gp3", "us-east-1")
        self.assertEqual({d.dim for d in gp3.dials}, {"blk.iops", "blk.throughput_mibps"})
        self.assertEqual((gp3.caps["blk.iops"], gp3.caps["blk.throughput_mibps"]), (Decimal(3000), Decimal(125)))
        self.assertEqual(gp3.capacity_range[1], Decimal(65536))                 # 64 TiB, from the file, not a constant
        linux, win = cat.get("m5.xlarge/linux/none", "us-east-1"), cat.get("m5.xlarge/windows/none", "us-east-1")
        self.assertEqual((linux.variant["os"], win.variant["os"]), ("linux", "windows"))
        self.assertGreater(win.meters[0].rate.amount, linux.meters[0].rate.amount)

    def test_unknown_capability_facts_mean_gated_potential_not_a_recommendation(self):
        """Without the class facts (latency, durability) gp2 -> gp3 must show as gated, never recommended."""
        db, _ = build(self.tmp)
        empty = self.tmp / "no_classes.json"
        empty.write_text('{"classes": {}}')
        cat = loader.load_catalog(db, classes_path=empty)
        u = ResourceUsage("v1", "v1", "storage.block", "us-east-1", "gp2", {}, {"capacity_gib_month": Decimal(500)},
                          CostSplit(unblended=Money(Decimal(0), "USD")), DataRichness.L3_RESOURCES,
                          capacity=Decimal(500), capabilities={"blk.iops": Decimal(1500), "blk.throughput_mibps": Decimal(250)})
        r = sweep(u, cat, all_available())
        self.assertEqual(r.status, Status.ALREADY_OPTIMAL)
        gp3 = next(x for x in r.rejected if x.offer_ref == "gp3")
        self.assertEqual(gp3.kind, RejectKind.UNKNOWN)
        self.assertEqual(r.catalog_current.amount, Decimal("50.00"))             # 500 GiB x $0.10


if __name__ == "__main__":
    unittest.main()
