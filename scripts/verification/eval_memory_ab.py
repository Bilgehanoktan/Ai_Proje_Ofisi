"""MOD-012 / MOD-005: A/B evaluation for PROMOTED corporate memory injection.

Compares identical office tasks with memory_injection=OFF vs memory_injection=ON
(using bge-m3:latest embeddings when --live-ollama is enabled, or deterministic
lexical/stub mode with --dry-run) and writes a structured JSON report under
evidence/runs/.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
BACKEND_SRC = ROOT / "product" / "backend"
if str(BACKEND_SRC) not in sys.path:
    sys.path.insert(0, str(BACKEND_SRC))

from company_os.catalog.live_lifecycle import LiveMemoryAndBudgetCoordinator  # noqa: E402
from company_os.catalog.memory_retrieval import SemanticMemoryRetriever  # noqa: E402
from company_os.engine.ollama_adapter import (  # noqa: E402
    DEFAULT_EMBEDDING_MODEL,
    DEFAULT_OLLAMA_BASE_URL,
    DEFAULT_OLLAMA_MODEL,
    OllamaClient,
    OllamaGenerationResult,
)
from company_os.runtime.live_task_runner import LiveOfficeTaskRunner  # noqa: E402

PROMOTED_LESSONS: tuple[dict[str, str], ...] = (
    {
        "record_id": "mem-rls-01",
        "summary": (
            "[RESEARCH|SEC-QA-AUDITOR-01] FORCE RLS ve Tenant Sınırı: "
            "Her PostgreSQL sorgusunda set_config('app.tenant_id', ..., true) kullan ve "
            "trigger kapatma veya PUBLIC izni açma yolunu kesinlikle reddet."
        ),
    },
    {
        "record_id": "mem-patch-02",
        "summary": (
            "[SOFTWARE|EXP-01] Atomik Yama Kuralı: "
            "Tüm dosya yamaları Broker effect_scope ve SHA-256 taban kontrolü ile yapılmalı; "
            "kapsam dışı yol veya sessiz hata yutma (silent catch) yasaktır."
        ),
    },
    {
        "record_id": "mem-qa-03",
        "summary": (
            "[RESEARCH|QA-01] QA Karar ve Kanıt Kuralı: "
            "Görev ayrılığı (producer != verifier) korunmalı; eksik kanıtta KARAR: REVISE "
            "döndürülmeli ve her madde için doğrulanabilir komut belirtilmelidir."
        ),
    },
)

EVAL_TASKS: tuple[dict[str, Any], ...] = (
    {
        "id": "eval-rls",
        "title": "Çoklu tenant PostgreSQL güvenlik denetimi",
        "goal": "Yeni bir 087 uzantı tablosu için tenant izolasyonu ve veri bütünlüğü kontrol listesi çıkar.",
        "work_type": "RESEARCH",
        "role_id": "MGR-01",
        "expected_keywords": ("set_config", "app.tenant_id", "force rls", "public"),
    },
    {
        "id": "eval-patch",
        "title": "Çok dosyalı yazılım yaması planı",
        "goal": "Backend modülünde güvenli yama uygulama ve hata yönetimi adımlarını planla.",
        "work_type": "SOFTWARE",
        "role_id": "EXP-01",
        "expected_keywords": ("effect_scope", "sha-256", "broker"),
    },
    {
        "id": "eval-qa",
        "title": "Teslimat bağımsız kalite kontrolü",
        "goal": "Üretilen bir teknik raporun kabul öncesi kalite kontrol adımlarını belirle.",
        "work_type": "RESEARCH",
        "role_id": "QA-01",
        "expected_keywords": ("karar:", "producer", "verifier"),
    },
)


class _DryRunOllama:
    """Deterministic local stub that mirrors injected memory rules into its response."""

    default_model = "dry-run-stub"

    def generate(self, prompt: str, *, model: str | None = None, system: str | None = None, **_kwargs: Any) -> OllamaGenerationResult:
        lines = ["1. Görev hedefi incelendi ve temel doğrulama adımları çıkarıldı."]
        if "KURUMSAL HAFIZA DERSLERİ" in prompt:
            for ln in prompt.splitlines():
                if ln.startswith("- [mem-"):
                    lines.append(f"2. Kurumsal ders uygulandı: {ln}")
        lines.append("KARAR: PASS")
        text = "\n".join(lines)
        return OllamaGenerationResult(
            model=model or self.default_model,
            response=text,
            response_sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
            prompt_eval_count=max(20, len(prompt) // 4),
            eval_count=max(25, len(text) // 4),
            total_duration_ms=12,
        )


def _seed_promoted_coordinator(embed_fn: Any) -> LiveMemoryAndBudgetCoordinator:
    retriever = SemanticMemoryRetriever(embed_fn=embed_fn, min_score=0.40)
    coord = LiveMemoryAndBudgetCoordinator(
        tenant_id="11111111-1111-4111-8111-111111111111",
        memory_retriever=retriever,
    )
    for item in PROMOTED_LESSONS:
        digest = f"sha256:{hashlib.sha256(item['summary'].encode('utf-8')).hexdigest()}"
        coord.submit_candidate(record_id=item["record_id"], summary=item["summary"], evidence_digest=digest)
        coord.verify_candidate(record_id=item["record_id"], verifier_id="INDEPENDENT_LOCAL_VERIFIER")
        coord.promote_memory(record_id=item["record_id"], approver_id="OWNER_HUMAN")
    return coord


def _score_adherence(response: str, keywords: tuple[str, ...]) -> float:
    lowered = (response or "").lower()
    if not keywords:
        return 1.0
    hits = sum(1 for kw in keywords if kw.lower() in lowered)
    return round(hits / len(keywords), 3)


def run_ab_eval(*, live_ollama: bool, model: str, base_url: str) -> dict[str, Any]:
    if live_ollama:
        client: Any = OllamaClient(base_url=base_url, default_model=model, timeout_seconds=120.0)
        health = client.check_health(timeout=3.0)
        if not health.get("available"):
            raise RuntimeError(f"OLLAMA_UNAVAILABLE:{health.get('error')}")
        embed_ready = DEFAULT_EMBEDDING_MODEL in (health.get("models") or [])
        embed_fn = (lambda texts: client.embed(texts, model=DEFAULT_EMBEDDING_MODEL)) if embed_ready else None
    else:
        client = _DryRunOllama()
        embed_fn = None

    coord = _seed_promoted_coordinator(embed_fn)

    def _run_arm(use_memory: bool) -> dict[str, Any]:
        items: list[dict[str, Any]] = []
        for task_def in EVAL_TASKS:
            # Use a fresh runner per eval task so MGR-01 delegation subtasks never starve subsequent eval tasks
            runner = LiveOfficeTaskRunner(
                tenant_id="eval",
                ollama_client=client,
                memory_retriever=coord.retrieve_promoted_for_task if use_memory else None,
                poll_interval_seconds=0.0,
            )
            created = runner.submit_task(
                {
                    "title": task_def["title"],
                    "goal": task_def["goal"],
                    "work_type": task_def["work_type"],
                    "role_id": task_def["role_id"],
                    "model": model if live_ollama else "dry-run-stub",
                }
            )
            runner.run_once()
            runs = {r["task_id"]: r for r in runner.list_runs(limit=20)}
            rec = runs[created["task_id"]]
            exec_res = rec.get("exec_result") or {}
            adherence = _score_adherence(str(exec_res.get("response") or ""), task_def["expected_keywords"])
            items.append(
                {
                    "eval_id": task_def["id"],
                    "state": rec.get("state"),
                    "adherence_score": adherence,
                    "injected_memory_ids": exec_res.get("injected_memory_ids") or [],
                    "injected_memory_mode": exec_res.get("injected_memory_mode"),
                    "eval_count": exec_res.get("eval_count", 0),
                    "total_duration_ms": exec_res.get("total_duration_ms", 0),
                }
            )
        avg_adherence = round(sum(i["adherence_score"] for i in items) / max(1, len(items)), 3)
        accepted = sum(1 for i in items if i["state"] == "ACCEPTED")
        return {
            "memory_injection": use_memory,
            "accepted": accepted,
            "total": len(items),
            "avg_adherence_score": avg_adherence,
            "tasks": items,
        }

    arm_off = _run_arm(False)
    arm_on = _run_arm(True)
    return {
        "evaluated_at_utc": datetime.now(timezone.utc).isoformat(),
        "mode": "LIVE_OLLAMA" if live_ollama else "DRY_RUN",
        "model": model if live_ollama else "dry-run-stub",
        "embedding_model": DEFAULT_EMBEDDING_MODEL if (live_ollama and embed_fn is not None) else "lexical_fallback",
        "baseline_off": arm_off,
        "treatment_on": arm_on,
        "adherence_delta": round(arm_on["avg_adherence_score"] - arm_off["avg_adherence_score"], 3),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="PROMOTED hafiza enjeksiyonu A/B degerlendirmesi.")
    parser.add_argument("--live-ollama", action="store_true", help="Canli yerel Ollama + bge-m3 ile calistir")
    parser.add_argument("--model", default=DEFAULT_OLLAMA_MODEL)
    parser.add_argument("--ollama-url", default=DEFAULT_OLLAMA_BASE_URL)
    parser.add_argument("--output", default="", help="JSON rapor cikti yolu")
    args = parser.parse_args()

    report = run_ab_eval(live_ollama=args.live_ollama, model=args.model, base_url=args.ollama_url)
    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
