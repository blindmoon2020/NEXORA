# P5 — Tenant Isolation, Audit Integrity and Recovery Kickoff

**Date:** 2026-12-28  
**Base:** `main` (current main reference at branch creation)  
**Status:** P5 kickoff / source audit required; no acceptance claimed  
**Safety boundary:** synthetic fixtures and isolated test tenants only. No production tenant data or live execution.

## 1. Entry decision and dependency status

P5 is opened as an engineering workstream. P2 and P3 are not represented as fully production-accepted:
- **P2:** Issue #337 remains OPEN / NOT ACCEPTED FOR PRODUCTION. Tenant-bound session revocation and membership lifecycle code has meaningful CI coverage, but qualified independent Security, Legal/Compliance and Database/Operations approvals, persistent Staging, production IdP/KMS, approved retention/emergency governance, witnessed external restore and incident/alert evidence remain outstanding.
- **P3:** synthetic engineering scope is implemented and documented through PRs #372–#377, including assessment/review aggregate binding, event-type binding, canonical evidence digest integrity and P3 synthetic acceptance documentation. Production P3 remains blocked by P2 and qualified Risk/Legal review. No real investor data, production suitability determination, allocation or execution.
- **P4:** PRs #378–#380 are engineering branches/PRs. PR #380's current CI run passed the repository Python suite, but 186 tests were skipped; PostgreSQL DSN was not configured in that generic CI job. P4 remains OPEN / NOT ACCEPTED.

P5 may proceed in an isolated engineering branch without waiving any upstream acceptance gate.

## 2. Scope

P5 focuses on four independently testable properties:

1. **Tenant isolation:** authenticated tenant context is transaction-bound, signed, and independently verified by PostgreSQL RLS; no caller-controlled tenant identifier is trusted as authorization.
2. **Audit integrity:** critical identity, suitability, portfolio, execution and worker events are append-only, tenant-scoped, ordered, replay-resistant and tamper-evident.
3. **Concurrency correctness:** compare-and-swap state transitions, idempotency, lease fencing and unique durable effects remain correct under independent concurrent connections/processes.
4. **Crash/recovery:** crash at claim/commit/acknowledgement boundaries produces either a committed effect with durable evidence or a safe retry; stale workers cannot commit after lease takeover.

## 3. Source-audit checklist before code changes

Inspect actual `main` source and migrations for:
- tenant-context signing, transaction ID/backend PID binding, context expiry and pool reuse;
- RLS policies and FORCE RLS on every tenant-owned table;
- table ownership, role membership, BYPASSRLS, SECURITY DEFINER search_path and function EXECUTE grants;
- append-only audit tables, sequence permissions, direct UPDATE/DELETE denial and hash-chain verification;
- Outbox/Inbox claim, lease expiry, fencing token monotonicity, renewal, stale-owner rejection, retry/DLQ/quarantine and deduplication;
- transaction boundaries for domain state + audit + outbox event;
- idempotency key scope and replay semantics across tenant, operation and payload digest;
- backup/restore and audit-chain continuity after recovery.

Do not infer coverage from filenames or green unit tests. Record exact paths, migration versions, test names and missing cases.

## 4. Required test matrix

### Tenant isolation and privilege boundaries
- Tenant A read/write against Tenant B rows: zero leakage and zero mutation.
- Missing, malformed, expired, forged, cross-transaction and stale tenant context: deny.
- Connection-pool reuse after commit/rollback: no context bleed.
- Runtime roles: NOSUPERUSER, NOBYPASSRLS, least privilege, no ownership or inherited elevated role.
- FORCE RLS and direct-table ACL checks for each tenant-owned relation.

### Audit integrity
- Append-only enforcement for API/worker roles.
- Hash-chain tamper, deletion, reorder, duplicate sequence and cross-tenant splice detection.
- Concurrent append serialization and deterministic head advancement.
- Audit and business state atomicity; rollback leaves neither partial event nor advanced head.
- Backup/restore preserves chain continuity and verifies independently.

### Worker leases and recovery
- Claim → commit → ACK, crash before/after each durable boundary.
- Lease expiry, takeover, renewal, stale fencing token and delayed old worker.
- Concurrent claimers and duplicate event delivery.
- Idempotent handler effects and Outbox/Inbox duplicate suppression.
- Retry budget, DLQ/quarantine and operator replay with audit evidence.
- Pool saturation, disconnect recovery and no connection/context leaks.

### Evidence
For each run, retain exact commit SHA, PostgreSQL version, test command, passed/failed/skipped counts, duration, raw logs, artifact IDs, SHA-256, environment identity, and unresolved limitations. Separate expected negative-path denials from unexpected operational errors.

## 5. Acceptance gates

