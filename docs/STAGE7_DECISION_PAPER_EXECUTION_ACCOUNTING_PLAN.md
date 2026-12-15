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

### ST7-HANDLER-008 — Critical: no real application handler factory exists yet

The systemd runbook's `nexora.handlers.paper:build_handlers` reference is explicitly a placeholder. No `src/nexora/handlers/paper.py` or equivalent production handler module exists in the current repository. The CLI intentionally fails closed if the configured handler factory cannot be imported or returns an empty mapping. Test-only handlers in `tests/test_worker_cli.py` are not production handlers.

**Decision:** do not enable the systemd worker and do not point it at Staging or customer data. Do not add a no-op handler merely to make startup succeed. Before implementation, define each paper event topic's business effect, payload schema/version, tenant/portfolio binding, idempotency key, permitted DB-local mutations, audit record, retryability and terminal failure semantics. Handlers must perform only database-local work on the supplied connection; no broker, email, external API or other side effect is allowed.

**Acceptance tests:** real PostgreSQL 16 tests must prove tenant A/B isolation, exact topic allow-list, schema validation, idempotent duplicate delivery, rollback on partial handler failure, replay after process crash, poison-message quarantine, retry cap/dead-letter, and immutable audit. A handler's DB-local effects must be committed atomically with the inbox/ack transaction.

### Updated Stage 7 order

1. Finalize the event contract and topic allow-list with product, Risk and Operations ownership.
2. Implement only the approved DB-local paper handlers and their real PostgreSQL 16 tests.
3. Prove the worker CLI, environment/secret loading and systemd service in a disposable Linux Staging host; no customer credentials.
4. Add external reconciliation input/provenance and independent break-resolution workflow.
5. Obtain independent Security, Risk, Database and Operations sign-offs.

PR #286 proves only the runtime composition boundary. It does not create handlers, activate the worker or approve Staging. Stage 7 remains IN PROGRESS; live execution remains prohibited.


## 7.2 — Paper event contract v1 and first DB-local validators (2026-12-15)

- `docs/STAGE7_PAPER_EVENT_CONTRACT_V1.md` records the four actual PostgreSQL-emitted topics: `paper.fill.recorded`, `paper.order.accepted`, `paper.order.cancelled` and `paper.order.rejected`.
- `src/nexora/handlers/paper.py` implements exact-key/schema validation and verifies each event against its immutable source row under the worker's signed tenant context. It does not duplicate fills, accounting, order transitions or external effects.
- A permanent integrity failure is now classified separately and immediately quarantined as `invalid_event`; transient database failures retain bounded retry behavior.
- Unit tests cover the allow-list, valid fill source comparison, malformed fields, missing source and wrong topic.
- A PostgreSQL integration test exercises the real worker, signed tenant context, outbox transition, quarantine and inbox absence for a fill event whose authoritative source row is missing. This test is assigned to the PostgreSQL 16 workflow through the existing outbox integration suite.
- **Versioning limitation:** existing SQL producers do not yet persist an explicit `schema_version`. The current payload shape is pinned as v1 in the contract; a forward-only producer migration adding explicit version metadata remains required before production worker activation.
- This slice does not enable the systemd worker, establish Staging, prove all four successful source-row paths, or close independent approvals. Exact-head CI is required; skipped tests are not passes.


### Paper event contract v1 update

Migration `0031_paper_event_schema_version.sql` replaces both existing database producer functions with forward-only definitions that persist `schema_version: 1`. Handler validation requires the integer version exactly and rejects booleans/unknown versions. The unit suite now exercises valid source-row verification for all three lifecycle topics in addition to fill verification; PostgreSQL 16 remains the authoritative runtime integration gate.
