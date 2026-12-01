import datetime as dt
import http.client
from http.server import HTTPServer
from threading import Thread
import unittest

import agent_manager as agents
import control_center


NOW = dt.datetime(2026, 12, 1, 13, 0, tzinfo=dt.timezone.utc)
TID = "term_One"


def snapshot(rev="1", state="RUNNING_UNCLASSIFIED", after="same"):
    return {"sections": {
        "server_before": {"ok": True, "data": "same"},
        "server_after": {"ok": True, "data": after},
        "registry": {"ok": True, "data": {"agents": [{
            "name": "codex-pilot", "profile": "codex-01", "terminal_id": TID,
            "generation": "same", "live": {"state": state, "stream_revision": rev},
        }]}},
        "quota": {"ok": True, "data": {"profiles": [{
            "profile": "codex-01", "remaining": 0, "status": "CURRENT",
            "snapshot": {"checked": NOW.isoformat()},
        }]}},
    }}


def hook(state="working", **overrides):
    record = {"source": "hook", "terminal_id": TID, "state": state,
              "updated_at": NOW.isoformat(), "heartbeat_at": NOW.isoformat()}
    record.update(overrides)
    return record


class AgentManagerTests(unittest.TestCase):
    def manager(self, current=None, native=()):
        self.current = current or snapshot()
        return agents.AgentManager(snapshot=lambda _: self.current, native=lambda _: native,
                                   events=lambda _: [], clock=lambda: NOW)

    def test_terminal_connection_and_unknown_task_are_independent(self):
        view = self.manager().refresh(None)
        row, = view["agents"]
        self.assertEqual(row["terminal"], "CONNECTED")
        self.assertEqual(row["terminal_heartbeat"], NOW.isoformat())
        self.assertEqual(row["native"]["state"], "UNKNOWN")
        self.assertIsNone(row["native"]["heartbeat"])
        self.assertIsNone(row["terminal_activity"])
        self.assertEqual(row["remaining"], 0)

    def test_specific_native_states_and_task_association(self):
        for raw, expected in agents.NATIVE_STATES.items():
            with self.subTest(state=raw):
                record = hook(raw, task_id="task_A1")
                signal = agents.native_signal(record, NOW)
                self.assertEqual(signal["state"], expected)
                self.assertEqual(signal["activity"], NOW.isoformat())
                self.assertEqual(signal["heartbeat"], NOW.isoformat())
                if expected in {"RUNNING", "WAITING_APPROVAL", "WAITING_INPUT"}:
                    self.assertEqual(signal["task"], "task_A1")
                else:
                    self.assertIsNone(signal["task"])

    def test_guessable_ambiguous_and_stale_signals_stay_unknown(self):
        records = [hook("blocked"), hook("done"), hook("ended"), hook(source="socket"),
                   hook(updated_at=None), hook(updated_at=(NOW - dt.timedelta(minutes=5)).isoformat()),
                   hook(updated_at=(NOW + dt.timedelta(minutes=1)).isoformat())]
        for record in records:
            with self.subTest(record=record):
                self.assertEqual(agents.native_signal(record, NOW)["state"], "UNKNOWN")
        self.assertIsNone(agents.native_signal(hook(task_id="token:private"), NOW)["task"])

    def test_duplicate_native_and_generation_change_do_not_classify(self):
        read = self.manager(native=[hook(), hook()])
        self.assertEqual(read.refresh(None)["errors"], ["ambiguous_native"])
        self.current = snapshot(after="changed")
        row, = read.refresh(None)["agents"]
        self.assertEqual(row["terminal"], "UNKNOWN")
        self.assertEqual(row["native"]["state"], "UNKNOWN")

    def test_confirmed_exit_is_offline_without_task_completion(self):
        row, = self.manager(snapshot(state="EXITED"), [hook()]).refresh(None)["agents"]
        self.assertEqual(row["state"], "OFFLINE")
        self.assertIsNone(row["terminal_heartbeat"])
        self.assertEqual(row["native"]["state"], "UNKNOWN")

    def test_stream_change_updates_activity_without_guessing_task(self):
        read = self.manager()
        self.assertIsNone(read.refresh(None)["agents"][0]["terminal_activity"])
        self.current = snapshot(rev="2")
        view = read.refresh(None)
        self.assertEqual(view["agents"][0]["terminal_activity"], NOW.isoformat())
        self.assertEqual(view["agents"][0]["native"]["state"], "UNKNOWN")
        self.assertEqual(len(view["events"]), 1)
        self.current = snapshot(state="EXITED")
        self.assertEqual(len(read.refresh(None)["events"]), 2)

    def test_http_agent_view_and_mutation_denial(self):
        read = self.manager()
        with HTTPServer(("127.0.0.1", 0), control_center.BaseHTTPRequestHandler) as server:
            host = f"127.0.0.1:{server.server_port}"
            server.RequestHandlerClass = control_center.handler_for(
                "/private", host, None, "csrf", agents=read)
            worker = Thread(target=server.serve_forever, daemon=True)
            worker.start()
            client = http.client.HTTPConnection(host, timeout=5)
            try:
                client.request("GET", "/private/agents")
                response = client.getresponse()
                self.assertEqual(response.status, 200)
                markup = response.read().decode()
                for text in ("Live Agent Manager", "UNKNOWN", "CONNECTED", "Olay geçmişi"):
                    self.assertIn(text, markup)
                for method, path, headers, expected in (
                    ("GET", "/private/agents", {"Host": "other"}, 404),
                    ("POST", "/private/agents", {"Origin": f"http://{host}"}, 403),
                    ("POST", "/private/agents/dispatch", {"Origin": f"http://{host}"}, 403),
                ):
                    client.request(method, path, "csrf=csrf" if method == "POST" else None, headers)
                    response = client.getresponse()
                    self.assertEqual(response.status, expected)
                    response.read()
            finally:
                client.close()
                server.shutdown()
                worker.join(timeout=5)