P5 engineering acceptance requires:
- source audit completed against an exact commit;
- PostgreSQL 16 multi-connection tests on an isolated database;
- concurrency, lease-fencing, replay and crash/recovery suites pass;
- RLS and role/ACL checks pass under non-superuser runtime roles;
- audit integrity and restore/replay evidence is reproducible;
- full exact-head CI succeeds with skips explicitly justified;
- independent Security and Database/Operations review findings are recorded.

Production acceptance additionally requires persistent Staging, operational monitoring/alerting, backup/restore witness and independent sign-off. CI alone is insufficient.

## 6. Immediate work sequence

1. Build a file-by-file inventory of tenant-owned tables, RLS policies, runtime roles, audit tables and Outbox/Inbox implementations.
2. Map each durable transition to its transaction and idempotency boundary.
3. Add missing negative/concurrency tests only after source-level gaps are demonstrated.
4. Run PostgreSQL 16 integration with an explicit configured DSN; do not allow generic CI skips to count as passes.
5. Produce a P5 evidence dossier and review PR before merge.

## 7. Non-goals

No production tenant onboarding, customer-data migration, broker connectivity, live order dispatch, policy weakening, automatic data repair, or bypass of P2/P3/P4 gates is authorized by this kickoff.


## 8. First source-audit findings — 2026-12-28

The following current-`main` source files were inspected directly:

### `src/nexora/security/tenant_context.py`
- HMAC-SHA256 signed tenant context binds tenant, subject, normalized scopes, PostgreSQL backend PID, transaction ID, issue time, nonce and key ID.
- `establish_tenant_context` obtains backend PID and current transaction ID from the active connection before asking the database function to establish context.
- The legacy `nexora.tenant_id` GUC is explicitly a compatibility hint; comments state that RLS and database routines do not trust it as identity.
- This is a useful transaction-bound application primitive; it does not alone prove every table has correct FORCE RLS or runtime ACLs.

### `src/nexora/storage/postgres.py`
- `PostgresTenantDatabase.tenant_transaction` authenticates the bearer token before opening the tenant transaction and establishes signed context inside that transaction.
- Statement, lock and idle-transaction timeouts are set transaction-locally.
- `from_dsn` requires `sslmode=verify-full` when `require_tls=True`, validates constructor invariants before opening the pool, and closes the pool if later initialization fails.
- Source-level controls do not replace inspection of deployed PostgreSQL role attributes, grants, ownership, policies and connection-pool reset behavior.

### `src/nexora/suitability/audit_chain.py`
- The P3 audit chain is explicitly documented as synthetic-only and in-memory.
- It verifies sequence, tenant scope, previous-hash linkage, event hash and monotonic event time.
- It is not durable storage, a digital signature, trusted timestamping or external anchoring; a full-chain rewrite is outside its assurance boundary.
- P5 must not present this primitive as durable institutional audit integrity.

### `docs/ARCHITECTURE.md`
- Target architecture calls for append-only decision ledger, tenant isolation, independent Risk Gate, paper-only execution and monitoring.
- The document describes target controls, not evidence that every target control is deployed.

## 9. Remaining source inventory blockers

The first source pass has not yet verified the full migration tree, every tenant-owned table/policy, runtime-role grants, SECURITY DEFINER function configuration, durable audit storage, or exact Outbox/Inbox worker source paths. These must be found and inspected before code changes. No claim is made that P5 RLS/ACL/lease-fencing acceptance is complete.


## 10. Outbox / worker / role source audit findings — 2026-12-28

Further inspection of current-`main` source:

### `src/nexora/execution/postgres_outbox.py`
- The module documents at-least-once delivery and requires idempotent consumers; it explicitly does not dispatch to brokers.
- `enqueue` canonicalizes JSON and binds tenant/event identity to a payload SHA-256; same-content replay is idempotent, different-content replay raises `OutboxConflict`.
- `claim` selects tenant-scoped pending/expired leases with `FOR UPDATE SKIP LOCKED`, issues a fresh UUID lease token and increments attempts.
- `renew`, `acknowledge` and reject paths require tenant, event, worker, lease token and an unexpired lease; stale ownership raises `LeaseLost`.
- `reject` wraps state transition and quarantine insertion in a transaction.
- `consume_once` is explicitly constrained to DB-local writes on the same connection; external side effects require another outbox and idempotent API.
- Source comments state that database triggers validate transitions and append tenant audit entries. The actual SQL trigger definitions, function owners, search paths and ACLs still need migration-by-migration review.

### `src/nexora/runtime/paper_execution.py`
- The composition root is paper-only and does not create broker/live adapters.
- `PostgresOutboxWorker` is composed with an injected connection factory and DB-local handlers; the connection factory is expected to use a least-privilege NOBYPASSRLS worker role.
- This is a safe design boundary, but deployed identity and runtime configuration remain outside repository-only proof.

