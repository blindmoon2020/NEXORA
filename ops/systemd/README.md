# NEXORA worker process deployment template

This runbook prepares a Linux systemd deployment. It does not mean a worker host or Staging environment has been provisioned.

## What is included

- `nexora-worker` console entry point, installed from the NEXORA Python package.
- Explicit tenant UUID and handler-factory configuration; there is no tenant discovery and no default/no-op handler.
- Database connection secret loaded from a systemd credential file rather than a committed environment variable.
- SIGTERM/SIGINT graceful-stop handling.
- Structured lifecycle logs for degraded state, retry scheduling, recovery, batch results and fatal failures.
- A hardened systemd unit with a bounded restart policy, restricted filesystem, no-new-privileges and a dedicated OS account.

## Prerequisites before activation

1. A Linux host with Python 3.12+, systemd and network access to the approved PostgreSQL endpoint.
2. NEXORA migrations applied and the separate `nexora_runtime` worker DB role provisioned using the reviewed role script.
3. A dedicated LOGIN identity granted membership only in `nexora_runtime`; do not reuse the operations login.
4. An application-owned `nexora.*` handler module exposing `build_handlers()`. Each handler must perform only DB-local work on the supplied connection and must be idempotent through the transactional inbox. The example `nexora.handlers.paper:build_handlers` is a placeholder until that module is implemented and reviewed; without it the worker exits fail-closed.
5. A legally approved tenant UUID. The example UUID in `worker.env.example` is a placeholder, not a real tenant.

## Installation outline

1. Create a dedicated OS account `nexora-worker` with no interactive login.
2. Create the virtual environment at `/opt/nexora/venv` and install the reviewed NEXORA package with its PostgreSQL extra.
3. Install `worker.env.example` as `/etc/nexora/worker.env`, replace every placeholder, and set ownership to root with mode 0600.
4. Create `/etc/nexora/worker-dsn` containing the PostgreSQL DSN for the worker-only LOGIN identity, with `sslmode=verify-full` and an explicit trusted `sslrootcert`. Set root ownership and mode 0600. Never commit or paste this file.
5. Create `/etc/nexora/tenant-context-key` containing the hexadecimal HMAC key (at least 64 hex characters / 32 bytes). Set root ownership and mode 0600. Do not put the key in `worker.env`, source control or logs.
6. **Deployment blocker:** the current `tenant_context_keys` schema is not tenant-bound (TENANT-KEY-001). Do not activate a multi-tenant worker or reuse one key across tenants. The required tenant-bound key migration and per-tenant reprovisioning have not been implemented. The provisioning script now requires `sslmode=verify-full`, but it does not yet enforce a tenant binding. Inject `NEXORA_TENANT_CONTEXT_PROVISIONING_DSN`, `NEXORA_TENANT_CONTEXT_KEY_ID` and `NEXORA_TENANT_CONTEXT_HMAC_KEY_HEX` through a secret manager. The script does not print the secret and refuses to overwrite an existing key ID.
7. Install `nexora-outbox-worker.service` under `/etc/systemd/system/`.
8. Run `systemctl daemon-reload`, then enable/start only after tenant-bound key migration, per-tenant key provisioning, production approval verifier, handler module, worker LOGIN membership and TLS settings have been independently reviewed. Until then, keep the service disabled.
9. Review JSON lifecycle events with `journalctl -u nexora-outbox-worker`. Verify graceful stop and process restart in a non-customer environment before Staging acceptance.

## Operational behavior

- Transient PostgreSQL/claim failures use capped in-process exponential backoff and a bounded failure budget.
- After the budget is exhausted the process exits non-zero; systemd applies its restart policy and start-rate limit.
- SIGTERM stops new polling and allows the current synchronous batch to finish. If the process is forcibly killed or exceeds the 30-second systemd stop timeout, the committed lease is recovered by another worker after expiry.
- Handler failures are retried with persisted exponential backoff. Terminal failures enter the tenant-scoped immutable quarantine.
- Quarantine release is a separate operations action and requires the `outbox:quarantine:release` scope and a SHA-256 reference to reviewed release evidence.
- This worker is paper-only. No live broker, external side-effect handler or live trading path is configured.

## Not provided by this template

No Linux host, systemd service, PostgreSQL endpoint, TLS certificate, WAF, KMS/HSM, remote immutable storage, cross-region backup, metrics backend, alert routing, independent Security/Risk/Database sign-off or production RPO/RTO has been provisioned. The repository includes configuration and tests only. Windows 10 does not run this systemd unit; it requires a Linux host or Linux VM.
