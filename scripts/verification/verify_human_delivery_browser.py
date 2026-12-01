"""Edge browser E2E verification for WAITING_HUMAN -> Kernel human decision -> QA continuation."""
from __future__ import annotations

import os
from pathlib import Path
import sys
import threading
from uuid import uuid4
from wsgiref.simple_server import WSGIRequestHandler, make_server

ROOT = Path(__file__).resolve().parents[2]
for extra in (ROOT / "product/backend", ROOT / "contracts/source/python", ROOT / "verifier/src"):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))

from playwright.sync_api import expect, sync_playwright

from company_os.api.http.app import make_wsgi_app
import hashlib
from company_os.engine.ollama_adapter import OllamaGenerationResult
from company_os.runtime.live_task_runner import LiveOfficeTaskRunner


class _QuietHandler(WSGIRequestHandler):
    def log_message(self, format: str, *args) -> None:
        return


class _FakeOllama:
    def check_health(self, timeout: float = 1.5) -> dict:
        return {"ok": True, "models": ["fake-local"], "default_model": "fake-local"}

    def generate(self, prompt: str, *, model: str, system: str) -> OllamaGenerationResult:
        text = (
            "1. Analiz ve Plan: Uretim gorevi muhurlenip insan onayi sonrasi QA devamini dogruluyor.\n"
            + "\n".join(f"{i}. Girdiyi ve kanit bagini dogrula." for i in range(2, 40))
        )
        return OllamaGenerationResult(
            model=model,
            response=text,
            response_sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
            prompt_eval_count=20,
            eval_count=64,
            total_duration_ms=42,
        )


def main() -> int:
    seal_digest = "a" * 64
    build_digest = "b" * 64
    head_digest = "c" * 64
    accepted_subjects: list[dict] = []

    def fake_persist(payload: dict, _bearer: str | None) -> dict:
        return {
            "task_id": str(uuid4()),
            "objective_id": "obj-e2e-1",
            "plan_id": "plan-e2e-1",
        }

    def fake_sealed_runner(task: dict) -> dict:
        return {
            "outcome": "KERNEL_VERIFICATION_SEALED",
            "human_acceptance": "PENDING",
            "verification": {
                "verification_id": "ver-e2e-1",
                "evidence_id": "ev-e2e-1",
                "seal_digest": seal_digest,
                "acceptance": None,
            },
            "acceptance_subject": {
                "tenant_id": "t1",
                "project_id": "p1",
                "task_id": task["task_id"],
                "attempt_id": "att-e2e-1",
                "fence": 5,
                "expected_task_revision": 2,
                "verification_run_id": "ver-e2e-1",
                "evidence_id": "ev-e2e-1",
                "build_digest": build_digest,
                "head_digest": head_digest,
                "seal_digest": seal_digest,
            },
        }

    def fake_acceptor(subject: dict, _bearer: str | None) -> dict:
        accepted_subjects.append(dict(subject))
        return {
            "state": "ACCEPTED",
            "acceptance_id": "acc-e2e-99",
            "task_id": subject["task_id"],
            "attempt_id": subject["attempt_id"],
            "evidence_id": subject["evidence_id"],
            "seal_digest": subject["seal_digest"],
            "task_revision": 3,
        }

    runner = LiveOfficeTaskRunner(
        tenant_id="t1",
        project_id="p1",
        ollama_client=_FakeOllama(),
        persist_submission=fake_persist,
        canonical_software_runner=fake_sealed_runner,
        canonical_software_acceptor=fake_acceptor,
        poll_interval_seconds=0.05,
    )
    runner.start_background()

    def live_snapshot() -> dict:
        return {
            "mode": "LIVE_POSTGRES_18_6",
            "connected": True,
            "command_enabled": True,
            "lifecycle_enabled": True,
            "delivery_decision_enabled": True,
            "kernel_auto_session": True,
            "ollama": {"ok": True, "default_model": "fake-local"},
            "worker_runner": runner.status_summary(),
            "office_runs": runner.list_runs(limit=20),
            "memory_promotions": [],
            "external_effects": [],
            "counts": {"tasks": len(runner.list_runs())},
        }

    app = make_wsgi_app(
        live_snapshot_provider=live_snapshot,
        office_task_submitter=lambda payload, bearer: runner.submit_task(payload, bearer_token=bearer),
        office_tasks_provider=lambda: runner.list_runs(limit=20),
        delivery_decision_handler=lambda payload, bearer: runner.decide_sealed_software(
            task_id=str(payload.get("task_id") or ""),
            decision=str(payload.get("decision") or ""),
            bearer_token=bearer,
            reason=str(payload.get("reason") or ""),
        ),
    )

    server = make_server("127.0.0.1", 0, app, handler_class=_QuietHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        ceo_task = runner.submit_task(
            {
                "title": "E2E Insan Karari ve QA Devami",
                "goal": "EXP-01 muhurlensin, insan kabul etsin, QA-01 devam etsin.",
                "work_type": "SOFTWARE",
                "role_id": "MGR-01",
            }
        )
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge", headless=True)
            try:
                page = browser.new_page(viewport={"width": 1440, "height": 900})
                page.goto(f"http://127.0.0.1:{port}/", wait_until="domcontentloaded")
                page.locator("#tab-approvals").click()
                reviews = page.locator("#delivery-reviews")
                accept_btn = reviews.locator('button[data-delivery-decision="accept"]').first
                expect(accept_btn).to_be_visible(timeout=12000)
                expect(accept_btn).to_be_enabled()
                # Confirm QA subtask is still waiting while producer is WAITING_HUMAN
                runs_before = runner.list_runs(limit=20)
                qa_before = next(
                    (r for r in runs_before if r.get("parent_task_id") == ceo_task["task_id"] and r.get("role_id") == "QA-01"),
                    None,
                )
                assert qa_before is not None and qa_before["state"] == "QUEUED", qa_before

                with page.expect_response(
                    lambda resp: resp.url.endswith("/api/delivery-decisions") and resp.request.method == "POST"
                ) as resp_info:
                    accept_btn.click()
                assert resp_info.value.status == 200, resp_info.value.status

                # Wait until CEO final report is synthesized after QA-01 completes
                ceo_card = page.locator(f'.run-card[data-task-id="{ceo_task["task_id"]}"]')
                ceo_card.locator("summary").click()
                expect(ceo_card.locator(".run-ceo-report")).to_be_visible(timeout=12000)

                runs_after = runner.list_runs(limit=20)
                prod_after = next(
                    r for r in runs_after if r.get("parent_task_id") == ceo_task["task_id"] and r.get("role_id") == "EXP-01"
                )
                qa_after = next(
                    r for r in runs_after if r.get("parent_task_id") == ceo_task["task_id"] and r.get("role_id") == "QA-01"
                )
                assert prod_after["state"] == "ACCEPTED", prod_after
                assert prod_after["exec_result"]["delivery_evidence"]["acceptance_id"] == "acc-e2e-99"
                assert qa_after["state"] == "ACCEPTED", qa_after
                assert len(accepted_subjects) == 1 and accepted_subjects[0]["fence"] == 5
            finally:
                browser.close()
    finally:
        runner.stop()
        server.shutdown()
        thread.join(timeout=2)

    print("PASS: WAITING_HUMAN -> Onaylar Kabul Et (Kernel) -> ACCEPTED -> QA-01 continuation -> CEO report")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