### `ops/staging/free/worker-roles.sql`
- Declares separate runtime, operations, API and market-data roles as NOLOGIN, NOSUPERUSER, NOBYPASSRLS and NOINHERIT.
- Assigns outbox audit ownership to the dedicated paper-execution owner; revokes broad table/sequence and column privileges from application roles; grants scoped worker/API/operations permissions.
- Market-data runtime is EXECUTE-only for the ingestion function rather than direct market-table DML.
- These are staging provisioning instructions; a deployed role/catalog snapshot and independent ACL audit are still required.

### `tests/test_postgres_outbox.py`
- The integration suite provisions separate worker and operations login roles and asserts they cannot assume the security-owner identity.
- It exercises atomic/idempotent enqueue, independent-connection claims, expired lease reclaim after process crash, new fencing token issuance and rejection of the old worker's ACK.
- The module skips unless `NEXORA_TEST_POSTGRES_DSN` is configured; generic CI without that DSN is not evidence that these integration tests ran.

## 11. P5 source-audit interim assessment

Existing implementation already contains meaningful tenant-aware outbox and worker fencing primitives. P5 should therefore focus on independent verification and demonstrated gaps, not duplicate implementations:
- inspect all SQL migrations defining outbox/audit triggers, RLS, constraints and SECURITY DEFINER functions;
- verify all four runtime roles and their actual memberships/ownership/ACLs under PostgreSQL 16;
- map every worker state transition and audit append to transaction boundaries;
- verify old lease tokens cannot mutate after reclaim under independent connections and process crashes;
- verify audit chain continuity and tenant isolation after backup/restore;
- distinguish CI-synthetic proof from deployed Staging evidence.

No P5 acceptance is claimed by this source audit.


## 12. Migration/RLS audit — corrected source finding — 2026-12-28

The initial source scan found that migrations 0001, 0002, 0005, 0006, 0007, 0009, 0012, 0013, 0014 and 0019 initially define tenant policies using the caller-settable `nexora.tenant_id` GUC. The first audit incorrectly treated those initial definitions as the final installed policy state and missed the subsequent hardening migration.

**Migration 0021 — `0021_authenticated_tenant_context.sql`, lines 341–405 — explicitly rewrites every existing policy in schema `nexora` whose USING or WITH CHECK expression contains `current_setting`:**
- It replaces both supported SQL renderings of `current_setting('nexora.tenant_id', true)` with `nexora_private.current_tenant_id()`.
- It uses `ALTER POLICY`, preserving policy names, roles and additional predicates.
- It performs a postcondition scan of `pg_policy` and raises an exception if any NEXORA policy still trusts the mutable setting.

Migration 0023 separately rewrites legacy GUC references in database routine bodies, verifies none remain in those routines, and replaces the tenant-registry policy with the verified helper. Migration 0025 uses the same signed-context helper for the egress-audit policy.

The independent database audit and tests also enforce this boundary:
- `ops/staging/free/audit-runtime-security.sql` checks every tenant-owned relation for RLS + FORCE RLS, checks every permissive policy's USING/WITH CHECK expressions for `nexora_private.current_tenant_id()`, and rejects policy expressions containing `current_setting`.
- `tests/test_phase11_runtime_role.py` includes a catalog-driven policy check and `test_runtime_rls_guc_spoof_does_not_change_authenticated_tenant`.
- `tests/test_postgres_api_rate_limit.py` includes a real API-login boundary and forged-GUC tests.
- Exact-head full PostgreSQL integration push run `52253546281` and PR run `52253552610` both passed after the 0037 migration inventory correction.

**Corrected assessment:** no unresolved legacy-GUC RLS policy gap is established by this source audit. The earlier finding omitted migration 0021 and is withdrawn. No deployed cross-tenant exposure was observed or is claimed.

### Remaining P5 verification

1. Preserve the existing migration 0021 rewrite and its fail-closed postcondition; do not replace it with a permissive policy or remove its verification.
2. Capture a read-only PostgreSQL catalog/ACL snapshot from an independently provisioned staging database and compare it with the migration-defined state.
3. Independently review SECURITY DEFINER ownership/search_path/EXECUTE grants, runtime role memberships, table/sequence/column ACLs, RLS policy roles, and partition access paths.
4. Re-run the signed-context/forged-GUC negative tests against the actual least-privilege API and worker login identities, including pooled-connection reuse and rollback.
5. Complete independent Security/Database review, audit-chain continuity, backup/restore and crash/replay evidence.

PR #381's documentation-only checkpoint is merged to `main`. That merge and the successful CI tests do not constitute independent P5 acceptance or production approval.
