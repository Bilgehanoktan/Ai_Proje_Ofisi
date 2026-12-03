"""Unit tests for local OllamaClient, LiveOfficeTaskRunner, and POST /api/office-tasks."""

from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from io import BytesIO
from pathlib import Path

from company_os.api.http.app import make_wsgi_app
from company_os.engine.ollama_adapter import OllamaClient, OllamaError, OllamaGenerationResult
from company_os.runtime.live_task_runner import (
    OfficeTaskCommitUnconfirmed,
    ENGINEER_PILOT_PROMPT,
    ENGINEER_PILOT_VERSION,
    LiveOfficeTaskRunner,
    OfficeTaskValidationError,
    validate_office_task_payload,
    verify_office_task_output,
)


class _StubOllama:
    def __init__(self, response_text: str, eval_count: int = 42):
        self.response_text = response_text
        self.eval_count = eval_count
        self.calls: list[dict] = []

    def generate(self, prompt: str, *, model: str | None = None, system: str | None = None, temperature: float = 0.2):
        self.calls.append({"prompt": prompt, "model": model, "system": system, "temperature": temperature})
        return OllamaGenerationResult(
            model=model or "qwen2.5-coder:3b",
            response=self.response_text,
            response_sha256=hashlib.sha256(self.response_text.encode("utf-8")).hexdigest(),
            prompt_eval_count=25,
            eval_count=self.eval_count,
            total_duration_ms=120,
        )


class OllamaAdapterTests(unittest.TestCase):
    def test_rejects_non_loopback_base_url(self):
        with self.assertRaises(OllamaError):
            OllamaClient(base_url="https://api.example.com")
        with self.assertRaises(OllamaError):
            OllamaClient(base_url="http://192.168.1.10:11434")

    def test_rejects_empty_prompt(self):
        client = OllamaClient()
        with self.assertRaises(OllamaError):
            client.generate("   ")

    def test_strong_first_then_fallback_on_http_500_and_retries_strong_next_call(self):
        client = OllamaClient(
            default_model="qwen2.5-coder:7b",
            fallback_models=("qwen2.5-coder:3b", "llama3.2:3b"),
        )
        attempted: list[str] = []
        strong_fail_once = {"fail": True}

        def fake_request(_method, _path, payload=None, *, timeout=None):
            model = payload["model"]
            attempted.append(model)
            if model == "qwen2.5-coder:7b" and strong_fail_once["fail"]:
                strong_fail_once["fail"] = False
                raise OllamaError("OLLAMA_HTTP_500")
            return {"model": model, "response": f"ok:{model}", "eval_count": 12}

        client._request_json = fake_request  # type: ignore[method-assign]

        first = client.generate("Birinci görev")
        self.assertEqual(attempted, ["qwen2.5-coder:7b", "qwen2.5-coder:3b"])
        self.assertEqual(first.model, "qwen2.5-coder:3b")
        self.assertEqual(first.fallback_from, "qwen2.5-coder:7b")
        self.assertEqual(first.to_dict().get("fallback_from"), "qwen2.5-coder:7b")

        # Next call MUST try the strong model first again
        second = client.generate("İkinci görev")
        self.assertEqual(attempted, ["qwen2.5-coder:7b", "qwen2.5-coder:3b", "qwen2.5-coder:7b"])
        self.assertEqual(second.model, "qwen2.5-coder:7b")
        self.assertIsNone(second.fallback_from)
        self.assertNotIn("fallback_from", second.to_dict())

    def test_does_not_fallback_on_unreachable_and_fails_closed_when_all_500(self):
        client = OllamaClient(
            default_model="qwen2.5-coder:7b",
            fallback_models=("qwen2.5-coder:3b",),
        )
        attempted: list[str] = []

        def fail_unreachable(_method, _path, payload=None, *, timeout=None):
            attempted.append(payload["model"])
            raise OllamaError("OLLAMA_UNREACHABLE")

        client._request_json = fail_unreachable  # type: ignore[method-assign]
        with self.assertRaises(OllamaError):
            client.generate("Deneme")
        self.assertEqual(attempted, ["qwen2.5-coder:7b"])

        attempted.clear()

        def fail_all_500(_method, _path, payload=None, *, timeout=None):
            attempted.append(payload["model"])
            raise OllamaError("OLLAMA_HTTP_500")

        client._request_json = fail_all_500  # type: ignore[method-assign]
        with self.assertRaises(OllamaError):
            client.generate("Deneme 2")
        self.assertEqual(attempted, ["qwen2.5-coder:7b", "qwen2.5-coder:3b"])


