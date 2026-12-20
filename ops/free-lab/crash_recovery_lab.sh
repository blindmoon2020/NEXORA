#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

fail() { printf '[nexora-crash-recovery] ERROR: %s\n' "$*" >&2; exit 1; }
command -v initdb >/dev/null 2>&1 || fail "initdb is required (install PostgreSQL 16 server)"
command -v pg_ctl >/dev/null 2>&1 || fail "pg_ctl is required"
command -v psql >/dev/null 2>&1 || fail "psql is required"
initdb --version | grep -Eq '^initdb \(PostgreSQL\) 16([.]|$)' || fail "PostgreSQL 16 initdb is required"

ROOT="${NEXORA_CRASH_LAB_DIR:-${TMPDIR:-/tmp}/nexora-crash-lab-$$}"
PGDATA="$ROOT/data"
SOCKET_DIR="$ROOT/socket"
LOG="$ROOT/postgres.log"
PORT="${NEXORA_CRASH_LAB_PORT:-55439}"
mkdir -p "$PGDATA" "$SOCKET_DIR"
chmod 700 "$ROOT" "$PGDATA" "$SOCKET_DIR"
cleanup() {
  if [[ -d "$PGDATA" ]] && pg_ctl -D "$PGDATA" status >/dev/null 2>&1; then
    pg_ctl -D "$PGDATA" -m fast -w stop >/dev/null 2>&1 || true
  fi
}
trap cleanup EXIT

initdb -D "$PGDATA" --auth-local=trust --auth-host=scram-sha-256 >/dev/null
pg_ctl -D "$PGDATA" -l "$LOG" -o "-h 127.0.0.1 -p $PORT -k $SOCKET_DIR -c fsync=on -c full_page_writes=on -c synchronous_commit=on" -w start
PGUSER="$(id -un)"
export PGHOST="$SOCKET_DIR" PGPORT="$PORT" PGUSER PGDATABASE=postgres
psql --no-psqlrc --set=ON_ERROR_STOP=1 <<'SQL'
CREATE TABLE crash_recovery_fixture (
  id integer PRIMARY KEY,
  payload text NOT NULL
);
INSERT INTO crash_recovery_fixture VALUES (1, 'committed-before-immediate-stop');
SQL

# pg_ctl immediate is PostgreSQL's documented crash-stop mode: it aborts server
# processes without a clean shutdown checkpoint, requiring crash recovery at restart.
pg_ctl -D "$PGDATA" -m immediate -w stop
pg_ctl -D "$PGDATA" -l "$LOG" -o "-h 127.0.0.1 -p $PORT -k $SOCKET_DIR -c fsync=on -c full_page_writes=on -c synchronous_commit=on" -w start
value="$(psql --no-psqlrc --tuples-only --no-align --set=ON_ERROR_STOP=1 --command='SELECT payload FROM crash_recovery_fixture WHERE id = 1')"
[[ "$value" == "committed-before-immediate-stop" ]] || fail "Committed row missing after crash recovery"
psql --no-psqlrc --set=ON_ERROR_STOP=1 --command='INSERT INTO crash_recovery_fixture VALUES (2, '''post-recovery-write''')'
count="$(psql --no-psqlrc --tuples-only --no-align --set=ON_ERROR_STOP=1 --command='SELECT count(*) FROM crash_recovery_fixture')"
[[ "$count" == "2" ]] || fail "Post-recovery write/read verification failed"
printf '[nexora-crash-recovery] PASS: PostgreSQL 16 immediate-stop crash recovery preserved committed data and accepted a new write.\n'
printf '[nexora-crash-recovery] NOTE: This is a local synthetic crash-recovery drill, not a power-loss, storage-failure or production RPO/RTO certification.\n'
