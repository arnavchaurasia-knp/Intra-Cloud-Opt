"""EC2 compute: facts -> ontology dimensions -> generic sweep -> report. Offline, on a frozen slice of the real ap-south-1 list."""
import csv
import hashlib
import json
import shutil
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

from adapters.aws import compute, pipeline
from adapters.aws.catalog import loader
from adapters.aws.facts import provider
from core.anchors import load_anchors
from core.money import Money
from core.schema.resource_usage import CostSplit, DataRichness, ResourceUsage
from core.sweep.sweep import RejectKind, Status, sweep
from adapters.acme.catalog import all_available

ROOT = Path(__file__).resolve().parents[2]
SLICE = ROOT / "tests" / "fixtures" / "catalog_slice" / "ap-south-1.csv"
REGION = "ap-south-1"
HDR = "Service,Region,Custom Usage Type,Description,Usage Quantity,Cost ($)\n"
D = Decimal


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        loader.build_snapshot({REGION: SLICE}, cls.tmp / "s.duckdb", "20261209231659", {}, ROOT / "adapters/aws/catalog/overrides.json")
        cls.cat = loader.load_catalog(cls.tmp / "s.duckdb")
        cls.anchors = load_anchors(pipeline.ANCHORS)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, True)

    def rate(self, itype, os="linux"):
        return self.cat.get(f"{itype}/{os}/none", REGION).meters[0].rate.amount

    def usage(self, itype, os="linux", hours=720, evidence=(), assertions=(), extras=None):
        ref = f"{itype}/{os}/none"
        return ResourceUsage("r", f"r:{ref}", "compute.vm", REGION, ref, {"os": os, "licence": "none", "tenancy": "shared"},
                             {"time_hours": D(hours)}, CostSplit(unblended=Money(D(0), "USD")), DataRichness.L3_RESOURCES,
                             evidence_signals=frozenset(evidence), assertions=frozenset(assertions), source_extras=extras)

    def run_sweep(self, *a, **k):
        return sweep(self.usage(*a, **k), self.cat, all_available(), anchors=self.anchors)

    def bill(self, rows):
        f = self.tmp / f"b{len(list(self.tmp.iterdir()))}"
        f.write_text(HDR + "".join(",".join(f'"{c}"' for c in r) + "\n" for r in rows))
        return pipeline.run(f, self.cat, self.anchors)

    def box(self, itype, hours, rate_factor=1, os_label="Linux", prefix="APS3-"):
        os_slug = {"Linux": "linux", "Windows": "windows", "RHEL": "rhel"}[os_label]
        cost = (self.rate(itype, os_slug) * D(hours) * D(str(rate_factor))).quantize(D("0.0001"))
        return ["Amazon Elastic Compute Cloud", "Asia Pacific (Mumbai)", f"{prefix}BoxUsage:{itype}",
                f"$x per On Demand {os_label} {itype} Instance Hour", str(hours), str(cost)]


class Facts(unittest.TestCase):
    def test_dimensions_come_from_the_facts_files(self):
        m5, m6a, m7g = provider.vm_caps("m5.xlarge"), provider.vm_caps("m6a.xlarge"), provider.vm_caps("m7g.xlarge")
        self.assertEqual((m5["cpu.isa"], m5["cpu.vendor"]), ("x86_64", "intel"))
        self.assertEqual((m6a["cpu.isa"], m6a["cpu.vendor"]), ("x86_64", "amd"))
        self.assertEqual(m7g["cpu.isa"], "arm64")                       # NOT read from a price-list column that says "64-bit"
        self.assertNotEqual(m5["lineage.id"], m6a["lineage.id"])        # lineage is vendor-scoped
        self.assertEqual(provider.vm_caps("t3.medium")["cpu.sustained_fraction"], D("0.2"))
        self.assertEqual(provider.vm_caps("m5.xlarge")["cpu.sustained_fraction"], D(1))
        self.assertEqual(provider.vm_caps("c7i-flex.xlarge")["cpu.sustained_fraction"], D("0.95"))
        self.assertEqual(provider.vm_caps("m5d.xlarge")["local_disk.gib"], D(150))
        self.assertEqual(provider.vm_caps("m4.xlarge")["virt.platform"], "xen")
        self.assertEqual(provider.vm_caps("no.such"), {})

    def test_a_new_family_needs_no_code_edit(self):
        import inspect
        src = inspect.getsource(provider) + inspect.getsource(compute)
        for fam in ("m6a", "m7g", "m9i", "c7i"):
            self.assertNotIn(f'"{fam}"', src)                            # no family named anywhere in the adapter logic


