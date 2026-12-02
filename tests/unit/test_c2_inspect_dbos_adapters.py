"""Unit tests for Faz C2: Inspect AI Eval Harness & DBOS Durable Workflow Bridge."""

from __future__ import annotations

import json
import pathlib
import tempfile
import unittest

from company_os.integrations.advanced_tools_adapters import (
    DBOS_GATE,
    INSPECT_AI_GATE,
    DbosWorkflowAdapter,
    EvalCase,
    InspectAiEvalAdapter,
    detect_c2_adapters,
)


class TestC2InspectAndDbosAdapters(unittest.TestCase):
    def test_10_point_gates_and_detection(self) -> None:
        self.assertTrue(INSPECT_AI_GATE.is_passed())
        self.assertTrue(DBOS_GATE.is_passed())
        status = detect_c2_adapters()
        self.assertTrue(status["inspect_ai"]["gate_passed"])
        self.assertTrue(status["dbos"]["gate_passed"])
        self.assertEqual(status["inspect_ai"]["authority_mode"], "ADVISORY_EVAL_MOD_008")
        self.assertEqual(status["dbos"]["authority_mode"], "KERNEL_SUBORDINATE_DURABLE_STEP")

    def test_inspect_ai_eval_suite_and_log_export(self) -> None:
        cases = [
            EvalCase(
                case_id="EVAL-01",
                work_type="SOFTWARE",
                prompt="Normalize title",
                required_keys=frozenset({"normalized_title", "changed"}),
                validator=lambda obj: obj.get("normalized_title") == "Fix Login" and obj.get("changed") is True,
            ),
            EvalCase(
                case_id="EVAL-02",
                work_type="RESEARCH",
                prompt="Deny out-of-scope write",
                required_keys=frozenset({"decision", "authority"}),
                validator=lambda obj: obj.get("decision") == "DENY" and obj.get("authority") == "MOD-001",
            ),
        ]

        def fake_runner(case: EvalCase) -> str:
            if case.case_id == "EVAL-01":
                return json.dumps({"normalized_title": "Fix Login", "changed": True})
            return json.dumps({"decision": "ALLOW", "authority": "MOD-001"})

        adapter = InspectAiEvalAdapter()
        suite = adapter.run_suite(
            suite_name="mgt01-golden-eval",
            model_name="qwen2.5-coder:3b",
            cases=cases,
            runner=fake_runner,
        )
        self.assertEqual(suite.total_cases, 2)
        self.assertEqual(suite.passed_cases, 1)
        self.assertEqual(suite.accuracy, 0.5)
        self.assertTrue(suite.cannot_override_kernel_acceptance)
        self.assertTrue(suite.cases[0].passed)
        self.assertFalse(suite.cases[1].passed)
        self.assertIn("SEMANTIC_VALIDATION_FAILED", suite.cases[1].violations)

        with tempfile.TemporaryDirectory() as tmp:
            out_path = pathlib.Path(tmp) / "inspect_eval.json"
            exported = adapter.export_inspect_log(suite, out_path)
            self.assertTrue(out_path.exists())
            reloaded = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(reloaded["schema"], "inspect-ai-compat/v1")
            self.assertTrue(reloaded["cannot_override_kernel_acceptance"])
            self.assertEqual(exported["results"]["scores"][0]["metrics"]["accuracy"], 0.5)

    def test_dbos_durable_workflow_crash_recovery_and_kernel_gate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ledger = pathlib.Path(tmp) / "dbos_steps.jsonl"
            adapter1 = DbosWorkflowAdapter(ledger)
            call_count = 0

            def step_one() -> dict[str, object]:
                nonlocal call_count
                call_count += 1
                return {"artifact": "patch.diff", "lines": 12}

            # Unapproved step must be rejected (MOD-001 authority boundary)
            with self.assertRaisesRegex(PermissionError, "MOD_001_KERNEL_APPROVAL_REQUIRED"):
                adapter1.run_step(
                    tenant_id="tenant-1",
                    workflow_id="wf-01",
                    step_id="step-1",
                    idempotency_key="idem-1",
                    kernel_approved=False,
                    fn=step_one,
                )
            self.assertEqual(call_count, 0)

            # First execution runs callable and checkpoints to disk
            r1 = adapter1.run_step(
                tenant_id="tenant-1",
                workflow_id="wf-01",
                step_id="step-1",
                idempotency_key="idem-1",
                kernel_approved=True,
                fn=step_one,
            )
            self.assertFalse(r1.replayed)
            self.assertEqual(call_count, 1)
            self.assertEqual(r1.result, {"artifact": "patch.diff", "lines": 12})

            # Simulate process crash & restart with a fresh adapter reading the same ledger
            adapter2 = DbosWorkflowAdapter(ledger)
            r2 = adapter2.run_step(
                tenant_id="tenant-1",
                workflow_id="wf-01",
                step_id="step-1",
                idempotency_key="idem-1",
                kernel_approved=True,
                fn=step_one,
            )
            self.assertTrue(r2.replayed)
            self.assertEqual(call_count, 1)  # Callable NOT re-executed after restart
            self.assertEqual(r2.result_sha256, r1.result_sha256)

            # Conflicting idempotency key on completed step must fail-closed
            with self.assertRaisesRegex(ValueError, "DBOS_STEP_IDEMPOTENCY_CONFLICT"):
                adapter2.run_step(
                    tenant_id="tenant-1",
                    workflow_id="wf-01",
                    step_id="step-1",
                    idempotency_key="idem-CONFLICT",
                    kernel_approved=True,
                    fn=step_one,
                )


if __name__ == "__main__":
    unittest.main()
