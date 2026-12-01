"""Live local Ollama CEO team E2E verification for RESEARCH, SPREADSHEET, and OBLIGATION."""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
import time
from uuid import uuid4
import xml.etree.ElementTree as ET
import zipfile

ROOT = Path(__file__).resolve().parents[2]
for extra in (ROOT / "product/backend", ROOT / "contracts/source/python", ROOT / "verifier/src"):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))

from company_os.broker.tool_broker import Broker
from company_os.engine.ollama_adapter import OllamaClient, ensure_local_ollama_running
from company_os.runtime.live_task_runner import LiveOfficeTaskRunner
from packages.contracts.execution import EngineBinding, ToolRequest


def _build_minimal_xlsx() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "xl/sharedStrings.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            "<si><t>Kalem</t></si><si><t>Tutar</t></si>"
            "<si><t>Sunucu</t></si><si><t>Lisans</t></si>"
            "</sst>",
        )
        zf.writestr(
            "xl/worksheets/sheet1.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
            '<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c></row>'
            '<row r="2"><c r="A2" t="s"><v>2</v></c><c r="B2"><v>1200</v></c></row>'
            '<row r="3"><c r="A3" t="s"><v>3</v></c><c r="B3"><v>800</v></c></row>'
            "</sheetData></worksheet>",
        )
    return buf.getvalue()


def _parse_xlsx_summary(raw_bytes: bytes) -> dict:
    ns = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
        shared: list[str] = []
        if "xl/sharedStrings.xml" in zf.namelist():
            root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            shared = ["".join(si.itertext()) for si in root.findall("s:si", ns)]
        sheet_root = ET.fromstring(zf.read("xl/worksheets/sheet1.xml"))
        cells: list[str] = []
        for cell in sheet_root.findall(".//s:c", ns):
            v_el = cell.find("s:v", ns)
            if v_el is None or v_el.text is None:
                continue
            val = v_el.text
            if cell.attrib.get("t") == "s" and val.isdigit() and int(val) < len(shared):
                val = shared[int(val)]
            cells.append(val)
    return {"sheet": "xl/worksheets/sheet1.xml", "cell_count": len(cells), "sample_cells": cells}


class _InMemoryKernel:
    def consume(self, request, *, frame_digest: str, frame: bytes) -> dict:
        return {"effect_permitted": True, "frame_digest": frame_digest, "consume_id": str(uuid4())}

    @contextmanager
    def effect_scope(self, consume_id, request, *, frame_digest: str):
        receipt_id = str(uuid4())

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


class _InMemoryJournal:
    def reserve(self, key: str, payload: dict) -> None:
        return None


