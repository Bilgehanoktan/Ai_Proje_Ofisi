import datetime as dt
import http.client
import json
from threading import Event, Lock, Thread
from time import monotonic, sleep
from types import SimpleNamespace
import unittest
from urllib.parse import urlencode

import control_center as cc
import gpu_evidence as gpu
from kaggle_center import BridgeError
from read_cache import BoundedHTTPServer, ProviderReads
import resource_center as resources
from test_inference_center import FIELDS, REPORT


def eventually(fn):
    deadline = monotonic() + 3
    while monotonic() < deadline:
        if fn():
            return
        sleep(.01)
    raise AssertionError("Condition timed out")


class EvidenceTests(unittest.TestCase):
    def test_rejects_missing_malformed_and_inconsistent_evidence(self):
        for name in ("answer", "generated_tokens", "generation_seconds", "gpu_count", "device_map"):
            report = dict(REPORT)
            del report[name]
            with self.subTest(missing=name), self.assertRaises(BridgeError):
                gpu.read_report(json.dumps(report))
        for bad in (dict(answer="    "), dict(model="other/" + REPORT["model"].split("/")[-1]),
                    dict(generation_seconds=float("inf")), dict(generation_seconds=-1),
                    dict(generated_tokens=True), dict(gpu_count=1), dict(effective_tokens_per_second=42),
                    dict(peak_allocated_gib=[40, 2]), dict(peak_allocated_gib=[2, float("nan")]),
                    dict(gpu_utilization_percent=[2, 101]), dict(linear4bit_modules=-1)):
            with self.subTest(bad=bad), self.assertRaises(BridgeError):
                gpu.read_report(json.dumps(dict(REPORT, **bad)))

    def test_version_reference_and_quantization(self):
        old = gpu.read_report(json.dumps(dict(REPORT, is_loaded_in_4bit=True, linear4bit_modules=8)))
        self.assertEqual(old["evidence"], "UNVERIFIED_LEGACY")
        self.assertFalse(old["runtime4"])
        new = dict(REPORT, schema_version=1, kaggle_ref="account/pilot",
                   is_loaded_in_4bit=True, linear4bit_modules=8)
        self.assertEqual(gpu.read_report(json.dumps(new), "account/pilot")["evidence"], "VERIFIED")
        self.assertTrue(gpu.read_report(json.dumps(new), "account/pilot")["runtime4"])
        for ref in (None, "account/another"):
            with self.assertRaises(BridgeError):
                gpu.read_report(json.dumps(new), ref)


class ResourceTests(unittest.TestCase):
    def test_fresh_expired_and_deduped_history(self):
        now = dt.datetime(2026, 12, 1, tzinfo=dt.timezone.utc)
        sample = {"measured": now.isoformat(), "connected": True,
                  "quotas": {"GPU": ["0h", "30h", "30h", (now + dt.timedelta(days=2)).isoformat()]}}
        reader = lambda _: ({"profiles": []}, [])
        history = resources.History()
        for state, expected in (("FRESH", 30), ("STALE", None)):
            rows, items = resources.build(None, sample, state, history, reader, now)
            gpu_row = next(x for x in rows if x["key"] == "kaggle-gpu")
            self.assertEqual(gpu_row["current"], expected)
            self.assertEqual(len(items), 1)
            plan = resources.reservation_preview(gpu_row, 3)
            self.assertEqual(plan["fits_snapshot"], expected is not None)
            self.assertFalse(plan["dispatch_allowed"])
            self.assertFalse(plan["persisted"])
        rows, _ = resources.build(None, sample, "FRESH", history, reader, now + dt.timedelta(minutes=5))
        self.assertEqual(next(x for x in rows if x["key"] == "kaggle-gpu")["state"], "STALE")


class CacheTests(unittest.TestCase):
    def setUp(self):
        self.cache = ProviderReads()
        self.addCleanup(self.cache.close)

    def test_single_flight_and_provider_domains(self):
        entered, release, other = Event(), Event(), Event()
        self.addCleanup(release.set)
        calls = []
        def slow():
            calls.append("slow")
            entered.set()
            self.assertTrue(release.wait(3))
            return 1
        for _ in range(20):
            self.assertEqual(self.cache.request("gpu", "kaggle", slow, 30), (None, "LOADING"))
        self.assertTrue(entered.wait(2))
        self.cache.request("kaggle", "kaggle", lambda: calls.append("linked") or 2, 30)
        self.cache.request("agents", "cmux", lambda: other.set() or 3, 30)
        self.assertTrue(other.wait(2))
        self.assertEqual(calls, ["slow"])
        release.set()
        eventually(lambda: self.cache.peek("kaggle") == 2)
        self.assertEqual(calls, ["slow", "linked"])

    def test_inflight_invalidation_and_stale_on_error(self):
        clock = [0]
        cache = ProviderReads(clock=lambda: clock[0])
        self.addCleanup(cache.close)
        wait = Event()
        self.addCleanup(wait.set)
        def delayed():
            wait.wait(3)
            return "old"
        cache.request("dashboard", "cmux", delayed, 1)
        cache.invalidate("dashboard")
        wait.set()
        eventually(lambda: cache.request("dashboard", "cmux", lambda: "new", 1)[0] == "new")
        clock[0] = 4
        def failed():
            raise TimeoutError
        self.assertEqual(cache.request("dashboard", "cmux", failed, 1), ("new", "STALE"))
        eventually(lambda: cache.entries["dashboard"].error)
        self.assertEqual(cache.request("dashboard", "cmux", failed, 1), ("new", "STALE"))


