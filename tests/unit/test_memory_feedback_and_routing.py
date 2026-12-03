"""Unit tests for Packages 1-5:
- Semantic memory retrieval (bge-m3 embed + lexical fallback + disk cache)
- Distilled lesson extraction, PG hydration, summary edit, and PROMOTED deprecation
- Safe PROMOTED memory injection into LiveOfficeTaskRunner prompts + provenance tracking
- Event-driven Kaizen noise guards & human delivery rejection feedback loop
- Structured QA-01 PASS/REVISE verdict parsing and targeted CEO auto-revision
- Role-based local Ollama model routing
"""

from __future__ import annotations

import hashlib
import tempfile
import unittest
from pathlib import Path
from typing import Any

from company_os.catalog.live_lifecycle import LiveMemoryAndBudgetCoordinator
from company_os.catalog.memory_retrieval import (
    SemanticMemoryRetriever,
    cosine_similarity,
    distill_memory_lesson,
    distill_rejection_lesson,
    format_promoted_memory_block,
)
from company_os.engine.ollama_adapter import (
    OllamaClient,
    OllamaError,
    OllamaGenerationResult,
    select_model_for_role,
)
from company_os.runtime.ceo_improvement import KAIZEN_PREFIX, CeoContinuousImprovementEngine
from company_os.runtime.live_task_runner import LiveOfficeTaskRunner, parse_qa_verdict


class _RecordingOllama:
    def __init__(self, responses: dict[str, str] | None = None, default_text: str | None = None) -> None:
        self.default_model = "qwen2.5-coder:3b"
        self.responses = responses or {}
        self.default_text = default_text or "1. Somut teknik bulgu doğrulandı.\n2. Regresyon testi tanımlandı."
        self.calls: list[dict[str, Any]] = []

    def generate(
        self,
        prompt: str,
        *,
        model: str | None = None,
        system: str | None = None,
        **_kwargs: Any,
    ) -> OllamaGenerationResult:
        self.calls.append({"prompt": prompt, "model": model, "system": system})
        text = self.default_text
        for needle, reply in self.responses.items():
            if needle in prompt:
                text = reply
                break
        return OllamaGenerationResult(
            model=model or self.default_model,
            response=text,
            response_sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
            prompt_eval_count=30,
            eval_count=40,
            total_duration_ms=25,
        )


