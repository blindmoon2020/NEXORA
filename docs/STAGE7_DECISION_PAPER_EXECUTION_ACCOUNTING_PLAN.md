# Stage 7 — Decision, Paper Execution and Accounting

**Status:** IN PROGRESS — repository implementation and PostgreSQL CI foundations exist; this stage is being reopened for end-to-end application composition, operational validation and independent acceptance.
**Baseline:** `main` at `a3d0126a64605a32fe1bd62ad1fd3af4510c49aa` (2026-12-15).
**Execution boundary:** paper-only. No broker adapter, live route, production credential or real order dispatch is authorized.

## 1. Stage definition

Stage 7 is the seventh product/platform stage in the Eight-Stage Platform Foundation: decision governance, independent Risk Gate, human approval, paper execution, atomic accounting and reconciliation. It is distinct from the historical Phase 7 AI-model-evaluation workstream.

The existing repository already contains meaningful components: `PostgresPaperExecutionWorkflow`, signed approval persistence/revocation, atomic paper-order admission, durable kill-switch checks, PostgreSQL fill/accounting functions, transactional outbox/inbox, worker leases/retries, Decimal reconciliation and a paper-only runtime composition root. Their existence does not prove that the complete deployed application path is composed, operated or independently accepted.

## 2. Baseline findings from current main

### Confirmed repository foundations

- `src/nexora/runtime/paper_execution.py` builds one shared `PostgresTenantDatabase` and constructs PostgreSQL approval, order, operations, reconciliation and workflow services.
- The PostgreSQL worker enforces a non-superuser, `NOBYPASSRLS`, `NOINHERIT`, no-membership, no-tenant-table-owner runtime identity.
- Worker tests in `tests/test_postgres_outbox.py` use real PostgreSQL and cover DB-local idempotent delivery, handler rollback, retries, dead-lettering, worker restart/lease reclaim and database-role restrictions.
- `PostgresPaperExecutionWorkflow` is separate from the legacy SQLite workflow. SQLite remains explicitly opt-in for local/compatibility use.
- PostgreSQL paper order creation binds signed approval, kill-switch state, one-time consumption and order insert in a tenant transaction.
- PostgreSQL accounting records fills, cash, positions, fees, realized P&L and immutable audit evidence atomically; reconciliation independently replays Decimal facts.
- API route tests assert no order/trading endpoint and health reports `live_execution=false`.

### Open Stage 7 findings

1. **ST7-APP-COMPOSITION-001 — High:** a runtime composition factory exists, but an actual deployed application/service entry point and deployment identity have not been proven to invoke it exclusively. Inventory every API, worker, CLI, scheduled task and mobile-facing entry point.
2. **ST7-APPROVAL-002 — Critical production gate:** the application depends on an injected trusted `ApprovalSignatureVerifier`; production KMS/HSM signer/verifier, protected trust roots, rotation and revocation propagation are not configured or independently reviewed.
3. **ST7-OUTBOX-003 — High:** PostgreSQL worker semantics are covered by integration tests, but a production worker deployment, supervised process lifecycle, per-tenant scheduling, observability and operational recovery evidence are not present.
4. **ST7-RECON-004 — High:** Decimal replay and break persistence exist; independent external cash/position source reconciliation and a controlled break-resolution process remain unproven.
5. **ST7-POLICY-005 — High:** Risk Gate and approval primitives exist, but the approved, versioned maker-checker Risk Policy registry, effective-date governance, emergency change/revocation and independent Risk sign-off remain open.
6. **ST7-OPS-006 — High:** production identity, actual non-owner runtime grants, KMS/HSM, external immutable audit anchor, witnessed restore and measured RPO/RTO are external prerequisites.
7. **ST7-LIVE-007 — Critical guardrail:** live execution remains prohibited. No broker/custodian adapter, live order route, live credential or network egress is to be introduced in this stage.

## 3. Work packages and order

### 7.1 — Composition and entry-point closure
- Enumerate Python entry points, WSGI/API routes, worker commands, scheduled jobs and deployment manifests.
- Prove every non-test paper execution path constructs the PostgreSQL runtime only.
- Add negative tests for SQLite/mixed-store composition, missing verifier, wrong database identity and missing kill-switch state.
- Keep HTTP order submission routes absent until a separately approved product/API security design exists.

