#!/usr/bin/env bash
# Backup PostgreSQL (PostGIS + pgvector) into a verified custom-format dump with manifest.
#
# Usage:
#   ./backend/scripts/backup_db.sh [--out-dir backups] [--keep-days 14] [--mode auto|docker|local]
#
# Reads POSTGRES_USER / POSTGRES_DB (and POSTGRES_PASSWORD / POSTGRES_HOST / POSTGRES_PORT for
# local mode) from the environment or the root .env file. Never prints secrets.
set -euo pipefail
umask 077

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
OUT_DIR="${REPO_ROOT}/backups"
KEEP_DAYS=14
MODE="auto"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --out-dir)
      OUT_DIR="$2"
      shift 2
      ;;
    --keep-days)
      KEEP_DAYS="$2"
      shift 2
      ;;
    --mode)
      MODE="$2"
      shift 2
      ;;
    -h|--help)
      sed -n '2,8p' "$0" | sed 's/^# \{0,1\}//'
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      exit 2
      ;;
  esac
done

if [[ ! "${KEEP_DAYS}" =~ ^[0-9]+$ ]]; then
  echo "ERROR: --keep-days must be a non-negative integer" >&2
  exit 2
fi

if [[ -f "${REPO_ROOT}/.env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source "${REPO_ROOT}/.env"
  set +a
fi

: "${POSTGRES_USER:?POSTGRES_USER is required}"
: "${POSTGRES_DB:?POSTGRES_DB is required}"
: "${BACKUP_AGE_RECIPIENT:?BACKUP_AGE_RECIPIENT is required}"
command -v age >/dev/null 2>&1 || {
  echo "ERROR: age CLI is required to encrypt backups" >&2
  exit 1
}

mkdir -p "${OUT_DIR}"
TIMESTAMP="$(date -u +%Y%m%dT%H%M%SZ)"
DUMP_BASE="${OUT_DIR}/${POSTGRES_DB}_${TIMESTAMP}.dump"
DUMP_FILE="${DUMP_BASE}.age"
TMP_DUMP_FILE="${DUMP_BASE}.tmp"
TMP_FILE="${DUMP_FILE}.tmp"
CHECKSUM_FILE="${DUMP_FILE}.sha256"
MANIFEST_FILE="${DUMP_FILE}.manifest.json"
TMP_CHECKSUM_FILE="${CHECKSUM_FILE}.tmp"
TMP_MANIFEST_FILE="${MANIFEST_FILE}.tmp"

cleanup() {
  rm -f "${TMP_DUMP_FILE}" "${TMP_FILE}" "${TMP_CHECKSUM_FILE}" "${TMP_MANIFEST_FILE}"
}
trap cleanup EXIT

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
    pg_dump -U "${POSTGRES_USER}" -d "${POSTGRES_DB}" -Fc --no-owner --no-privileges \
    > "${TMP_DUMP_FILE}"
  docker compose -f "${REPO_ROOT}/docker-compose.yml" exec -T db \
    pg_restore --list < "${TMP_DUMP_FILE}" > /dev/null
elif [[ "${use_mode}" == "local" ]]; then
  : "${POSTGRES_PASSWORD:?POSTGRES_PASSWORD is required in local mode}"
  PGPASSWORD="${POSTGRES_PASSWORD}" pg_dump \
    -h "${POSTGRES_HOST:-localhost}" \
    -p "${POSTGRES_PORT:-5432}" \
    -U "${POSTGRES_USER}" \
    -d "${POSTGRES_DB}" \
    -Fc --no-owner --no-privileges \
    -f "${TMP_DUMP_FILE}"
  pg_restore --list "${TMP_DUMP_FILE}" > /dev/null
else
  echo "ERROR: --mode must be auto, docker or local (got ${use_mode})" >&2
  exit 2
fi

if [[ ! -s "${TMP_DUMP_FILE}" ]]; then
  echo "ERROR: backup file is empty" >&2
  exit 1
fi

age --encrypt --recipient "${BACKUP_AGE_RECIPIENT}" --output "${TMP_FILE}" "${TMP_DUMP_FILE}"
rm -f "${TMP_DUMP_FILE}"
if [[ ! -s "${TMP_FILE}" ]]; then
  echo "ERROR: encrypted backup file is empty" >&2
  exit 1
fi
mv "${TMP_FILE}" "${DUMP_FILE}"
if command -v sha256sum >/dev/null 2>&1; then
  HASH="$(sha256sum "${DUMP_FILE}" | awk '{print $1}')"
else
  HASH="$(shasum -a 256 "${DUMP_FILE}" | awk '{print $1}')"
fi
printf '%s  %s\n' "${HASH}" "$(basename "${DUMP_FILE}")" > "${TMP_CHECKSUM_FILE}"
SIZE_BYTES="$(wc -c < "${DUMP_FILE}" | tr -d ' ')"
python3 - "${TMP_MANIFEST_FILE}" "${POSTGRES_DB}" "$(basename "${DUMP_FILE}")" \
  "${TIMESTAMP}" "${SIZE_BYTES}" "${HASH}" <<'PY'
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

manifest_path, database, dump_name, timestamp, size, digest = sys.argv[1:]
created_at = datetime.strptime(timestamp, "%Y%m%dT%H%M%SZ").replace(
    tzinfo=timezone.utc
).isoformat().replace("+00:00", "Z")
manifest = {
    "format": "postgresql-custom",
    "schema_version": 1,
    "database": database,
    "created_at": created_at,
    "dump_file": dump_name,
    "size_bytes": int(size),
    "sha256": digest,
    "encrypted": True,
    "storage": "local",
}
Path(manifest_path).write_text(
    json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
)
PY
mv "${TMP_CHECKSUM_FILE}" "${CHECKSUM_FILE}"
mv "${TMP_MANIFEST_FILE}" "${MANIFEST_FILE}"

if [[ "${KEEP_DAYS}" -gt 0 ]]; then
  find "${OUT_DIR}" -maxdepth 1 -type f \( \
    -name "${POSTGRES_DB}_*.dump.age" -o \
    -name "${POSTGRES_DB}_*.dump.age.sha256" -o \
    -name "${POSTGRES_DB}_*.dump.age.manifest.json" \
  \) \
    -mtime "+${KEEP_DAYS}" -delete
fi

echo "Encrypted backup verified (${use_mode}): ${DUMP_FILE} (${SIZE_BYTES} bytes)"
echo "Checksum: ${CHECKSUM_FILE}"
echo "Manifest: ${MANIFEST_FILE}"