class LiveOfficeTaskRunnerTests(unittest.TestCase):
    def test_persisted_read_uses_kernel_attempt_for_independent_confirmation(self):
        seen = []

        def read(scope):
            seen.append(scope)
            return {"attempt_id": "native-attempt", "receipt_id": "native-receipt",
                    "relative_path": scope["read_path"], "sha256": "1" * 64}

        def confirm(scope, receipt):
            return scope == {**seen[0], "attempt_id": "native-attempt"} and receipt == "native-receipt"

        runner = LiveOfficeTaskRunner(
            ollama_client=_StubOllama("Kapsamlı görev için örnek araştırma çıktısı."),
            persist_submission=lambda spec, token: {"persisted": True, "task_id": "native-task"},
            registry_tenant_id="native-tenant", project_id="native-project",
            kernel_research_read=read, research_receipt_readback=confirm,
        )
        runner.submit_task({"work_type": "RESEARCH", "role_id": "EXP-02",
                            "title": "Kaynak doğrulama", "goal": "Kaynak makbuzunu kontrol et.",
                            "read_path": "task_title.py"})
        runner.run_once()
        result = runner.list_runs()[0]
        self.assertEqual(result["state"], "ACCEPTED")
        self.assertEqual(result["attempt_id"], "native-attempt")
        self.assertEqual(seen, [{"tenant_id": "native-tenant", "project_id": "native-project",
                                 "task_id": "native-task", "read_path": "task_title.py"}])

    def test_persisted_research_acceptance_requires_confirmed_receipt(self):
        task = {
            "tenant_id": "tenant-1",
            "task_id": "task-1",
            "attempt_id": "attempt-1",
            "work_type": "RESEARCH",
            "read_path": "research_note.txt",
            "db_persisted": True,
        }
        result = {"broker_read_receipt": {"receipt_id": "receipt-1"}}
        for confirms in (False, True):
            with self.subTest(confirms=confirms):
                calls = []

                def readback(scope, receipt_id):
                    calls.append((scope, receipt_id))
                    return confirms

                runner = LiveOfficeTaskRunner(
                    persist_submission=lambda payload, bearer: {},
                    project_id="project-1",
                    verifier=lambda submitted, output: {"accepted": True},
                    research_receipt_readback=readback,
                )
                verdict = runner._verify_task(task, result)
                self.assertIs(verdict["accepted"], confirms)
                expected_scope = {
                    key: task[key] for key in ("tenant_id", "task_id", "attempt_id", "read_path")
                }
                expected_scope["project_id"] = "project-1"
                self.assertEqual(calls, [(expected_scope, "receipt-1")])

    def test_research_receipt_must_match_requested_file(self):
        task = {"work_type": "RESEARCH", "read_path": "research_note.txt"}
        response = "Araştırmanın beklenen örnek çıktısı."
        result = {
            "response": response,
            "response_sha256": hashlib.sha256(response.encode("utf-8")).hexdigest(),
            "eval_count": 1,
        }
        for receipt in ({}, {"relative_path": "other_note.txt"}, {"source": task["read_path"]}):
            with self.subTest(receipt=receipt):
                verdict = verify_office_task_output(task, dict(result, broker_read_receipt=receipt))
                self.assertFalse(verdict["accepted"])
                self.assertEqual(verdict["reason"], "FAILED_BROKER_READ_RECEIPT_SOURCE_MATCH")
        verdict = verify_office_task_output(
            task, dict(result, broker_read_receipt={"relative_path": task["read_path"]})
        )
        self.assertFalse(verdict["accepted"])
        self.assertEqual(verdict["reason"], "FAILED_BROKER_READ_RECEIPT_EVIDENCE_PRESENT")
        self.assertTrue(verify_office_task_output(
            task, dict(result, broker_read_receipt={"relative_path": task["read_path"], "sha256": "a" * 64})
        )["accepted"])

        bad_sheet = verify_office_task_output(
            {"work_type": "SPREADSHEET", "read_path": "budget.xlsx"},
            dict(result, broker_read_receipt={"relative_path": "budget.xlsx", "cell_count": 0}),
        )
        self.assertFalse(bad_sheet["accepted"])
        self.assertEqual(bad_sheet["reason"], "FAILED_SPREADSHEET_CELLS_POSITIVE")

        bad_obl = verify_office_task_output(
            {"work_type": "OBLIGATION", "read_path": "reg.html"},
            dict(result, broker_read_receipt={"source": "reg.html", "uncertainty": 0.9}),
        )
        self.assertFalse(bad_obl["accepted"])
        self.assertEqual(bad_obl["reason"], "FAILED_OBLIGATION_UNCERTAINTY_BOUNDED")

    def test_engineer_pilot_requires_active_matching_catalog_digest(self):
        from unittest.mock import Mock

        stub = _StubOllama("Test çıktısı")
        catalog = Mock()
        entry = {
            "tenant_id": "pilot-tenant",
            "kind": "ROLE",
            "name": "EXP-01",
            "version": ENGINEER_PILOT_VERSION,
            "digest": hashlib.sha256(ENGINEER_PILOT_PROMPT.encode("utf-8")).hexdigest(),
            "active": True,
        }
        runner = LiveOfficeTaskRunner(
            ollama_client=stub,
            registry_tenant_id="pilot-tenant",
            engineer_pilot_catalog=catalog,
        )
        task = {
            "task_id": "pilot-task",
            "title": "Başlık normalizasyonu",
            "goal": "Boş girdiyi koruyan en küçük değişikliği öner.",
            "work_type": "SOFTWARE",
            "role_id": "EXP-01",
        }
        catalog.list_catalog_entries.return_value = [{**entry, "digest": "wrong"}]
        with self.assertRaisesRegex(OfficeTaskValidationError, "CATALOG_PIN"):
            runner._execute_task(task)
        self.assertEqual(stub.calls, [])

        catalog.list_catalog_entries.return_value = [entry]
        result = runner._execute_task(task)
        self.assertEqual(stub.calls[0]["system"], ENGINEER_PILOT_PROMPT)
        self.assertEqual(result["role_profile"]["sha256"], entry["digest"])
        self.assertEqual(result["model_profile"]["name"], "qwen2.5-coder:3b")

        from company_os.catalog.memory_promotion import DEFAULT_ROLE_CARDS

        exp02_spec = DEFAULT_ROLE_CARDS["EXP-02"]
        catalog.list_catalog_entries.return_value = [
            entry,
            {
                "tenant_id": "pilot-tenant",
                "kind": "ROLE",
                "name": exp02_spec.name,
                "version": exp02_spec.version,
                "digest": exp02_spec.digest,
                "active": True,
            },
        ]
        res_task = {
            "task_id": "res-pilot-task",
            "title": "Araştırma rol profili",
            "goal": "Kaynak makbuzunu ve belirsizlik sınırını özetle.",
            "work_type": "RESEARCH",
            "role_id": "EXP-02",
            "model": "qwen2.5-coder:7b",
        }
        res_out = runner._execute_task(res_task)
        self.assertEqual(stub.calls[-1]["system"], exp02_spec.content)
        self.assertEqual(res_out["role_profile"]["name"], "EXP-02")
        self.assertEqual(res_out["role_profile"]["sha256"], exp02_spec.digest)
        self.assertEqual(res_out["model_profile"]["name"], "qwen2.5-coder:7b")

    def test_validation_rejects_invalid_fields(self):
        with self.assertRaises(OfficeTaskValidationError):
            validate_office_task_payload({"title": "ab", "goal": "Yeterince uzun bir hedef metni"})
        with self.assertRaises(OfficeTaskValidationError):
            validate_office_task_payload({"title": "Gecerli", "goal": "kisa"})
        with self.assertRaises(OfficeTaskValidationError):
            validate_office_task_payload(
                {"title": "Gecerli", "goal": "Yeterince uzun bir hedef metni", "work_type": "UNKNOWN"}
            )
        with self.assertRaises(OfficeTaskValidationError):
            validate_office_task_payload(
                {"title": "Gecerli", "goal": "Yeterince uzun bir hedef metni", "role_id": "BAD"}
            )

    def test_submit_run_once_accepts_and_emits_events(self):
        stub = _StubOllama("1. Kod incelendi.\n2. Birim testleri ile dogrulandi.\n3. Temiz sonuc hazir.")
        persisted_results = []
        runner = LiveOfficeTaskRunner(
            tenant_id="t1",
            ollama_client=stub,  # type: ignore[arg-type]
            persist_result=lambda rec: persisted_results.append(rec.state),
            poll_interval_seconds=0.0,
        )
        submitted = runner.submit_task(
            {
                "title": "Baslik normalizasyonu analizi",
                "goal": "Baslik normalizasyonu icin adimlari ve test planini cikar.",
                "work_type": "RESEARCH",
                "role_id": "EXP-02",
                "acceptance_criteria": ["En az 2 somut adim icermeli"],
            }
        )
        self.assertEqual(submitted["state"], "QUEUED")
        summary = runner.run_once()
        self.assertIsNotNone(summary)
        self.assertEqual(summary.outcome, "ACCEPTED")
        self.assertEqual(persisted_results, ["ACCEPTED"])
        runs = runner.list_runs()
        self.assertEqual(runs[0]["state"], "ACCEPTED")
        self.assertEqual(runs[0]["verification"]["verified_by"], "INDEPENDENT_LOCAL_VERIFIER")
        event_kinds = [ev.event_type for ev in runner.recent_events()]
        self.assertEqual(event_kinds, ["OfficeTaskQueued", "WorkerTaskClaimed", "WorkerTaskAccepted"])

    def test_short_model_output_is_rejected_by_independent_verifier(self):
        stub = _StubOllama("kisa", eval_count=2)
        runner = LiveOfficeTaskRunner(ollama_client=stub, poll_interval_seconds=0.0)  # type: ignore[arg-type]
        runner.submit_task(
            {
                "title": "Kisa cikti red testi",
                "goal": "Dogrulayici kisa ciktiyi reddetmelidir.",
                "work_type": "SOFTWARE",
                "role_id": "EXP-01",
            }
        )
        summary = runner.run_once()
        self.assertEqual(summary.outcome, "REJECTED")
        self.assertEqual(runner.list_runs()[0]["state"], "REJECTED")

    def test_permission_error_during_persistence_does_not_enqueue(self):
        def _deny(_spec, _bearer):
            raise PermissionError("OWNER_SESSION_TOKEN_REQUIRED")

        runner = LiveOfficeTaskRunner(
            ollama_client=_StubOllama("Yeterince uzun bir yanit metni."),  # type: ignore[arg-type]
            persist_submission=_deny,
        )
        with self.assertRaises(PermissionError):
            runner.submit_task(
                {"title": "Yetkisiz istek", "goal": "Yetkisiz istek kuyruga girmemelidir."}
            )
        self.assertEqual(runner.list_runs(), [])

    def test_ceo_mgr01_auto_delegates_to_specialist_and_qa(self):
        stub = _StubOllama("1. Gorev parcalandi.\n2. Uygulama ve QA dogrulama adimlari tanimlandi.")
        runner = LiveOfficeTaskRunner(
            tenant_id="t1",
            ollama_client=stub,  # type: ignore[arg-type]
            poll_interval_seconds=0.0,
        )
        parent = runner.submit_task(
            {
                "title": "Yeni API ucunu tasarla",
                "goal": "CEO olarak hedefi parcala, muhendise ve QA'ya delege et.",
                "work_type": "SOFTWARE",
                "role_id": "MGR-01",
            }
        )
        runner.run_once()
        # CEO run should be ACCEPTED and should have delegated 2 subtasks (EXP-01 + QA-01)
        runs_after_ceo = {r["task_id"]: r for r in runner.list_runs(limit=10)}
        parent_rec = runs_after_ceo[parent["task_id"]]
        self.assertEqual(parent_rec["state"], "ACCEPTED")
        self.assertEqual(len(parent_rec["delegated_task_ids"]), 2)

        # Execute both delegated subtasks
        runner.run_once()
        runner.run_once()
        all_runs = {r["task_id"]: r for r in runner.list_runs(limit=10)}
        child_roles = {all_runs[cid]["role_id"] for cid in parent_rec["delegated_task_ids"]}
        child_states = {all_runs[cid]["state"] for cid in parent_rec["delegated_task_ids"]}
        self.assertEqual(child_roles, {"EXP-01", "QA-01"})
        self.assertEqual(child_states, {"ACCEPTED"})
        self.assertTrue(
            all(all_runs[cid]["parent_task_id"] == parent["task_id"] for cid in parent_rec["delegated_task_ids"])
        )
        final_parent = all_runs[parent["task_id"]]
        self.assertIsNotNone(final_parent["ceo_final_report"])
        self.assertTrue(final_parent["ceo_final_report"]["all_accepted"])
        report = final_parent["ceo_final_report"]
        self.assertEqual(report["decision"], "İNSAN KARARI BEKLENİYOR")
        self.assertEqual(report["kernel_verification_status"], "UNCONFIRMED")
        subject = report["decision_subject"]
        self.assertEqual(subject["task_id"], parent["task_id"])
        self.assertEqual({item["task_id"] for item in subject["tasks"]}, set(parent_rec["delegated_task_ids"]))
        self.assertTrue(all(item["verification_scope"] == "LOCAL_STRUCTURAL_CHECK" for item in subject["tasks"]))
        subject_bytes = json.dumps(subject, sort_keys=True, separators=(",", ":")).encode("utf-8")
        self.assertEqual(report["decision_subject_sha256"], hashlib.sha256(subject_bytes).hexdigest())
        self.assertEqual(final_parent["ceo_final_report"]["completed_subtasks"], 2)
        event_types = [ev.event_type for ev in runner.recent_events()]
        self.assertIn("CeoDelegatedSubtasks", event_types)
        self.assertIn("CeoFinalReportReady", event_types)

    def test_ceo_children_keep_parent_kernel_plan_after_snapshot_reload(self):
        from company_os.runtime.deliverables_store import OfficeDeliverablesStore

        submissions = []

        def persist(spec, bearer):
            submissions.append(spec)
            return {"task_id": f"task-{spec['role_id']}", "plan_id": "kernel-plan"}

        with tempfile.TemporaryDirectory() as directory:
            store = OfficeDeliverablesStore(Path(directory))
            runner = LiveOfficeTaskRunner(
                tenant_id="t1",
                ollama_client=_StubOllama("1. Uygulama ve kalite adımları belirlendi."),
                persist_submission=persist,
                deliverables_store=store,
                poll_interval_seconds=0.0,
            )
            parent = runner.submit_task({
                "title": "Yeni API ucunu tasarla",
                "goal": "Hedefi uzman ve kalite kontrol görevlerine ayır.",
                "work_type": "SOFTWARE",
                "role_id": "MGR-01",
                "delegation_parent_task_id": "untrusted",
            })
            runner.run_once()
            self.assertNotIn("delegation_parent_task_id", submissions[0])
            self.assertEqual(len(submissions), 3)
            for spec in submissions[1:]:
                self.assertEqual(spec["delegation_parent_task_id"], parent["task_id"])
                self.assertEqual(spec["delegation_plan_id"], "kernel-plan")
            self.assertEqual(submissions[2]["delegation_depends_on_task_id"], "task-EXP-01")

            reopened = LiveOfficeTaskRunner(tenant_id="t1", deliverables_store=store, ollama_client=runner.ollama)
            runs = {item["task_id"]: item for item in reopened.list_runs(limit=10)}
            root = runs[parent["task_id"]]
            self.assertEqual(len(root["delegated_task_ids"]), 2)
            for child_id in root["delegated_task_ids"]:
                self.assertEqual(runs[child_id]["db_receipt"]["plan_id"], "kernel-plan")
                self.assertEqual(runs[child_id]["parent_task_id"], root["task_id"])
            self.assertEqual(runs["task-QA-01"]["depends_on_task_id"], "task-EXP-01")

            production = runner._claim_next()
            self.assertEqual(production["task_id"], "task-EXP-01")
            self.assertIsNone(runner._claim_next())
            output = runner._execute_task(production)
            runner._verify_task(production, output)
            qa = runner._claim_next()
            self.assertEqual(qa["task_id"], "task-QA-01")
            review = runner._execute_task(qa)
            self.assertIn(output["response"], runner.ollama.calls[-1]["prompt"])
            self.assertEqual(review["qa_review_source"]["production_task_id"], production["task_id"])
            self.assertEqual(review["qa_review_source"]["response_sha256"], output["response_sha256"])

    def test_ceo_report_preserves_failed_qa_assignment(self):
        def persist(spec, bearer):
            if spec["role_id"] == "QA-01":
                raise PermissionError("QA assignment refused")
            return {}

        runner = LiveOfficeTaskRunner(
            tenant_id="t1",
            ollama_client=_StubOllama("1. Uygulama ve kalite adımları belirlendi."),
            persist_submission=persist,
            poll_interval_seconds=0.0,
        )
        parent = runner.submit_task({
            "title": "Yeni API ucunu tasarla",
            "goal": "Hedefi uzman ve kalite kontrol görevlerine ayır.",
            "work_type": "SOFTWARE",
            "role_id": "MGR-01",
        })
        runner.run_once()
        runner.run_once()

        runs = {run["task_id"]: run for run in runner.list_runs(limit=10)}
        completed = runs[parent["task_id"]]
        self.assertEqual(completed["delegation_failed_roles"], ["QA-01"])
        self.assertFalse(completed["ceo_final_report"]["all_accepted"])
        self.assertIn("1/2", completed["ceo_final_report"]["summary"])

    def test_canonical_software_runner_preserves_exact_delivery_evidence(self):
        proof = {
            "scope": "KERNEL_TECHNICAL_ACCEPTANCE", "task_id": "native-task",
            "project_id": "fixture-project", "tenant_id": "t1", "attempt_id": "native-attempt",
            "record_id": "acceptance", "verification_run_id": "verification",
            "evidence_id": "evidence", "build_digest": "a" * 64, "head_digest": "b" * 64, "task_revision": 2,
        }
        model = _StubOllama("Local fallback must never be called")
        verification = {
            "verification_id": "verification", "evidence_id": "evidence",
            "acceptance": {"state": "ACCEPTED", "task_id": "native-task",
                           "attempt_id": "native-attempt", "acceptance_id": "acceptance",
                           "head_digest": "b" * 64, "task_revision": 2},
        }

        def execute(evidence):
            ready = False
            runner = LiveOfficeTaskRunner(
                ollama_client=model, project_id="fixture-project",
                persist_submission=lambda spec, bearer: {"task_id": "native-task"},
                canonical_software_runner=lambda task: {
                    "outcome": "KERNEL_ACCEPTANCE_RECORDED",
                    "delivery_evidence": evidence, "verification": verification,
                },
                canonical_software_ready=lambda scope: ready,
            )
            runner.submit_task({"title": "Canonical software", "goal": "Exercise the configured workflow"})
            self.assertIsNone(runner.run_once())
            pending = runner.list_runs()[0]
            self.assertEqual(pending["state"], "QUEUED")
            self.assertEqual(pending["wait_reason"], "SUPERVISOR_ADMISSION_PENDING")
            ready = True
            runner.run_once()
            return runner.list_runs()[0]

        run = execute(proof)
        self.assertEqual(run["exec_result"]["delivery_evidence"], proof)
        self.assertEqual(run["verification"]["evidence_scope"], "KERNEL_TECHNICAL_ACCEPTANCE")
        self.assertEqual(run["attempt_id"], proof["attempt_id"])
        for changes in ({"tenant_id": "foreign"}, {"attempt_id": "wrong-attempt"},
                        {"record_id": "wrong-record"}, {"build_digest": "malformed"}, {"task_revision": 1}):
            with self.subTest(changes=changes):
                rejected = execute({**proof, **changes})
                self.assertEqual(rejected["state"], "ERROR")
                self.assertIsNone(rejected["exec_result"])
        self.assertEqual(model.calls, [])


    def test_sealed_software_waits_for_human_without_accepting_or_rejecting(self):
        subject = {
            "task_id": "native-task", "project_id": "fixture-project", "tenant_id": "t1",
            "attempt_id": "native-attempt", "expected_task_revision": 2,
            "verification_run_id": "verification", "evidence_id": "evidence",
            "build_digest": "a" * 64, "head_digest": "b" * 64, "seal_digest": "c" * 64,
        }
        verification = {
            "verification_id": "verification", "evidence_id": "evidence", "seal_digest": "c" * 64,
        }
        accepted = []
        for evidence_id, outcome in (("evidence", "WAITING_HUMAN"), ("other", "ERROR")):
            with self.subTest(evidence_id=evidence_id):
                runner = LiveOfficeTaskRunner(
                    ollama_client=_StubOllama("unused"), project_id="fixture-project",
                    persist_submission=lambda spec, bearer: {"task_id": "native-task"},
                    canonical_software_runner=lambda task: {
                        "outcome": "KERNEL_VERIFICATION_SEALED", "human_acceptance": "PENDING",
                        "acceptance_subject": {**subject, "evidence_id": evidence_id},
                        "verification": verification,
                    },
                    on_task_accepted=accepted.append,
                )
                runner.submit_task({"title": "Canonical software", "goal": "Review sealed evidence"})
                self.assertEqual(runner.run_once().outcome, outcome)
                run = runner.list_runs()[0]
                self.assertEqual(run["state"], outcome)
                if outcome == "WAITING_HUMAN":
                    self.assertEqual(run["exec_result"]["sealed_delivery"]["evidence_id"], evidence_id)
                    self.assertFalse(run["verification"]["accepted"])
        self.assertEqual(accepted, [])