### 7.2 — Approval and Risk Policy governance
- Bind approval evidence to tenant, portfolio, instrument, decision digest, initiator, approver, scope, MFA freshness, issue/expiry, nonce and policy version.
- Require maker-checker separation and tenant-scoped revocation.
- Add a versioned, signed policy registry with effective dates, reviewer authority, revocation and immutable change history.
- Do not change signature format, algorithms, trust roots or cryptographic key material in this package without a separate design and approval.

### 7.3 — Atomic paper lifecycle
- Prove order admission, approval consumption, kill-switch interlock, fills, accounting, outbox and audit behavior under PostgreSQL 16.
- Add crash/fault injection at every commit boundary and verify no partial economic state.
- Verify duplicate, replay, concurrent fill, partial-fill cancel, reject, reversal/correction and stale lifecycle transitions.
- Keep all values Decimal and preserve currency, multiplier, FX and fee provenance.

### 7.4 — Worker and reconciliation operations
- Verify graceful stop, restart, lease expiry/reclaim, poison message quarantine, retry caps and tenant isolation with real PostgreSQL roles.
- Add health/metrics without logging payloads, secrets or customer data.
- Require external expected-cash/position inputs with provenance for independent reconciliation; never mark an internal replay alone as external reconciliation.
- Define break ownership, resolution evidence, reviewer separation and execution hold policy.

### 7.5 — Staging and independent acceptance
- Only after Staging infrastructure and production-like identities are available: apply migrations, verify TLS, runtime grants, RLS, KMS/HSM and approval verifier.
- Run end-to-end paper-only scenario and fault/recovery drills; retain exact commit, config hash, run IDs and sanitized evidence.
- Obtain independent Security, Risk, Database and Operations sign-offs.
- No live execution until a separate technical, quantitative, security, legal and operational release decision.

## 4. Required real test matrix

- PostgreSQL 16 integration with non-owner `NOBYPASSRLS` runtime and worker roles.
- Approval signature invalid/expired/revoked/replayed/mismatched; maker-checker and MFA boundaries.
- Halt vs order admission and stale-generation races across independent connections.
- Atomic order/fill/accounting/outbox rollback and duplicate/idempotency behavior.
- Partial fill, cancel, reject, correction/reversal and Decimal reconciliation.
- Worker SIGTERM, process crash, lease expiry, retry/backoff, dead-letter and restart.
- Tenant A/B isolation, unauthorized role, missing context, role inheritance and table ownership negatives.
- Security/SAST/dependency/license/secret/SBOM, OIDC/JWT and browser/API boundary workflows.

A skipped test is not a pass. A green unit suite is not Staging evidence. Synthetic data is not external settlement evidence.

## 5. Acceptance criteria

Stage 7 can be accepted only when all required code and tests pass on the same exact PR head, post-merge CI passes, every production entry point is inventoried, Staging uses actual least-privilege identities, approval signing is independently reviewed, external reconciliation and recovery evidence are demonstrated, and independent Security/Risk/Database/Operations reviewers sign off.

No arbitrary 99% score is assigned. Software implementation, test pass rate, test coverage, Staging readiness and independent acceptance must be reported separately.

## 6. First delivery from this branch

This branch establishes the Stage 7 charter and records the current-main findings. Subsequent code changes must be incremental, independently tested and submitted through dedicated PRs. No production service or live execution configuration is changed here.


## 7.1 first executable slice — PostgreSQL runtime composition contract

Branch `stage7/postgres-runtime-composition-tests-2026-12-15` adds `tests/test_paper_execution_runtime_composition.py`. The tests instantiate the actual composition root and assert:
- Approval, order, operations, reconciliation and workflow all share the exact same `PostgresTenantDatabase` object.
- The workflow references the composed PostgreSQL stores and the supplied trusted approval verifier/Risk Gate.
- Composition does not open a database connection or apply migrations as a side effect.
- Authentication without a token-revocation store is rejected.
- Missing/short tenant-context signing keys, missing approval verifier and an invalid pool contract fail closed.