class MemoryFeedbackAndRetrievalTests(unittest.TestCase):
    def test_distill_lesson_and_semantic_retriever_with_cache_and_threshold(self) -> None:
        class _DummyTask:
            title = "RLS Denetimi"
            work_type = "RESEARCH"
            role_id = "EXP-02"
            exec_result = {
                "response": (
                    "Görev Başlığı: RLS Denetimi\n"
                    "1. Tüm 087 sorgularında set_config('app.tenant_id', ..., true) zorunludur.\n"
                    "2. Trigger kapatma hiçbir koşulda kabul edilmez.\n"
                )
            }

        lesson = distill_memory_lesson(_DummyTask())
        self.assertIn("[RESEARCH|EXP-02] RLS Denetimi:", lesson)
        self.assertIn("set_config('app.tenant_id'", lesson)
        self.assertNotIn("Görev Başlığı:", lesson)

        rej_lesson = distill_rejection_lesson(
            title="Yama Teslimi",
            work_type="SOFTWARE",
            role_id="EXP-01",
            reason="SHA-256 taban kontrolü eksik",
        )
        self.assertIn("[RED-DERSİ|SOFTWARE|EXP-01]", rej_lesson)
        self.assertIn("SHA-256 taban kontrolü eksik", rej_lesson)

        # Semantic retrieval with deterministic stub embedder + disk cache
        embed_calls: list[list[str]] = []

        def fake_embed(texts: list[str]) -> list[list[float]]:
            embed_calls.append(list(texts))
            vecs: list[list[float]] = []
            for t in texts:
                low = t.lower()
                if "rls" in low or "tenant" in low:
                    vecs.append([1.0, 0.0, 0.0])
                elif "yama" in low or "patch" in low:
                    vecs.append([0.0, 1.0, 0.0])
                else:
                    vecs.append([0.0, 0.0, 1.0])
            return vecs

        with tempfile.TemporaryDirectory() as tmp:
            cache_file = Path(tmp) / "emb_cache.json"
            retriever = SemanticMemoryRetriever(embed_fn=fake_embed, cache_path=cache_file, min_score=0.5)
            promoted = [
                {"record_id": "mem-1", "state": "PROMOTED", "summary": "RLS ve tenant izolasyonu zorunludur"},
                {"record_id": "mem-2", "state": "PROMOTED", "summary": "Yama işlemlerinde atomik kontrol gerekir"},
                {"record_id": "mem-3", "state": "VERIFIED", "summary": "RLS adayı henüz terfi etmedi"},
            ]
            hits = retriever.select_relevant("Tenant RLS kontrolü", promoted, top_k=3)
            self.assertEqual([h["record_id"] for h in hits], ["mem-1"])
            self.assertEqual(hits[0]["retrieval_mode"], "bge-m3")
            self.assertTrue(cache_file.is_file())

            # Second call with same inputs hits cache (0 new embed calls)
            prev_calls = len(embed_calls)
            hits2 = retriever.select_relevant("Tenant RLS kontrolü", promoted, top_k=3)
            self.assertEqual(len(embed_calls), prev_calls)
            self.assertEqual([h["record_id"] for h in hits2], ["mem-1"])

        self.assertAlmostEqual(cosine_similarity([1.0, 0.0], [1.0, 0.0]), 1.0, places=5)
        block = format_promoted_memory_block(hits)
        self.assertIn("KURUMSAL HAFIZA DERSLERİ", block)
        self.assertIn("[mem-1]", block)

    def test_hydration_summary_update_and_promoted_deprecation(self) -> None:
        tid = "11111111-1111-4111-8111-111111111111"
        persisted: list[tuple[str, str, str]] = []
        coord = LiveMemoryAndBudgetCoordinator(
            tenant_id=tid,
            persist_promotion=lambda rec: persisted.append((rec.record_id, rec.state.value, rec.summary)),
        )
        restored = coord.hydrate_promotions(
            [
                {
                    "tenant_id": tid,
                    "record_id": "mem-old-1",
                    "summary": "Eski terfi kuralı: FORCE RLS zorunlu",
                    "evidence_digest": "sha256:abc",
                    "state": "PROMOTED",
                    "verified_by": "VERIFIER",
                    "promoted_by": "OWNER_HUMAN",
                },
                {
                    "tenant_id": "22222222-2222-4222-8222-222222222222",
                    "record_id": "mem-foreign",
                    "summary": "Yabancı tenant kaydı yüklenmemeli",
                    "evidence_digest": "sha256:def",
                    "state": "PROMOTED",
                    "verified_by": "VERIFIER",
                    "promoted_by": "OWNER_HUMAN",
                },
            ]
        )
        self.assertEqual(restored, 1)
        self.assertEqual(len(coord.list_promotions()), 1)

        # Deprecating a PROMOTED memory removes it from active retrieval while preserving SoD audit fields
        deprecated = coord.deprecate_promoted_memory(record_id="mem-old-1", actor_id="OWNER_HUMAN")
        self.assertEqual(deprecated["state"], "REJECTED")
        self.assertEqual(coord.retrieve_promoted_for_task("FORCE RLS"), [])
        self.assertEqual(persisted[-1][0:2], ("mem-old-1", "REJECTED"))

        # Updating summary before promotion persists the refined lesson text
        coord.submit_candidate(record_id="mem-new-2", summary="Ham özet metni", evidence_digest="sha256:123")
        coord.verify_candidate(record_id="mem-new-2", verifier_id="VERIFIER")
        promoted = coord.promote_memory(
            record_id="mem-new-2",
            approver_id="OWNER_HUMAN",
            summary="İnsan tarafından damıtılmış net kurumsal kural",
        )
        self.assertEqual(promoted["state"], "PROMOTED")
        self.assertEqual(promoted["summary"], "İnsan tarafından damıtılmış net kurumsal kural")

    def test_promoted_memory_injected_into_runner_prompt_with_provenance(self) -> None:
        coord = LiveMemoryAndBudgetCoordinator(tenant_id="11111111-1111-4111-8111-111111111111")
        coord.submit_candidate(
            record_id="mem-rls-99",
            summary="[RESEARCH|EXP-02] PostgreSQL FORCE RLS kontrolünde set_config zorunlu",
            evidence_digest="sha256:999",
        )
        coord.verify_candidate(record_id="mem-rls-99", verifier_id="VERIFIER")
        coord.promote_memory(record_id="mem-rls-99", approver_id="OWNER_HUMAN")

        ollama = _RecordingOllama()
        runner = LiveOfficeTaskRunner(
            ollama_client=ollama,  # type: ignore[arg-type]
            memory_retriever=coord.retrieve_promoted_for_task,
            poll_interval_seconds=0.0,
        )
        created = runner.submit_task(
            {
                "title": "PostgreSQL FORCE RLS incelemesi",
                "goal": "FORCE RLS ve set_config sınırlarını incele.",
                "work_type": "RESEARCH",
                "role_id": "EXP-02",
            }
        )
        runner.run_once()
        self.assertEqual(len(ollama.calls), 1)
        self.assertIn("KURUMSAL HAFIZA DERSLERİ", ollama.calls[0]["prompt"])
        self.assertIn("[mem-rls-99]", ollama.calls[0]["prompt"])
        # System prompt stays untouched (preserves 087 ROLE digest pinning)
        self.assertNotIn("mem-rls-99", ollama.calls[0]["system"] or "")
        run_rec = runner.list_runs(limit=5)[0]
        self.assertEqual(run_rec["task_id"], created["task_id"])
        self.assertEqual(run_rec["exec_result"]["injected_memory_ids"], ["mem-rls-99"])


