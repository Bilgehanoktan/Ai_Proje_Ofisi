import datetime as dt
from http.server import HTTPServer
import http.client
import json
from threading import Thread
import unittest

import control_center
import kaggle_center as center


QUOTA = """resource  used   remaining  total   refreshAt
--------  -----  ---------  ------  -------------------------
GPU       0.00h  30.00h     30.00h  2026-12-05T00:00:00+00:00
TPU       0.00h  20.00h     20.00h  2026-12-05T00:00:00+00:00
"""
LIST = """ref             title     author  lastRunTime  totalVotes
--------------  --------  ------  -----------  ----------
account/pilot   Pilot     Tester  2026-12-01   0
account/other   <script>  Tester  2026-12-01   0
"""


class KaggleCenterTests(unittest.TestCase):
    def collect(self, state="QUEUED", output="", quota=QUOTA):
        self.calls = []

        def read(operation, reference=None):
            self.calls.append((operation, reference))
            return {
                "quota": quota, "list": LIST,
                "status": f'account/pilot has status "KernelWorkerStatus.{state}"',
                "job-status": 'account/other has status "KernelWorkerStatus.RUNNING"',
                "output": output,
            }[operation]

        return center.collect(read, lambda: dt.datetime(2026, 12, 1, tzinfo=dt.timezone.utc))

    def test_queued_and_running_with_real_contract_shape(self):
        data = self.collect()
        self.assertEqual(data["quotas"]["TPU"][1], "20.00h")
        self.assertEqual(data["measured"], "2026-12-01T00:00:00+00:00")
        self.assertEqual(data["pilot_state"], "QUEUED")
        self.assertIsNone(data["report"])
        self.assertNotIn(("output", None), self.calls)
        page = center.render(data, "/private")
        self.assertIn("RUNNING", page)
        self.assertNotIn("TPU hesaplama PASS", page)
        self.assertIn("&lt;script&gt;", page)
        self.assertIn("disabled>Gönder", page)

    def test_complete_requires_eight_verified_device_checks(self):
        report = {"status": "PASS", "backend": "tpu", "device_count": 8,
                  "compute_checks": [True] * 8}
        output = "RESULTS: /private/location\n" + json.dumps(report)
        data = self.collect("COMPLETE", output)
        self.assertEqual(data["report"]["successful_checks"], 8)
        self.assertNotIn("/private/location", center.render(data, "/private"))
        report["compute_checks"][0] = 1
        invalid = self.collect("COMPLETE", "RESULTS: /local\n" + json.dumps(report))
        self.assertIsNone(invalid["report"])
        self.assertEqual(invalid["errors"]["output"], "TPU_REPORT_INVALID")

    def test_partial_failure_has_no_fallback_numbers(self):
        data = self.collect(quota="provider returned unrecognized data")
        self.assertIsNone(data["quotas"])
        self.assertIsNone(data["measured"])
        self.assertIn("Kısmi bağlantı", center.render(data, "/private"))

    def test_disconnected(self):
        def unavailable(*args):
            raise center.BridgeError("BRIDGE_UNAVAILABLE")

        data = center.collect(unavailable)
        self.assertFalse(data["connected"])
        self.assertEqual(data["jobs"], {})
        self.assertEqual(set(data["errors"]), {"quota", "list", "status"})

    def test_rejects_mutation_before_running_bridge(self):
        with self.assertRaisesRegex(center.BridgeError, "READ_OPERATION_REQUIRED"):
            center.read("pilot")
        with self.assertRaisesRegex(center.BridgeError, "INVALID_JOB_REFERENCE"):
            center.read("job-status", "--bad")

    def test_http_read_and_dispatch_block(self):
        data = self.collect()
        with HTTPServer(("127.0.0.1", 0), control_center.BaseHTTPRequestHandler) as server:
            host = f"127.0.0.1:{server.server_port}"
            server.RequestHandlerClass = control_center.handler_for(
                "/private", host, None, "csrf", kaggle=lambda: data)
            worker = Thread(target=server.serve_forever, daemon=True)
            worker.start()
            client = http.client.HTTPConnection(host, timeout=5)
            try:
                client.request("GET", "/private/kaggle")
                response = client.getresponse()
                self.assertEqual(response.status, 200)
                self.assertIn("Kaggle Compute Center", response.read().decode())
                client.request("GET", "/private/kaggle", headers={"Host": "other"})
                response = client.getresponse()
                self.assertEqual(response.status, 404)
                response.read()
                for path in ("/private/kaggle", "/private/kaggle/submit"):
                    client.request("POST", path, "csrf=csrf", {"Origin": f"http://{host}"})
                    response = client.getresponse()
                    self.assertEqual(response.status, 403)
                    response.read()
            finally:
                client.close()
                server.shutdown()
                worker.join(timeout=5)
