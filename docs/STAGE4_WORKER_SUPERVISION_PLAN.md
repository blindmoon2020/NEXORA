# Stage 4 — Worker Supervision, Retry and Recovery

## Objective

Provide bounded, observable and recoverable PostgreSQL outbox workers. Workers remain tenant-scoped, least-privilege, paper-only and at-least-once at the delivery boundary. DB-local consumer effects must remain idempotent through the transactional inbox. No broker, webhook or live execution adapter is introduced.

## Existing baseline audited on 2026-12-12

Already present on `main`:
- PostgreSQL `FOR UPDATE SKIP LOCKED` claims with unique lease tokens and expiry reclaim.
- Lease renewal, expiry checks, stale-token rejection and append-only hash-linked outbox audit.
- DB-local inbox idempotency and transactionally coupled handler writes.
- Retry attempt counting and a terminal `dead` state after a configured maximum.
- Runtime worker role checks for non-superuser, NOBYPASSRLS, NOINHERIT, no memberships and no tenant-table ownership.
- Per-tenant worker polling and process-crash recovery tests.

Initial gaps identified (addressed in the merged Stage 4 implementation):
- Worker polling terminated on transient connection/claim errors rather than applying a bounded supervision policy.
- Retry delay was fixed rather than exponential and capped.
- Idle polling used a generic sleeper and had no first-class interruptible wait in the supervision loop.
- The terminal `dead` state was not yet backed by a separately queryable quarantine record with a controlled release workflow.
- Need more real PostgreSQL 16 tests for retry timing, terminal quarantine, worker restart and multi-worker isolation.

## Itemized acceptance

1. Bounded worker supervision: retry transient infrastructure failures with capped exponential restart delay; fail fast on invalid configuration and privilege violations; stop after a configured consecutive-failure budget.
2. Interruptible graceful stop: stop accepting new batches promptly on a stop signal; an in-flight transaction either commits atomically or rolls back. Hard process death leaves leases to expire and be reclaimed.
3. Event retry policy: deterministic capped exponential backoff based on persisted attempt count; no retry before `available_at`; no unbounded attempt count.
4. Quarantine/dead-letter: terminal failures are durable, tenant-isolated and auditable; replay/release requires a separate authorized operation and evidence.
5. Lease fencing: expired/reclaimed worker tokens cannot renew, acknowledge, reject, or commit a consumer effect.
6. PostgreSQL restart/connection loss: fresh connections recover work without duplicate DB-local effects; stale connections cannot acknowledge.
7. Concurrency: multiple independent workers claim disjoint work; test tenant isolation under concurrent claims and recovery.
8. Regression/security: full unit, PostgreSQL 16 integration, RLS, audit immutability, crash injection and runtime least-privilege suites.
9. Documentation and closure: exact-head CI evidence, explicit external gates and no production-readiness overclaim.

## Implementation slices merged

- PR #201: adds `PostgresOutboxWorker.serve_supervised`, makes public `serve()` use the supervised loop, adds bounded restart delay, fail-fast privilege/configuration handling, interruptible waits and capped per-event exponential retry. Unit tests cover reset, exhaustion, fail-fast, callbacks and graceful stop; PostgreSQL 16 tests verify persisted retry times and terminal dead-letter.
- PR #202: adds immutable tenant quarantine, separately privileged release operation, evidence digest in the hash-linked audit chain, stale-lease fencing, connection loss and actual PostgreSQL 16 service restart. It also extends signed backup/restore reconciliation to include outbox and quarantine state.
- PR #203: adds the fail-closed `nexora-worker` CLI, protected DSN credential file, structured lifecycle callbacks, hardened systemd template, least-privilege role provisioning runbook and configuration tests.

## Production boundary

GitHub Actions PostgreSQL 16 containers prove repository behavior only. The repository now includes a fail-closed `nexora-worker` process entry point, structured lifecycle logging callbacks, a hardened systemd unit template, and a protected DSN credential-file path. These are deployment artifacts, not a deployed process manager or persistent Staging service.

Production supervision still requires a provisioned Linux host/orchestrator, real process-manager activation, health/metrics backend and alert routing, operational runbooks, real IAM and persistent Staging. The durable quarantine and controlled release implementation is present in repository scope, but external release-evidence validation and independent operator identity/MFA remain deployment controls.


## Item 4 — durable quarantine and controlled release

