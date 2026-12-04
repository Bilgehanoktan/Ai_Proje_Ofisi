"""Unit tests for SupervisorBridge (launch reserve/consume + tuple_digest) and Faz D1-D5 SandboxGuard."""

from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from company_os.broker.https_allowlist import HttpsAllowlistPolicy
from company_os.runtime.launch.launch_controller import Denied
from company_os.runtime.live_task_runner import LiveOfficeTaskRunner
from company_os.runtime.sandbox_guard import SandboxGuard, SandboxPolicy
from company_os.runtime.supervisor_bridge import SupervisorBridge


def _canonical_tuple(reservation_id: str) -> dict[str, object]:
    return {
        "capability_id": "11111111-1111-4111-8111-111111111111",
        "tenant_id": "22222222-2222-4222-8222-222222222222",
        "project_id": "33333333-3333-4333-8333-333333333333",
        "task_id": "44444444-4444-4444-8444-444444444444",
        "attempt_id": "55555555-5555-4555-8555-555555555555",
        "fencing_epoch": 1,
        "worker_id": "66666666-6666-4666-8666-666666666666",
        "qualification_id": "77777777-7777-4777-8777-777777777777",
        "binding_digest": "a" * 64,
        "workspace_id": "88888888-8888-4888-8888-888888888888",
        "head_digest": "b" * 64,
        "host_id": "99999999-9999-4999-8999-999999999999",
        "host_revision": 1,
        "host_generation": 1,
        "host_boot_id": "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
        "controller_id": "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
        "controller_generation": 1,
        "process_id": "cccccccc-cccc-4ccc-8ccc-cccccccccccc",
        "executable_digest": "c" * 64,
        "argv": ["python", "-B", "worker.py"],
        "reservation_id": reservation_id,
        "claims": ["workspace.read"],
        "lease_policy_revision": 1,
        "not_after_boottime_ns": 5_000_000,
    }


def _enrollment() -> dict[str, object]:
    return {
        "tenant_id": "22222222-2222-4222-8222-222222222222",
        "project_id": "33333333-3333-4333-8333-333333333333",
        "host_id": "99999999-9999-4999-8999-999999999999",
        "host_revision": 1,
        "host_generation": 1,
        "host_boot_id": "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
        "controller_id": "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
        "controller_generation": 1,
        "executable_digest": "c" * 64,
        "claims": ["workspace.read"],
    }


