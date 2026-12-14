"""The API the ported frontend talks to: upload -> router -> pipeline -> report, by content only."""
import json
import threading
import time
import unittest
import urllib.error
import urllib.request
import uuid
from http.server import ThreadingHTTPServer
from pathlib import Path

from server import app
from tests.aws.test_block_slice import FLAT, Slice

ROOT = Path(__file__).resolve().parents[2]


def multipart(filename: str, data: bytes, prospect: str):
    b = uuid.uuid4().hex
    body = (f'--{b}\r\nContent-Disposition: form-data; name="prospect_name"\r\n\r\n{prospect}\r\n'
            f'--{b}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"\r\n'
            f'Content-Type: application/octet-stream\r\n\r\n').encode() + data + f"\r\n--{b}--\r\n".encode()
    return body, f"multipart/form-data; boundary={b}"


class Api(Slice):
    def setUp(self):
        app.JOBS_DIR = self.tmp / "jobs"
        app.ASSERTIONS = self.tmp / f"assertions-{uuid.uuid4().hex[:6]}.json"
        self.state = app.State(self.cat, self.anchors)
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), app.make_handler(self.state))
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.shutdown)
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"

    def get(self, path):
        return urllib.request.urlopen(self.base + path).read()

    def upload(self, filename, data):
        body, ctype = multipart(filename, data, "demo")
        req = urllib.request.Request(self.base + "/api/jobs", body, {"Content-Type": ctype})
        jid = json.load(urllib.request.urlopen(req))["id"]
        for _ in range(100):
            j = json.loads(self.get(f"/api/jobs/{jid}"))
            if j["status"] in ("done", "failed"):
                return jid, j
            time.sleep(0.05)
        self.fail("job did not finish")

    def test_a_bill_with_a_misleading_name_is_identified_by_content_and_reported(self):
        jid, j = self.upload("notes.pdf", FLAT.read_bytes())           # a CSV named like a PDF
        self.assertEqual(j["status"], "done")
        self.assertAlmostEqual(j["aws_spend"], 1947.06, places=2)
        run = json.loads(self.get(f"/api/jobs/{jid}/runs"))["runs"][0]
        self.assertGreater(run["aws_total"], run["gcp_od"])               # optimised total is below the billed total
        self.assertIn("flat_6col", self.get(f"/api/jobs/{jid}/summary").decode())
        logs = json.loads(self.get(f"/api/jobs/{jid}/logs?stream=pipeline"))["entries"]
        self.assertTrue(any("router: source=aws shape=flat_6col" in e["message"] for e in logs))
        self.assertIn(b"Headline saving", self.get(f"/api/jobs/{jid}/download"))

    def test_the_router_stop_reason_reaches_the_job(self):
        jid, j = self.upload("anything", b"Service,EC2-Instances($),Tax($)\nService total,1,2\n")
        self.assertEqual(j["status"], "failed")
        self.assertIn("unsupported_shape", j["error"])

    def test_unknown_files_are_refused_not_guessed(self):
        jid, j = self.upload("x.csv", b"a,b\n1,2\n")
        self.assertEqual(j["status"], "failed")
        self.assertIn("unknown_source", j["error"])

    def post(self, path, payload=None):
        req = urllib.request.Request(self.base + path, json.dumps(payload or {}).encode(), {"Content-Type": "application/json"})
        return json.load(urllib.request.urlopen(req))

    def wait_done(self, jid):
        for _ in range(100):
            j = json.loads(self.get(f"/api/jobs/{jid}"))
            if j["status"] in ("done", "failed"):
                return j
            time.sleep(0.05)
        self.fail("job did not finish")

    def test_click_to_assert_moves_a_saving_from_if_you_confirm_to_confirmed(self):
        jid, _ = self.upload("bill.csv", FLAT.read_bytes())
        html = self.get(f"/api/jobs/{jid}/download").decode()
        self.assertIn('class="ask"', html)                                  # a row waits on the customer
        self.assertIn('data-key="isa_compatible"', html)
        self.assertIn("Plus if you confirm", html)
        self.assertNotIn("Customer-confirmed (separate)", html)
        self.post("/api/assertions", {"key": "isa_compatible", "value": True, "scope_kind": "all", "evidence": "customer sheet"})
        self.assertEqual(len(json.loads(self.get("/api/assertions"))["assertions"]), 1)
        self.post(f"/api/jobs/{jid}/retry")
        time.sleep(0.2)
        self.wait_done(jid)
        html = self.get(f"/api/jobs/{jid}/download").decode()
        self.assertIn("Customer-confirmed (separate)", html)

    def test_a_bad_assertion_is_refused(self):
        req = urllib.request.Request(self.base + "/api/assertions", json.dumps({"key": "k", "scope_kind": "planet"}).encode(),
                                     {"Content-Type": "application/json"})
        with self.assertRaises(urllib.error.HTTPError) as cm:
            urllib.request.urlopen(req)
        self.assertEqual(cm.exception.code, 400)

    def test_parameters_are_validated_against_their_domain_and_have_no_defaults(self):
        app.PARAMETERS = self.tmp / f"params-{uuid.uuid4().hex[:6]}.json"
        reg = json.loads(self.get("/api/parameters"))
        self.assertEqual(reg["parameters"], [])                                     # nothing is assumed until someone supplies it
        self.assertEqual(set(reg["registry"]), {"nat_gateway_endpoint_share", "s3_cold_fraction"})
        ok = self.post("/api/parameters", {"key": "nat_gateway_endpoint_share", "value": "0.25", "evidence": "flow-log sample"})
        self.assertEqual(ok["parameters"][0]["value"], "0.25")
        for bad in ({"key": "nat_gateway_endpoint_share", "value": "1.5"}, {"key": "unknown", "value": "0.1"}, {"key": "s3_cold_fraction"}):
            req = urllib.request.Request(self.base + "/api/parameters", json.dumps(bad).encode(), {"Content-Type": "application/json"})
            with self.assertRaises(urllib.error.HTTPError) as cm:
                urllib.request.urlopen(req)
            self.assertEqual(cm.exception.code, 400)
        self.assertEqual(len(json.loads(self.get("/api/parameters"))["parameters"]), 1)       # the refused ones were not stored

    def test_only_localhost(self):
        self.assertEqual(self.srv.server_address[0], "127.0.0.1")
        self.assertEqual(json.loads(self.get("/api/auth/me"))["is_admin"], False)


if __name__ == "__main__":
    unittest.main()
