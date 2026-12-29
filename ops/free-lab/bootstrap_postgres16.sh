#!/usr/bin/env bash
set -Eeuo pipefail

log() { printf '[nexora-free-lab] %s\n' "$*"; }
fail() { printf '[nexora-free-lab] ERROR: %s\n' "$*" >&2; exit 1; }

[[ "$EUID" -eq 0 ]] || fail "Run as root: sudo bash bootstrap_postgres16.sh"
[[ -r /etc/os-release ]] || fail "Cannot identify operating system"
# shellcheck disable=SC1091 # Runtime-provided Ubuntu release metadata
. /etc/os-release
[[ "${ID:-}" == "ubuntu" && "${VERSION_ID:-}" == "24.04" ]] || fail "Only Ubuntu 24.04 LTS is supported by this bootstrap script"
[[ "$(dpkg --print-architecture)" == "amd64" || "$(dpkg --print-architecture)" == "arm64" ]] || fail "Unsupported CPU architecture"

log "Updating Ubuntu package metadata"
export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y --no-install-recommends postgresql-16 postgresql-client-16 ufw ca-certificates

command -v pg_lsclusters >/dev/null 2>&1 || fail "PostgreSQL cluster tools missing"
pg_lsclusters
# Package installation may leave the cluster stopped (for example, on CI runners
# with service-start policy disabled). Start it explicitly before applying SQL settings.
if ! pg_ctlcluster 16 main status >/dev/null 2>&1; then
  pg_ctlcluster 16 main start
fi

log "Applying loopback-only PostgreSQL network policy"
sudo -u postgres psql -v ON_ERROR_STOP=1 <<'SQL'
ALTER SYSTEM SET listen_addresses = '127.0.0.1,::1';
ALTER SYSTEM SET password_encryption = 'scram-sha-256';
SQL

PG_HBA="$(find /etc/postgresql -path '*/main/pg_hba.conf' -print -quit)"
[[ -n "$PG_HBA" ]] || fail "Could not locate PostgreSQL main pg_hba.conf"
if ! grep -Eq '^[[:space:]]*host[[:space:]]+all[[:space:]]+all[[:space:]]+127\.0\.0\.1/32[[:space:]]+scram-sha-256([[:space:]]|$)' "$PG_HBA"; then
  printf '\nhost all all 127.0.0.1/32 scram-sha-256' >> "$PG_HBA"
fi
if ! grep -Eq '^[[:space:]]*host[[:space:]]+all[[:space:]]+all[[:space:]]+::1/128[[:space:]]+scram-sha-256([[:space:]]|$)' "$PG_HBA"; then
  printf '\nhost all all ::1/128 scram-sha-256' >> "$PG_HBA"
fi

if [[ -d /run/systemd/system ]]; then
  systemctl enable postgresql
fi
pg_ctlcluster 16 main restart

log "Configuring host firewall: deny inbound by default, allow SSH"
ufw default deny incoming
ufw default allow outgoing
ufw allow OpenSSH
ufw --force enable

log "Verifying PostgreSQL 16 and loopback binding"
PG_VERSION="$(sudo -u postgres psql -Atqc 'SHOW server_version_num')"
[[ "$PG_VERSION" =~ ^160[0-9]+$ ]] || fail "Expected PostgreSQL 16; server_version_num=$PG_VERSION"
LISTEN="$(sudo -u postgres psql -Atqc 'SHOW listen_addresses')"
[[ "$LISTEN" == "127.0.0.1,::1" ]] || fail "Unexpected listen_addresses=$LISTEN"
pg_isready -h 127.0.0.1 -p 5432
pg_ctlcluster 16 main status >/dev/null 2>&1 || fail "PostgreSQL 16 main cluster is not active"

log "Bootstrap complete. No application role/password was created. PostgreSQL is not exposed publicly."
log "Run ops/free-lab/verify_postgres16_lab.sh for the independent post-install check."
