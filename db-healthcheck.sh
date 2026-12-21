#!/bin/sh
# POSTGRES_PASSWORD is applied only when PostgreSQL initializes an empty data volume.
# Check over the container network (not loopback), matching backend connection behavior.
set -eu

DB_IP=$(hostname -i | awk '{print $1}')
if PGPASSWORD="$POSTGRES_PASSWORD" psql \
  -h "$DB_IP" -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc 'SELECT 1' >/dev/null 2>&1; then
  exit 0
fi

# The configured POSTGRES_USER is the initialization superuser. Use the local socket,
# which is trusted by the official image, to reconcile the persistent role password.
gosu postgres psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" \
  --no-psqlrc --set=ON_ERROR_STOP=1 \
  --set=role="$POSTGRES_USER" \
  --set=password="$POSTGRES_PASSWORD" <<'SQL'
ALTER ROLE :"role" WITH PASSWORD :'password';
SQL

# Healthy only after a fresh TCP login succeeds on the container network address.
PGPASSWORD="$POSTGRES_PASSWORD" psql \
  -h "$DB_IP" -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc 'SELECT 1' >/dev/null
