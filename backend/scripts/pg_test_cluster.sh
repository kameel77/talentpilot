#!/usr/bin/env bash
# Manage an ephemeral local PostgreSQL 15 + pgvector test cluster.
#
# Usage:
#   ./backend/scripts/pg_test_cluster.sh start
#   ./backend/scripts/pg_test_cluster.sh stop
#
# Environment overrides:
#   PG_BIN       Path to PostgreSQL binaries (default: /opt/homebrew/opt/postgresql@15/bin)
#   PG_PORT      TCP port to bind on 127.0.0.1 (default: 55432)
#   PG_DB        Database name to create (default: tp_test)
#   PG_USER      Superuser name for initdb (default: postgres)
#   PG_DATA_DIR  Temporary data directory (default: $TMPDIR/tp_test_pgdata_<PG_PORT>)

set -euo pipefail
export LC_ALL=C

PG_BIN="${PG_BIN:-/opt/homebrew/opt/postgresql@15/bin}"
PG_PORT="${PG_PORT:-55432}"
PG_DB="${PG_DB:-tp_test}"
PG_USER="${PG_USER:-postgres}"
TMP_BASE="${TMPDIR:-/tmp}"
TMP_BASE="${TMP_BASE%/}"
PG_DATA_DIR="${PG_DATA_DIR:-${TMP_BASE}/tp_test_pgdata_${PG_PORT}}"

TEST_URL="postgresql://${PG_USER}@127.0.0.1:${PG_PORT}/${PG_DB}"

require_pg_bin() {
  local tool
  for tool in initdb pg_ctl createdb pg_isready; do
    if [[ ! -x "${PG_BIN}/${tool}" ]]; then
      echo "ERROR: ${PG_BIN}/${tool} not found or not executable. Set PG_BIN to your PostgreSQL bin directory." >&2
      exit 1
    fi
  done
}

safe_remove_data_dir() {
  local base
  base="$(basename "$PG_DATA_DIR")"
  if [[ "$PG_DATA_DIR" == *".."* || "$base" != tp_test_pgdata_* ]]; then
    echo "ERROR: Refusing to remove non-standard PG_DATA_DIR: ${PG_DATA_DIR}" >&2
    exit 1
  fi
  rm -rf "$PG_DATA_DIR"
}

start_cluster() {
  require_pg_bin

  if [[ -d "$PG_DATA_DIR" ]] && "${PG_BIN}/pg_ctl" -D "$PG_DATA_DIR" status >/dev/null 2>&1; then
    echo "PostgreSQL test cluster already running (data dir: ${PG_DATA_DIR})."
    echo "export TEST_POSTGRES_URL=\"${TEST_URL}\""
    return 0
  fi

  if "${PG_BIN}/pg_isready" -h 127.0.0.1 -p "$PG_PORT" >/dev/null 2>&1; then
    echo "ERROR: Another PostgreSQL server is already listening on 127.0.0.1:${PG_PORT}." >&2
    exit 1
  fi

  if [[ -d "$PG_DATA_DIR" ]]; then
    safe_remove_data_dir
  fi

  mkdir -p "$PG_DATA_DIR"

  "${PG_BIN}/initdb" \
    -D "$PG_DATA_DIR" \
    -U "$PG_USER" \
    --locale=C \
    --encoding=UTF8 \
    --auth=trust >/dev/null

  "${PG_BIN}/pg_ctl" \
    -D "$PG_DATA_DIR" \
    -l "${PG_DATA_DIR}/postgres.log" \
    -o "-p ${PG_PORT} -c listen_addresses=127.0.0.1 -c max_connections=60 -k '${PG_DATA_DIR}'" \
    start >/dev/null

  local ready=0
  for _ in $(seq 1 30); do
    if "${PG_BIN}/pg_isready" -h 127.0.0.1 -p "$PG_PORT" -U "$PG_USER" >/dev/null 2>&1; then
      ready=1
      break
    fi
    sleep 0.2
  done

  if [[ "$ready" -ne 1 ]]; then
    "${PG_BIN}/pg_ctl" -D "$PG_DATA_DIR" stop -m fast >/dev/null 2>&1 || true
    echo "ERROR: PostgreSQL test cluster failed to become ready. Check ${PG_DATA_DIR}/postgres.log" >&2
    exit 1
  fi

  if ! "${PG_BIN}/createdb" -h 127.0.0.1 -p "$PG_PORT" -U "$PG_USER" "$PG_DB"; then
    "${PG_BIN}/pg_ctl" -D "$PG_DATA_DIR" stop -m fast >/dev/null 2>&1 || true
    echo "ERROR: createdb failed for ${PG_DB}." >&2
    exit 1
  fi

  echo "PostgreSQL test cluster started on 127.0.0.1:${PG_PORT} (data dir: ${PG_DATA_DIR})."
  echo "Run:"
  echo "  export TEST_POSTGRES_URL=\"${TEST_URL}\""
}

stop_cluster() {
  require_pg_bin

  if [[ -d "$PG_DATA_DIR" ]]; then
    if "${PG_BIN}/pg_ctl" -D "$PG_DATA_DIR" status >/dev/null 2>&1; then
      "${PG_BIN}/pg_ctl" -D "$PG_DATA_DIR" stop -m fast >/dev/null
    fi
    safe_remove_data_dir
    echo "PostgreSQL test cluster stopped and ${PG_DATA_DIR} removed."
  else
    echo "PostgreSQL test cluster is not running (no ${PG_DATA_DIR})."
  fi
}

case "${1:-}" in
  start)
    start_cluster
    ;;
  stop)
    stop_cluster
    ;;
  *)
    echo "Usage: $0 {start|stop}" >&2
    exit 2
    ;;
esac
