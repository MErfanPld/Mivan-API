#!/bin/sh
set -eu
# DB access via PGPASSWORD or a protected pgpass file. Credentials never in arguments.
umask 077
: "${POSTGRES_HOST:?Set POSTGRES_HOST}"
: "${POSTGRES_DB:?Set POSTGRES_DB}"
: "${POSTGRES_USER:?Set POSTGRES_USER}"
: "${BACKUP_DIR:?Set BACKUP_DIR}"
mkdir -p "$BACKUP_DIR"
stamp="$(date -u +%Y%m%dT%H%M%SZ)"
file="$BACKUP_DIR/mivan-$stamp.dump"
pg_dump -h "$POSTGRES_HOST" -p "${POSTGRES_PORT:-5432}" -U "$POSTGRES_USER" --format=custom --no-owner --file="$file.tmp" "$POSTGRES_DB"
pg_restore --list "$file.tmp" >/dev/null
mv "$file.tmp" "$file"
printf 'Verified backup: %s\n' "$file"