This is unit-level composition evidence. It does not replace PostgreSQL 16 integration, deployment-entry-point inventory, actual staging runtime grants, KMS/HSM, worker process deployment or independent review. Exact-head GitHub Actions must pass before this slice is accepted.


## 7.1 entry-point audit addendum — 2026-12-15

### Confirmed runtime entry point

- `pyproject.toml` exposes `nexora-worker = nexora.runtime.worker_cli:main`.
- `src/nexora/runtime/worker_cli.py` validates TLS with `sslmode=verify-full` and an explicit CA, requires one explicit tenant UUID, a fixed `nexora_runtime` database role, protected DSN input, bounded retry/batch settings and an application-owned handler factory under the `nexora.*` package.
- The systemd unit uses a dedicated non-root OS identity, systemd credentials, restricted filesystem, no-new-privileges, bounded restart and SIGTERM handling.
- `tests/test_worker_cli.py` covers environment validation, package-only handler loading, missing/empty handler rejection, secret-safe logging, TLS rejection and graceful lifecycle callbacks.
- The worker's tenant context is established with the tenant-derived signing key from the protected credential file; it does not discover tenants or grant database privileges.

### ST7-HANDLER-008 — initial missing-handler blocker resolved; operational acceptance remains open

The earlier finding that `nexora.handlers.paper:build_handlers` was only a placeholder is superseded by PR #291. The repository now contains `src/nexora/handlers/paper.py` and an exact four-topic handler registry. Each handler validates the v1 schema and re-reads the immutable source row under the signed tenant context. The handlers do not duplicate accounting, mutate order state, or perform network/external side effects.

The database producers now persist explicit integer `schema_version: 1` through forward-only migration `0031_paper_event_schema_version.sql`. The handlers reject absent, boolean and unsupported schema versions. The worker's read-only access to source rows is provisioned through the free worker-role manifest, with forced RLS retained.

**Verified CI:** PR #291 passed all seven exact-head checks; PR #292 passed all seven exact-head checks; PR #293 passed its dedicated ephemeral TLS worker-smoke workflow. The post-merge `main` head `f465716cd81b733940f39186fb51e2d4cef4c3fb` also passed all seven push workflows. Base suite: 1,045 passed / 149 skipped; skips are not counted as passes. PostgreSQL Integration and PostgreSQL 16 Integration passed, including the migration/runtime-role/backup-restore checks and the new four-topic worker success test. The ephemeral worker smoke verified PostgreSQL 16 TLS `verify-full`, real handler factory loading, empty-queue polling and graceful SIGTERM. No line-coverage percentage or 99% engineering acceptance is inferred from these counts.

**Verified Paper handler coverage:** PR #292 adds `test_all_four_paper_event_handlers_verify_real_postgres_source_rows_and_deliver`. It creates synthetic PostgreSQL source rows for all four topics, lets the actual producer triggers write versioned outbox events, and runs the real worker. Assertions require four delivered events, zero retries/dead letters and four durable inbox receipts. The PostgreSQL 16 suite also covers worker-level tenant isolation, duplicate/idempotent delivery, rollback, lease expiry/reclaim after crash, retry and dead-letter behavior. **Remaining:** explicit forged cross-tenant payload tests for the four paper topics and event-specific crash/replay after the handler has validated its source row.

**Decision:** keep the systemd worker disabled. PR #293 has completed an ephemeral Linux/PostgreSQL 16 TLS smoke using only synthetic tenant data and disposable CI credentials; it starts the actual CLI, uses `sslmode=verify-full` and the real handler factory, polls an empty queue, and stops cleanly. This does not validate a systemd-managed service on a persistent Staging host, production DSN/key custody, monitoring, or incident response. No customer data or credentials were used. No live trading is enabled.

### Updated Stage 7 order

1. Keep the four-topic contract and v1 payload version pinned; obtain product/Risk/Operations ownership.
2. Add explicit forged cross-tenant payload and event-specific crash/replay tests for the four paper topics.
3. Provision a persistent disposable TLS-enabled Linux Staging host and validate the systemd unit, credential loading, monitoring and graceful recovery with synthetic data only.
4. Add external reconciliation input/provenance and independent break-resolution workflow.
5. Obtain independent Security, Risk, Database and Operations sign-offs.