class OfficeTasksWsgiTests(unittest.TestCase):
    def test_wsl_submission_timeout_is_uncertain_and_does_not_retry(self):
        from subprocess import TimeoutExpired
        from unittest.mock import Mock, patch

        from scripts.operations import start_office_local as launcher

        fixture = Mock()
        fixture.is_file.return_value = True
        fixture.read_bytes.return_value = b"synthetic-profile"
        with (
            patch.object(launcher.sys, "platform", "win32"),
            patch.object(launcher, "DEFAULT_KERNEL_PROFILE", fixture),
            patch.object(launcher.subprocess, "run", side_effect=TimeoutExpired("wsl", 30)) as run,
        ):
            with self.assertRaises(OfficeTaskCommitUnconfirmed):
                launcher._persist_submission_via_wsl_kernel(
                    "fixture", {}, None, require_session_token=False,
                )
        run.assert_called_once()

    def test_unconfirmed_kernel_commit_returns_conflict(self):
        def unconfirmed(payload, bearer):
            raise OfficeTaskCommitUnconfirmed()

        app = make_wsgi_app(office_task_submitter=unconfirmed)
        status, body = self._call(
            app, "POST", "/api/office-tasks", body=b"{}",
            headers={"CONTENT_TYPE": "application/json", "HTTP_ORIGIN": "http://127.0.0.1:8765"},
        )
        self.assertEqual(status, "409 Conflict")
        self.assertEqual(json.loads(body), {"error": "OFFICE_TASK_COMMIT_UNCONFIRMED"})

    def _call(self, app, method: str, path: str, *, body: bytes = b"", headers: dict[str, str] | None = None):
        status_box = []

        def start_response(status, resp_headers):
            status_box.append((status, dict(resp_headers)))

        env = {
            "REQUEST_METHOD": method,
            "PATH_INFO": path,
            "QUERY_STRING": "",
            "CONTENT_LENGTH": str(len(body)),
            "wsgi.input": BytesIO(body),
            "HTTP_HOST": "127.0.0.1:8765",
        }
        for k, v in (headers or {}).items():
            env[k] = v
        out = b"".join(app(env, start_response))
        return status_box[0][0], out

    def test_readonly_app_still_rejects_post_office_tasks_with_405(self):
        app = make_wsgi_app()
        st, _ = self._call(app, "POST", "/api/office-tasks", body=b"{}")
        self.assertTrue(st.startswith("405"))

    def test_office_tasks_post_origin_and_success_flow(self):
        received = {}
        runner = LiveOfficeTaskRunner(
            ollama_client=_StubOllama("Detayli ve dogrulanabilir ajan yaniti hazirlandi."),  # type: ignore[arg-type]
            persist_submission=lambda spec, bearer: (
                received.update({"bearer": bearer, "title": spec["title"]})
                or {"persisted": bool(bearer), "mode": "TEST"}
            ),
        )
        app = make_wsgi_app(
            office_task_submitter=lambda payload, bearer: runner.submit_task(payload, bearer_token=bearer),
            office_tasks_provider=runner.list_runs,
        )

        # Foreign origin rejected
        st_bad, _ = self._call(
            app,
            "POST",
            "/api/office-tasks",
            body=b"{}",
            headers={"CONTENT_TYPE": "application/json", "HTTP_ORIGIN": "https://evil.example"},
        )
        self.assertTrue(st_bad.startswith("403"))

        # Valid submission succeeds
        payload = json.dumps(
            {
                "title": "Canli ofis gorevi",
                "goal": "Ofis ekranindan gonderilen gorevin kuyruga alinmasi.",
                "work_type": "SOFTWARE",
                "role_id": "EXP-01",
            }
        ).encode("utf-8")
        st_ok, body_ok = self._call(
            app,
            "POST",
            "/api/office-tasks",
            body=payload,
            headers={
                "CONTENT_TYPE": "application/json",
                "HTTP_ORIGIN": "http://127.0.0.1:8765",
                "HTTP_AUTHORIZATION": "Bearer test-session-token",
            },
        )
        self.assertTrue(st_ok.startswith("201"))
        data = json.loads(body_ok)
        self.assertEqual(data["status"], "QUEUED")
        self.assertEqual(received["bearer"], "test-session-token")

        # GET /api/office-tasks lists the queued task
        st_list, body_list = self._call(app, "GET", "/api/office-tasks")
        self.assertTrue(st_list.startswith("200"))
        self.assertEqual(len(json.loads(body_list)["runs"]), 1)

    def test_research_task_with_broker_read_path_and_queue_runner(self) -> None:
        from company_os.workflows.queue_adapter import MultiWorkTypeQueueRunner
        from company_os.workflows.templates import WorkType

        queue_runner = MultiWorkTypeQueueRunner(
            executors={
                WorkType.RESEARCH: lambda t: {
                    "summary": "Araştırma özeti",
                    "citations": [{"uri": "https://example.org/doc"}],
                    "read_path": t.get("read_path"),
                }
            },
            allowed_read_paths=frozenset({"task_title.py"}),
        )
        runner = LiveOfficeTaskRunner(
            ollama_client=_StubOllama("Araştırma sonucu Broker üzerinden doğrulandı ve özetlendi."),
            queue_runner=queue_runner,
            research_broker_reader=lambda path: {"relative_path": path, "sha256": "abc123"},
        )
        submitted = runner.submit_task(
            {
                "title": "Araştırma Broker okuma testi",
                "goal": "task_title.py dosyasını Broker üzerinden okuyup özetle.",
                "work_type": "RESEARCH",
                "role_id": "EXP-02",
                "read_path": "task_title.py",
            }
        )
        run_result = runner.run_once()
        self.assertIsNotNone(run_result)
        items = runner.list_runs()
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["task_id"], submitted["task_id"])
        self.assertEqual(items[0]["state"], "ACCEPTED")
        self.assertEqual(
            items[0]["exec_result"]["broker_read_receipt"],
            {"relative_path": "task_title.py", "sha256": "abc123"},
        )

    def test_spreadsheet_and_obligation_broker_readers(self) -> None:
        from company_os.workflows.queue_adapter import MultiWorkTypeQueueRunner
        from company_os.workflows.templates import WorkType

        queue_runner = MultiWorkTypeQueueRunner(
            executors={
                WorkType.SPREADSHEET: lambda t: {
                    "post_commit_verified": True,
                    "sheet_digest": "sha256:sheet1",
                    "read_path": t.get("read_path"),
                },
                WorkType.OBLIGATION: lambda t: {
                    "uncertainty": 0.1,
                    "checklist": ["ok"],
                    "read_path": t.get("read_path"),
                },
                WorkType.RESEARCH: lambda t: {"read_path": t.get("read_path")},
            },
            allowed_read_paths=frozenset({"budget.xlsx", "notes.txt"}),
        )
        runner = LiveOfficeTaskRunner(
            ollama_client=_StubOllama("Tablo ve yükümlülük çıktısı Broker üzerinden doğrulandı."),
            queue_runner=queue_runner,
            research_broker_reader=lambda path: {"relative_path": path, "receipt_id": "fixture-research"},
            spreadsheet_broker_reader=lambda path: {"relative_path": path, "sheet_digest": "sha256:sheet1"},
            obligation_web_reader=lambda path: {"source": path, "uncertainty": 0.1, "sha256": "a" * 64},
        )
        t1 = runner.submit_task(
            {
                "title": "Tablo Broker testi",
                "goal": "budget.xlsx dosyasını Broker üzerinden okuyup özetle.",
                "work_type": "SPREADSHEET",
                "role_id": "EXP-01",
                "read_path": "budget.xlsx",
            }
        )
        t2 = runner.submit_task(
            {
                "title": "Yükümlülük Web/Broker testi",
                "goal": "reg_2026.html kaynağını okuyup yükümlülükleri listele.",
                "work_type": "OBLIGATION",
                "role_id": "EXP-02",
                "read_path": "reg_2026.html",
            }
        )
        runner.run_once()
        runner.run_once()
        runs = {r["task_id"]: r for r in runner.list_runs()}
        self.assertEqual(runs[t1["task_id"]]["state"], "ACCEPTED")
        self.assertEqual(
            runs[t1["task_id"]]["exec_result"]["broker_read_receipt"],
            {"relative_path": "budget.xlsx", "sheet_digest": "sha256:sheet1"},
        )
        self.assertEqual(runs[t2["task_id"]]["state"], "ACCEPTED")
        self.assertEqual(
            runs[t2["task_id"]]["exec_result"]["broker_read_receipt"],
            {"source": "reg_2026.html", "uncertainty": 0.1, "sha256": "a" * 64},
        )
        for work_type, path, evidence in (
            ("SPREADSHEET", "budget.xlsx", {"sheet_digest": "sha256:sheet1"}),
            ("RESEARCH", "notes.txt", {"receipt_id": "fixture-research"}),
            ("OBLIGATION", "reg_2026.html", {"sha256": "a" * 64}),
        ):
            with self.subTest(work_type=work_type):
                parent = runner.submit_task({
                    "title": "Kaynak ekip çalışması",
                    "goal": "Belirtilen kaynak için ekip çıktılarını hazırla.",
                    "work_type": work_type, "role_id": "MGR-01", "read_path": path,
                })
                for _ in range(3):
                    runner.run_once()
                team = next(run for run in runner.list_runs() if run["task_id"] == parent["task_id"])
                subject = team["ceo_final_report"]["decision_subject"]
                producer = next(task for task in subject["tasks"] if task["broker_evidence"])
                self.assertEqual(producer["work_type"], work_type)
                self.assertEqual(producer["broker_evidence"], evidence)

    def test_research_real_tool_broker_read_and_out_of_scope_denial(self) -> None:
        import json
        import tempfile
        from contextlib import contextmanager
        from pathlib import Path
        from uuid import uuid4
        from company_os.broker.tool_broker import Broker

        with tempfile.TemporaryDirectory() as tmpdir:
            allowed_file = Path(tmpdir) / "research_note.txt"
            allowed_content = b"Sentetik RESEARCH bulgusu: MADDE-42 dogrulandi.\n"
            allowed_file.write_bytes(allowed_content)
            expected_digest = hashlib.sha256(allowed_content).hexdigest()

            class _InMemoryJournal:
                def __init__(self) -> None:
                    self.reserved: dict[str, dict] = {}

                def reserve(self, key: str, payload: dict) -> None:
                    self.reserved[key] = payload

            class _InMemoryKernel:
                def __init__(self) -> None:
                    self.receipt_id = uuid4()

                def consume(self, request, *, frame_digest: str, frame: bytes) -> dict:
                    return {
                        "effect_permitted": True,
                        "frame_digest": frame_digest,
                        "consume_id": str(uuid4()),
                    }

                @contextmanager
                def effect_scope(self, consume_id, request, *, frame_digest: str):
                    receipt_id = self.receipt_id

                    class _Tx:
                        def complete(self_tx, c_id, result):
                            return {
                                "status": "SUCCEEDED",
                                "consume_id": str(c_id),
                                "frame_digest": frame_digest,
                                "receipt_id": str(receipt_id),
                                "artifact_ids": [],
                            }

                    yield _Tx()

                def finalize_patch(self, transaction) -> None:
                    return None

            class _SyntheticReadExecutor:
                def execute(self, call, *, transaction):
                    raw = (Path(tmpdir) / call.arguments.relative_path).read_bytes()
                    return {
                        "kind": "READ",
                        "content_digest": hashlib.sha256(raw).hexdigest(),
                        "bytes_read": len(raw),
                    }

            from packages.contracts.execution import EngineBinding, ToolRequest

            binding_obj = EngineBinding(
                engine_session_id=uuid4(),
                attempt_id=uuid4(),
                fencing_epoch=1,
                revision=1,
                tool_manifest_digest="a" * 64,
            )

            broker = Broker(
                kernel=_InMemoryKernel(),
                journal=_InMemoryJournal(),
                executor=_SyntheticReadExecutor(),
                binding=binding_obj,
                allowed_read_paths=frozenset({"research_note.txt"}),
            )

            def broker_reader(relative_path: str) -> dict:
                req = ToolRequest.model_validate(
                    {
                        "protocol": "company-tool/1",
                        "request_id": str(uuid4()),
                        "engine_session_id": str(binding_obj.engine_session_id),
                        "attempt_id": str(binding_obj.attempt_id),
                        "fencing_epoch": binding_obj.fencing_epoch,
                        "expected_revision": binding_obj.revision,
                        "sequence": broker.sequence,
                        "tool_manifest_digest": binding_obj.tool_manifest_digest,
                        "call": {
                            "tool_id": "workspace.read",
                            "arguments": {"relative_path": relative_path, "max_bytes": 4096},
                        },
                    }
                )
                frame = (req.model_dump_json() + "\n").encode("utf-8")
                reply = broker.handle(frame, channel="BOUND_ENGINE_STDOUT")
                if reply.status != "OK":
                    raise PermissionError(reply.error_code or "BROKER_DENIED")
                return {
                    "relative_path": relative_path,
                    "receipt_id": str(reply.receipt_id),
                    "content_digest": expected_digest,
                }

            runner = LiveOfficeTaskRunner(
                ollama_client=_StubOllama("MADDE-42 sentetik araştırma dosyası doğrulandı."),
                research_broker_reader=broker_reader,
            )
            ok_task = runner.submit_task(
                {
                    "title": "Sentetik RESEARCH Broker okuma",
                    "goal": "research_note.txt dosyasını Broker üzerinden oku.",
                    "work_type": "RESEARCH",
                    "role_id": "EXP-02",
                    "read_path": "research_note.txt",
                }
            )
            runner.run_once()
            runs = {r["task_id"]: r for r in runner.list_runs()}
            self.assertEqual(runs[ok_task["task_id"]]["state"], "ACCEPTED", runs[ok_task["task_id"]].get("error"))
            self.assertEqual(
                runs[ok_task["task_id"]]["exec_result"]["broker_read_receipt"]["content_digest"],
                expected_digest,
            )

            with self.assertRaises(PermissionError) as ctx:
                broker_reader("secret.txt")
            self.assertEqual(str(ctx.exception), "PILOT_PATH_OUT_OF_SCOPE")
            self.assertTrue(broker.halted)

    def test_spreadsheet_and_obligation_synthetic_validation_and_denial(self) -> None:
        import csv
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as tmpdir:
            sheet_path = Path(tmpdir) / "budget_2026.csv"
            sheet_path.write_text("kalem,tutar\nLisans,1200\nSunucu,800\n", encoding="utf-8")
            corrupt_path = Path(tmpdir) / "corrupt.csv"
            corrupt_path.write_text("kalem,tutar\nLisans,NOT_A_NUMBER\n", encoding="utf-8")

            obligation_path = Path(tmpdir) / "reg_2026.txt"
            obligation_path.write_text("MADDE-7: Aylik yedekleme raporu saklanir.\n", encoding="utf-8")

            def spreadsheet_reader(relative_path: str) -> dict:
                target = Path(tmpdir) / relative_path
                if not target.exists():
                    raise FileNotFoundError("SHEET_NOT_FOUND")
                total = 0
                with target.open("r", encoding="utf-8", newline="") as fh:
                    for row in csv.DictReader(fh):
                        total += int(row["tutar"])
                return {
                    "relative_path": relative_path,
                    "formula_result": total,
                    "sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
                }

            def obligation_reader(relative_path: str) -> dict:
                allowed = {"reg_2026.txt"}
                if relative_path not in allowed:
                    raise PermissionError("OBLIGATION_SOURCE_OUT_OF_SCOPE")
                text = (Path(tmpdir) / relative_path).read_text(encoding="utf-8")
                if "MADDE-7:" not in text:
                    raise ValueError("OBLIGATION_CLAUSE_MISSING")
                return {
                    "source": relative_path,
                    "clause_id": "MADDE-7",
                    "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                }

            runner = LiveOfficeTaskRunner(
                ollama_client=_StubOllama("Sentetik tablo ve yükümlülük çıktısı doğrulandı."),
                spreadsheet_broker_reader=spreadsheet_reader,
                obligation_web_reader=obligation_reader,
            )
            t_sheet = runner.submit_task(
                {
                    "title": "Sentetik SPREADSHEET doğrulama",
                    "goal": "budget_2026.csv toplam tutarını hesapla.",
                    "work_type": "SPREADSHEET",
                    "role_id": "EXP-01",
                    "read_path": "budget_2026.csv",
                }
            )
            t_ob = runner.submit_task(
                {
                    "title": "Sentetik OBLIGATION doğrulama",
                    "goal": "reg_2026.txt MADDE-7 yükümlülüğünü çıkar.",
                    "work_type": "OBLIGATION",
                    "role_id": "EXP-02",
                    "read_path": "reg_2026.txt",
                }
            )
            runner.run_once()
            runner.run_once()
            runs = {r["task_id"]: r for r in runner.list_runs()}
            self.assertEqual(runs[t_sheet["task_id"]]["state"], "ACCEPTED")
            self.assertEqual(
                runs[t_sheet["task_id"]]["exec_result"]["broker_read_receipt"]["formula_result"],
                2000,
            )
            self.assertEqual(runs[t_ob["task_id"]]["state"], "ACCEPTED")
            self.assertEqual(
                runs[t_ob["task_id"]]["exec_result"]["broker_read_receipt"]["clause_id"],
                "MADDE-7",
            )

            with self.assertRaises(ValueError):
                spreadsheet_reader("corrupt.csv")
            with self.assertRaises(PermissionError) as ctx:
                obligation_reader("unauthorized_reg.txt")
            self.assertEqual(str(ctx.exception), "OBLIGATION_SOURCE_OUT_OF_SCOPE")

    def test_multi_file_patch_regression_enforces_scope_and_atomicity(self) -> None:
        from contextlib import contextmanager
        from uuid import uuid4
        from company_os.broker.tool_broker import Broker
        from packages.contracts.execution import EngineBinding, ToolRequest

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / "a.py").write_text("x = 1\n", encoding="utf-8")
            (root / "b.py").write_text("y = 2\n", encoding="utf-8")
            allowed = frozenset({"a.py", "b.py"})

            class _InMemoryJournal:
                def __init__(self) -> None:
                    self.reserved: dict[str, dict] = {}

                def reserve(self, key: str, payload: dict) -> None:
                    self.reserved[key] = payload

            class _InMemoryKernel:
                def __init__(self) -> None:
                    self.receipts: list[str] = []

                def consume(self, request, *, frame_digest: str, frame: bytes) -> dict:
                    return {
                        "effect_permitted": True,
                        "frame_digest": frame_digest,
                        "consume_id": str(uuid4()),
                    }

                @contextmanager
                def effect_scope(self, consume_id, request, *, frame_digest: str):
                    receipt_id = str(uuid4())
                    self.receipts.append(receipt_id)

                    class _Tx:
                        def complete(self_tx, c_id, result):
                            return {
                                "status": "SUCCEEDED",
                                "consume_id": str(c_id),
                                "frame_digest": frame_digest,
                                "receipt_id": receipt_id,
                                "artifact_ids": [],
                            }

                    yield _Tx()

                def finalize_patch(self, transaction) -> None:
                    return None

            artifact_store: dict[str, tuple[str, str, str]] = {}

            class _ScopedPatchExecutor:
                def execute(self, call, *, transaction):
                    rel_path, new_content, expected_sha = artifact_store[str(call.patch_artifact_id)]
                    norm = rel_path.replace("\\", "/").lstrip("/")
                    if norm not in allowed:
                        raise PermissionError(f"PATCH_SCOPE_DENIED:{norm}")
                    target = (root / norm).resolve()
                    if root not in target.parents:
                        raise ValueError(f"PATCH_PATH_ESCAPE:{norm}")
                    if hashlib.sha256(target.read_bytes()).hexdigest() != call.expected_source_digest:
                        raise ValueError("BASE_SHA256_MISMATCH")
                    digest = hashlib.sha256(new_content.encode("utf-8")).hexdigest()
                    if digest != expected_sha:
                        raise ValueError("PATCH_SHA256_MISMATCH")
                    target.write_text(new_content, encoding="utf-8")
                    return {"kind": "PATCH", "relative_path": norm, "sha256": digest}

            binding_obj = EngineBinding(
                engine_session_id=uuid4(),
                attempt_id=uuid4(),
                fencing_epoch=1,
                revision=1,
                tool_manifest_digest="a" * 64,
            )
            kernel = _InMemoryKernel()
            broker = Broker(
                kernel=kernel,
                journal=_InMemoryJournal(),
                executor=_ScopedPatchExecutor(),
                binding=binding_obj,
                allowed_read_paths=allowed,
            )

            def broker_patch_multi(patches: list[tuple[str, str]]) -> list[str]:
                for rel_path, _ in patches:
                    norm = rel_path.replace("\\", "/").lstrip("/")
                    if norm not in allowed:
                        raise PermissionError(f"PATCH_SCOPE_DENIED:{norm}")
                receipt_ids: list[str] = []
                for rel_path, new_content in patches:
                    art_id = str(uuid4())
                    sha = hashlib.sha256(new_content.encode("utf-8")).hexdigest()
                    artifact_store[art_id] = (rel_path, new_content, sha)
                    req = ToolRequest.model_validate(
                        {
                            "protocol": "company-tool/1",
                            "request_id": str(uuid4()),
                            "engine_session_id": str(binding_obj.engine_session_id),
                            "attempt_id": str(binding_obj.attempt_id),
                            "fencing_epoch": binding_obj.fencing_epoch,
                            "expected_revision": binding_obj.revision,
                            "sequence": broker.sequence,
                            "tool_manifest_digest": binding_obj.tool_manifest_digest,
                            "call": {
                                "tool_id": "patch.apply",
                                "patch_artifact_id": art_id,
                                "expected_source_digest": hashlib.sha256((root / rel_path).read_bytes()).hexdigest(),
                            },
                        }
                    )
                    reply = broker.handle((req.model_dump_json() + "\n").encode("utf-8"), channel="BOUND_ENGINE_STDOUT")
                    self.assertEqual(reply.status, "OK")
                    receipt_ids.append(str(reply.receipt_id))
                return receipt_ids

            receipts = broker_patch_multi([("a.py", "x = 10\n"), ("b.py", "y = 20\n")])
            self.assertEqual(len(receipts), 2)
            self.assertEqual((root / "a.py").read_text(encoding="utf-8"), "x = 10\n")
            self.assertEqual((root / "b.py").read_text(encoding="utf-8"), "y = 20\n")
            with self.assertRaises(PermissionError):
                broker_patch_multi([("a.py", "x = 99\n"), ("../outside.py", "bad\n")])
            self.assertEqual((root / "a.py").read_text(encoding="utf-8"), "x = 10\n")

    def test_human_delivery_decision_api_requires_kernel_acceptor_and_verifies_receipt(self) -> None:
        import io
        from uuid import uuid4
        from company_os.api.http.app import make_wsgi_app

        seal_digest = "a" * 64
        build_digest = "b" * 64
        head_digest = "c" * 64
        captured: list[tuple[dict, str | None]] = []

        def fake_sealed_runner(task: dict) -> dict:
            return {
                "outcome": "KERNEL_VERIFICATION_SEALED",
                "human_acceptance": "PENDING",
                "verification": {
                    "verification_id": "ver-1",
                    "evidence_id": "ev-1",
                    "seal_digest": seal_digest,
                    "acceptance": None,
                },
                "acceptance_subject": {
                    "tenant_id": "t1",
                    "project_id": "p1",
                    "task_id": task["task_id"],
                    "attempt_id": "att-1",
                    "fence": 3,
                    "expected_task_revision": 2,
                    "verification_run_id": "ver-1",
                    "evidence_id": "ev-1",
                    "build_digest": build_digest,
                    "head_digest": head_digest,
                    "seal_digest": seal_digest,
                },
            }

        def fake_persist(payload: dict, _bearer: str | None) -> dict:
            return {"task_id": str(uuid4()), "objective_id": "obj-1", "plan_id": "plan-1"}

        # 1. Fail-closed when canonical_software_acceptor is not configured
        runner_no_acceptor = LiveOfficeTaskRunner(
            tenant_id="t1",
            project_id="p1",
            persist_submission=fake_persist,
            canonical_software_runner=fake_sealed_runner,
            poll_interval_seconds=0.02,
        )
        t_no_acc = runner_no_acceptor.submit_task(
            {"title": "Sealed no acceptor", "goal": "Verify fail-closed", "work_type": "SOFTWARE", "role_id": "EXP-01"}
        )
        runner_no_acceptor.run_once()
        self.assertEqual(runner_no_acceptor.list_runs()[0]["state"], "WAITING_HUMAN")
        with self.assertRaises(PermissionError):
            runner_no_acceptor.decide_sealed_software(task_id=t_no_acc["task_id"], decision="accept")

        # 2. Authorized acceptor via HTTP POST /api/delivery-decisions
        bad_mode = {"mismatch": True}

        def fake_acceptor(subject: dict, bearer: str | None) -> dict:
            captured.append((dict(subject), bearer))
            return {
                "state": "ACCEPTED",
                "acceptance_id": "acc-99",
                "task_id": subject["task_id"],
                "attempt_id": subject["attempt_id"],
                "evidence_id": "wrong-ev" if bad_mode["mismatch"] else subject["evidence_id"],
                "seal_digest": subject["seal_digest"],
                "task_revision": 3,
            }

        runner = LiveOfficeTaskRunner(
            tenant_id="t1",
            project_id="p1",
            persist_submission=fake_persist,
            canonical_software_runner=fake_sealed_runner,
            canonical_software_acceptor=fake_acceptor,
            poll_interval_seconds=0.02,
        )
        t1 = runner.submit_task(
            {"title": "Sealed accept", "goal": "Verify Kernel accept", "work_type": "SOFTWARE", "role_id": "EXP-01"}
        )
        runner.run_once()
        self.assertEqual(runner.list_runs()[0]["state"], "WAITING_HUMAN")

        app = make_wsgi_app(
            delivery_decision_handler=lambda payload, bearer: runner.decide_sealed_software(
                task_id=str(payload.get("task_id") or ""),
                decision=str(payload.get("decision") or ""),
                bearer_token=bearer,
                reason=str(payload.get("reason") or ""),
            ),
        )

        def post_decision(body_dict: dict, bearer: str | None = None) -> tuple[str, dict]:
            raw = json.dumps(body_dict).encode("utf-8")
            env = {
                "REQUEST_METHOD": "POST",
                "PATH_INFO": "/api/delivery-decisions",
                "HTTP_HOST": "127.0.0.1:8765",
                "HTTP_ORIGIN": "http://127.0.0.1:8765",
                "CONTENT_TYPE": "application/json",
                "CONTENT_LENGTH": str(len(raw)),
                "wsgi.input": io.BytesIO(raw),
            }
            if bearer:
                env["HTTP_AUTHORIZATION"] = f"Bearer {bearer}"
            status_box: list[str] = []
            chunks = app(env, lambda st, _hdrs: status_box.append(st))
            return status_box[0], json.loads(b"".join(chunks).decode("utf-8"))

        # Mismatched receipt must be rejected (400) and task remains WAITING_HUMAN
        st_bad, body_bad = post_decision({"task_id": t1["task_id"], "decision": "accept"}, bearer="tok-owner")
        self.assertTrue(st_bad.startswith("400"))
        self.assertEqual(body_bad["error"], "KERNEL_ACCEPTANCE_RECEIPT_MISMATCH")
        self.assertEqual(runner.list_runs()[0]["state"], "WAITING_HUMAN")

        # Matching receipt transitions to ACCEPTED with delivery_evidence
        bad_mode["mismatch"] = False
        st_ok, body_ok = post_decision({"task_id": t1["task_id"], "decision": "accept"}, bearer="tok-owner")
        self.assertTrue(st_ok.startswith("200"))
        self.assertEqual(body_ok["task"]["state"], "ACCEPTED")
        self.assertEqual(body_ok["task"]["exec_result"]["delivery_evidence"]["acceptance_id"], "acc-99")
        self.assertEqual(captured[-1][1], "tok-owner")
        self.assertEqual(captured[-1][0]["fence"], 3)

        # Second decision on already accepted task fails with 400
        st_dup, body_dup = post_decision({"task_id": t1["task_id"], "decision": "reject"})
        self.assertTrue(st_dup.startswith("400"))
        self.assertEqual(body_dup["error"], "TASK_NOT_WAITING_HUMAN")

        # Human reject path
        t2 = runner.submit_task(
            {"title": "Sealed reject", "goal": "Verify human reject", "work_type": "SOFTWARE", "role_id": "EXP-01"}
        )
        runner.run_once()
        st_rej, body_rej = post_decision({"task_id": t2["task_id"], "decision": "reject", "reason": "Eksik test"})
        self.assertTrue(st_rej.startswith("200"))
        self.assertEqual(body_rej["task"]["state"], "REJECTED")
        self.assertEqual(body_rej["task"]["verification"]["reason"], "Eksik test")


if __name__ == "__main__":
    unittest.main()
