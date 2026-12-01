from concurrent.futures import ThreadPoolExecutor
import http.client
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from urllib.parse import urlencode

import control_center
from read_cache import BoundedHTTPServer
from task_queue import Queue


class QueueTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "queue.sqlite3"
        self.now = 100
        self.queue = Queue(self.path, lambda: self.now)

    def create(self, title, target="local", priority=3, dependency=""):
        return self.queue.create(title, target, priority, 5, dependency)

    def test_get_does_not_create_store_and_creation_is_idempotent(self):
        self.assertEqual(self.queue.view(), ([], []))
        self.assertFalse(self.path.exists())
        values = ("one", "local", 3, 5, "", "a" * 32)
        self.assertEqual(self.queue.create(*values), self.queue.create(*values))
        with self.assertRaises(ValueError):
            self.queue.create("different", *values[1:])
        self.assertEqual(len(Queue(self.path).view()[0]), 1)

    def test_approval_dependencies_priority_and_results(self):
        first = self.create("first", priority=1)
        dependent = self.create("dependent", "kaggle-gpu", 5, first)
        second = self.create("second", priority=3)
        self.assertIsNone(self.queue.claim())
        for task in (dependent, first, second):
            self.queue.change(task, "approve")
        self.assertEqual(self.queue.run_next(), "SUCCEEDED")
        self.assertEqual(self.queue.run_next(), "SUCCEEDED")
        self.assertEqual(self.queue.run_next(), "SIMULATED")
        rows, events = self.queue.view()
        self.assertEqual([row["task"] for row in events if row["state"] == "RUNNING"],
                         [dependent, first, second])
        self.assertEqual(len(next(row["result"] for row in rows if row["id"] == first)), 64)

    def test_concurrent_claim_reserves_only_one_local_slot(self):
        for label in ("one", "two"):
            self.queue.change(self.create(label), "approve")
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda _: self.queue.claim(), range(8)))
        claimed = [job for job in results if job]
        self.assertEqual(len(claimed), 1)
        task, _, lease = claimed[0]
        self.assertFalse(self.queue.complete(task, "wrong", "SUCCEEDED", "none"))
        self.queue.change(task, "cancel")
        self.assertFalse(self.queue.complete(task, lease, "SUCCEEDED", "late"))
        self.assertIsNotNone(self.queue.claim())

    def test_timeout_leases_and_retry_require_new_approval(self):
        task = self.create("timeout")
        self.queue.change(task, "approve")
        _, _, original = self.queue.claim()
        self.now += 5
        self.assertEqual(self.queue.view()[0][0]["state"], "TIMED_OUT")
        self.assertFalse(self.queue.complete(task, original, "SUCCEEDED", "late"))
        self.queue.change(task, "retry")
        self.assertIsNone(self.queue.claim())
        self.queue.change(task, "approve")
        _, _, latest = self.queue.claim()
        self.assertNotEqual(original, latest)
        self.assertTrue(self.queue.complete(task, latest, "FAILED", "controlled"))
        self.queue.change(task, "retry")
        self.queue.change(task, "approve")
        _, _, latest = self.queue.claim()
        self.queue.complete(task, latest, "FAILED", "controlled")
        with self.assertRaises(ValueError):
            self.queue.change(task, "retry")

    def test_http_csrf_and_disabled_dispatch(self):
        with BoundedHTTPServer(("127.0.0.1", 0), control_center.BaseHTTPRequestHandler) as server:
            host = f"127.0.0.1:{server.server_port}"
            server.RequestHandlerClass = control_center.handler_for("/check", host, None, "csrf", tasks=self.queue)
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            client = http.client.HTTPConnection(host, timeout=5)
            origin = {"Origin": "http://" + host, "Content-Type": "application/x-www-form-urlencoded"}
            try:
                client.request("GET", "/check/tasks")
                response = client.getresponse()
                self.assertEqual(response.status, 200)
                self.assertIn("Merkezi Task Manager", response.read().decode())
                self.assertFalse(self.path.exists())
                data = dict(csrf="wrong", title="<example>", target="local", priority=3,
                            timeout=30, dependency="", request_id="b"*32)
                client.request("POST", "/check/tasks/create", urlencode(data), origin)
                response = client.getresponse()
                self.assertEqual(response.status, 403)
                response.read()
                data["csrf"] = "csrf"
                client.request("POST", "/check/tasks/create", urlencode(data), origin)
                response = client.getresponse()
                self.assertEqual(response.status, 200)
                self.assertIn("&lt;example&gt;", response.read().decode())
                client.request("POST", "/check/tasks/dispatch", "csrf=csrf", origin)
                response = client.getresponse()
                self.assertEqual(response.status, 403)
                response.read()
            finally:
                client.close()
                server.shutdown()
                thread.join(timeout=5)
