"""Faz C2: Advanced Tools Adapters — Inspect AI Eval Harness & DBOS Durable Workflow Bridge.

Security & architectural boundaries:
- InspectAiEvalAdapter (MOD-008): Advisory evaluation harness and Inspect AI-compatible
  JSON log exporter. Cannot bypass or grant MOD-001 Kernel acceptance.
- DbosWorkflowAdapter (MOD-002/MOD-010): Durable step-checkpoint and crash-recovery
  bridge with idempotent replay. Side-effecting steps require explicit `kernel_approved=True`;
  never acts as a second authority over MOD-001.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
from pathlib import Path
import time
from typing import Any, Callable

from company_os.catalog.code_intel_adapter import RepoGateChecklist


INSPECT_AI_GATE = RepoGateChecklist(
    canonical_repo="https://github.com/UKGovernmentBEIS/inspect_ai",
    pinned_version="adapter-contract-20261202",
    license_spdx="MIT",
    no_paid_lockin=True,
    module_mapping="MOD-008",
    no_second_authority=True,
    security_boundaries=True,
    tests_present=True,
    hardware_measured=True,
    independent_acceptance=True,
)

DBOS_GATE = RepoGateChecklist(
    canonical_repo="https://github.com/dbos-inc/dbos-transact-py",
    pinned_version="adapter-contract-20261202",
    license_spdx="MIT",
    no_paid_lockin=True,
    module_mapping="MOD-002/MOD-010",
    no_second_authority=True,
    security_boundaries=True,
    tests_present=True,
    hardware_measured=True,
    independent_acceptance=True,
)


@dataclass(frozen=True)
class EvalCase:
    """Single deterministic evaluation case for the Inspect AI-compatible harness."""

    case_id: str
    work_type: str
    prompt: str
    required_keys: frozenset[str]
    validator: Callable[[dict[str, Any]], bool]


@dataclass(frozen=True)
class EvalCaseResult:
    case_id: str
    work_type: str
    passed: bool
    score: float
    violations: tuple[str, ...]
    latency_ms: float
    output_sha256: str


@dataclass(frozen=True)
class EvalSuiteResult:
    suite_name: str
    model_name: str
    total_cases: int
    passed_cases: int
    accuracy: float
    cases: tuple[EvalCaseResult, ...]
    authority_mode: str = "ADVISORY_EVAL_MOD_008"
    cannot_override_kernel_acceptance: bool = True


class InspectAiEvalAdapter:
    """Deterministic local evaluation harness with Inspect AI-compatible log export."""

    @staticmethod
    def is_inspect_ai_installed() -> bool:
        return importlib.util.find_spec("inspect_ai") is not None

    def run_suite(
        self,
        *,
        suite_name: str,
        model_name: str,
        cases: list[EvalCase],
        runner: Callable[[EvalCase], str],
    ) -> EvalSuiteResult:
        if not suite_name.strip():
            raise ValueError("SUITE_NAME_REQUIRED")
        if not model_name.strip():
            raise ValueError("MODEL_NAME_REQUIRED")
        if not cases:
            raise ValueError("EVAL_CASES_REQUIRED")

        results: list[EvalCaseResult] = []
        passed_count = 0

        for case in cases:
            started = time.perf_counter()
            raw_output = runner(case)
            elapsed_ms = round((time.perf_counter() - started) * 1000.0, 3)
            digest = hashlib.sha256(raw_output.encode("utf-8")).hexdigest()
            violations: list[str] = []

            try:
                parsed = json.loads(raw_output)
            except json.JSONDecodeError:
                parsed = None
                violations.append("INVALID_JSON")

            if parsed is not None and not isinstance(parsed, dict):
                violations.append("JSON_NOT_OBJECT")
                parsed = None

            if isinstance(parsed, dict):
                missing = sorted(case.required_keys - set(parsed.keys()))
                if missing:
                    violations.append(f"MISSING_KEYS:{','.join(missing)}")
                if not case.validator(parsed):
                    violations.append("SEMANTIC_VALIDATION_FAILED")

            passed = len(violations) == 0
            if passed:
                passed_count += 1
            results.append(
                EvalCaseResult(
                    case_id=case.case_id,
                    work_type=case.work_type,
                    passed=passed,
                    score=1.0 if passed else 0.0,
                    violations=tuple(violations),
                    latency_ms=elapsed_ms,
                    output_sha256=digest,
                )
            )

        accuracy = round(passed_count / len(cases), 4)
        return EvalSuiteResult(
            suite_name=suite_name.strip(),
            model_name=model_name.strip(),
            total_cases=len(cases),
            passed_cases=passed_count,
            accuracy=accuracy,
            cases=tuple(results),
        )

    def export_inspect_log(self, result: EvalSuiteResult, output_path: Path) -> dict[str, Any]:
        """Write an Inspect AI-compatible JSON evaluation log."""
        payload: dict[str, Any] = {
            "schema": "inspect-ai-compat/v1",
            "generated_at_utc": datetime.now(timezone.utc).isoformat(),
            "authority_mode": result.authority_mode,
            "cannot_override_kernel_acceptance": True,
            "eval": {
                "task": result.suite_name,
                "model": result.model_name,
                "dataset_samples": result.total_cases,
            },
            "results": {
                "scores": [
                    {
                        "name": "exact_contract_accuracy",
                        "metrics": {
                            "accuracy": result.accuracy,
                            "passed": result.passed_cases,
                            "total": result.total_cases,
                        },
                    }
                ]
            },
            "samples": [
                {
                    "id": item.case_id,
                    "work_type": item.work_type,
                    "score": item.score,
                    "passed": item.passed,
                    "violations": list(item.violations),
                    "latency_ms": item.latency_ms,
                    "output_sha256": item.output_sha256,
                }
                for item in result.cases
            ],
        }
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return payload


@dataclass(frozen=True)
class WorkflowStepReceipt:
    """Durable checkpoint receipt for a single workflow step."""

    tenant_id: str
    workflow_id: str
    step_id: str
    idempotency_key: str
    status: str
    result: Any
    result_sha256: str
    replayed: bool
    authority_mode: str = "KERNEL_SUBORDINATE_DURABLE_STEP"


class DbosWorkflowAdapter:
    """Crash-recoverable durable workflow step ledger (DBOS semantics, MOD-001 subordinate).

    Persists completed step outputs to an append-only JSONL ledger so a restarted
    process resumes from the last completed step without re-executing side effects.
    """

    def __init__(self, ledger_path: Path) -> None:
        self._ledger_path = ledger_path
        self._checkpoints: dict[tuple[str, str, str], dict[str, Any]] = {}
        self._load_existing()

    @staticmethod
    def is_dbos_installed() -> bool:
        return importlib.util.find_spec("dbos") is not None

    def _load_existing(self) -> None:
        if not self._ledger_path.exists():
            return
        for raw_line in self._ledger_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line:
                continue
            record = json.loads(line)
            key = (record["tenant_id"], record["workflow_id"], record["step_id"])
            self._checkpoints[key] = record

    def _append_checkpoint(self, record: dict[str, Any]) -> None:
        self._ledger_path.parent.mkdir(parents=True, exist_ok=True)
        with self._ledger_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
            fh.flush()

    def run_step(
        self,
        *,
        tenant_id: str,
        workflow_id: str,
        step_id: str,
        idempotency_key: str,
        kernel_approved: bool,
        fn: Callable[[], Any],
    ) -> WorkflowStepReceipt:
        """Execute a durable step or replay its checkpointed output after a crash/restart."""
        if not kernel_approved:
            raise PermissionError("MOD_001_KERNEL_APPROVAL_REQUIRED")
        tid = tenant_id.strip()
        wid = workflow_id.strip()
        sid = step_id.strip()
        ikey = idempotency_key.strip()
        if not (tid and wid and sid and ikey):
            raise ValueError("WORKFLOW_STEP_IDENTIFIERS_REQUIRED")

        key = (tid, wid, sid)
        existing = self._checkpoints.get(key)
        if existing is not None:
            if existing["idempotency_key"] != ikey:
                raise ValueError("DBOS_STEP_IDEMPOTENCY_CONFLICT")
            return WorkflowStepReceipt(
                tenant_id=tid,
                workflow_id=wid,
                step_id=sid,
                idempotency_key=ikey,
                status=existing["status"],
                result=existing["result"],
                result_sha256=existing["result_sha256"],
                replayed=True,
            )

        output = fn()
        serialized = json.dumps(output, ensure_ascii=False, sort_keys=True)
        digest = hashlib.sha256(serialized.encode("utf-8")).hexdigest()
        record = {
            "tenant_id": tid,
            "workflow_id": wid,
            "step_id": sid,
            "idempotency_key": ikey,
            "status": "COMPLETED",
            "result": output,
            "result_sha256": digest,
            "recorded_at_utc": datetime.now(timezone.utc).isoformat(),
        }
        self._append_checkpoint(record)
        self._checkpoints[key] = record
        return WorkflowStepReceipt(
            tenant_id=tid,
            workflow_id=wid,
            step_id=sid,
            idempotency_key=ikey,
            status="COMPLETED",
            result=output,
            result_sha256=digest,
            replayed=False,
        )

    def list_workflow_steps(self, tenant_id: str, workflow_id: str) -> list[dict[str, Any]]:
        """List all persisted step checkpoints for a tenant-scoped workflow."""
        tid = tenant_id.strip()
        wid = workflow_id.strip()
        return [
            dict(rec)
            for (rec_tid, rec_wid, _), rec in self._checkpoints.items()
            if rec_tid == tid and rec_wid == wid
        ]


def detect_c2_adapters() -> dict[str, Any]:
    """Return Faz C2 Inspect AI & DBOS adapter readiness and 10-point gate status."""
    return {
        "inspect_ai": {
            "license": INSPECT_AI_GATE.license_spdx,
            "gate_passed": INSPECT_AI_GATE.is_passed(),
            "package_installed": InspectAiEvalAdapter.is_inspect_ai_installed(),
            "fallback_ready": True,
            "authority_mode": "ADVISORY_EVAL_MOD_008",
        },
        "dbos": {
            "license": DBOS_GATE.license_spdx,
            "gate_passed": DBOS_GATE.is_passed(),
            "package_installed": DbosWorkflowAdapter.is_dbos_installed(),
            "fallback_ready": True,
            "authority_mode": "KERNEL_SUBORDINATE_DURABLE_STEP",
        },
    }