- Migration `0019_outbox_quarantine.sql` adds a tenant-isolated quarantine history with a normalized failure code, terminal attempt count, payload digest and quarantine timestamp.
- Quarantine metadata cannot be edited or deleted. Exactly one release attestation may be appended, including the authenticated actor and a SHA-256 reference to independent release evidence.
- A terminal `dead` transition writes the quarantine record in the same PostgreSQL transaction as the outbox state change and hash-linked audit entry.
- `PostgresOperationsStore.release_quarantined_outbox` requires the `outbox:quarantine:release` scope and a valid evidence digest. It atomically resets the dead event to pending, resets its retry counter, marks the quarantine record released and appends a hash-linked `released` audit action.
- Migration 0019 adds `evidence_sha256` to the outbox audit record. The release evidence digest is included in the canonical audit hash, and restore verification checks that field when validating the chain. Older audit entries remain compatible because their evidence field is NULL.
- Releasing the same quarantine record twice is rejected. Cross-tenant visibility is constrained by forced RLS.
- Worker failure codes are controlled values (`handler_failure`, `unsupported_topic`); exception messages and payloads are not copied into quarantine metadata.
- CI tests cover tenant isolation, immutable quarantine metadata, denied release without scope, one-time evidence-bound release, retry counter reset and audit history.
- Database privileges are split: the worker role receives only SELECT/INSERT on quarantine; a separate operations role receives SELECT/UPDATE plus the narrowly required outbox/audit privileges for the release transaction. The worker role cannot release or edit quarantine records even if worker code is compromised.
- Deployment/IaC must provision these separate least-privilege roles; the migration does not silently grant privileges to pre-existing roles.

**Boundary:** release evidence is a digest reference supplied by the authorized caller; the service does not independently validate the external evidence object. Independent evidence review and operator identity/MFA policy remain deployment controls.


## Items 2, 5, 6 and 7 — shutdown, fencing, connection loss and concurrency

- The public `serve()` entry point now delegates to the supervised loop; default waits use `threading.Event.wait` and are interruptible. Graceful shutdown completes the current synchronous batch and starts no further batch. Hard SIGKILL recovery remains covered by the existing PostgreSQL subprocess crash tests from Stage 2.
- PostgreSQL 16 fencing tests prove an expired worker token cannot renew, acknowledge, reject, or run a DB-local consumer effect after another worker has reclaimed the lease. The new lease succeeds and applies its effect once.
- A PostgreSQL 16 integration test terminates the backend holding a committed lease. The stale connection fails; a fresh connection reclaims after expiry and completes the event.
- The PostgreSQL 16 GitHub Actions job now performs a real service-container restart while a worker lease is committed. It verifies the old connection is broken, waits for PostgreSQL readiness, then proves a new worker reclaims the expired lease and delivers exactly once. This is an ephemeral CI restart drill, not a production host/power-loss test.
- Existing independent-connection concurrency tests claim disjoint event sets with `FOR UPDATE SKIP LOCKED`; tenant RLS tests continue to prove cross-tenant rows are invisible and writes are rejected.
- The worker role can INSERT quarantine rows but cannot UPDATE or DELETE them. A separate `nexora_operations_runtime` role is used for evidence-bound release and has only the required tenant-scoped outbox/quarantine/audit permissions in CI.


## Local free-tier infrastructure preparation

- Adds `ops/staging/free/worker-roles.sql` and its runbook. The script provisions separate NOLOGIN least-privilege worker and operations roles after migrations; it creates no login users or passwords.
- The worker role can claim/consume/ack and INSERT quarantine records but cannot release or modify them. The operations role can perform the evidence-bound release transaction but does not receive worker privileges.
- This is a local PostgreSQL 16 provisioning template only. No local server, persistent Staging, TLS ingress, KMS/HSM, remote backup, process manager, alerting or external identity provider has been connected by this repository change.


## Backup/restore integration for the new quarantine state

- The PostgreSQL 16 encrypted backup/restore reconciliation drill now includes both `transactional_outbox` and `outbox_quarantine` in the signed tenant table allowlist.
- The test captures and verifies the quarantine row digest, row count, forced RLS, and the quarantine identity sequence across custom-archive backup, AES-256-GCM envelope encryption, separate-database restore and signed evidence verification.
- This prevents the new Stage 4 state from being silently omitted from the Stage 3 restore verification contract.


## Process entrypoint, observability and systemd deployment template

- Registers the `nexora-worker` console command in `pyproject.toml`.
- `worker_cli.py` requires an explicit tenant UUID, worker ID, consumer name, PostgreSQL DSN and a handler factory imported only from a `nexora.*` package module. It refuses to run with missing configuration, an empty handler registry, an unapproved database role or invalid bounded settings. No no-op handler or tenant discovery exists.
- PostgreSQL credentials can be read from a systemd credential file via `NEXORA_WORKER_DSN_FILE`; the DSN is not written to logs. The systemd unit uses a dedicated OS identity, credential loading, SIGTERM, bounded restart policy, filesystem hardening and a 0600 umask.
- Supervisor callbacks report degraded/recovered state, retry delay, batch counts and fatal error type. Logs omit exception messages, DSNs and payload data.
- `ops/systemd/worker.env.example` intentionally contains placeholders. The sample handler module does not exist until the approved application-specific DB-local handlers are implemented; startup therefore fails closed until that dependency is supplied.
- Static tests check deployment hardening and secret boundaries. The systemd unit has not been installed or started on a real Linux host; the user's Windows environment cannot run systemd directly.


---

## Final closure — 2026-12-12

**Status: COMPLETE — repository/CI engineering scope.**

**Disposition:** All nine Stage 4 acceptance criteria have implementation and test evidence in the NEXORA repository. This is a closure of the software/CI scope only; it is not a production deployment or Live Trading approval.

### Merged implementation

