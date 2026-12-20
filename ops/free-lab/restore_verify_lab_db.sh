#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

fail() { printf '[nexora-lab-restore] ERROR: %s\n' "$*" >&2; exit 1; }
[[ "$#" -eq 1 ]] || fail "Usage: restore_verify_lab_db.sh /path/to/database.dump"
archive="$1"
[[ -f "$archive" ]] || fail "Backup archive not found"
[[ -f "$archive.sha256" && -f "$archive.manifest" ]] || fail "Checksum or manifest missing"
: "${NEXORA_RESTORE_DATABASE:?Set NEXORA_RESTORE_DATABASE to a new disposable target database}"
[[ "$NEXORA_RESTORE_DATABASE" =~ ^[A-Za-z0-9_.-]+$ ]] || fail "Target database name contains unsupported characters"
command -v pg_restore >/dev/null 2>&1 || fail "pg_restore is required"
command -v createdb >/dev/null 2>&1 || fail "createdb is required"
command -v dropdb >/dev/null 2>&1 || fail "dropdb is required"
command -v psql >/dev/null 2>&1 || fail "psql is required"
pg_restore --version | grep -Eq '^pg_restore \(PostgreSQL\) 16([.]|$)' || fail "pg_restore client major version 16 is required"

(
  cd "$(dirname "$archive")"
  sha256sum --check "$(basename "$archive").sha256"
)
pg_restore --list "$archive" >/dev/null
if dropdb --if-exists --echo "$NEXORA_RESTORE_DATABASE" 2>/dev/null; then
  : # Existing disposable target removed explicitly before restore.
fi
createdb "$NEXORA_RESTORE_DATABASE"
pg_restore --exit-on-error --no-owner --no-acl --dbname="$NEXORA_RESTORE_DATABASE" "$archive"
restored_name="$(psql --dbname="$NEXORA_RESTORE_DATABASE" --no-psqlrc --tuples-only --no-align --command='SELECT current_database()')"
[[ "$restored_name" == "$NEXORA_RESTORE_DATABASE" ]] || fail "Restored database identity check failed"

printf '[nexora-lab-restore] PASS restored_database=%s\n' "$restored_name"
printf '[nexora-lab-restore] NOTE: This validates archive readability and database restore, not business-level reconciliation or a production RPO/RTO.\n'
