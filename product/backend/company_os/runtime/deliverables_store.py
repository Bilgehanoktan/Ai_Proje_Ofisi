"""Persistent local archive for MGR-01 (CEO) and specialist team deliverables.

Saves completed office task runs (`.runtime/office_deliverables/runs_journal.jsonl`)
so UI task history survives local server restarts, and writes human-readable Markdown
team reports (`.runtime/office_deliverables/reports/<date>_<id>_ceo_raporu.md`) whenever
CEO synthesizes a final decision report. Strictly local telemetry/deliverable storage;
does not replace or mutate Company Kernel (MOD-001) authority tables.
"""

from __future__ import annotations

import json
import re
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SAFE_REPORT_FILENAME_RE = re.compile(r"^[0-9]{8}_[0-9]{6}_[a-zA-Z0-9_-]{4,36}_ceo_raporu\.md$")


class OfficeDeliverablesStore:
    """Thread-safe JSONL run journal + Markdown CEO/team report writer under .runtime/."""

    def __init__(self, base_dir: Path) -> None:
        self.base_dir = base_dir.resolve()
        self.reports_dir = (self.base_dir / "reports").resolve()
        self.journal_path = self.base_dir / "runs_journal.jsonl"
        self._lock = threading.Lock()
        self.reports_dir.mkdir(parents=True, exist_ok=True)

    def save_runs_snapshot(self, runs: list[dict[str, Any]]) -> None:
        """Persist current ordered task runs atomically so server restarts preserve history."""
        lines = [json.dumps(r, ensure_ascii=False) for r in runs if isinstance(r, dict) and r.get("task_id")]
        tmp_path = self.base_dir / "runs_journal.jsonl.tmp"
        with self._lock:
            self.base_dir.mkdir(parents=True, exist_ok=True)
            tmp_path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
            tmp_path.replace(self.journal_path)

    def load_runs_snapshot(self, *, limit: int = 40) -> list[dict[str, Any]]:
        """Load persisted task runs on startup; resets any interrupted RUNNING/QUEUED state cleanly."""
        with self._lock:
            if not self.journal_path.is_file():
                return []
            raw_lines = self.journal_path.read_text(encoding="utf-8").splitlines()
        loaded: list[dict[str, Any]] = []
        seen: set[str] = set()
        for line in raw_lines:
            stripped = line.strip()
            if not stripped:
                continue
            try:
                item = json.loads(stripped)
            except json.JSONDecodeError:
                continue
            tid = str(item.get("task_id") or "")
            if not tid or tid in seen:
                continue
            seen.add(tid)
            if item.get("state") in {"QUEUED", "RUNNING"}:
                item["state"] = "ERROR"
                item["error"] = "SERVER_RESTARTED_BEFORE_COMPLETION"
            loaded.append(item)
            if len(loaded) >= limit:
                break
        return loaded

    def write_ceo_team_report(
        self,
        parent: dict[str, Any],
        children: list[dict[str, Any]],
    ) -> dict[str, str]:
        """Write a complete Markdown report containing CEO plan, decision, and full specialist outputs."""
        report = parent.get("ceo_final_report") or {}
        existing_file = str(report.get("report_filename") or "").strip()
        if existing_file and SAFE_REPORT_FILENAME_RE.match(existing_file):
            existing_path = (self.reports_dir / existing_file).resolve()
            if existing_path.is_file():
                return {
                    "report_filename": existing_file,
                    "saved_report_path": f".runtime/office_deliverables/reports/{existing_file}",
                }

        stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        short_id = re.sub(r"[^a-zA-Z0-9_-]", "", str(parent.get("task_id") or "task")[:8]) or "task"
        filename = f"{stamp}_{short_id}_ceo_raporu.md"
        target = (self.reports_dir / filename).resolve()
        if not target.is_relative_to(self.reports_dir):
            raise ValueError("UNSAFE_REPORT_PATH")

        ceo_plan = str((parent.get("exec_result") or {}).get("response") or "").strip()
        lines = [
            f"# {parent.get('title') or 'CEO Görev Raporu'}",
            "",
            f"- **Görev Kimliği:** `{parent.get('task_id')}`",
            f"- **Tarih (UTC):** `{report.get('synthesized_at') or parent.get('updated_at') or ''}`",
            f"- **İş Türü / Orkestratör:** `{parent.get('work_type')}` · `{parent.get('role_id')}`",
            f"- **CEO Kararı:** **{report.get('decision') or '-'}**",
            f"- **Sıradaki Adım:** {report.get('next_action') or '-'}",
            f"- **Teslim özeti (SHA-256):** `{report.get('decision_subject_sha256') or '-'}`",
            f"- **Kernel doğrulama durumu:** `{report.get('kernel_verification_status') or 'UNCONFIRMED'}`",
            "",
            "## 1. Üst Hedef",
            str(parent.get("goal") or "").strip(),
            "",
            "## 2. CEO (MGR-01) Başlangıç Planı",
            ceo_plan or "_Plan metni yok._",
            "",
            "## 3. Ekip (Uzman Ajanlar) Tam Çıktıları ve Doğrulama Sonuçları",
        ]
        evidence_by_task = {
            item["task_id"]: item.get("broker_evidence") or {}
            for item in (report.get("decision_subject") or {}).get("tasks", [])
        }
        for idx, ch in enumerate(children, start=1):
            c_resp = str((ch.get("exec_result") or {}).get("response") or ch.get("error") or "").strip()
            ver = ch.get("verification") or {}
            tok = (ch.get("exec_result") or {}).get("eval_count") or 0
            dur = (ch.get("exec_result") or {}).get("total_duration_ms") or 0
            lines.append(f"### 3.{idx}. {ch.get('title')} (`{ch.get('role_id')}` · `{ch.get('state')}`)")
            scope = ver.get("evidence_scope") or "UNSPECIFIED"
            lines.append(f"- **Kontrol:** `{ver.get('reason') or '-'}` (`{scope}`) · `{tok}` token · `{dur}` ms")
            for field, value in sorted(evidence_by_task.get(ch.get("task_id"), {}).items()):
                if field in {"receipt_id", "sha256", "content_digest", "sheet_digest"} and isinstance(value, str):
                    if re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", value):
                        lines.append(f"- **Kaynak makbuzu ({field}):** `{value}`")
            lines.extend(["", c_resp or "_Çıktı yok._", ""])
        lines.extend(
            [
                "## 4. CEO Nihai Yönetici Sentezi",
                str(report.get("summary") or "").strip(),
                "",
            ]
        )

        with self._lock:
            self.reports_dir.mkdir(parents=True, exist_ok=True)
            target.write_text("\n".join(lines), encoding="utf-8")

        return {
            "report_filename": filename,
            "saved_report_path": f".runtime/office_deliverables/reports/{filename}",
        }

    def list_reports(self, *, limit: int = 30) -> list[dict[str, Any]]:
        with self._lock:
            if not self.reports_dir.is_dir():
                return []
            files = sorted(
                (p for p in self.reports_dir.glob("*_ceo_raporu.md") if p.is_file()),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )[: max(1, limit)]
            return [
                {
                    "filename": p.name,
                    "relative_path": f".runtime/office_deliverables/reports/{p.name}",
                    "size_bytes": p.stat().st_size,
                }
                for p in files
            ]

    def read_report(self, filename: str) -> str:
        clean = str(filename or "").strip()
        if not SAFE_REPORT_FILENAME_RE.match(clean):
            raise ValueError("INVALID_REPORT_FILENAME")
        target = (self.reports_dir / clean).resolve()
        if not target.is_relative_to(self.reports_dir) or not target.is_file():
            raise FileNotFoundError("REPORT_NOT_FOUND")
        return target.read_text(encoding="utf-8")
