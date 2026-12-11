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
