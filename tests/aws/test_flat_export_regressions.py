"""Regression cases for flat exports (small synthetic lines; no customer data)."""
import threading
import unittest
import urllib.request
from decimal import Decimal
from http.server import ThreadingHTTPServer

from adapters.aws import serve
from adapters.aws.classify import classify
from core.coverage import Bucket
from tests.aws.test_block_slice import FLAT, Slice
from tests.aws.test_cur_ingest import line


class RealBillGaps(unittest.TestCase):
    def test_geo_prefixed_and_region_pair_transfer_is_network(self):
        for ut in ("IN-DataTransfer-Out-Bytes", "EU-DataTransfer-Out-Bytes", "APS3-USE1-AWS-Out-Bytes", "APS3-APS1-AWS-In-Bytes"):
            self.assertEqual(classify(line(service="Amazon Elastic Compute Cloud", usage_type=ut))[0], Bucket.NETWORK_TRANSFER, ut)

    def test_grouped_misc_label_uses_usage_type_hint_not_a_guess(self):
        misc = "AWS Developer/Management Services (misc)"
        self.assertEqual(classify(line(service=misc, usage_type="APS3-Build-Min:ARM:g1.small"))[0], Bucket.USAGE_PRICED)
        self.assertEqual(classify(line(service=misc, usage_type="APS3-SomethingNew"))[0], Bucket.UNCLASSIFIED)


class Viewer(Slice):
    def test_serves_report_on_localhost_only(self):
        pages = serve.build_pages({"demo": FLAT}, self.tmp / "s.duckdb")
        srv = ThreadingHTTPServer(("127.0.0.1", 0), serve.make_handler(pages))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.shutdown)
        port = srv.server_address[1]
        html = urllib.request.urlopen(f"http://127.0.0.1:{port}/demo").read().decode()
        self.assertIn("Headline saving", html)
        self.assertIn("1,947.06", html)
        self.assertIn("demo", urllib.request.urlopen(f"http://127.0.0.1:{port}/").read().decode())
        self.assertEqual(srv.server_address[0], "127.0.0.1")


if __name__ == "__main__":
    unittest.main()


class ConsolePdf(unittest.TestCase):
    """Found on four real console PDFs: a Savings Plan fee was 32% of one bill and landed in unclassified."""
    def pdf_line(self, desc, svc="Amazon Web Services India Private Limited"):
        from adapters.aws.bill import Shape
        return line(shape=Shape.CONSOLE_PDF, service=svc, description=desc)

    def test_commitment_fee_and_marketplace_lines(self):
        self.assertEqual(classify(self.pdf_line("1 year No Upfront Compute Savings Plan"))[0], Bucket.COMMITMENT_LEDGER)
        self.assertEqual(classify(self.pdf_line("AWS Marketplace hourly software usage|ap-south-1|t3a.large"))[0], Bucket.NOT_A_RESOURCE)

    def test_on_demand_instance_hours_are_not_ledger(self):
        b = classify(self.pdf_line("$0.455 per On Demand RHEL c5.2xlarge Instance Hour", "Amazon Elastic Compute Cloud"))
        self.assertEqual(b[0], Bucket.NO_TWIN_YET)

    def test_ebs_volume_decoded_from_description(self):
        from adapters.aws import ebs
        self.assertEqual(ebs.decode_volume_description("$0.0912 per GB-month of General Purpose (gp3) provisioned storage - Asia Pacific (Mumbai)")[0], "gp3")
        self.assertIsNone(ebs.decode_volume_description("$0.131 per GB-month of provisioned gp2 storage running MySQL")[0])


class StopReasons(unittest.TestCase):
    def test_known_but_unsupported_inputs_get_their_own_reason(self):
        import tempfile
        from pathlib import Path
        from adapters.aws import pipeline
        d = Path(tempfile.mkdtemp())
        ce = d / "ce.csv"
        ce.write_text("Usage type,Unit,2026-11,Total\nAPS3-BoxUsage:m5.large,USD,1,1\n")
        bom = d / "bom.csv"
        bom.write_text("Service,EC2-Instances($),Tax($)\nService total,1,2\n")
        self.assertIn("Cost Explorer", pipeline._why_unsupported(ce))
        self.assertIn("per-service totals only", pipeline._why_unsupported(bom))
