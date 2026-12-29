#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

fail() { printf '[nexora-lab-backup] ERROR: %s\n' "$*" >&2; exit 1; }
: "${PGDATABASE:?Set PGDATABASE to the synthetic lab database name}"
BACKUP_DIR="${BACKUP_DIR:-./.nexora-lab-backups}"

[[ "$PGDATABASE" =~ ^[A-Za-z0-9_.-]+$ ]] || fail "PGDATABASE contains unsupported filename characters"
command -v pg_dump >/dev/null 2>&1 || fail "pg_dump is required"
command -v pg_restore >/dev/null 2>&1 || fail "pg_restore is required"
command -v sha256sum >/dev/null 2>&1 || fail "sha256sum is required"
pg_dump --version | grep -Eq '^pg_dump \(PostgreSQL\) 16([.]|$)' || fail "pg_dump client major version 16 is required"

mkdir -p "$BACKUP_DIR"
chmod 700 "$BACKUP_DIR"
timestamp="$(date -u +%Y%m%dT%H%M%SZ)"
archive="$BACKUP_DIR/${PGDATABASE}_${timestamp}.dump"
manifest="$archive.manifest"

[[ ! -e "$archive" && ! -e "$manifest" ]] || fail "Refusing to overwrite an existing backup"

pg_dump --format=custom --compress=6 --no-owner --no-acl --file="$archive"
pg_restore --list "$archive" >/dev/null
(cd "$BACKUP_DIR" && sha256sum "$(basename "$archive")" > "$(basename "$archive").sha256")
{
  printf 'database=%s\n' "$PGDATABASE"
  printf 'created_at_utc=%s\n' "$timestamp"
  printf 'pg_dump_version=%s\n' "$(pg_dump --version)"
  printf 'archive_file=%s\n' "$(basename "$archive")"
} > "$manifest"
chmod 600 "$archive" "$archive.sha256" "$manifest"

printf '[nexora-lab-backup] PASS archive=%s\n' "$archive"
printf '[nexora-lab-backup] SHA256: '
cut -d ' ' -f 1 "$archive.sha256"
printf '[nexora-lab-backup] WARNING: local lab archive is not encrypted; synthetic data only. Do not use for customer or production data.\n'