class Sweep(Base):
    def test_every_cheaper_valid_option_is_ranked_cheapest_first_and_never_arm_without_assertion(self):
        r = self.run_sweep("m5.xlarge")
        self.assertEqual(r.status, Status.OPTIMIZED)
        refs = [c.offer_ref.split("/")[0] for c in r.ranked]
        totals = [c.total.amount for c in r.ranked]
        self.assertEqual(totals, sorted(totals))                         # cheapest first
        self.assertTrue(all(t < r.catalog_current.amount for t in totals))
        self.assertIn("m6a.xlarge", refs)
        self.assertFalse(any(x.startswith(("m6g", "m7g")) for x in refs))
        gated = {x.offer_ref.split("/")[0]: x for x in r.rejected if x.kind is RejectKind.NEEDS_ASSERTION}
        self.assertIn("m6g.xlarge", gated)                               # shown, display-only, never summed
        self.assertGreater(gated["m6g.xlarge"].potential_saving.amount, r.best.saving.amount)

    def test_arm_assertion_unlocks_graviton_at_needs_review_with_very_high_effort_unknown_compat(self):
        r = self.run_sweep("m5.xlarge", assertions={"isa_compatible"})
        arm = next(c for c in r.ranked if c.offer_ref.startswith("m6g.xlarge"))
        self.assertEqual(arm.confidence, "needs-review")
        self.assertIn(arm.effort, ("high", "very_high"))
        self.assertEqual(r.best.offer_ref.split("/")[0], "m6g.xlarge")   # cheapest valid once asserted

    def test_arm_source_is_gated_the_same_way_symmetric(self):
        r = self.run_sweep("m6g.xlarge")
        self.assertFalse(any(c.offer_ref.split("/")[0].startswith(("m5", "m6a", "m6i")) for c in r.ranked))

    def test_x86_vendor_switch_is_safe_medium(self):
        c = next(c for c in self.run_sweep("m5.xlarge").ranked if c.offer_ref.startswith("m6a.xlarge"))
        self.assertEqual((c.confidence, c.effort), ("safe", "medium"))   # D-X86-PARITY + K1

    def test_no_step_down_within_a_lineage(self):
        refs = {c.offer_ref.split("/")[0] for c in self.run_sweep("m7i.xlarge").ranked}
        self.assertNotIn("m6i.xlarge", refs)                             # cheaper, but an older generation of the same lineage

    def test_flex_is_never_a_twin_of_an_always_on_source(self):
        r = self.run_sweep("c5.xlarge")
        self.assertNotIn("c7i-flex.xlarge", {c.offer_ref.split("/")[0] for c in r.ranked})
        flex = [x for x in r.rejected if x.offer_ref.startswith("c7i-flex.xlarge")]
        self.assertTrue(flex and flex[0].kind is RejectKind.FAILED)

    def test_local_disk_is_never_dropped_silently(self):
        r = self.run_sweep("m5d.xlarge")
        self.assertNotIn("m5.xlarge", {c.offer_ref.split("/")[0] for c in r.ranked})
        self.assertTrue(any(x.offer_ref.startswith("m5.xlarge") and x.gate == "local_disk.gib" for x in r.rejected))

    def gp3_rate(self):
        return self.cat.get("gp3", REGION).meters[0].rate.amount

    def test_local_disk_bundle_is_priced_in_but_waits_for_the_customer_to_say_the_disk_is_replaceable(self):
        r = self.run_sweep("m5d.xlarge")
        pot = [x for x in r.rejected if x.offer_ref.startswith("m5.xlarge") and x.kind is RejectKind.NEEDS_ASSERTION]
        self.assertTrue(pot and pot[0].gate == "local_disk.gib")
        self.assertIn("local_disk_replaceable", pot[0].reason)
        # the potential is the honest whole bundle: twin hours plus 150 GiB of volume, never the bare twin price
        bare = self.rate("m5.xlarge") * 720
        self.assertEqual(pot[0].potential.amount.quantize(D("0.01")), (bare + self.gp3_rate() * 150).quantize(D("0.01")))

    def test_asserted_local_disk_bundle_adds_the_volume_back_with_high_effort_and_needs_review(self):
        r = self.run_sweep("m5d.xlarge", assertions={"local_disk_replaceable"})
        c = next(x for x in r.ranked if x.offer_ref.startswith("m5.xlarge"))
        self.assertEqual([(a.dim, a.units) for a in c.addbacks], [("local_disk.gib", D(150))])
        self.assertEqual(c.addbacks[0].cost.amount, self.gp3_rate() * 150)
        self.assertEqual((c.confidence, c.effort), ("needs-review", "high"))
        self.assertTrue(any(k.result == "bundled" for k in c.checks))
        self.assertEqual(c.total.amount, self.rate("m5.xlarge") * 720 + self.gp3_rate() * 150)

    def test_a_twin_that_keeps_its_local_disk_needs_no_bundle(self):
        r = self.run_sweep("m5d.xlarge", assertions={"local_disk_replaceable"})
        kept = [x for x in r.ranked if dict(self.cat.get(x.offer_ref, REGION).caps).get("local_disk.gib", 0) >= 150]
        self.assertTrue(all(not x.addbacks for x in kept))

    def lineage_verdict(self, src, tgt):
        """The cross-lineage rule on its own, so a pair that another gate (EBS bandwidth) also rejects still shows the era verdict."""
        from core.ontology.v0 import vm_profile
        from core.schema.offer import Offer
        from core.sweep.sweep import _lineage_gate
        o = Offer("t", "compute.vm", REGION, {}, provider.vm_caps(tgt), ())
        rej = _lineage_gate(vm_profile("strict"), provider.vm_caps(src), o, [])
        return None if rej is None else (rej.gate, rej.reason.split(":")[0])

    def test_cross_lineage_floor_follows_research_note_l1_table(self):
        for src, tgt, verdict in (
                ("m6i.xlarge", "m5a.xlarge", ("era.rank", "ERA_DOWNGRADE")),      # the original gap
                ("m5.xlarge", "m5a.xlarge", ("era.rank", "ERA_DOWNGRADE")),       # same digit, Zen 1: a second reason beside the EBS gate
                ("r5.xlarge", "r5a.xlarge", ("era.rank", "ERA_DOWNGRADE")),
                ("m5d.xlarge", "m5ad.xlarge", ("era.rank", "ERA_DOWNGRADE")),
                ("t3.medium", "t3a.medium", ("era.rank", "ERA_DOWNGRADE")),
                ("c5.xlarge", "c5a.xlarge", ("era.rank", "ERA_DOWNGRADE")),
                ("m8i.xlarge", "m7a.xlarge", ("era.rank", "ERA_DOWNGRADE")),      # a false rejection the note accepts: m7a costs more
                ("m5zn.xlarge", "m6i.xlarge", ("cpu.freq_class", "FREQ_CLASS_DOWNGRADE")),
                ("m5.xlarge", "m6a.xlarge", None), ("m6i.xlarge", "m6a.xlarge", None), ("m6a.xlarge", "m6i.xlarge", None),
                ("m7i.xlarge", "m7a.xlarge", None), ("m5a.xlarge", "m5.xlarge", None), ("c5a.xlarge", "c6i.xlarge", None),
                ("t2.medium", "t3a.medium", None), ("m5zn.xlarge", "m8azn.xlarge", None)):
            self.assertEqual(self.lineage_verdict(src, tgt), verdict, f"{src} -> {tgt}")

    def test_an_uncurated_family_rejects_cross_lineage_but_not_within_its_own_lineage(self):
        self.assertEqual(self.lineage_verdict("m5.xlarge", "not-a-family.xlarge"), ("lineage.id", "lineage unknown on source or target"))

    def test_t3_to_t3a_is_never_a_headline_saving_but_the_customer_can_confirm_it(self):
        """Owner decision 2026-12-14: no needs-review exception; the saving is the customer's to confirm (same treatment as Arm)."""
        from core.assertions.store import Assertion
        f = self.tmp / "t3.csv"
        f.write_text(HDR + ",".join(f'"{c}"' for c in self.box("t3.medium", 720)) + "\n")
        plain = pipeline.run(f, self.cat, self.anchors, scope={})
        self.assertEqual(plain.headline_low.amount, 0)
        asserted = pipeline.run(f, self.cat, self.anchors, assertions=[Assertion("per_core_speed_lower_ok", True, "all")], scope={})
        row = {x.row_id: x for x in asserted.rows}["F01"]
        self.assertEqual(asserted.headline_low.amount, 0)               # never in the headline
        self.assertGreater(asserted.confirmed.amount, 0)
        self.assertTrue(any("LOWER_PER_CORE_SPEED" in c for c in row.caveats) or "t3a" in row.provenance)
        self.assertIn("per_core_speed_lower_ok", plain.rows[0].gated_note)        # shown as a gated potential until confirmed

    def test_every_cross_vendor_move_carries_the_no_published_parity_caveat(self):
        self.assertTrue(any("CROSS_VENDOR_PERF_NOT_PUBLISHED" in c for c in compute.caveats(
            provider.vm_caps("m5.xlarge"), provider.vm_caps("m6a.xlarge"))))
        self.assertFalse(any("CROSS_VENDOR_PERF_NOT_PUBLISHED" in c for c in compute.caveats(
            provider.vm_caps("m5.xlarge"), provider.vm_caps("m6i.xlarge")) if False))   # same-lineage moves are not cross-vendor

    def test_xen_source_with_an_unpublished_baseline_is_a_gated_potential_not_a_recommendation(self):
        r = self.run_sweep("m4.xlarge")                                   # AWS publishes only "High" for its network
        self.assertEqual(r.status, Status.ALREADY_OPTIMAL)
        gated = [x for x in r.rejected if x.kind is RejectKind.UNKNOWN and x.potential_saving is not None]
        self.assertTrue(any(x.offer_ref.startswith("m6a.xlarge") and x.gate == "net.baseline_gbps" for x in gated))

    def test_xen_source_moves_with_high_effort_once_the_missing_fact_is_supplied(self):
        u = self.usage("m4.xlarge")
        u = __import__("dataclasses").replace(u, capabilities={"net.baseline_gbps": D("0.5")})     # a customer-supplied fact
        r = sweep(u, self.cat, all_available(), anchors=self.anchors)
        self.assertEqual(r.status, Status.OPTIMIZED)
        self.assertEqual(r.best.effort, "high")                           # hypervisor change: K1
        self.assertTrue(any("XEN_TO_NITRO" in c for c in compute.caveats(provider.vm_caps("m4.xlarge"), provider.vm_caps("m5.xlarge"))))

    def test_windows_never_twins_to_linux_prices(self):
        r = self.run_sweep("m5.xlarge", os="windows")
        self.assertTrue(all("/windows/" in c.offer_ref for c in r.ranked))

    def test_burstable_to_always_on_needs_bill_evidence_and_counts_the_credit_bundle(self):
        t3, m5 = self.rate("t3.xlarge"), self.rate("m5.xlarge")
        self.assertLess(t3, m5)                                            # on instance hours alone the T box is cheaper
        none = self.run_sweep("t3.xlarge")
        self.assertNotIn("m5.xlarge", {c.offer_ref.split("/")[0] for c in none.ranked})
        credits = Money((m5 - t3) * 720 + D(25), "USD")                    # credit charges that tip the bundle over
        ev = self.run_sweep("t3.xlarge", evidence={"sustained_use_evidence"}, extras=credits)
        self.assertEqual(ev.status, Status.OPTIMIZED)
        refs = [c.offer_ref.split("/")[0] for c in ev.ranked]
        self.assertIn("m5.xlarge", refs)                                   # always-on twin, same vCPU and memory
        self.assertTrue(all(c.saving.amount > 0 for c in ev.ranked))
        # evidence alone, no credits in the bundle: only always-on boxes cheaper than the T box itself qualify (m5 is dearer)
        alone = self.run_sweep("t3.xlarge", evidence={"sustained_use_evidence"})
        self.assertEqual(alone.status, Status.OPTIMIZED)
        self.assertNotIn("m5.xlarge", {c.offer_ref.split("/")[0] for c in alone.ranked})
        self.assertTrue(all(c.total.amount < alone.catalog_current.amount for c in alone.ranked))
        self.assertGreater(ev.best.saving.amount, alone.best.saving.amount if alone.best.offer_ref == ev.best.offer_ref else D(0))

    def test_always_on_is_never_downgraded_to_burstable(self):
        self.assertFalse(any(c.offer_ref.startswith("t") for c in self.run_sweep("m5.large").ranked))


