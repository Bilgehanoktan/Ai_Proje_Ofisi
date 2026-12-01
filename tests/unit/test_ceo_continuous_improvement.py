"""Unit and HTTP boundary tests for MGR-01 (CEO) Continuous Company Improvement (Kaizen)."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any
from uuid import uuid4

from company_os.api.http.app import make_wsgi_app
from company_os.runtime.agent_instances import AgentInstanceRegistry
from company_os.runtime.ceo_improvement import (
    KAIZEN_PREFIX,
    CeoContinuousImprovementEngine,
    CeoImprovementValidationError,
)
from company_os.runtime.deliverables_store import OfficeDeliverablesStore
from company_os.runtime.live_task_runner import LiveOfficeTaskRunner


def _wsgi_request(
    app: Any,
    method: str,
    path: str,
    *,
    body: dict[str, Any] | None = None,
    origin: str = "http://127.0.0.1:8765",
) -> tuple[str, dict[str, Any]]:
    raw = json.dumps(body).encode("utf-8") if body is not None else b""
    environ: dict[str, Any] = {
        "REQUEST_METHOD": method,
        "PATH_INFO": path,
        "QUERY_STRING": "",
        "HTTP_HOST": "127.0.0.1:8765",
        "HTTP_ORIGIN": origin,
        "wsgi.input": io.BytesIO(raw),
    }
    if body is not None:
        environ["CONTENT_TYPE"] = "application/json"
        environ["CONTENT_LENGTH"] = str(len(raw))
    captured: dict[str, str] = {}

    def start_response(status: str, _headers: list[tuple[str, str]]) -> None:
        captured["status"] = status

    chunks = app(environ, start_response)
    payload = json.loads(b"".join(chunks).decode("utf-8"))
    return captured["status"], payload


class CeoContinuousImprovementTests(unittest.TestCase):
    def test_detects_budget_unknown_and_failed_runs_without_kaizen_recursion(self) -> None:
        dispatched_specs: list[dict[str, Any]] = []
        engine = CeoContinuousImprovementEngine(
            task_submitter=lambda spec, _bearer: (
                dispatched_specs.append(spec) or {"task_id": f"task-{len(dispatched_specs)}"}
            ),
        )
        runs = [
            {
                "task_id": "t-fail-1",
                "title": "Tablo Denetimi",
                "work_type": "SPREADSHEET",
                "role_id": "EXP-04",
                "state": "REJECTED",
                "verification": {"reason": "SPREADSHEET_CELL_COUNT_ZERO"},
            },
            {
                "task_id": "t-kaizen-fail",
                "title": f"{KAIZEN_PREFIX} Önceki Kaizen Görevi",
                "work_type": "RESEARCH",
                "role_id": "MGR-01",
                "state": "REJECTED",
                "verification": {"reason": "SHOULD_NOT_RECURSE"},
            },
        ]
        promotions = [{"record_id": "mem-1", "state": "VERIFIED"}]
        budget = {"budget_limit_minor": 1000, "spent_minor": 200, "blocked_by_unknown": True}
        effects = [{"effect_id": "eff-1", "status": "UNKNOWN"}]

        snap = engine.evaluate_company_state(
            runs=runs,
            memory_promotions=promotions,
            budget=budget,
            external_effects=effects,
        )
        self.assertLess(snap["metrics"]["health_score"], 70)
        categories = {p["category"] for p in snap["proposals"]}
        self.assertIn("BUDGET_RECONCILIATION", categories)
        self.assertIn("QUALITY_REMEDIATION", categories)
        self.assertIn("MEMORY_GOVERNANCE", categories)

        # Ensure the failed [CEO-KAIZEN] task did NOT generate a recursive remediation proposal
        remediations = [p for p in snap["proposals"] if p["category"] == "QUALITY_REMEDIATION"]
        self.assertEqual(len(remediations), 1)
        self.assertIn("EXP-04", remediations[0]["title"])
        self.assertNotIn("SHOULD_NOT_RECURSE", remediations[0]["rationale"])

        # Separation of duties: memory promotion stays untouched until human action
        self.assertEqual(promotions[0]["state"], "VERIFIED")
        self.assertEqual(len(dispatched_specs), 0)

    def test_proactive_kaizen_and_bounded_auto_dispatch_respects_idle_and_cap(self) -> None:
        submitted: list[dict[str, Any]] = []
        engine = CeoContinuousImprovementEngine(
            task_submitter=lambda spec, _bearer: (
                submitted.append(spec) or {"task_id": f"auto-{len(submitted)}"}
            ),
            max_auto_dispatches=2,
        )

        # 1. Idle state without failures still yields 1 proactive Kaizen proposal
        snap0 = engine.evaluate_company_state(runs=[])
        self.assertEqual(snap0["open_proposals_count"], 1)
        self.assertEqual(snap0["proposals"][0]["category"], "PROACTIVE_KAIZEN")
        self.assertEqual(len(submitted), 0)

        # 2. Enabling auto-kaizen while a task is RUNNING must NOT auto-dispatch
        engine.set_auto_kaizen(True)
        busy_runs = [{"task_id": "r1", "title": "Aktif İş", "state": "RUNNING", "role_id": "EXP-01"}]
        engine.evaluate_company_state(runs=busy_runs)
        self.assertEqual(len(submitted), 0)

        # 3. Once queue is idle, auto-kaizen dispatches up to max_auto_dispatches=2 and then stops
        engine.evaluate_company_state(runs=[])
        self.assertEqual(len(submitted), 1)
        engine.evaluate_company_state(runs=[])
        self.assertEqual(len(submitted), 2)
        snap_capped = engine.evaluate_company_state(runs=[])
        self.assertEqual(len(submitted), 2)
        self.assertEqual(snap_capped["auto_dispatched_count"], 2)

    def test_http_endpoints_origin_guard_and_runner_settlement_hook(self) -> None:
        settled_ids: list[str] = []
        runner = LiveOfficeTaskRunner(
            ollama_client=None,
            on_task_settled=lambda rec: settled_ids.append(rec.task_id),
        )
        engine = CeoContinuousImprovementEngine(
            task_submitter=lambda spec, bearer: runner.submit_task(spec, bearer_token=bearer),
        )
        app = make_wsgi_app(
            ceo_improvement_provider=lambda: engine.evaluate_company_state(runs=runner.list_runs()),
            ceo_improvement_handler=lambda payload, bearer: engine.handle_action(
                payload,
                bearer_token=bearer,
                state_provider=lambda: {"runs": runner.list_runs()},
            ),
        )

        status_get, data_get = _wsgi_request(app, "GET", "/api/ceo-improvement")
        self.assertEqual(status_get, "200 OK")
        self.assertGreaterEqual(len(data_get["proposals"]), 1)
        prop_id = data_get["proposals"][0]["proposal_id"]

        # Cross-origin POST rejected
        status_bad_origin, err_origin = _wsgi_request(
            app,
            "POST",
            "/api/ceo-improvement",
            body={"action": "dispatch", "proposal_id": prop_id},
            origin="https://attacker.example",
        )
        self.assertEqual(status_bad_origin, "403 Forbidden")
        self.assertEqual(err_origin["error"], "ORIGIN_REJECTED")

        # Valid loopback dispatch queues real task in LiveOfficeTaskRunner
        status_disp, res_disp = _wsgi_request(
            app,
            "POST",
            "/api/ceo-improvement",
            body={"action": "dispatch", "proposal_id": prop_id},
        )
        self.assertEqual(status_disp, "200 OK")
        self.assertEqual(res_disp["result"]["proposal"]["state"], "DISPATCHED")
        queued_runs = runner.list_runs()
        self.assertEqual(len(queued_runs), 1)
        self.assertIn(KAIZEN_PREFIX, queued_runs[0]["title"])

        # Unknown proposal returns 404, invalid action returns 400
        status_404, _ = _wsgi_request(
            app,
            "POST",
            "/api/ceo-improvement",
            body={"action": "dismiss", "proposal_id": "missing-id"},
        )
        self.assertEqual(status_404, "404 Not Found")
        status_400, _ = _wsgi_request(
            app,
            "POST",
            "/api/ceo-improvement",
            body={"action": "invalid_cmd"},
        )
        self.assertEqual(status_400, "400 Bad Request")
        with self.assertRaises(CeoImprovementValidationError):
            engine.dismiss_proposal("")

    def test_memory_backlog_updates_in_place_and_runner_preserves_parent_and_skips_kaizen_promo(self) -> None:
        engine = CeoContinuousImprovementEngine()
        snap1 = engine.evaluate_company_state(
            memory_promotions=[{"record_id": "m1", "state": "VERIFIED"}],
        )
        mem_props_1 = [p for p in snap1["proposals"] if p["category"] == "MEMORY_GOVERNANCE"]
        self.assertEqual(len(mem_props_1), 1)
        first_id = mem_props_1[0]["proposal_id"]

        snap4 = engine.evaluate_company_state(
            memory_promotions=[{"record_id": f"m{i}", "state": "VERIFIED"} for i in range(4)],
        )
        mem_props_4 = [p for p in snap4["proposals"] if p["category"] == "MEMORY_GOVERNANCE"]
        self.assertEqual(len(mem_props_4), 1)
        self.assertEqual(mem_props_4[0]["proposal_id"], first_id)
        self.assertIn("Bekleyen 4", mem_props_4[0]["title"])

        # Runner parent inclusion in list_runs(limit=1) and [CEO-KAIZEN] skipping on_task_accepted
        class _StubOllama:
            default_model = "stub-model"

            @staticmethod
            def generate(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
                return {
                    "model": "stub-model",
                    "response": "1. Adım kontrolü\n2. Doğrulama adımı\n3. Sonuç özeti tamamlandı.",
                    "eval_count": 24,
                    "total_duration_ms": 5,
                }

        accepted_promos: list[str] = []
        runner = LiveOfficeTaskRunner(
            ollama_client=_StubOllama(),  # type: ignore[arg-type]
            on_task_accepted=lambda rec: accepted_promos.append(rec.title),
            verifier=lambda _spec, _exec: {"accepted": True, "verified_by": "TEST", "reason": "OK"},
        )
        created_kaizen = runner.submit_task(
            {
                "title": f"{KAIZEN_PREFIX} Test Kaizen",
                "goal": "Test kaizen hedefi uzun aciklama",
                "work_type": "RESEARCH",
                "role_id": "MGR-01",
            }
        )
        runner.run_once()
        # Kaizen task itself must not trigger MOD-012 product memory promotion candidate
        self.assertEqual(accepted_promos, [])
        # Even with limit=1, the delegated child pulls its parent MGR-01 task into list_runs
        runs_limited = runner.list_runs(limit=1)
        returned_ids = {r["task_id"] for r in runs_limited}
        self.assertIn(created_kaizen["task_id"], returned_ids)

    def test_agent_running_lease_and_ceo_deliverables_persistence(self) -> None:
        tid = str(uuid4())
        pid = str(uuid4())
        aid = str(uuid4())
        reg = AgentInstanceRegistry(stale_after_seconds=60.0)
        reg.register_agent(
            agent_instance_id=aid,
            tenant_id=tid,
            project_id=pid,
            role_id="QA-01",
            display_name="QA #1",
            worker_principal="worker-qa-01",
        )
        reg.assign_task(agent_instance_id=aid, task_id="task-123", task_title="Kalite Kontrol")
        listed = reg.list_authorized(
            tenant_id=tid,
            project_id=pid,
            allowed_tenant_id=tid,
            allowed_project_ids=frozenset({pid}),
        )
        self.assertEqual(listed[0]["state"], "RUNNING")
        self.assertIsInstance(listed[0]["lease_remaining_ms"], int)
        self.assertGreater(listed[0]["lease_remaining_ms"], 1000)

        class _StubGen:
            @staticmethod
            def to_dict() -> dict[str, Any]:
                return {
                    "model": "stub-model",
                    "response": "1. Somut bulgu\n2. Doğrulama adımı\n3. Sonuç özeti tamamlandı.",
                    "response_sha256": "stub-sha",
                    "eval_count": 30,
                    "total_duration_ms": 8,
                }

        class _StubOllama:
            default_model = "stub-model"

            @staticmethod
            def generate(*_args: Any, **_kwargs: Any) -> _StubGen:
                return _StubGen()

        with tempfile.TemporaryDirectory() as tmp:
            store = OfficeDeliverablesStore(Path(tmp) / "office_deliverables")
            runner = LiveOfficeTaskRunner(
                ollama_client=_StubOllama(),  # type: ignore[arg-type]
                deliverables_store=store,
                research_broker_reader=lambda path: {"relative_path": path, "receipt_id": "fixture-research-origin"},
                verifier=lambda _spec, _exec: {"accepted": True, "verified_by": "TEST", "reason": "OK"},
            )
            parent = runner.submit_task(
                {
                    "title": "Güvenlik Denetimi",
                    "goal": "RLS ve en az yetki sınırlarını denetle",
                    "work_type": "RESEARCH",
                    "role_id": "MGR-01",
                    "read_path": "fixture.txt",
                }
            )
            # Run parent + all delegated subtasks
            for _ in range(5):
                runner.run_once()

            runs = runner.list_runs(limit=10)
            parent_run = next(r for r in runs if r["task_id"] == parent["task_id"])
            ceo_rep = parent_run["ceo_final_report"]
            self.assertIsNotNone(ceo_rep)
            self.assertTrue(str(ceo_rep["report_filename"]).endswith("_ceo_raporu.md"))
            md_content = store.read_report(ceo_rep["report_filename"])
            self.assertIn("Ekip (Uzman Ajanlar) Tam Çıktıları", md_content)
            self.assertIn(ceo_rep["decision_subject_sha256"], md_content)
            self.assertIn("Kaynak makbuzu (receipt_id):** `fixture-research-origin`", md_content)

            # Path traversal rejected
            with self.assertRaises(ValueError):
                store.read_report("../outside.md")

            # Restart recovery loads persisted runs & CEO report
            restarted_runner = LiveOfficeTaskRunner(
                ollama_client=_StubOllama(),  # type: ignore[arg-type]
                deliverables_store=store,
            )
            restored = restarted_runner.list_runs(limit=10)
            self.assertTrue(any(r["task_id"] == parent["task_id"] and r["ceo_final_report"] for r in restored))

    def test_strip_prompt_echo_and_verifier_rejects_refusal_and_verbatim_copy(self) -> None:
        import hashlib
        from company_os.runtime.live_task_runner import strip_prompt_echo, verify_office_task_output

        echoed = (
            "**Görev Başlığı:** Güvenlik Denetimi\n"
            "**İş Türü:** RESEARCH\n"
            "**Ajan Rolü:** SEC-QA-AUDITOR-01\n"
            "**Hedef:** RLS ve yetki sınırlarını denetle.\n"
            "---\n"
            "1. FORCE RLS politikaları tüm tablolarda aktif olmalıdır.\n"
            "2. Superuser olmayan transport rolleri doğrulanmalıdır."
        )
        cleaned = strip_prompt_echo(echoed, "RLS ve yetki sınırlarını denetle.")
        self.assertTrue(cleaned.startswith("1. FORCE RLS"))
        self.assertNotIn("Görev Başlığı:", cleaned)

        # Refusal response must be REJECTED
        refusal_text = (
            "Üzgünüm, ama size verdiğiniz görev açıklaması tamamen eksik görünüyor. "
            "Daha fazla bilgi sağlamanız gerekiyor."
        )
        refusal_verdict = verify_office_task_output(
            {"goal": "Kalite kontrol listesini üret ve doğrula.", "work_type": "RESEARCH"},
            {
                "response": refusal_text,
                "response_sha256": hashlib.sha256(refusal_text.encode("utf-8")).hexdigest(),
                "eval_count": 25,
            },
        )
        self.assertFalse(refusal_verdict["accepted"])
        self.assertEqual(refusal_verdict["reason"], "FAILED_NO_REFUSAL_OR_EVASION")

        # Verbatim copy of task goal without new content must be REJECTED
        goal_text = "Ortak temiz kod kuralları doğrultusunda hata yakalama ve kaynak temizliği kontrol listesi hazırla."
        echo_only = f"Görev Başlığı: Test\nİş Türü: SOFTWARE\nAjan Rolü: EXP-01\nHedef:\n{goal_text}"
        echo_verdict = verify_office_task_output(
            {"goal": goal_text, "work_type": "SOFTWARE"},
            {
                "response": echo_only,
                "response_sha256": hashlib.sha256(echo_only.encode("utf-8")).hexdigest(),
                "eval_count": 30,
            },
        )
        self.assertFalse(echo_verdict["accepted"])
        self.assertEqual(echo_verdict["reason"], "FAILED_SUBSTANTIVE_NON_ECHO_CONTENT")


if __name__ == "__main__":
    unittest.main()