class KaizenGuardsQaVerdictAndRoutingTests(unittest.TestCase):
    def test_kaizen_subtasks_skip_memory_candidates_and_high_priority_auto_kaizen(self) -> None:
        accepted_titles: list[str] = []
        ollama = _RecordingOllama()
        runner = LiveOfficeTaskRunner(
            ollama_client=ollama,  # type: ignore[arg-type]
            on_task_accepted=lambda rec: accepted_titles.append(rec.title),
            poll_interval_seconds=0.0,
        )
        runner.submit_task(
            {
                "title": f"{KAIZEN_PREFIX} Operasyonel Süreklilik ve Kurtarma Hazırlığı",
                "goal": "Periyodik proaktif Kaizen kontrol raporu oluştur.",
                "work_type": "RESEARCH",
                "role_id": "MGR-01",
            }
        )
        # Run parent + delegated children (EXP-02 + QA-01)
        for _ in range(5):
            if runner.run_once() is None:
                break
        # Neither the proactive Kaizen parent nor any of its delegated subtasks should flood memory candidates
        self.assertEqual(accepted_titles, [])

        # High-priority-only auto-kaizen ignores NORMAL proactive & MEMORY_GOVERNANCE proposals
        dispatched: list[dict[str, Any]] = []
        engine = CeoContinuousImprovementEngine(
            task_submitter=lambda spec, _b: dispatched.append(spec) or {"task_id": f"k-{len(dispatched)}"},
            auto_kaizen_high_priority_only=True,
        )
        engine.set_auto_kaizen(True)
        engine.evaluate_company_state(
            runs=[],
            memory_promotions=[{"record_id": "m1", "state": "VERIFIED"}],
        )
        self.assertEqual(dispatched, [])

        # Once a real HIGH failure occurs, auto-kaizen dispatches it immediately
        engine.evaluate_company_state(
            runs=[
                {
                    "task_id": "t-real-fail",
                    "title": "Gerçek İş",
                    "work_type": "SOFTWARE",
                    "role_id": "EXP-01",
                    "state": "REJECTED",
                    "verification": {"reason": "MISSING_TEST_PROOF"},
                }
            ],
        )
        self.assertEqual(len(dispatched), 1)
        self.assertIn("Kalite ve Kabul İyileştirmesi", dispatched[0]["title"])

    def test_qa_revise_verdict_triggers_single_ceo_revision_and_role_model_routing(self) -> None:
        parsed_revise = parse_qa_verdict("1. Kanıt eksik.\nKARAR: REVISE\n- SHA-256 özeti yok.")
        self.assertEqual(parsed_revise["verdict"], "REVISE")
        self.assertTrue(parsed_revise["explicit"])
        self.assertIn("SHA-256 özeti yok.", parsed_revise["blockers"])

        parsed_free = parse_qa_verdict("1. Çıktı kabul ölçütlerine uygundur.")
        self.assertEqual(parsed_free["verdict"], "PASS")
        self.assertFalse(parsed_free["explicit"])

        ollama = _RecordingOllama(
            responses={
                "İnceleme girdisi": "1. Eksik kanıt tespit edildi.\nKARAR: REVISE\n- Negatif regresyon testi eklenmeli.",
            }
        )
        installed = ("qwen2.5-coder:7b", "qwen2.5-coder:3b", "llama3.2:3b", "bge-m3:latest")
        runner = LiveOfficeTaskRunner(
            ollama_client=ollama,  # type: ignore[arg-type]
            role_model_resolver=lambda r: select_model_for_role(r, installed),
            poll_interval_seconds=0.0,
        )
        parent = runner.submit_task(
            {
                "title": "Güvenlik Raporu",
                "goal": "Sistem güvenlik sınırlarını incele ve raporla.",
                "work_type": "RESEARCH",
                "role_id": "MGR-01",
                "model": "auto",
            }
        )
        self.assertEqual(parent["model"], "qwen2.5-coder:7b")

        for _ in range(10):
            if runner.run_once() is None:
                break

        runs = runner.list_runs(limit=20)
        titles = [r["title"] for r in runs]
        self.assertTrue(any("[CEO→REVİZYON]" in t for t in titles), f"Expected QA-triggered revision in {titles}")
        exp02_runs = [r for r in runs if r["role_id"] == "EXP-02"]
        self.assertTrue(exp02_runs)
        self.assertEqual(exp02_runs[0]["model"], "llama3.2:3b")

    def test_human_rejection_callback_creates_verified_lesson_candidate(self) -> None:
        coord = LiveMemoryAndBudgetCoordinator(tenant_id="11111111-1111-4111-8111-111111111111")
        runner = LiveOfficeTaskRunner(
            ollama_client=_RecordingOllama(),  # type: ignore[arg-type]
            on_task_rejected=lambda rec, reason: coord.on_human_rejection(rec, reason=reason),
            poll_interval_seconds=0.0,
        )
        created = runner.submit_task(
            {
                "title": "Atomik Yama Görevi",
                "goal": "Dosya yamasını güvenli uygula.",
                "work_type": "SOFTWARE",
                "role_id": "EXP-01",
            }
        )
        # Put task into WAITING_HUMAN state with valid sealed_delivery
        rec = runner._tasks[created["task_id"]]
        rec.state = "WAITING_HUMAN"
        rec.exec_result = {
            "sealed_delivery": {
                "task_id": created["task_id"],
                "attempt_id": "att-1",
                "expected_task_revision": 1,
                "verification_run_id": "ver-1",
                "evidence_id": "ev-1",
                "build_digest": "a" * 64,
                "head_digest": "b" * 64,
                "seal_digest": "c" * 64,
            }
        }
        runner.decide_sealed_software(
            task_id=created["task_id"],
            decision="reject",
            reason="Rollback testi eksik bırakılmış",
        )
        promos = coord.list_promotions()
        self.assertEqual(len(promos), 1)
        self.assertEqual(promos[0]["state"], "VERIFIED")
        self.assertIn("[RED-DERSİ|SOFTWARE|EXP-01]", promos[0]["summary"])
        self.assertIn("Rollback testi eksik bırakılmış", promos[0]["summary"])

    def test_ollama_client_embed_rejects_empty_input(self) -> None:
        client = OllamaClient()
        with self.assertRaises(OllamaError):
            client.embed("   ")
        with self.assertRaises(OllamaError):
            client.embed([])


if __name__ == "__main__":
    unittest.main()
