"""Deterministic, evidence-based routing for human-approved simulations."""
import datetime as dt
import math

from agent_manager import time_value
from inference_center import MODEL_ID

KINDS = {"smoke": "Yerel doğrulama", "code": "Kod", "research": "Araştırma",
         "inference": "Model çıkarımı", "tpu-check": "TPU doğrulama"}
CAPABILITIES = {
    "local": {"smoke"},
    "codex-01": {"code", "research"},
    "agy-claude": {"code", "research"},
    "kaggle-gpu": {"inference"},
    "kaggle-tpu": {"tpu-check"},
}
FAMILIES = {"local": "SHA-256 fixture", "codex-01": "Codex", "agy-claude": "Antigravity Claude",
            "kaggle-gpu": MODEL_ID, "kaggle-tpu": "TPU pilot profili"}


def measurement(value):
    return value if type(value) in (float, int) and 0 <= value <= 10**9 and math.isfinite(value) else None


def decide(kind, max_seconds, resources, agents, telemetry=None, now=None):
    max_seconds = int(max_seconds)
    if kind not in KINDS or not 5 <= max_seconds <= 120:
        raise ValueError("Yönlendirme girdisi geçersiz.")
    now = now or dt.datetime.now(dt.timezone.utc)
    telemetry = telemetry or {}
    observations = {row["profile"]: row for row in agents.get("agents", [])}
    at = time_value(agents.get("observed_at"))
    fresh = bool(agents.get("connected") and at and 0 <= (now - at).total_seconds() < 10)
    quotas = {row["key"]: row for row in resources}
    candidates = []
    for target, capabilities in CAPABILITIES.items():
        reasons = []
        quota = quotas.get(target, {})
        remaining = measurement(quota.get("current")) if quota.get("state") == "CURRENT" else None
        agent = observations.get(target, {}) if fresh else {}
        state = agent.get("native", {}).get("state", "UNKNOWN")
        eligible = quota.get("review")
        if kind not in capabilities:
            reasons.append("CAPABILITY_MISMATCH")
        if target != "local":
            if remaining is None:
                reasons.append("QUOTA_UNKNOWN_OR_STALE")
            elif remaining <= 0:
                reasons.append("QUOTA_EXHAUSTED")
            if target in ("codex-01", "agy-claude"):
                if not eligible:
                    reasons.append("RESOURCE_POLICY_BLOCKED")
                if agent.get("terminal") != "CONNECTED" or state != "IDLE":
                    reasons.append("AGENT_NOT_VERIFIED_IDLE")
            elif quota.get("availability") not in ("CONNECTED", "PARTIAL"):
                reasons.append("PROVIDER_UNAVAILABLE")
        raw = telemetry.get(target, {})
        cost, seconds = measurement(raw.get("cost")), measurement(raw.get("seconds"))
        if seconds is not None and seconds > max_seconds:
            reasons.append("ESTIMATE_EXCEEDS_TIMEOUT")
        model = agent.get("native", {}).get("model")
        candidates.append(dict(target=target, model=model or FAMILIES[target],
                               model_source="NATIVE" if model else "PROFILE",
                               cost=cost, seconds=seconds, quota=remaining, unit=quota.get("unit"),
                               quota_at=quota.get("measured"), agent_state=state, reasons=reasons))
    viable = [item for item in candidates if not item["reasons"]]

    def order(item):
        cost, seconds, quota = item["cost"], item["seconds"], item["quota"]
        return (cost is None, cost or 0, seconds is None, seconds or 0, -(quota or 0), item["target"])

    chosen = min(viable, key=order) if viable else None
    return dict(version=1, mode="SIMULATION_ONLY", kind=kind, chosen=chosen,
                candidates=candidates, observed_at=now.isoformat(timespec="seconds"))
