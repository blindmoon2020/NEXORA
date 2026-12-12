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

Gaps identified:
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

## First implementation slice

- Adds `PostgresOutboxWorker.serve_supervised`: capped exponential restart delays for transient infrastructure failures, bounded consecutive failures, fail-fast configuration/privilege handling and interruptible stop waits.
- Changes per-event retry delay from fixed to deterministic capped exponential backoff.
- Adds unit tests for supervisor retry/reset/failure budget/fail-fast behavior and a real PostgreSQL 16 test for event retry progression and terminal dead-letter behavior.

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