Stage 7 remains IN PROGRESS; Stage 6 external and independent release gates remain mandatory; live execution remains prohibited.


## 7.2 — Paper event contract v1 and first DB-local validators (2026-12-15)

- `docs/STAGE7_PAPER_EVENT_CONTRACT_V1.md` records the four actual PostgreSQL-emitted topics: `paper.fill.recorded`, `paper.order.accepted`, `paper.order.cancelled` and `paper.order.rejected`.
- `src/nexora/handlers/paper.py` implements exact-key/schema validation and verifies each event against its immutable source row under the worker's signed tenant context. It does not duplicate fills, accounting, order transitions or external effects.
- A permanent integrity failure is now classified separately and immediately quarantined as `invalid_event`; transient database failures retain bounded retry behavior.
- Unit tests cover the allow-list, valid fill source comparison, malformed fields, missing source and wrong topic.
- PostgreSQL 16 tests exercise both permanent invalid/missing-source quarantine and successful real-worker delivery for all four producer topics. PR #292 asserts four delivered events and four durable inbox receipts.
- Migration `0031_paper_event_schema_version.sql` now persists explicit integer `schema_version: 1` in both producer payloads; the handler rejects unsupported versions.
- The systemd worker remains disabled; persistent systemd Staging, explicit paper-topic cross-tenant forgery and event-specific crash/replay tests remain open. Exact-head CI must pass; skipped tests are not passes.


### Paper event contract v1 update

Migration `0031_paper_event_schema_version.sql` replaces both existing database producer functions with forward-only definitions that persist `schema_version: 1`. Handler validation requires the integer version exactly and rejects booleans/unknown versions. The unit suite now exercises valid source-row verification for all three lifecycle topics in addition to fill verification; PostgreSQL 16 remains the authoritative runtime integration gate.


### 7.3 — Ephemeral TLS worker staging smoke (PR #293)

- Added `.github/workflows/stage7-worker-smoke.yml`: a disposable Linux runner plus PostgreSQL 16 service, generated test-only CA/server certificate, and a real `sslmode=verify-full` connection with explicit CA verification.
- Applied all migrations and the reviewed least-privilege worker role manifest; provisioned one synthetic tenant and tenant-bound HMAC key. No customer records or customer credentials are used.
- Started the installed `nexora-worker` CLI using the actual `nexora.handlers.paper:build_handlers` factory and the non-superuser `nexora_runtime` role. Verified repeated empty-queue polls and graceful SIGTERM shutdown.
- Exact workflow run `49571893037` succeeded. Logs show verified PostgreSQL 16 TLS, `worker_started`, batches with zero claimed events and `worker_stopped` with exit code 0.
- Added `ops/systemd/nexora-worker.env.example` with non-secret per-tenant configuration only. DSN and tenant signing key remain systemd credentials, not environment literals.

**Boundary:** this is an ephemeral synthetic Staging smoke, not a persistent Staging deployment, not a systemd-managed host test, and not production operational acceptance. The systemd service remains disabled until a real disposable host, approved DB identity/credentials, monitoring, backup/restore evidence and independent approvals are provisioned. Stage 6 gates remain mandatory.

## 7.4 — Cross-tenant forgery and event-specific crash/replay evidence (2026-12-16)

PR #295 is merged at `5bc596646590aa6e3acd0fab0c4c53532fec5a99`.

- `test_all_four_paper_topics_reject_forged_cross_tenant_source_references` seeds real synthetic Paper source rows under Tenant B, then creates four forged Tenant A events referencing those source identifiers. The real handlers run under Tenant A's signed context; forced RLS hides Tenant B's source rows. All four events are permanently quarantined as `invalid_event`, with no inbox receipt and no source-row disclosure.
- `test_all_four_paper_topics_replay_after_real_worker_process_crash_without_duplicate_effect` runs each real handler in a child process, commits the validated inbox receipt, and terminates before outbox acknowledgement. The parent reclaims all four expired leases, replays through the actual handler registry, verifies the existing receipt suppresses duplicate handler execution, and acknowledges the recovered leases.
- PR #295 exact-head CI passed all seven workflows: NEXORA CI, Security Checks, PostgreSQL Integration, PostgreSQL 16 Integration, OIDC/JWT, Browser E2E and Stage 7 Ephemeral Worker Staging Smoke.
- Post-merge `main` at `5bc596646590aa6e3acd0fab0c4c53532fec5a99` passed six push workflows: NEXORA CI, Security Checks, PostgreSQL Integration, PostgreSQL 16 Integration, OIDC/JWT and Stage 7 Ephemeral Worker Staging Smoke. Base suite: 1,045 passed / 149 skipped; skips are not passes.