class HTTPConcurrencyTests(unittest.TestCase):
    def run_server(self, **kwargs):
        server = BoundedHTTPServer(("127.0.0.1", 0), cc.BaseHTTPRequestHandler)
        host = f"127.0.0.1:{server.server_port}"
        snap = lambda _: dict(ok=True, acceptance=False, observed_at="now", sections={
            key: dict(ok=False, error="fixture") for key in ("registry", "quota", "tasks", "server_after")})
        server.RequestHandlerClass = cc.handler_for("/test", host, None, "csrf",
                                                       snapshot=snap, **kwargs)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        def request(path, values=None):
            conn = http.client.HTTPConnection(host, timeout=3)
            try:
                if values is None:
                    conn.request("GET", "/test" + path)
                else:
                    conn.request("POST", "/test" + path, urlencode(dict(values, csrf="csrf")),
                                 {"Origin": "http://" + host, "Content-Type": "application/x-www-form-urlencoded"})
                response = conn.getresponse()
                return response.status, response.read().decode()
            finally:
                conn.close()
        return request

    def test_slow_provider_does_not_block_preview_or_duplicate_read(self):
        cache = ProviderReads()
        self.addCleanup(cache.close)
        entered, release = Event(), Event()
        calls = []
        def gpu_read():
            calls.append(1)
            entered.set()
            release.wait(3)
            return {}
        request = self.run_server(reads=cache, gpu=gpu_read)
        self.addCleanup(release.set)
        self.assertEqual(request("/inference")[0], 200)
        self.assertTrue(entered.wait(2))
        self.assertIn("Sağlayıcı verisi alınıyor", request("/inference")[1])
        self.assertEqual(request("/inference/preview", FIELDS)[0], 200)
        self.assertEqual(calls, [1])
        release.set()

    def test_expired_agent_state_is_not_rendered_as_live(self):
        clock = [0]
        cache = ProviderReads(clock=lambda: clock[0])
        self.addCleanup(cache.close)
        view = {"connected": True, "events": [], "errors": [], "observed_at": "then", "agents": [{
            "name": "fixture", "provider": "fixture", "profile": "fixture", "profile_model": None,
            "terminal_id": None, "terminal": "CONNECTED", "terminal_heartbeat": "then",
            "terminal_activity": None, "state": "RUNNING", "remaining": None,
            "quota_status": None, "quota_at": None, "native": {
                "state": "RUNNING", "model": "fixture", "reason": "NATIVE_HOOK",
                "heartbeat": "then", "activity": None, "task": "fixture",
            },
        }]}
        request = self.run_server(reads=cache, agents=SimpleNamespace(refresh=lambda _: view))
        request("/agents")
        eventually(lambda: cache.peek("agents") is not None)
        clock[0] = 11
        _, body = request("/agents")
        self.assertIn("STALE_READ", body)
        self.assertIn('class="status">UNKNOWN', body)
        self.assertNotIn('class="status">RUNNING', body)

    def test_duplicate_task_serialized(self):
        entered, release = Event(), Event()
        def local(_, form):
            if entered.is_set():
                raise ValueError("TASK_ALREADY_RECORDED_NO_RETRY")
            entered.set()
            release.wait(3)
            return {"task_id": form["task_id"]}
        request = self.run_server(local=local, poll=cc.Polling(None))
        self.addCleanup(release.set)
        status = []
        worker = lambda: status.append(request("/local-task", {"task_id": "same", "confirm": "YES"})[0])
        a, b = Thread(target=worker), Thread(target=worker)
        a.start()
        self.assertTrue(entered.wait(2))
        b.start()
        release.set()
        a.join(3)
        b.join(3)
        self.assertEqual(sorted(status), [200, 400])

    def test_stop_serialized_after_inflight_measurement(self):
        writer = Lock()
        clock = [0]
        calls = []
        entered, release = Event(), Event()
        def collect(*args, **kwargs):
            calls.append(clock[0])
            if len(calls) == 2:
                entered.set()
                release.wait(3)
            return "", {"checked": "fixture"}
        poll = cc.Polling(None, clock=lambda: clock[0], collect=collect)
        request = self.run_server(poll=poll, writes=writer)
        self.addCleanup(release.set)
        self.assertEqual(request("/poll-start", {"email": "test@example.com", "confirm": "YES"})[0], 200)
        clock[0] = 600
        def tick():
            with writer:
                poll.tick()
        a = Thread(target=tick)
        a.start()
        self.assertTrue(entered.wait(2))
        stopped = []
        b = Thread(target=lambda: stopped.append(request("/poll-stop", {})[0]))
        b.start()
        self.assertTrue(poll.view()["active"])
        release.set()
        a.join(3)
        b.join(3)
        self.assertEqual(stopped, [200])
        self.assertFalse(poll.view()["active"])
        clock[0] = 1200
        tick()
        self.assertEqual(calls, [0, 600])
