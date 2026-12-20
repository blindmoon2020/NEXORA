#!/usr/bin/env bash
set -Eeuo pipefail

fail() { printf '[nexora-free-lab-verify] ERROR: %s\n' "$*" >&2; exit 1; }
[[ "$EUID" -eq 0 ]] || fail "Run as root: sudo bash verify_postgres16_lab.sh"
# shellcheck disable=SC1091 # Runtime-provided Ubuntu release metadata
. /etc/os-release
[[ "${ID:-}" == "ubuntu" && "${VERSION_ID:-}" == "24.04" ]] || fail "Expected Ubuntu 24.04"
command -v psql >/dev/null 2>&1 || fail "psql not installed"
command -v pg_isready >/dev/null 2>&1 || fail "pg_isready not installed"

if [[ -d /run/systemd/system ]]; then
  systemctl is-active --quiet postgresql || fail "PostgreSQL service inactive"
else
  pg_ctlcluster 16 main status >/dev/null 2>&1 || fail "PostgreSQL cluster inactive"
fi
version_num="$(sudo -u postgres psql -Atqc 'SHOW server_version_num')"
[[ "$version_num" =~ ^160[0-9]+$ ]] || fail "Expected PostgreSQL 16; found server_version_num=$version_num"
listen="$(sudo -u postgres psql -Atqc 'SHOW listen_addresses')"
[[ "$listen" == "127.0.0.1,::1" ]] || fail "PostgreSQL is not configured for loopback-only binding: $listen"
pg_isready -h 127.0.0.1 -p 5432 >/dev/null || fail "PostgreSQL TCP readiness failed"
pg_isready -h ::1 -p 5432 >/dev/null || fail "PostgreSQL IPv6 loopback readiness failed"

if command -v ss >/dev/null 2>&1; then
  sockets="$(ss -lntp '( sport = :5432 )' || true)"
  printf '%s\n' "$sockets"
  if printf '%s\n' "$sockets" | grep -Eq '0\.0\.0\.0:5432|\*:5432|\[::\]:5432'; then
    fail "PostgreSQL appears to listen on a non-loopback interface"
  fi
fi

printf '[nexora-free-lab-verify] PASS: Ubuntu 24.04; PostgreSQL 16; service active; TCP ready; loopback-only binding.\n'
printf '[nexora-free-lab-verify] NOTE: This does not validate cloud firewall rules, backups, TLS certificates, monitoring or disaster recovery.\n'