class SupervisorBridgeAndSandboxTests(unittest.TestCase):
    def test_unbound_supervisor_bridge_fails_closed(self) -> None:
        bridge = SupervisorBridge()
        self.assertFalse(bridge.is_ready)
        with self.assertRaisesRegex(Denied, "SUPERVISOR_BRIDGE_NOT_BOUND"):
            bridge.reserve_and_consume({"task_id": "task-101"})

    def test_supervisor_bridge_reserve_consume_and_tuple_digest_verification(self) -> None:
        res_id = "dddddddd-dddd-4ddd-8ddd-dddddddddddd"
        t = _canonical_tuple(res_id)
        raw = json.dumps(t, sort_keys=True)
        digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()

        bridge = SupervisorBridge(
            admissions=object(),
            reserve_fn=lambda ctx: {"reservation_id": res_id, "task_id": ctx["task_id"]},
            consume_fn=lambda rid, ctx: {
                "spawn_permitted": True,
                "release_only_after_commit": True,
                "capability_id": t["capability_id"],
                "tuple_raw": raw,
                "tuple_digest": digest,
                "tuple": t,
            },
            enrollment=_enrollment(),
            boottime_fn=lambda: 1_000_000,
        )
        self.assertTrue(bridge.is_ready)
        receipt = bridge.reserve_and_consume({"task_id": "task-101"})
        self.assertEqual(receipt.reservation_id, res_id)
        self.assertEqual(receipt.tuple_digest, digest)
        self.assertEqual(bridge.status()["verified_launches"], 1)
        self.assertEqual(bridge.status()["last_tuple_digest"], digest)

    def test_supervisor_bridge_rejects_tampered_tuple_digest(self) -> None:
        res_id = "res-002"
        t = _canonical_tuple(res_id)
        raw = json.dumps(t, sort_keys=True)

        bridge = SupervisorBridge(
            admissions=object(),
            reserve_fn=lambda ctx: {"reservation_id": res_id},
            consume_fn=lambda rid, ctx: {
                "spawn_permitted": True,
                "release_only_after_commit": True,
                "capability_id": t["capability_id"],
                "tuple_raw": raw,
                "tuple_digest": "0" * 64,
                "tuple": t,
            },
            enrollment=_enrollment(),
            boottime_fn=lambda: 1_000_000,
        )
        with self.assertRaisesRegex(Denied, "TUPLE_DIGEST"):
            bridge.reserve_and_consume({"task_id": "task-101"})
        self.assertEqual(bridge.status()["verified_launches"], 0)

    def test_faz_d1_d5_sandbox_guard_enforces_all_boundaries(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "task_title.py").write_text("x = 1\n", encoding="utf-8")
            policy = SandboxPolicy(
                workspace_root=root,
                allowed_read_paths=frozenset({"task_title.py"}),
                allowed_tools=frozenset({"workspace.read"}),
                https_policy=HttpsAllowlistPolicy(allowed_domains=frozenset({"docs.python.org"})),
                read_only_workspace=True,
                max_patch_bytes=1024,
                independent_verifier_required=True,
            )
            guard = SandboxGuard(policy)

            # D1: Workspace path boundary
            self.assertEqual(guard.validate_workspace_path("task_title.py").name, "task_title.py")
            with self.assertRaisesRegex(ValueError, "SANDBOX_WORKSPACE_ESCAPE"):
                guard.validate_workspace_path("../secret.txt")
            with self.assertRaisesRegex(ValueError, "SANDBOX_ABSOLUTE_PATH_FORBIDDEN"):
                guard.validate_workspace_path("/etc/passwd")
            with self.assertRaisesRegex(ValueError, "SANDBOX_PATH_OUT_OF_SCOPE"):
                guard.validate_workspace_path("other.py")

            # D2: Tool broker allowlist
            self.assertEqual(guard.validate_tool("workspace.read"), "workspace.read")
            with self.assertRaisesRegex(ValueError, "INDEPENDENT_VERIFIER_ROUTE_REQUIRED"):
                guard.validate_tool("verification.request")
            with self.assertRaisesRegex(ValueError, "SANDBOX_TOOL_DENIED"):
                guard.validate_tool("shell.exec")

            # D3: HTTPS allowlist & SSRF guard
            self.assertEqual(
                guard.validate_external_url("https://docs.python.org/3/"),
                "https://docs.python.org/3/",
            )
            with self.assertRaises((ValueError, PermissionError)):
                guard.validate_external_url("http://127.0.0.1:8080/admin")
            with self.assertRaises((ValueError, PermissionError)):
                guard.validate_external_url("https://evil.example.com/")

            # D4: Read-only workspace / patch limit
            with self.assertRaisesRegex(ValueError, "SANDBOX_WORKSPACE_READ_ONLY"):
                guard.validate_patch_write(b"diff --git")

            # D5 + LiveOfficeTaskRunner status_summary integration
            runner = LiveOfficeTaskRunner(
                tenant_id="t1",
                supervisor_bridge=SupervisorBridge(),
                sandbox_guard=guard,
            )
            summary = runner.status_summary()
            self.assertFalse(summary["supervisor_bridge"]["ready"])
            self.assertTrue(summary["sandbox_boundaries"]["configured"])
            self.assertTrue(summary["sandbox_boundaries"]["phases"]["D1_workspace_boundary"]["active"])
            self.assertTrue(summary["sandbox_boundaries"]["phases"]["D5_independent_verifier"]["active"])


if __name__ == "__main__":
    unittest.main()
