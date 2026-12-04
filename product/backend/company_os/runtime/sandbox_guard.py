"""Faz D1-D5: Fail-closed sandbox policy and boundary guard for live office tasks.

Enforces:
- D1: Isolated workspace path boundary (no traversal, no absolute path, no symlink escape).
- D2: Deny-by-default tool allowlist (verification.request always denied on producer route).
- D3: Fail-closed HTTPS allowlist and SSRF guard (via company_os.broker.https_allowlist).
- D4: Read-only workspace & patch size boundary.
- D5: Independent verifier separation requirement.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from company_os.broker.https_allowlist import HttpsAllowlistPolicy


@dataclass(frozen=True)
class SandboxPolicy:
    """Explicit Faz D1-D5 sandbox boundaries."""

    workspace_root: Path
    allowed_read_paths: frozenset[str] = frozenset()
    allowed_tools: frozenset[str] = frozenset({"workspace.read"})
    https_policy: HttpsAllowlistPolicy = HttpsAllowlistPolicy(allowed_domains=frozenset())
    read_only_workspace: bool = True
    max_patch_bytes: int = 64 * 1024
    independent_verifier_required: bool = True


class SandboxGuard:
    """Fail-closed runtime evaluator for Faz D1-D5 sandbox boundaries."""

    def __init__(self, policy: SandboxPolicy) -> None:
        self._policy = policy
        self._root = policy.workspace_root.resolve()

    @property
    def policy(self) -> SandboxPolicy:
        return self._policy

    def validate_workspace_path(self, relative_path: str) -> Path:
        """D1: Ensure path stays strictly inside workspace_root and allowed_read_paths (if set)."""
        if type(relative_path) is not str or not relative_path.strip():
            raise ValueError("SANDBOX_PATH_REQUIRED")
        raw = relative_path.strip()
        if "\x00" in raw or raw.startswith(("/", "\\")) or Path(raw).is_absolute():
            raise ValueError("SANDBOX_ABSOLUTE_PATH_FORBIDDEN")
        candidate = (self._root / raw).resolve()
        try:
            rel_resolved = candidate.relative_to(self._root)
        except ValueError as exc:
            raise ValueError("SANDBOX_WORKSPACE_ESCAPE") from exc
        normalized = rel_resolved.as_posix()
        if self._policy.allowed_read_paths and normalized not in self._policy.allowed_read_paths:
            raise ValueError("SANDBOX_PATH_OUT_OF_SCOPE")
        return candidate

    def validate_tool(self, tool_id: str) -> str:
        """D2: Deny-by-default tool allowlist; verification.request is never allowed for producers."""
        if type(tool_id) is not str or not tool_id.strip():
            raise ValueError("SANDBOX_TOOL_REQUIRED")
        cleaned = tool_id.strip()
        if cleaned == "verification.request":
            raise ValueError("INDEPENDENT_VERIFIER_ROUTE_REQUIRED")
        if cleaned not in self._policy.allowed_tools:
            raise ValueError(f"SANDBOX_TOOL_DENIED:{cleaned}")
        return cleaned

    def validate_external_url(self, url: str) -> str:
        """D3: Delegate external URL validation to fail-closed HttpsAllowlistPolicy."""
        return self._policy.https_policy.validate_url(url)

    def validate_patch_write(self, patch_bytes: bytes) -> int:
        """D4: Enforce read-only workspace and max_patch_bytes limit."""
        if self._policy.read_only_workspace:
            raise ValueError("SANDBOX_WORKSPACE_READ_ONLY")
        if not isinstance(patch_bytes, (bytes, bytearray)):
            raise ValueError("SANDBOX_PATCH_BYTES_REQUIRED")
        size = len(patch_bytes)
        if size > self._policy.max_patch_bytes:
            raise ValueError("SANDBOX_PATCH_LIMIT_EXCEEDED")
        return size

    def status_summary(self) -> dict[str, Any]:
        """D1-D5 boundary summary without claiming runtime/G0 acceptance."""
        return {
            "configured": True,
            "phases": {
                "D1_workspace_boundary": {
                    "active": True,
                    "workspace_root": str(self._root),
                    "scoped_read_paths": len(self._policy.allowed_read_paths),
                },
                "D2_tool_broker_allowlist": {
                    "active": True,
                    "allowed_tools": sorted(self._policy.allowed_tools),
                    "deny_by_default": True,
                },
                "D3_https_allowlist": {
                    "active": True,
                    "allowed_domains": sorted(self._policy.https_policy.allowed_domains),
                    "allow_loopback_http": self._policy.https_policy.allow_loopback_http,
                },
                "D4_patch_boundary": {
                    "active": True,
                    "read_only_workspace": self._policy.read_only_workspace,
                    "max_patch_bytes": self._policy.max_patch_bytes,
                },
                "D5_independent_verifier": {
                    "active": self._policy.independent_verifier_required,
                    "separate_principal_required": True,
                },
            },
        }
