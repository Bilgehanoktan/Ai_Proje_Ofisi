#!/usr/bin/env bash
set -euo pipefail

DRY_RUN=0
WITH_OLLAMA=0
OLLAMA_MODEL=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --dry-run)
      DRY_RUN=1
      shift
      ;;
    --with-ollama)
      WITH_OLLAMA=1
      shift
      ;;
    --ollama-model)
      if [[ $# -lt 2 ]]; then
        echo "ERROR: --ollama-model requires a value" >&2
        exit 2
      fi
      OLLAMA_MODEL="$2"
      shift 2
      ;;
    -h|--help)
      echo "Usage: $0 [--dry-run] [--with-ollama] [--ollama-model MODEL]"
      exit 0
      ;;
    *)
      echo "ERROR: Unknown argument: $1" >&2
      exit 2
      ;;
  esac
done

ARCH=$(uname -m)
if [[ "$ARCH" != "x86_64" && "$ARCH" != "aarch64" ]]; then
  echo "ERROR: Unsupported architecture: $ARCH (expected x86_64 or aarch64)" >&2
  exit 1
fi

CGROUP_FS=$(stat -fc %T /sys/fs/cgroup 2>/dev/null || echo "unknown")
if [[ "$CGROUP_FS" != "cgroup2fs" ]]; then
  echo "ERROR: cgroup2fs required at /sys/fs/cgroup (got: $CGROUP_FS)" >&2
  exit 1
fi

MEM_TOTAL_MB=$(awk '/^MemTotal:/ {printf "%d", $2/1024}' /proc/meminfo)
if [[ -z "$OLLAMA_MODEL" ]]; then
  if (( MEM_TOTAL_MB >= 12000 )); then
    OLLAMA_MODEL="qwen2.5-coder:7b"
  else
    OLLAMA_MODEL="qwen2.5-coder:3b"
  fi
fi

WITH_OLLAMA_JSON=false
if (( WITH_OLLAMA == 1 )); then
  WITH_OLLAMA_JSON=true
fi

if (( DRY_RUN == 1 )); then
  cat <<JSON
{
  "mode": "DRY_RUN",
  "arch": "$ARCH",
  "cgroup_fs": "$CGROUP_FS",
  "mem_total_mb": $MEM_TOTAL_MB,
  "with_ollama": $WITH_OLLAMA_JSON,
  "selected_ollama_model": "$OLLAMA_MODEL",
  "loopback_only": true,
  "planned_steps": [
    "Install base packages and PostgreSQL 18 (PGDG apt repository)",
    "Create system user aipof-dbtest and 0700 directories under /opt/aipof and /var/lib/ai-proje-ofisi-local",
    "Compile /opt/aipof/lib/r65_spawn_linux.so from product/backend/native/linux/r65_spawn_linux.c",
    "Prepare delegated cgroup v2 leaf /sys/fs/cgroup/aipof_eval/worker owned by aipof-dbtest",
    "Keep PostgreSQL (55490), office HTTP (8765), and optional Ollama (11434) strictly on loopback/unix-socket"
  ]
}
JSON
  exit 0
fi

if (( EUID != 0 )); then
  echo "ERROR: Live bootstrap must run as root (use sudo)." >&2
  exit 1
fi

export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y --no-install-recommends \
  ca-certificates curl gnupg lsb-release gcc libc6-dev \
  python3 python3-venv python3-pip sqlite3 zstd

install -d -m 0755 /etc/apt/keyrings
if [[ ! -f /etc/apt/keyrings/postgresql.asc ]]; then
  curl -fsSL https://www.postgresql.org/media/keys/ACCC4CF8.asc -o /etc/apt/keyrings/postgresql.asc
fi
CODENAME=$(lsb_release -cs)
cat >/etc/apt/sources.list.d/pgdg.list <<EOF
deb [signed-by=/etc/apt/keyrings/postgresql.asc] https://apt.postgresql.org/pub/repos/apt ${CODENAME}-pgdg main
EOF
apt-get update
apt-get install -y --no-install-recommends postgresql-18

if ! id -u aipof-dbtest >/dev/null 2>&1; then
  useradd --system --home-dir /var/lib/ai-proje-ofisi-local --shell /usr/sbin/nologin aipof-dbtest
fi

install -d -m 0755 /opt/aipof/lib
install -d -o aipof-dbtest -g aipof-dbtest -m 0700 /var/lib/ai-proje-ofisi-local
install -d -o aipof-dbtest -g aipof-dbtest -m 0700 /var/lib/ai-proje-ofisi-local/data
install -d -o aipof-dbtest -g aipof-dbtest -m 0700 /var/lib/ai-proje-ofisi-local/socket
install -d -o aipof-dbtest -g aipof-dbtest -m 0700 /var/lib/ai-proje-ofisi-local/backups

NATIVE_SRC="/opt/aipof/product/backend/native/linux/r65_spawn_linux.c"
if [[ -f "$NATIVE_SRC" ]]; then
  gcc -Wall -Wextra -Werror -O2 -shared -fPIC \
    -o /opt/aipof/lib/r65_spawn_linux.so "$NATIVE_SRC"
fi

install -d -m 0755 /sys/fs/cgroup/aipof_eval/worker
chown -R aipof-dbtest:aipof-dbtest /sys/fs/cgroup/aipof_eval

if (( WITH_OLLAMA == 1 )); then
  if ! command -v ollama >/dev/null 2>&1; then
    curl -fsSL https://ollama.com/install.sh | sh
  fi
  install -d -m 0755 /etc/systemd/system/ollama.service.d
  cat >/etc/systemd/system/ollama.service.d/loopback.conf <<EOF
[Service]
Environment="OLLAMA_HOST=127.0.0.1:11434"
EOF
  systemctl daemon-reload
  systemctl enable --now ollama
  OLLAMA_HOST=127.0.0.1:11434 ollama pull "$OLLAMA_MODEL"
fi

echo "BOOTSTRAP_OK: arch=$ARCH mem_mb=$MEM_TOTAL_MB ollama=$WITH_OLLAMA model=$OLLAMA_MODEL"
