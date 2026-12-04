#!/usr/bin/env bash
set -euo pipefail

PACKAGE="${1:-postgresql-client-16}"
PG_BIN_DIR="/usr/lib/postgresql/16/bin"

if [[ -d "$PG_BIN_DIR" ]]; then
  export PATH="$PG_BIN_DIR:$PATH"
fi

check_clients() {
  local dump_bin restore_bin dump_ver restore_ver
  dump_bin="$(command -v pg_dump || true)"
  restore_bin="$(command -v pg_restore || true)"
  if [[ -z "$dump_bin" || -z "$restore_bin" ]]; then
    return 1
  fi
  dump_ver="$("$dump_bin" --version 2>/dev/null || true)"
  restore_ver="$("$restore_bin" --version 2>/dev/null || true)"
  if [[ "$dump_ver" == *"(PostgreSQL) 16."* && "$restore_ver" == *"(PostgreSQL) 16."* ]]; then
    echo "Reusing preinstalled PostgreSQL 16 clients:"
    echo "  pg_dump:    $dump_bin -> $dump_ver"
    echo "  pg_restore: $restore_bin -> $restore_ver"
    return 0
  fi
  echo "Incompatible PostgreSQL client versions: pg_dump='$dump_ver', pg_restore='$restore_ver'" >&2
  return 1
}

if check_clients; then
  if [[ -d "$PG_BIN_DIR" && -n "${GITHUB_PATH:-}" ]]; then
    echo "$PG_BIN_DIR" >> "$GITHUB_PATH"
  fi
  exit 0
fi

echo "PostgreSQL 16 client binaries not ready; installing $PACKAGE with bounded timeouts..."
apt_opts=(
  -o "Acquire::Retries=2"
  -o "Acquire::http::Timeout=15"
  -o "Acquire::https::Timeout=15"
  -o "DPkg::Lock::Timeout=60"
)

installed=0
for attempt in 1 2; do
  echo "Attempt $attempt/2: apt-get update && apt-get install $PACKAGE"
  if timeout 45s sudo DEBIAN_FRONTEND=noninteractive apt-get "${apt_opts[@]}" update \
    && timeout 60s sudo DEBIAN_FRONTEND=noninteractive apt-get "${apt_opts[@]}" install --yes --no-install-recommends "$PACKAGE"; then
    installed=1
    break
  fi
  echo "Attempt $attempt/2 failed." >&2
  if [[ "$attempt" -lt 2 ]]; then
    sleep 3
  fi
done

if [[ -d "$PG_BIN_DIR" ]]; then
  export PATH="$PG_BIN_DIR:$PATH"
  if [[ -n "${GITHUB_PATH:-}" ]]; then
    echo "$PG_BIN_DIR" >> "$GITHUB_PATH"
  fi
fi

if [[ "$installed" -ne 1 ]] || ! check_clients; then
  echo "::error::Failed to verify PostgreSQL 16 backup/restore clients ($PACKAGE)." >&2
  which -a pg_dump pg_restore || true
  ls -la /usr/lib/postgresql/ || true
  apt-cache policy "$PACKAGE" || true
  exit 1
fi