| Acceptance | Verified result | Evidence |
|---|---|---|
| 1. Worker supervision | Bounded restart budget, capped exponential restart delay, fail-fast privilege/configuration handling, health lifecycle callbacks | PR #201, #203 |
| 2. Shutdown | Interruptible Event.wait, graceful current-batch completion, no subsequent batch; hard SIGKILL lease recovery retained from Stage 2 | PR #201; Stage 2 PR #171/#172 |
| 3. Event retry | Persisted attempt-based capped exponential backoff; attempts and timing bounded | PR #201/#202 |
| 4. Quarantine | Tenant-isolated immutable quarantine history; one-time scoped release; actor and evidence digest recorded in audit hash | PR #202 |
| 5. Lease fencing | Stale worker cannot renew, acknowledge, reject or commit consumer effect after reclaim | PR #202 |
| 6. Database recovery | Backend termination and actual PostgreSQL 16 service-container restart; new worker reclaims committed expired lease and completes one idempotent inbox/ACK; separate fencing tests prove stale workers cannot repeat DB-local probe effects | PR #202 |
| 7. Concurrency/isolation | Independent connections use SKIP LOCKED; forced RLS, tenant isolation and idempotent inbox tests | Existing PostgreSQL suite + PR #202 |
| 8. Regression/security | Exact-head CI, PostgreSQL 16 integration, backup/restore, Security, Browser E2E and OIDC/JWT all succeeded | PR #203 |
| 9. Documentation/process | Worker CLI, systemd template, least-privilege role script, runbooks and this closure record | PR #203/#204 |

### Exact CI evidence

- PR #201 merged after all six required workflows succeeded on its exact head.
- PR #202 merged after all six required workflows succeeded on its exact head. Its PostgreSQL 16 job performed the real service restart drill.
- PR #203 exact tested head: `b97e0606880111021be7517a208dc5b4382f3537`; all six required workflows completed successfully: NEXORA CI, NEXORA PostgreSQL Integration, PostgreSQL 16 Integration, Security Checks, Browser E2E and OIDC/JWT Verification.
- NEXORA CI on that exact head: **924 passed, 93 skipped**. Skipped tests are not counted as passed. The optional optimizer job also completed successfully.
- The PostgreSQL integration workflow completed the encrypted custom-archive backup/restore reconciliation with `transactional_outbox` and `outbox_quarantine`, plus the WAL/PITR recovery drill.
- The PostgreSQL 16 outbox workflow completed backend-loss, committed-lease recovery, quarantine, fencing and actual PostgreSQL service restart tests. Graceful-stop behavior is covered by the unit suite.
- Post-merge workflows on main commit `6f255395e2ad39c1a28a309b147e4ce74b9ca00d` also completed successfully for NEXORA CI, PostgreSQL Integration, PostgreSQL 16 Integration, Security and OIDC/JWT.

**Measurement note:** 9/9 acceptance criteria have evidence; this is not a 99% source-line coverage claim. No source coverage percentage is claimed because no coverage measurement was run.

### Repository deliverables

- `PostgresOutboxWorker.serve()` uses the supervised loop with bounded transient restarts and interruptible stop.
- Per-event retries use deterministic capped exponential backoff; terminal events enter durable quarantine.
- Release requires `outbox:quarantine:release`, an authenticated actor and a SHA-256 evidence reference. The digest is included in the hash-linked audit event and restore verifier.
- Worker and operations database roles are separate. The worker can INSERT quarantine rows but cannot UPDATE or release them.
- `nexora-worker` CLI requires explicit tenant and reviewed handler factory; no default/no-op handler is provided.
- systemd unit and DSN credential-file template are committed, but are not installed or activated on a host.

### External gates — not completed

1. **Application handlers:** `nexora.handlers.paper:build_handlers` in the sample environment is a placeholder. The reviewed business-specific DB-local handler module must be implemented before a worker can process real application events. CLI startup fails closed until supplied.
2. **Host/process manager:** no Linux host or persistent Staging has been provisioned; the systemd template has not been installed or started. The user's Windows 10 environment cannot run systemd directly.
3. **Database identities:** the SQL creates NOLOGIN roles only. Separate LOGIN identities, role memberships, secret custody and real TLS/CA verification have not been provisioned.
4. **Observability:** structured logs and callback hooks exist; no production metrics backend, alert routing, on-call rotation or incident drill is connected.
5. **Quarantine evidence:** the release service validates digest syntax and authorization scope, but does not independently retrieve or verify the external evidence object or a human approval signature/MFA.
6. **Shared infrastructure:** production KMS/HSM, immutable remote object storage/Object Lock, off-site/cross-region backups, WAF/ingress, persistent Staging and independent credentials remain outstanding.
7. **Operational acceptance:** production workload RPO/RTO, load/failover, physical host power-loss/storage failure tests and independent Security/Risk/Database sign-offs remain outstanding.

**Final boundary:** Stage 4 is complete for repository implementation and CI-verifiable engineering behavior. It does not certify Production Readiness, regulatory compliance, customer-data hosting or Live Trading. Paper Trading remains the only permitted execution mode.
