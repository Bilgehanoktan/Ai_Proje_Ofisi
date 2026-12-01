import datetime as dt
import http.client
from http.server import HTTPServer
import json
from threading import Thread
import unittest
from urllib.parse import urlencode

import agent_manager
import control_center
import inference_center as center
from kaggle_center import BridgeError


REPORT = {
    "model": center.MODEL_ID, "status": "PASS", "generated_tokens": 687,
    "generation_seconds": 100, "answer": "<script>data</script>",
    "precision": "NF4 / FP16", "gpu_count": 2, "gpu_memory_gib": [14.56, 14.56],
    "peak_allocated_gib": [4.31, 6.63], "effective_tokens_per_second": 6.87,
    "device_map": {"a": 0, "b": "cuda:1", "c": "cuda:1"},
}
FIELDS = {"model": center.MODEL, "gpu": center.GPUS[0], "prompt": "$(echo text) <b>",
          "max_tokens": "128", "temperature": "0.7", "review": "YES"}


class InferenceTests(unittest.TestCase):
    def test_runtime_proof_is_distinct_from_report_label(self):
        result = center.read_report(json.dumps(REPORT))
        self.assertFalse(result["runtime4"])
        self.assertEqual(result["placements"], {"0": 1, "1": 2})
        self.assertEqual(result["peaks"], [4.31, 6.63])
        proof = dict(REPORT, schema_version=1, kaggle_ref="owner/first",
                     is_loaded_in_4bit=True, linear4bit_modules=40)
        self.assertTrue(center.read_report(json.dumps(proof), "owner/first")["runtime4"])
        with self.assertRaises(BridgeError):
            center.read_report(json.dumps(dict(REPORT, status="FAIL")))

    def test_existing_gpu_result_and_reference_recheck(self):
        calls = []
        def reader(operation, bridge):
            self.assertEqual(bridge, "gpu")
            calls.append(operation)
            ref = "owner/second" if len(calls) == 3 else "owner/first"
            return json.dumps(REPORT) if operation == "output" else f'{ref} has status "COMPLETE"'
        result = center.collect(reader)
        self.assertEqual(calls, ["status", "output", "status"])
        self.assertEqual(result["error"], "GPU_PILOT_CHANGED_DURING_READ")
        self.assertIsNone(result["report"])

    def test_input_bounds_and_command_text_preserved_as_data(self):
        self.assertEqual(center.preview(FIELDS)["prompt"], FIELDS["prompt"])
        for fields in (dict(FIELDS, temperature="nan"), dict(FIELDS, max_tokens="513"),
                       dict(FIELDS, prompt="ş" * 1001), dict(FIELDS, gpu="other")):
            with self.assertRaises(ValueError):
                center.preview(fields)

    def test_live_model_requires_trusted_fresh_signal(self):
        now = dt.datetime.now(dt.timezone.utc)
        fresh = {"source": "hook", "updated_at": now.isoformat(), "model": "gpt-5-codex",
                 "state": "working"}
        self.assertEqual(agent_manager.native_signal(fresh, now)["model"], "gpt-5-codex")
        self.assertIsNone(agent_manager.native_signal(dict(fresh, source="socket"), now)["model"])
        self.assertIsNone(agent_manager.native_signal(dict(fresh, model="secret-private"), now)["model"])

    def test_hook_health_returns_only_provider_flags(self):
        record = {"providers": [{"provider": "codex", "state": "installed", "path": "private"},
                                {"provider": "antigravity", "state": "missing"}]}
        self.assertEqual(agent_manager.hook_diagnostics(lambda _: record),
                         {"codex": True, "antigravity": False})

    def test_http_preview_escapes_prompt_and_never_runs_provider(self):
        with HTTPServer(("127.0.0.1", 0), control_center.BaseHTTPRequestHandler) as server:
            host = f"127.0.0.1:{server.server_port}"
            def forbidden_read():
                self.fail("Preview must not call Bridge")
            server.RequestHandlerClass = control_center.handler_for(
                "/private", host, None, "csrf", gpu=forbidden_read)
            worker = Thread(target=server.serve_forever, daemon=True)
            worker.start()
            client = http.client.HTTPConnection(host, timeout=5)
            try:
                good = {"Origin": f"http://{host}", "Content-Type": "application/x-www-form-urlencoded"}
                for endpoint, csrf, code in (("preview", "csrf", 200), ("preview", "other", 403),
                                              ("submit", "csrf", 403)):
                    client.request("POST", f"/private/inference/{endpoint}",
                                   urlencode(dict(FIELDS, csrf=csrf)), good)
                    response = client.getresponse()
                    self.assertEqual(response.status, code)
                    body = response.read().decode()
                    if code == 200:
                        self.assertIn("$(echo text) &lt;b&gt;", body)
                        self.assertIn("disabled>Buluta gönder", body)
            finally:
                client.close()
                server.shutdown()
                worker.join(timeout=5)
