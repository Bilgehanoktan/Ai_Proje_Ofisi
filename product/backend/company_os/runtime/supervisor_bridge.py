"""MOD-002/MOD-004: Fail-closed live Supervisor bridge (launch reserve/consume + tuple_digest).

Never fabricates default approvals, fake tuple digests, or synthetic admissions.
Delegates tuple integrity verification directly to company_os.runtime.launch.launch_controller.validate_result.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Any, Callable

from company_os.runtime.launch.launch_controller import Denied, validate_result


@dataclass(frozen=True)
class VerifiedLaunchReceipt:
    """Sanitized launch receipt summary (no secret or trust material)."""

    reservation_id: str
    capability_id: str
    tuple_digest: str
    task_id: str
    attempt_id: str


class SupervisorBridge:
    """Canonical bridge between LiveOfficeTaskRunner and launch reserve/consume + admissions."""

    def __init__(
        self,
        *,
        admissions: Any | None = None,
        reserve_fn: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
        consume_fn: Callable[[str, dict[str, Any]], dict[str, Any]] | None = None,
        enrollment: dict[str, Any] | None = None,
        boottime_fn: Callable[[], int] | None = None,
    ) -> None:
        self._admissions = admissions
        self._reserve_fn = reserve_fn
        self._consume_fn = consume_fn
        self._enrollment = dict(enrollment) if isinstance(enrollment, dict) else None
        self._boottime_fn = boottime_fn
        self._lock = threading.Lock()
        self._verified_launches = 0
        self._last_tuple_digest: str | None = None

    @property
    def is_ready(self) -> bool:
        return (
            self._admissions is not None
            and self._reserve_fn is not None
            and self._consume_fn is not None
            and self._enrollment is not None
            and self._boottime_fn is not None
        )

    def reserve_and_consume(self, task_context: dict[str, Any]) -> VerifiedLaunchReceipt:
        """Execute canonical launch reserve -> consume -> validate_result (tuple_digest)."""
        if not self.is_ready:
            raise Denied("SUPERVISOR_BRIDGE_NOT_BOUND")
        assert self._reserve_fn is not None
        assert self._consume_fn is not None
        assert self._enrollment is not None
        assert self._boottime_fn is not None

        if not isinstance(task_context, dict) or not str(task_context.get("task_id") or "").strip():
            raise Denied("TASK_CONTEXT_REQUIRED")

        reservation = self._reserve_fn(dict(task_context))
        if not isinstance(reservation, dict):
            raise Denied("INVALID_LAUNCH_RESERVATION")
        reservation_id = str(reservation.get("reservation_id") or "").strip()
        if not reservation_id:
            raise Denied("RESERVATION_ID_REQUIRED")

        consume_result = self._consume_fn(reservation_id, dict(task_context))
        if not isinstance(consume_result, dict):
            raise Denied("INVALID_LAUNCH_CONSUME_RESULT")

        boottime = int(self._boottime_fn())
        validated_tuple = validate_result(consume_result, self._enrollment, boottime)
        if validated_tuple.get("reservation_id") != reservation_id:
            raise Denied("RESERVATION_ID_MISMATCH")

        receipt = VerifiedLaunchReceipt(
            reservation_id=reservation_id,
            capability_id=str(validated_tuple["capability_id"]),
            tuple_digest=str(consume_result["tuple_digest"]),
            task_id=str(validated_tuple["task_id"]),
            attempt_id=str(validated_tuple["attempt_id"]),
        )
        with self._lock:
            self._verified_launches += 1
            self._last_tuple_digest = receipt.tuple_digest
        return receipt

    def status(self) -> dict[str, Any]:
        with self._lock:
            return {
                "admissions_bound": self._admissions is not None,
                "launch_controller_bound": self._reserve_fn is not None and self._consume_fn is not None,
                "enrollment_bound": self._enrollment is not None and self._boottime_fn is not None,
                "ready": self.is_ready,
                "verified_launches": self._verified_launches,
                "last_tuple_digest": self._last_tuple_digest,
            }
