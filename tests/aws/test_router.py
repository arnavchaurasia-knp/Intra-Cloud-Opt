"""Router (Step 0b): content only. Every file is copied to a random, extension-less name before it is routed."""
import json
import secrets
import shutil
import tempfile
import unittest
from pathlib import Path

from adapters.registry import ROUTES, SIGNATURES
from core.route.gate import route
from core.schema.route_record import GateOutcome, InputFormat, Mode, UserIntent

ROOT = Path(__file__).resolve().parents[2]
SNIFF = ROOT / "tests" / "fixtures" / "route_sniff"


class Router(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def blind(self, src: Path) -> Path:
        dst = self.tmp / secrets.token_hex(6)
        shutil.copyfile(src, dst)
        return dst

    def test_fixture_expectations_hold_with_no_file_name_or_extension(self):
        exp = json.loads((SNIFF / "expected.json").read_text())
        exp.pop("_note")
        for name, want in exp.items():
            rec = route(self.blind(SNIFF / name), SIGNATURES, ROUTES)
            self.assertEqual(rec.sniff.source_cloud, want["source_cloud"], name)
            self.assertEqual(rec.sniff.input_format.value, want["input_format"], name)
            self.assertEqual(rec.sniff.cost_basis_hint.value, want["cost_basis_hint"], name)
            self.assertEqual(rec.gate.outcome.value, want["gate_optimize"], name)

    def test_shapes_and_evidence(self):
        corpus = ROOT / "tests" / "corpus" / "synthetic_month"
        cur = route(self.blind(corpus / "fixture_cur2.csv"), SIGNATURES, ROUTES)
        flat = route(self.blind(corpus / "fixture_flat.csv"), SIGNATURES, ROUTES)
        self.assertEqual((cur.sniff.shape, flat.sniff.shape), ("cur", "flat_6col"))
        self.assertEqual(cur.adapter, "aws_same_cloud")
        self.assertTrue(any(e.startswith("column:") for e in cur.sniff.evidence))      # carries its evidence

    def test_migrate_to_another_cloud_stops_at_the_gate(self):
        rec = route(self.blind(SNIFF / "aws_cur_legacy.csv"), SIGNATURES, ROUTES, UserIntent(Mode.MIGRATE, "gcp"))
        self.assertEqual(rec.gate.outcome, GateOutcome.UNSUPPORTED_ROUTE)

    def test_prose_json_and_binary_are_not_bills(self):
        for name, data in (("a", b"# notes\nsome, text\n"), ("b", b'{"a": 1}'), ("c", b"\xff\xd8\xff\xe0jpegdata"),
                           ("d", b"x,y\n1,2\n")):
            p = self.tmp / name
            p.write_bytes(data)
            rec = route(p, SIGNATURES, ROUTES)
            self.assertEqual(rec.gate.outcome, GateOutcome.UNKNOWN_SOURCE, name)

    def test_a_misleading_name_does_not_fool_it(self):
        p = self.tmp / "aws_cur_report.csv"                  # looks like AWS, is a GCP export
        shutil.copyfile(SNIFF / "gcp_export.csv", p)
        self.assertEqual(route(p, SIGNATURES, ROUTES).sniff.source_cloud, "gcp")

    def test_xlsx_is_read_from_a_stream(self):
        import openpyxl
        p = self.tmp / "q9"
        wb = openpyxl.Workbook()
        wb.active.append(["Service", "Region", "Custom Usage Type", "Description", "Usage Quantity", "Cost ($)"])
        wb.active.append(["Elastic Compute Cloud", "Asia Pacific (Singapore)", "EBS", "x", 1, 1])
        wb.save(p.with_suffix(".xlsx"))
        shutil.move(p.with_suffix(".xlsx"), p)
        rec = route(p, SIGNATURES, ROUTES)
        self.assertEqual((rec.sniff.input_format, rec.sniff.shape, rec.gate.outcome),
                         (InputFormat.XLSX, "flat_6col", GateOutcome.PROCEED))


if __name__ == "__main__":
    unittest.main()
