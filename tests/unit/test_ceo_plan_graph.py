"""Unit tests for single-version Kernel plan work graph (CEO delegation DAG)."""

from __future__ import annotations

import hashlib
import json
import unittest
from io import BytesIO
from wsgiref.util import setup_testing_defaults

from company_os.api.http.app import make_wsgi_app
from company_os.engine.ollama_adapter import OllamaGenerationResult
from company_os.runtime.live_task_runner import LiveOfficeTaskRunner


class _StubOllama:
    def generate(self, prompt: str, **kwargs):
        text = (
            "1. Kapsam ve kabul ölçütleri analiz edildi.\n"
            "2. Uzman üretim adımı ve regresyon doğrulama kontrolü tanımlandı.\n"
            "3. Bağımsız kalite kontrolü tamamlandı.\n"
            "KARAR: PASS"
        )
        return OllamaGenerationResult(
            model=kwargs.get("model") or "qwen2.5-coder:3b",
            response=text,
            eval_count=42,
            prompt_eval_count=10,
            total_duration_ms=120,
            response_sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
        )


def _call_wsgi(app, path: str):
    environ = {}
    setup_testing_defaults(environ)
    environ.update(REQUEST_METHOD="GET", PATH_INFO=path, QUERY_STRING="")
    environ["wsgi.input"] = BytesIO(b"")
    box = {}

    def start_response(status, headers):
        box["status"] = status
        box["headers"] = {k.lower(): v for k, v in headers}

    body = b"".join(app(environ, start_response))
    return box["status"], box["headers"], body


class CeoPlanGraphTests(unittest.TestCase):
    def test_build_plan_graphs_groups_ceo_subtasks_under_single_kernel_plan_with_stages(self):
        seq = {"n": 0}

        def persist(payload, _token):
            seq["n"] += 1
            return {
                "objective_id": "obj-1",
                "plan_id": payload.get("delegation_plan_id") or "plan-canonical-1",
                "task_id": f"pg-task-{seq['n']}",
                "revision": 1,
            }

        runner = LiveOfficeTaskRunner(
            ollama_client=_StubOllama(),
            persist_submission=persist,
        )
        parent = runner.submit_task(
            {
                "title": "CEO plan grafiği testi",
                "work_type": "SOFTWARE",
                "role_id": "MGR-01",
                "goal": "Yazılım değişikliği planla ve QA ile doğrula.",
            }
        )
        for _ in range(6):
            if runner.run_once() is None:
                break

        graphs = runner.build_plan_graphs()
        self.assertEqual(len(graphs), 1)
        g = graphs[0]
        self.assertEqual(g["parent_task_id"], parent["task_id"])
        self.assertEqual(g["plan_id"], "plan-canonical-1")
        self.assertTrue(g["plan_consistent"])
        self.assertGreaterEqual(len(g["nodes"]), 2)
        self.assertGreaterEqual(len(g["edges"]), 1)
        # QA-01 bağımlı görev olduğu için uzman görevden sonraki aşamada (stage >= 1) olmalı
        stages_by_role = {n["role_id"]: n["stage"] for n in g["nodes"]}
        self.assertEqual(stages_by_role.get("EXP-01"), 0)
        self.assertEqual(stages_by_role.get("QA-01"), 1)

    def test_http_plan_graph_endpoint_returns_graphs_and_supervisor_summary(self):
        runner = LiveOfficeTaskRunner(ollama_client=_StubOllama())
        app = make_wsgi_app(plan_graphs_provider=runner.build_plan_graphs)
        status, _, body = _call_wsgi(app, "/api/plan-graph")
        self.assertEqual(status, "200 OK")
        payload = json.loads(body.decode("utf-8"))
        self.assertEqual(payload["plan_graphs"], [])
        summary = runner.status_summary()
        self.assertIn("supervisor_bridge", summary)
        self.assertFalse(summary["supervisor_bridge"]["canonical_runner_bound"])
        self.assertFalse(summary["supervisor_bridge"]["canonical_ready_bound"])
        self.assertFalse(summary["supervisor_bridge"]["canonical_acceptor_bound"])


if __name__ == "__main__":
    unittest.main()