### Remaining Stage 7 activation boundary

The four-topic forgery and event-specific crash/replay test gaps are closed at repository/CI level. The persistent systemd Staging host is still **not provisioned**. The current Free Staging blueprint explicitly provides only local PostgreSQL 16 and ephemeral GitHub Actions services; it does not claim a persistent free hosted host. No cloud resources, persistent PostgreSQL endpoint, Linux systemd host, monitoring backend, operational credentials, or production KMS/HSM have been provisioned. Do not enable the systemd unit or claim Stage 7 acceptance until a disposable Linux host and approved synthetic-only staging endpoint are supplied, the service is deployed and observed, and independent Security/Risk/Database/Operations approvals are recorded.

Stage 7 remains IN PROGRESS. Paper-only; live execution remains disabled.


## 7.5 — Persistent systemd Worker preflight correction (PR #298, 2026-12-20)

A deployment-readiness review found that the earlier systemd environment example did not explicitly set the signed tenant-context subject and worker scope. The service unit loaded the tenant key credential, but the example did not prove the worker would establish the subject-bound outbox:worker context before claiming events.

PR #298 corrected this fail-closed:
- The worker CLI now requires exactly one HMAC key source (protected credential file or explicit hex input), validates that it contains at least 32 bytes, and never logs key material.
- It requires a valid tenant-context key ID.
- It requires NEXORA_TENANT_CONTEXT_SUBJECT_ID to equal NEXORA_WORKER_ID, because the outbox worker claims and acknowledges under that exact subject.
- It requires the only configured tenant-context scope to be outbox:worker.
- The systemd environment example and deployment runbook now contain these fields.
- The ephemeral PostgreSQL 16 TLS worker smoke configures the same identity and scope and starts the actual worker CLI, polls the queue and stops with SIGTERM.
- PR #298 exact-head checks: all seven passed. Post-merge main at f351043cde5dfa2dcc57cdc557063750789ce4af: all six push workflows passed. Base NEXORA CI: 1,048 passed / 149 skipped; dedicated PostgreSQL Integration and PostgreSQL 16 checks passed separately.

This correction closes a repository-level worker-configuration gap. It does not prove a persistent systemd service. The actual host must still demonstrate the loaded credential directory, service UID/GID and file permissions, real PostgreSQL LOGIN role and grants, TLS CA trust, signed tenant context, worker health/alerts, SIGTERM and restart recovery, and a witnessed restore. The service remains disabled until those checks and independent reviews pass.

## 7.6 — Current Stage 7 activation decision

**Status remains IN PROGRESS / NOT ACCEPTED.** The four Paper topics, source validation, forged cross-tenant rejection and event-specific crash/replay/idempotency are now covered by PostgreSQL 16 tests and exact-head CI. The ephemeral TLS worker CLI smoke and systemd unit syntax check are also green.

The following activation gates remain open:
1. A persistent disposable Linux host with systemd and an approved synthetic-only PostgreSQL 16 Staging endpoint.
2. Host-specific TLS CA, worker LOGIN identity and credential provisioning through an approved secret manager. CI credentials/test keys must never be reused.
3. Actual service enable/start/restart/stop verification, including journal review and no secret/payload leakage.
4. Monitoring, alert routing, incident owner and operational runbook.
5. External immutable audit anchoring, offsite immutable backup, witnessed restore and measured RPO/RTO.
6. Independent Security, Risk, Database and Operations sign-offs.

No persistent host or database endpoint has been provisioned in this repository session. GitHub-hosted CI runners are ephemeral and cannot be represented as persistent Staging. The systemd unit must remain disabled until a real disposable host is available. Paper-only; live execution remains prohibited.
