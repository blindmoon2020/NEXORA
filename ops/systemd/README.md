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
4. The implemented application-owned `nexora.handlers.paper:build_handlers` factory. It validates the four versioned Paper topics against their authoritative source rows under the signed tenant context. Handlers remain DB-local and idempotent through the transactional inbox.
5. A legally approved tenant UUID. The example UUID in `worker.env.example` is a placeholder, not a real tenant.

## Installation outline

1. Create a dedicated OS account `nexora-worker` with no interactive login.
2. Create the virtual environment at `/opt/nexora/venv` and install the reviewed NEXORA package with its PostgreSQL extra.
3. Install `worker.env.example` as `/etc/nexora/worker.env`, replace every placeholder, and set ownership to root with mode 0600.
4. Create `/etc/nexora/worker-dsn` containing the PostgreSQL DSN for the worker-only LOGIN identity. Set root ownership and mode 0600. Never commit or paste this file.
5. Create `/etc/nexora/tenant-context-key` containing the hexadecimal tenant-context root key (at least 64 hex characters / 32 bytes). Set root ownership and mode 0600. Do not put the key in `worker.env`, source control or logs.
6. In `/etc/nexora/worker.env`, set `NEXORA_TENANT_CONTEXT_KEY_ID` to the provisioned key ID, `NEXORA_TENANT_CONTEXT_SUBJECT_ID` to exactly the same value as `NEXORA_WORKER_ID`, and `NEXORA_TENANT_CONTEXT_SCOPES=outbox:worker`. The worker now validates the key file, minimum 32-byte key length, key ID, subject binding and exact least-privilege scope before it starts polling. Provision the tenant-bound database key using `scripts/provision_tenant_context_key.py` from a controlled administrative shell; inject provisioning inputs through an approved secret manager. The provisioner stores `SHA-256(root_secret || canonical tenant UUID)`, matching runtime derivation. Never use CI credentials or test keys on a persistent host.
7. Install `nexora-outbox-worker.service` under `/etc/systemd/system/`.
8. Run `systemctl daemon-reload`; keep the service disabled until migrations 0028 and 0030, tenant-specific key provisioning, the handler module, worker LOGIN membership, TLS, KMS/HSM custody and independent Security/Database review are complete.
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

## Current implementation and verification boundary — 2026-12-16

The application-owned handler factory `nexora.handlers.paper:build_handlers` is implemented for the four versioned Paper topics. PostgreSQL 16 CI now verifies:
- real source-row success delivery for all four topics;
- forged Tenant A payloads referencing actual Tenant B source rows are quarantined under forced RLS;
- child-process crash after handler validation and durable inbox commit but before ACK, followed by lease reclaim and idempotent replay for all four topics;
- TLS `verify-full`, worker CLI startup, empty-queue polling and graceful SIGTERM in an ephemeral CI service.

These checks are not a persistent systemd deployment. Before enabling this unit, provision a dedicated disposable Linux host and persistent synthetic-only PostgreSQL Staging endpoint, configure the actual least-privilege LOGIN identity and TLS CA, provision the tenant-bound key through an approved secret manager, configure monitoring/alerts and incident ownership, and complete witnessed recovery and independent reviews. Do not use GitHub Actions credentials or CI test keys on a persistent host. Do not enable live execution.


## Persistent Staging preflight correction — 2026-12-20

A deployment review found that the earlier example omitted the tenant-context subject and worker scope. The service could start but fail when it first attempted to establish signed tenant context. The worker CLI now fails closed before polling unless:
- exactly one protected HMAC key source is configured and contains at least 32 bytes;
- a valid tenant-context key ID is configured;
- the tenant-context subject exactly matches the worker ID; and
- the only configured scope is `outbox:worker`.

The ephemeral PostgreSQL 16 smoke workflow now supplies those explicit identity fields. This is a configuration and CI correction, not evidence that a persistent host has been deployed. Persistent Staging remains blocked on an approved Linux host, persistent synthetic-only PostgreSQL endpoint, real TLS CA, host-specific credentials, monitoring/alerts, witnessed restore and independent approvals.
