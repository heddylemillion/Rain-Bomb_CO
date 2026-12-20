#!/usr/bin/env bash
# Restore PostgreSQL from a custom-format backup created by backup_db.sh.
#
# Usage:
#   ./backend/scripts/restore_db.sh <backup.dump> --confirm [--mode auto|docker|local]
#
# Requires --confirm because existing objects in the target database are dropped/replaced.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
DUMP_FILE=""
CONFIRMED=0
MODE="auto"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --confirm)
      CONFIRMED=1
      shift
      ;;
    --mode)
      MODE="$2"
      shift 2
      ;;
    -h|--help)
      sed -n '2,7p' "$0" | sed 's/^# \{0,1\}//'
      exit 0
      ;;
    -*)
      echo "Unknown option: $1" >&2
      exit 2
      ;;
    *)
      if [[ -n "${DUMP_FILE}" ]]; then
        echo "ERROR: only one backup file may be specified" >&2
        exit 2
      fi
      DUMP_FILE="$1"
      shift
      ;;
  esac
done

if [[ -z "${DUMP_FILE}" || ! -f "${DUMP_FILE}" ]]; then
  echo "ERROR: backup file not found: ${DUMP_FILE:-<missing>}" >&2
  exit 2
fi

if [[ "${CONFIRMED}" -ne 1 ]]; then
  echo "ERROR: restoring drops and replaces data in POSTGRES_DB. Re-run with --confirm." >&2
  exit 2
fi

CHECKSUM_FILE="${DUMP_FILE}.sha256"
if [[ -f "${CHECKSUM_FILE}" ]]; then
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum -c "${CHECKSUM_FILE}"
  else
    shasum -a 256 -c "${CHECKSUM_FILE}"
  fi
fi

if [[ -f "${REPO_ROOT}/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "${REPO_ROOT}/.env"
  set +a
fi

: "${POSTGRES_USER:?POSTGRES_USER is required}"
: "${POSTGRES_DB:?POSTGRES_DB is required}"

use_mode="${MODE}"
if [[ "${use_mode}" == "auto" ]]; then
  if docker compose -f "${REPO_ROOT}/docker-compose.yml" ps --status running --services 2>/dev/null | grep -qx "db"; then
    use_mode="docker"
  else
    use_mode="local"
  fi
fi

if [[ "${use_mode}" == "docker" ]]; then
  docker compose -f "${REPO_ROOT}/docker-compose.yml" exec -T db \
    pg_restore -U "${POSTGRES_USER}" -d "${POSTGRES_DB}" \
    --clean --if-exists --no-owner --no-privileges \
    < "${DUMP_FILE}"
elif [[ "${use_mode}" == "local" ]]; then
  : "${POSTGRES_PASSWORD:?POSTGRES_PASSWORD is required in local mode}"
  PGPASSWORD="${POSTGRES_PASSWORD}" pg_restore \
    -h "${POSTGRES_HOST:-localhost}" \
    -p "${POSTGRES_PORT:-5432}" \
    -U "${POSTGRES_USER}" \
    -d "${POSTGRES_DB}" \
    --clean --if-exists --no-owner --no-privileges \
    "${DUMP_FILE}"
else
  echo "ERROR: --mode must be auto, docker or local (got ${use_mode})" >&2
  exit 2
fi

echo "Restore complete (${use_mode}) into database '${POSTGRES_DB}' from ${DUMP_FILE}"
