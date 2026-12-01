"""Read-only SSH config check and optional bounded remote probe for Oracle/Linux deployment."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
for extra in (ROOT, ROOT / "product/backend", ROOT / "contracts/source/python", ROOT / "verifier/src"):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))

from scripts.operations.start_office_local import (  # noqa: E402
    build_remote_production_preflight,
    parse_allowed_https_domains,
)

_HOST_ALIAS_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


def check_ssh_config_has_host(ssh_config_text: str, alias: str) -> bool:
    """Return True if SSH config text contains an explicit non-wildcard Host entry matching alias."""
    target = str(alias or "").strip()
    if not target or not _HOST_ALIAS_RE.fullmatch(target):
        return False
    for raw_line in ssh_config_text.splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line:
            continue
        parts = line.split()
        if parts[0].lower() != "host" or len(parts) < 2:
            continue
        for pattern in parts[1:]:
            if "*" in pattern or "?" in pattern:
                continue
            if pattern == target:
                return True
    return False


def _probe_remote_host(alias: str) -> dict[str, object]:
    remote_cmd = (
        "uname -m && stat -fc %T /sys/fs/cgroup && "
        "awk '/^MemTotal:/ {printf \"%d\\n\", $2/1024}' /proc/meminfo"
    )
    try:
        proc = subprocess.run(
            ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", alias, remote_cmd],
            capture_output=True,
            text=True,
            timeout=12,
        )
    except subprocess.TimeoutExpired:
        return {"reachable": False, "error": "SSH_PROBE_TIMEOUT"}
    except OSError as exc:
        return {"reachable": False, "error": f"SSH_PROBE_OS_ERROR:{type(exc).__name__}"}

    if proc.returncode != 0:
        return {"reachable": False, "error": f"SSH_EXIT_{proc.returncode}"}
    lines = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
    if len(lines) < 3:
        return {"reachable": False, "error": "SSH_PROBE_INCOMPLETE_OUTPUT"}
    try:
        mem_mb = int(lines[2])
    except ValueError:
        mem_mb = 0
    return {
        "reachable": True,
        "arch": lines[0],
        "cgroup_fs": lines[1],
        "mem_total_mb": mem_mb,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check SSH config readiness and remote preflight.")
    parser.add_argument("--ssh-host", default="aipof-oracle-01")
    parser.add_argument("--allowed-https-domains", default="")
    parser.add_argument("--ssh-config", default=str(Path.home() / ".ssh" / "config"))
    parser.add_argument("--probe-ssh", action="store_true")
    args = parser.parse_args(argv)

    allowed_domains = parse_allowed_https_domains(args.allowed_https_domains)
    preflight = build_remote_production_preflight(args.ssh_host, allowed_domains)

    ssh_config_path = Path(args.ssh_config)
    alias_in_config = False
    if ssh_config_path.is_file():
        alias_in_config = check_ssh_config_has_host(
            ssh_config_path.read_text(encoding="utf-8", errors="replace"),
            args.ssh_host,
        )

    probe_result: dict[str, object] | None = None
    if args.probe_ssh:
        if not alias_in_config:
            probe_result = {"reachable": False, "error": "SSH_ALIAS_MISSING_IN_CONFIG"}
        else:
            probe_result = _probe_remote_host(args.ssh_host)

    report = {
        "ssh_host_alias": args.ssh_host,
        "alias_in_ssh_config": alias_in_config,
        "ready_for_live_probe": alias_in_config,
        "ssh_probe": probe_result,
        "preflight": preflight,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if args.probe_ssh:
        return 0 if (probe_result and probe_result.get("reachable") is True) else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
