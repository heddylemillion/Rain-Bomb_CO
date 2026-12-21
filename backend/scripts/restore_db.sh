#!/usr/bin/env bash
# Restore PostgreSQL from a custom-format backup created by backup_db.sh.
#
# Usage:
#   ./backend/scripts/restore_db.sh <backup.dump> --confirm [--mode auto|docker|local]
#
# Requires --confirm because existing objects in the target database are dropped/replaced.
set -euo pipefail
umask 077

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
DUMP_FILE=""
CONFIRMED=0
MODE="auto"
RESTORE_FILE=""
TMP_RESTORE_FILE=""

cleanup() {
  if [[ -n "${TMP_RESTORE_FILE}" ]]; then
    rm -f "${TMP_RESTORE_FILE}"
  fi
}
trap cleanup EXIT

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
case "${DUMP_FILE}" in
  *.dump.age) ENCRYPTED=1 ;;
  *.dump) ENCRYPTED=0 ;;
  *)
    echo "ERROR: backup must be a .dump.age file (or a legacy .dump)" >&2
    exit 2
    ;;
esac

if [[ "${CONFIRMED}" -ne 1 ]]; then
  echo "ERROR: restoring drops and replaces data in POSTGRES_DB. Re-run with --confirm." >&2
  exit 2
fi

CHECKSUM_FILE="${DUMP_FILE}.sha256"
if [[ ! -f "${CHECKSUM_FILE}" ]]; then
  echo "ERROR: backup checksum file not found: ${CHECKSUM_FILE}" >&2
  exit 2
fi
if command -v sha256sum >/dev/null 2>&1; then
  (cd "$(dirname "${DUMP_FILE}")" && sha256sum -c "$(basename "${CHECKSUM_FILE}")")
else
  (cd "$(dirname "${DUMP_FILE}")" && shasum -a 256 -c "$(basename "${CHECKSUM_FILE}")")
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
if [[ "${use_mode}" != "docker" && "${use_mode}" != "local" ]]; then
  echo "ERROR: --mode must be auto, docker or local (got ${use_mode})" >&2
  exit 2
fi

MANIFEST_FILE="${DUMP_FILE}.manifest.json"
if [[ -f "${MANIFEST_FILE}" ]]; then
  python3 - "${MANIFEST_FILE}" "${DUMP_FILE}" "${ENCRYPTED}" <<'PY'
import hashlib
import json
import sys
from pathlib import Path

manifest_path, dump_path = map(Path, sys.argv[1:3])
encrypted = sys.argv[3] == "1"
manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
digest = hashlib.sha256()
with dump_path.open("rb") as dump:
    for chunk in iter(lambda: dump.read(1024 * 1024), b""):
        digest.update(chunk)
if (
    manifest.get("schema_version") != 1
    or manifest.get("format") != "postgresql-custom"
    or manifest.get("dump_file") != dump_path.name
    or manifest.get("encrypted") is not encrypted
    or manifest.get("size_bytes") != dump_path.stat().st_size
    or manifest.get("sha256") != digest.hexdigest()
):
    raise SystemExit("ERROR: backup manifest does not match the dump file")
PY
else
  if [[ "${ENCRYPTED}" -eq 1 ]]; then
    echo "ERROR: encrypted backups require a verified manifest" >&2
    exit 2
  fi
  echo "WARNING: legacy backup has no manifest; checksum and archive checks still apply" >&2
fi

if [[ "${ENCRYPTED}" -eq 1 ]]; then
  : "${BACKUP_AGE_IDENTITY:?BACKUP_AGE_IDENTITY is required to decrypt this backup}"
  [[ -f "${BACKUP_AGE_IDENTITY}" ]] || {
    echo "ERROR: age identity file not found" >&2
    exit 2
  }
  command -v age >/dev/null 2>&1 || {
    echo "ERROR: age CLI is required to decrypt backups" >&2
    exit 1
  }
  TMP_RESTORE_FILE="$(mktemp "${TMPDIR:-/tmp}/rainburst-restore.XXXXXX")"
  age --decrypt --identity "${BACKUP_AGE_IDENTITY}" \
    --output "${TMP_RESTORE_FILE}" "${DUMP_FILE}"
  RESTORE_FILE="${TMP_RESTORE_FILE}"
else
  RESTORE_FILE="${DUMP_FILE}"
fi

if [[ "${use_mode}" == "docker" ]]; then
  docker compose -f "${REPO_ROOT}/docker-compose.yml" exec -T db \
    pg_restore --list < "${RESTORE_FILE}" > /dev/null
else
  pg_restore --list "${RESTORE_FILE}" > /dev/null
fi

if [[ "${use_mode}" == "docker" ]]; then
  docker compose -f "${REPO_ROOT}/docker-compose.yml" exec -T db \
    pg_restore -U "${POSTGRES_USER}" -d "${POSTGRES_DB}" \
    --clean --if-exists --no-owner --no-privileges \
    < "${RESTORE_FILE}"
elif [[ "${use_mode}" == "local" ]]; then
  : "${POSTGRES_PASSWORD:?POSTGRES_PASSWORD is required in local mode}"
  PGPASSWORD="${POSTGRES_PASSWORD}" pg_restore \
    -h "${POSTGRES_HOST:-localhost}" \
    -p "${POSTGRES_PORT:-5432}" \
    -U "${POSTGRES_USER}" \
    -d "${POSTGRES_DB}" \
    --clean --if-exists --no-owner --no-privileges \
    "${RESTORE_FILE}"
fi

echo "Restore complete (${use_mode}) into database '${POSTGRES_DB}' from ${DUMP_FILE}"