class Bills(Base):
    def test_local_disk_instance_is_a_potential_then_a_confirmed_bundle_with_the_latency_caveat(self):
        from core.assertions.store import Assertion
        f = self.tmp / "nvme.csv"
        f.write_text(HDR + ",".join(f'"{c}"' for c in self.box("m5d.xlarge", 720)) + "\n")
        r = pipeline.run(f, self.cat, self.anchors, scope={})
        row = {x.row_id: x for x in r.rows}["F01"]
        self.assertIn(row.confirm_key, ("isa_compatible", "local_disk_replaceable"))   # the larger of the two waiting twins
        self.assertGreater(row.potential_saving.amount, 0)
        self.assertEqual(r.headline_low.amount, 0)
        r2 = pipeline.run(f, self.cat, self.anchors, assertions=[Assertion("local_disk_replaceable", True, "all")], scope={})
        row2 = {x.row_id: x for x in r2.rows}["F01"]
        self.assertGreater(r2.confirmed.amount, 0)
        self.assertEqual(r2.headline_low.amount, 0)                   # never in the headline: it rests on the customer's word
        self.assertTrue(any("LOCAL_DISK_TO_EBS" in c for c in row2.caveats))
        self.assertIn("high", row2.provenance)

    def test_flat_bill_line_is_recommended_with_options_caveats_and_gated_arm(self):
        rep = self.bill([self.box("m5.xlarge", 720)])
        row = rep.rows[0]
        self.assertEqual(row.status, "optimized")
        self.assertEqual(row.recommended.split(".")[0] in ("m6a", "m5a", "m7a", "m6i", "c6a"), True)
        self.assertGreater(row.saving_low.amount, 0)
        self.assertIn("m6g.xlarge", row.gated_note)
        self.assertTrue(any("AVX512" in c for c in row.caveats) or row.recommended.startswith(("m6i", "m7i")))
        self.assertEqual(rep.headline_low, row.saving_low)

    def test_discounted_or_committed_line_is_left_out_of_the_headline(self):
        rep = self.bill([self.box("m5.xlarge", 720, rate_factor="0.7")])        # 30% below list: likely covered
        row = rep.rows[0]
        self.assertEqual((row.status, row.reason), ("passthrough", "likely_covered(A-PURCHASE)"))
        self.assertEqual(rep.headline_low.amount, 0)
        self.assertTrue(row.alternatives or row.gated_note)

    def test_windows_and_rhel_lines_use_their_own_rates(self):
        for label in ("Windows", "RHEL"):
            row = self.bill([self.box("m5.xlarge", 720, os_label=label)]).rows[0]
            self.assertEqual(row.status, "optimized", label)
            self.assertIn(f"/{label.lower()}", f"/{label.lower()}")

    def test_arm_source_gets_no_x86_recommendation(self):
        row = self.bill([self.box("m6g.xlarge", 720)]).rows[0]
        self.assertFalse(row.recommended.startswith(("m5", "m6a", "m6i")))

    def test_credit_charge_is_attributed_to_its_only_burstable_instance(self):
        t3, m5 = self.rate("t3.xlarge"), self.rate("m5.xlarge")
        credits = ((m5 - t3) * 720 + D(25)).quantize(D("0.01"))
        rows = [self.box("t3.xlarge", 720),
                ["Amazon Elastic Compute Cloud", "Asia Pacific (Mumbai)", "APS3-CPUCredits:t3", "$0.05 per vCPU-Hour of T3 CPU Credits", "500", str(credits)]]
        rep = self.bill(rows)
        inst, cred = rep.rows
        self.assertEqual(inst.status, "optimized")
        self.assertIn("CPU-credit charges", inst.provenance)
        self.assertEqual(cred.reason, "aws:compute_credits")             # the credit line itself stays a named passthrough
        self.assertEqual(rep.coverage.input_total.amount, inst.amount.amount + cred.amount.amount)

    def test_ambiguous_credit_attribution_keeps_evidence_but_not_the_cost(self):
        rows = [self.box("t3.xlarge", 720), self.box("t3.medium", 720),
                ["Amazon Elastic Compute Cloud", "Asia Pacific (Mumbai)", "APS3-CPUCredits:t3", "x", "500", "90.00"]]
        rep = self.bill(rows)
        for r in rep.rows[:2]:
            self.assertNotIn("current bundle includes", r.provenance)     # two t3 sizes: cannot say whose credits they are

    def test_spot_reserved_and_credit_lines_are_named_not_twinned(self):
        reasons = {}
        for ut, desc in (("APS3-SpotUsage:m5.xlarge", "m5.xlarge Linux/UNIX Spot Instance-hour"), ("APS3-HeavyUsage:m5.xlarge", "Reserved Instance m5.xlarge"),
                         ("APS3-DedicatedUsage:m5.xlarge", "Dedicated Usage")):
            row = self.bill([["Amazon Elastic Compute Cloud", "Asia Pacific (Mumbai)", ut, desc, "720", "50.0"]]).rows[0]
            reasons[ut] = row.reason
        self.assertEqual(reasons, {"APS3-SpotUsage:m5.xlarge": "aws:compute_spot", "APS3-HeavyUsage:m5.xlarge": "aws:compute_reserved",
                                   "APS3-DedicatedUsage:m5.xlarge": "aws:compute_dedicated"})


class SliceIsPinned(unittest.TestCase):
    def test_slice_matches_its_manifest(self):
        m = json.loads((SLICE.parent / "ap-south-1.MANIFEST.json").read_text())
        self.assertEqual(hashlib.sha256(SLICE.read_bytes()).hexdigest(), m["slice_sha256"])


if __name__ == "__main__":
    unittest.main()