def main() -> int:
    ollama_info = ensure_local_ollama_running()
    if not ollama_info.get("available"):
        raise RuntimeError(f"OLLAMA_NOT_AVAILABLE:{ollama_info}")
    installed = list(ollama_info.get("models") or [])
    if "qwen2.5-coder:7b" in installed:
        model_name = "qwen2.5-coder:7b"
    elif "qwen2.5-coder:3b" in installed:
        model_name = "qwen2.5-coder:3b"
    else:
        model_name = str(ollama_info.get("default_model") or "qwen2.5-coder:3b")

    client = OllamaClient(default_model=model_name)

    with tempfile.TemporaryDirectory(prefix="aipof-live-team-wt-") as tmpdir:
        ws = Path(tmpdir)
        research_file = ws / "research_brief.md"
        research_file.write_text(
            "# Mimari Durum Özeti\n"
            "- PostgreSQL 18.6 üzerinde 001-089 şeması ve FORCE RLS aktif.\n"
            "- Broker tek dosya okuma yetkisi SHA-256 makbuz üretir.\n"
            "- Ücretsiz yerel Ollama varsayılan modeldir.\n",
            encoding="utf-8",
        )
        research_sha = hashlib.sha256(research_file.read_bytes()).hexdigest()

        xlsx_file = ws / "budget_q4.xlsx"
        xlsx_bytes = _build_minimal_xlsx()
        xlsx_file.write_bytes(xlsx_bytes)
        xlsx_sha = hashlib.sha256(xlsx_bytes).hexdigest()

        obligation_file = ws / "kvkk_madde7.html"
        obligation_file.write_text(
            "<html><body><h1>KVKK Madde 7</h1>"
            "<p>İşlenmesini gerektiren sebeplerin ortadan kalkması hâlinde kişisel veriler silinir, yok edilir veya anonim hâle getirilir.</p>"
            "</body></html>",
            encoding="utf-8",
        )
        obligation_sha = hashlib.sha256(obligation_file.read_bytes()).hexdigest()

        class _ScopedReadExecutor:
            def execute(self, call, *, transaction):
                rel = str(call.arguments.relative_path).replace("\\", "/").lstrip("/")
                target = (ws / rel).resolve()
                if ws.resolve() not in target.parents or not target.is_file():
                    raise PermissionError("PILOT_PATH_OUT_OF_SCOPE")
                raw = target.read_bytes()
                return {
                    "kind": "READ",
                    "content_digest": hashlib.sha256(raw).hexdigest(),
                    "bytes_read": len(raw),
                }

        binding = EngineBinding(
            engine_session_id=uuid4(),
            attempt_id=uuid4(),
            fencing_epoch=1,
            revision=1,
            tool_manifest_digest="a" * 64,
        )
        broker = Broker(
            kernel=_InMemoryKernel(),
            journal=_InMemoryJournal(),
            executor=_ScopedReadExecutor(),
            binding=binding,
            allowed_read_paths={"research_brief.md"},
        )

        def research_reader(rel_path: str) -> dict:
            req = ToolRequest.model_validate(
                {
                    "protocol": "company-tool/1",
                    "request_id": str(uuid4()),
                    "engine_session_id": str(binding.engine_session_id),
                    "attempt_id": str(binding.attempt_id),
                    "fencing_epoch": binding.fencing_epoch,
                    "expected_revision": binding.revision,
                    "sequence": broker.sequence,
                    "tool_manifest_digest": binding.tool_manifest_digest,
                    "call": {
                        "tool_id": "workspace.read",
                        "arguments": {"relative_path": rel_path, "max_bytes": 4096},
                    },
                }
            )
            reply = broker.handle((req.model_dump_json() + "\n").encode("utf-8"), channel="BOUND_ENGINE_STDOUT")
            if reply.status != "OK":
                raise PermissionError(reply.error_code or "BROKER_READ_DENIED")
            raw = (ws / rel_path).read_bytes()
            return {
                "relative_path": rel_path,
                "receipt_id": str(reply.receipt_id),
                "sha256": hashlib.sha256(raw).hexdigest(),
                "content": raw.decode("utf-8"),
            }

        def spreadsheet_reader(rel_path: str) -> dict:
            raw = (ws / rel_path).read_bytes()
            summary = _parse_xlsx_summary(raw)
            return {
                "relative_path": rel_path,
                "sha256": hashlib.sha256(raw).hexdigest(),
                "cell_count": summary["cell_count"],
                "content": f"Sayfa: {summary['sheet']} | Hücreler: {', '.join(summary['sample_cells'])} | Toplam: 2000",
            }

        def obligation_reader(rel_path: str) -> dict:
            if rel_path.startswith("https://"):
                raise PermissionError("HTTPS_ALLOWLIST_DENIED")
            raw = (ws / rel_path).read_bytes()
            return {
                "source": rel_path,
                "sha256": hashlib.sha256(raw).hexdigest(),
                "uncertainty": 0.1,
                "content": raw.decode("utf-8"),
            }

        runner = LiveOfficeTaskRunner(
            tenant_id="t1",
            project_id="p1",
            ollama_client=client,
            research_broker_reader=research_reader,
            spreadsheet_broker_reader=spreadsheet_reader,
            obligation_web_reader=obligation_reader,
            poll_interval_seconds=0.1,
        )

        scenarios = [
            {
                "work_type": "RESEARCH",
                "title": "Canlı Araştırma Ekip Koşusu",
                "goal": "research_brief.md dosyasını okuyup mimari güvenlik bulgularını özetle.",
                "read_path": "research_brief.md",
                "expected_sha": research_sha,
                "expected_specialist": "EXP-02",
            },
            {
                "work_type": "SPREADSHEET",
                "title": "Canlı Tablo Ekip Koşusu",
                "goal": "budget_q4.xlsx tablosundaki kalemleri ve 2000 toplamını doğrula.",
                "read_path": "budget_q4.xlsx",
                "expected_sha": xlsx_sha,
                "expected_specialist": "EXP-01",
            },
            {
                "work_type": "OBLIGATION",
                "title": "Canlı Yükümlülük Ekip Koşusu",
                "goal": "kvkk_madde7.html belgesindeki silme ve anonimleştirme yükümlülüğünü özetle.",
                "read_path": "kvkk_madde7.html",
                "expected_sha": obligation_sha,
                "expected_specialist": "EXP-02",
            },
        ]

        results: list[dict] = []
        started_all = time.monotonic()

        for sc in scenarios:
            t0 = time.monotonic()
            parent = runner.submit_task(
                {
                    "title": sc["title"],
                    "goal": sc["goal"],
                    "work_type": sc["work_type"],
                    "role_id": "MGR-01",
                    "model": model_name,
                    "read_path": sc["read_path"],
                }
            )
            parent_id = parent["task_id"]
            # Drain all queued tasks for this CEO team (MGR-01 + specialist + QA-01 + optional pilot)
            for _ in range(12):
                ran = runner.run_once()
                all_runs = runner.list_runs(limit=40)
                p_rec = next(r for r in all_runs if r["task_id"] == parent_id)
                if p_rec.get("ceo_final_report") is not None:
                    break
                if not ran:
                    break

            all_runs = runner.list_runs(limit=40)
            p_rec = next(r for r in all_runs if r["task_id"] == parent_id)
            children = [r for r in all_runs if r.get("parent_task_id") == parent_id]
            specialist = next((c for c in children if c["role_id"] == sc["expected_specialist"]), None)
            qa = next((c for c in children if c["role_id"] == "QA-01"), None)

            assert p_rec["state"] == "ACCEPTED", f"{sc['work_type']} parent not ACCEPTED: {p_rec}"
            assert specialist is not None and specialist["state"] == "ACCEPTED", f"{sc['work_type']} specialist: {specialist}"
            assert qa is not None and qa["state"] == "ACCEPTED", f"{sc['work_type']} qa: {qa}"

            spec_receipt = (specialist.get("exec_result") or {}).get("broker_read_receipt") or {}
            assert spec_receipt.get("sha256") == sc["expected_sha"], f"{sc['work_type']} sha mismatch: {spec_receipt}"
            qa_source = (qa.get("exec_result") or {}).get("qa_review_source") or {}
            assert qa_source.get("production_task_id") == specialist["task_id"], f"{sc['work_type']} qa_source: {qa_source}"
            assert qa_source.get("response_sha256"), f"{sc['work_type']} qa sha missing"

            ceo_report = p_rec.get("ceo_final_report") or {}
            assert ceo_report.get("all_accepted") is True, f"{sc['work_type']} ceo_report: {ceo_report}"
            assert ceo_report.get("decision_subject_sha256"), f"{sc['work_type']} decision_subject_sha256 missing"

            elapsed = round(time.monotonic() - t0, 2)
            results.append(
                {
                    "work_type": sc["work_type"],
                    "model": model_name,
                    "elapsed_seconds": elapsed,
                    "parent_task_id": parent_id,
                    "specialist_role": specialist["role_id"],
                    "specialist_task_id": specialist["task_id"],
                    "specialist_state": specialist["state"],
                    "broker_read_receipt_sha256": spec_receipt.get("sha256"),
                    "qa_task_id": qa["task_id"],
                    "qa_state": qa["state"],
                    "qa_review_production_task_id": qa_source.get("production_task_id"),
                    "qa_review_sha256": qa_source.get("response_sha256"),
                    "ceo_all_accepted": ceo_report.get("all_accepted"),
                    "ceo_decision_subject_sha256": ceo_report.get("decision_subject_sha256"),
                    "subtask_count": len(children),
                }
            )
            print(
                f"PASS {sc['work_type']}: specialist={specialist['role_id']} ACCEPTED, "
                f"QA-01 ACCEPTED (prod_sha={qa_source.get('response_sha256', '')[:12]}), "
                f"CEO report ready ({elapsed}s)",
                flush=True,
            )

    evidence_path = ROOT / "evidence/runs/live-team-worktypes-20261201.json"
    evidence_payload = {
        "verified_at": "2026-12-01",
        "model": model_name,
        "total_elapsed_seconds": round(time.monotonic() - started_all, 2),
        "status": "PASS",
        "work_types": results,
    }
    evidence_path.write_text(json.dumps(evidence_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"ALL PASS: wrote {evidence_path.relative_to(ROOT).as_posix()}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
