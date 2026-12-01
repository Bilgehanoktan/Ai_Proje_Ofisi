import datetime as dt
import http.client
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from urllib.parse import urlencode

import control_center
from intelligent_router import decide
from read_cache import BoundedHTTPServer
from task_queue import Queue

NOW = dt.datetime(2026, 12, 1, 12, tzinfo=dt.timezone.utc)


def resource(key, remaining=60, state="CURRENT"):
    return dict(key=key, current=remaining, state=state, review=True, availability="CONNECTED", unit="%")


def agents(*profiles, seconds=0):
    return dict(connected=True, observed_at=(NOW - dt.timedelta(seconds=seconds)).isoformat(),
                agents=[dict(profile=profile, terminal="CONNECTED", native=dict(state="IDLE", model="gpt-test"))
                        for profile in profiles])


class RouterTests(unittest.TestCase):
    def test_selects_by_cost_time_and_quota_after_eligibility(self):
        quotas = [resource("codex-01"), resource("agy-claude", 90)]
        eligible = agents("codex-01", "agy-claude")
        chosen = decide("code", 30, quotas, eligible, {
            "codex-01": {"cost": 2, "seconds": 29}, "agy-claude": {"cost": 3, "seconds": 5}}, NOW)["chosen"]
        self.assertEqual(chosen["target"], "codex-01")
        self.assertEqual(chosen["model_source"], "NATIVE")
        chosen = decide("code", 30, quotas, eligible, {
            "codex-01": {"cost": 2, "seconds": 31}, "agy-claude": {"cost": 3, "seconds": 5}}, NOW)["chosen"]
        self.assertEqual(chosen["target"], "agy-claude")
        chosen = decide("research", 30, quotas, eligible, now=NOW)["chosen"]
        self.assertEqual(chosen["target"], "agy-claude")
        self.assertIsNone(chosen["seconds"])

    def test_unverified_native_or_stale_quota_blocks_selection(self):
        quotas = [resource("codex-01"), resource("agy-claude", state="STALE")]
        for observation in ({}, agents("codex-01", seconds=11)):
            decision = decide("code", 15, quotas, observation, now=NOW)
            self.assertIsNone(decision["chosen"])
            reasons = {row["target"]: row["reasons"] for row in decision["candidates"]}
            self.assertIn("AGENT_NOT_VERIFIED_IDLE", reasons["codex-01"])
            self.assertIn("QUOTA_UNKNOWN_OR_STALE", reasons["agy-claude"])

    def test_gpu_uses_resource_without_inventing_native_agent(self):
        result = decide("inference", 30, [resource("kaggle-gpu", 3)], {}, now=NOW)["chosen"]
        self.assertEqual(result["target"], "kaggle-gpu")
        self.assertEqual(result["model_source"], "PROFILE")
        self.assertIsNone(result["cost"])
        self.assertIsNone(result["seconds"])
        self.assertIsNone(decide("inference", 30, [resource("kaggle-gpu", 0)], {}, now=NOW)["chosen"])

    def test_persistence_approval_reservation_and_simulated_result(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / "tasks.sqlite3"
            queue = Queue(path)
            decision = decide("inference", 30, [resource("kaggle-gpu", 3)], {}, now=NOW)
            task = queue.create("task", "kaggle-gpu", 3, 30, "", decision=decision)
            self.assertIsNone(queue.claim())
            queue = Queue(path)
            self.assertEqual(queue.routing_receipt(task), decision)
            queue.change(task, "approve")
            self.assertEqual(queue.run_next(), "SIMULATED")
            self.assertEqual(queue.view()[0][0]["state"], "SIMULATED")
            self.assertIn("kaggle-gpu", queue.view()[0][0]["routing"])

    def test_http_router_keeps_approval_and_cloud_dispatch_closed(self):
        with TemporaryDirectory() as temp, BoundedHTTPServer(
                ("127.0.0.1", 0), control_center.BaseHTTPRequestHandler) as server:
            host = f"127.0.0.1:{server.server_port}"
            queue = Queue(Path(temp) / "tasks.sqlite3")
            server.RequestHandlerClass = control_center.handler_for("/route", host, None, "csrf", tasks=queue)
            runner = Thread(target=server.serve_forever, daemon=True)
            runner.start()
            client = http.client.HTTPConnection(host, timeout=5)
            fields = dict(csrf="csrf", title="fixture", kind="smoke", priority=3, timeout=30,
                          dependency="", request_id="a" * 32)
            headers = {"Origin": "http://" + host, "Content-Type": "application/x-www-form-urlencoded"}
            try:
                for endpoint, expected in (("route", 200), ("route", 200), ("dispatch", 403)):
                    client.request("POST", f"/route/tasks/{endpoint}", urlencode(fields), headers)
                    response = client.getresponse()
                    self.assertEqual(response.status, expected)
                    body = response.read().decode()
                    if endpoint == "route":
                        self.assertIn("PENDING_APPROVAL", body)
                        self.assertIn("Yönlendirme kararı", body)
                self.assertEqual(len(queue.view()[0]), 1)
                self.assertIsNone(queue.claim())
            finally:
                client.close()
                server.shutdown()
                runner.join(timeout=5)
