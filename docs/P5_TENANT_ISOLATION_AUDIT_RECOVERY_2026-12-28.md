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


## 12. Migration/RLS audit — correction after migration-chain review — 2026-12-28

The earlier statement that existing tenant RLS policies remained bound to the caller-settable `nexora.tenant_id` GUC was incorrect and is withdrawn.

### Verified source correction

- Migration `0021_authenticated_tenant_context.sql` explicitly iterates `pg_policy` for policies on schema `nexora` whose USING or WITH CHECK expression contains `current_setting`.
- It replaces the known normalized forms of `current_setting('nexora.tenant_id', true)` with `nexora_private.current_tenant_id()`, preserving each policy's existing role and other predicates through `ALTER POLICY`.
- The migration then checks the catalog again and raises an exception if any NEXORA policy still contains `current_setting`. A migration containing this postcondition cannot silently complete while such a policy remains.
- Migration `0023_stage5_tenant_context_hardening.sql` adds signed transaction-bound context verification and hardens routines; it is not the migration responsible for the catalog-wide policy rewrite.
- The staging role script grants read access to selected market-data tables, but that fact alone does not demonstrate a cross-tenant bypass once the verified-context RLS policies are applied.

### Revised assessment

The previous source-level claim of a confirmed mutable-GUC RLS gap is **not supported** by the inspected migration chain and must not be used as a P5 blocker or represented as an observed vulnerability. No cross-tenant exposure has been reproduced.

P5 tenant-isolation acceptance nevertheless remains open because source inspection is not a substitute for deployed PostgreSQL evidence. The following checks remain required:

1. On PostgreSQL 16, confirm migration 0021 is applied and its postcondition completed successfully; enumerate every tenant-owned relation and verify RLS and FORCE RLS.
2. Capture actual role attributes, role memberships, ownership, BYPASSRLS status, table/column/sequence ACLs and SECURITY DEFINER ownership/search_path/EXECUTE grants from the target Staging catalog.
3. As the least-privilege API/runtime roles, attempt forged-GUC reads and writes without signed context; verify denial or zero-row visibility.
4. Verify a valid signed context permits access only to its tenant, including after rollback and pooled-connection reuse.
5. Inspect partitioned relations and inherited/attached policies, and retain the SQL query output, PostgreSQL version, exact commit, test logs and artifact hashes.

**Status:** source-level RLS rewrite is present; deployed ACL/catalog verification and independent Security/Database review remain outstanding. P5 is not accepted.


## 13. PostgreSQL 16 recovery artifact verification — 2026-12-28

Two recovery artifacts produced by the same P4 database-backed-series-rights branch head `57510291bc009967d9e47760f3d429d0c999af7f` were downloaded and independently inspected as ZIP/JSON files.

| Workflow run | Artifact ID | ZIP SHA-256 | Metrics JSON SHA-256 |
|---|---:|---|---|
| `52257885488` (push) | `18033994127` | `f35473863562fab7fa33b013a2dcb49d591d32a864fc0920a866f61b2a6b0b9b` | `0285fd1069f590a97ea22cf7d7196fd5c0a13238ae3398914d95486cf6583a47` |
| `52257919404` (pull request) | `18034571647` | `829c49727898475f108010e5643d3763f512cbd5e34b887473424d466977c4fd` | `09828be7b4fdcada5943ef4d1ab2813c13997ba6b5cab7578718bfaa052a320d` |

Both artifacts contain `postgres16-recovery-metrics.json`. Both report PostgreSQL `16.16`, successful logical custom-archive restore validation, and successful physical base-backup/WAL PITR promotion and query validation.

| Metric | Run `52257885488` | Run `52257919404` |
|---|---:|---:|
| Logical restore duration | 0.059658 s | 0.095645 s |
| Logical restored rows | 1 | 1 |
| Base backup size | 40,401,472 bytes | 40,401,472 bytes |
| Archived WAL segments | 4 | 4 |
| Base backup manifest verified | yes | yes |
| PITR data-loss window (synthetic target) | 0.198832 s | 0.274268 s |
| Recovery start to queryable DB | 0.875663 s | 1.129584 s |
| Restored markers | A, B | A, B |
| Excluded marker at target | C | C |

**Evidence boundary:** these are ephemeral synthetic CI drills. The JSON explicitly states that the logical backup test does not measure RPO; the PITR RPO window is a synthetic point-in-time target, not a production SLA; the RTO excludes remote backup retrieval and production KMS. The artifacts do not establish external backup durability, key recovery, production RPO/RTO, or an independent restore witness.

## 14. ACL and membership-recovery source review — interim

The following migrations were inspected directly on `main`: `0020_stage5_security_definer_acl.sql`, `0021_authenticated_tenant_context.sql`, `0022_validated_outbox_audit_transitions.sql`, `0023_stage5_tenant_context_hardening.sql`, `0034_governed_membership_lifecycle.sql`, `0035_governed_membership_changes_recovery_appeal.sql`, and `0036_identity_session_retention_guard.sql`.

Source-level observations:
- The inspected SECURITY DEFINER routines use fixed `search_path` settings and explicit PUBLIC EXECUTE revocation; application-facing membership/recovery functions grant EXECUTE to the scoped API runtime role, while the session cleanup routine is granted to the operations runtime role.
- Outbox transition/audit and membership lifecycle evidence have database-enforced append-only or guarded-transition mechanisms.
- Membership role changes use a versioned request, expiry, an active role-policy version, canonical decision digest verification, and a distinct active administrator as approver. Self-approval and stale membership versions are rejected.
- Recovery/appeal submission stores evidence digests. Human review requires an eligible administrator distinct from the requester. A positive recovery review does not itself reinstate membership; reinstatement uses the separate dual-control governance request path.
- Session cleanup is bounded, tenant-scoped, requires an enabled approved versioned retention policy, and writes cleanup audit evidence. No default retention duration is invented.

Review note: `approve_membership_governance_request(uuid,text)` validates that the caller-supplied digest parameter has length 64, then independently recomputes and validates the stored request digest; the supplied parameter is not compared with that recomputed digest. This is an API-contract/defense-in-depth issue to clarify with a focused test or signature cleanup, not evidence by itself of a privilege bypass.

**Unresolved P5 evidence:** no live Staging PostgreSQL catalog snapshot has been supplied or inspected. Actual deployed role membership, ownership, BYPASSRLS, table/column/sequence ACLs, migration history, partition policies, and external restore witness remain unverified. These gates keep P5 open; source review and CI drills are not independent production acceptance.


## 15. Current-main PostgreSQL 16 recovery and ACL CI checkpoint — 2026-12-28

- PR #387 exact head at this checkpoint: `7d7fe20f7c7f24b38c761643336e48576f7320e2`.
- PostgreSQL 16 workflow run `52259608371` completed successfully. Artifact `18036745179` was downloaded; ZIP SHA-256 `d80b78e9fecea3a5a871145fedd54ca62c071827e3e87f328804a7a1fa165612` matches the GitHub artifact digest. The extracted metrics JSON SHA-256 `27b4009a439bceb89e8c6c5bb4dd85302b24c778079b8279e0d10110b1e49f24` matches its adjacent `.sha256` file.
- PostgreSQL 16.16 recovery metrics: 78 passed, 0 failed; 1,240 successful benchmark events; 49.582843 events/sec; 593,639 instrumented operations; 20 expected negative-path outcomes; zero unexpected operational errors; zero test failures.
- Event claim-to-ACK P50/P95/P99: 70.518441 / 802.054221 / 1213.017799 ms. Pool wait P50/P95/P99: 0.007246 / 0.009375 / 0.023522 ms. Lease takeovers: 27; replays: 7; retries: 4; duplicate suppression: 1 Outbox enqueue + 7 Inbox consumer suppressions.
- PostgreSQL integration, NEXORA CI, Security Checks, OIDC/JWT, Browser E2E, Local R2, S3-compatible backup integration and ephemeral worker staging smoke workflows also completed successfully on this PR head.
- The PostgreSQL 16 recovery job is synthetic CI evidence. The event-rate and latency figures are not production performance claims; the test does not establish production RPO/RTO, remote backup durability, KMS key recovery or an independent restore witness.

**P5 decision:** CI source-level evidence is green for this documentation correction. P5 remains OPEN / NOT ACCEPTED because no deployed Staging catalog/ACL snapshot or independent Security/Database/Operations witness has been reviewed.


## 16. P5 continuation — read-only PostgreSQL 16 catalog audit — 2026-12-31

**Audit branch:** `audit/p5-tenant-isolation-integrity-2026-12-31`  
**Base main SHA:** `aec7392cd9d9d7de43ff2cbaa9e51ae52b884d77`  
**Workflow:** [P5 Tenant Isolation Catalog Audit — run 52926424146](https://github.com/blindmoon2020/NEXORA/actions/runs/52926424146)

### New audit tooling

- Added `ops/staging/free/p5_catalog_audit.py`, a read-only PostgreSQL catalog collector. It emits no passwords, DSNs, secrets or tenant business rows.
- Captures PostgreSQL version/database/audit role, four runtime-role attributes, role memberships, every `nexora` tenant-owned table, RLS policies and expressions, SECURITY DEFINER function owners/settings/EXECUTE grants, triggers, and runtime table grants.
- Automated invariants fail closed when a runtime role is missing, SUPERUSER/BYPASSRLS/INHERIT is enabled, a runtime role has a role membership, a tenant-owned table lacks ENABLE+FORCE RLS or a policy, a runtime role owns a tenant table, or a policy still relies on the mutable legacy tenant GUC.
- Added a dedicated PostgreSQL 16.16 workflow and integration test. The test applies the reviewed staging role script only to an ephemeral CI database, then collects a catalog snapshot.

### Verified synthetic PG16 result

- P5 catalog workflow: **success**.
- Test: **1 passed in 0.79s**.
- PostgreSQL: **16.16**.
- Tenant-owned tables inspected: **37**.
- RLS policies inspected: **37**.
- SECURITY DEFINER functions inventoried: **30**.
- Triggers inventoried: **51**.
- Runtime-role memberships: **0**.
- Automated invariant findings: **0**.
- Evidence artifact ID: `18313611878`.
- Artifact ZIP SHA-256: `5a69bff061652a8ef12e443562032b7a277dbcd48fa16d9d1f15789cef2e0b91`.
- Catalog JSON SHA-256: `b3e913acf60a394232af6a800bc4d5034ad51f7da9011c4a6cfee8bd23249fc1`.

### Evidence boundary and next audit work

This is a reproducible catalog check against an ephemeral PostgreSQL 16.16 database after repository migrations and the staging role script. It is **not** a deployed Staging catalog snapshot, a two-tenant attack simulation, a privileged-host threat test, or an independent Security/Database review.

Next source/audit tasks:
1. Review all 30 inventoried SECURITY DEFINER functions for fixed search_path, owner, PUBLIC EXECUTE, and role-specific grants; record exceptions and remediate only demonstrated gaps.
2. Expand the tenant-table inventory to protected/private schemas and partition-child access boundaries; distinguish private owner-only metadata from public tenant relations.
3. Run explicit two-tenant read/write denial tests and forged/missing/expired context tests under the actual least-privilege API/runtime roles, including pooled connection reuse.
4. Extend the P5 evidence run to Outbox lease fencing, stale-token rejection, audit-chain append/replay/tamper, and crash/recovery on PostgreSQL 16.
5. Obtain a deployed Staging catalog/ACL snapshot and independent Security and Database/Operations review.

**P5 remains OPEN / NOT ACCEPTED.** Zero findings in this narrow automated invariant set do not constitute full tenant-isolation acceptance or independent review. P2/P3 production acceptance gates remain open. P4's atomic public-series path has exact-head CI and PG16 end-to-end evidence in PR #426, but P4 itself remains OPEN / NOT ACCEPTED pending legal rights, independent review and off-host audit anchoring. No upstream gate is waived by this P5 branch.


## 17. Expanded P5 catalog audit — private tenant metadata and SECURITY DEFINER ACLs — 2026-12-31

The catalog collector was expanded to include private-schema tenant metadata and enforce additional function/ACL invariants.

**Latest tested code head:** `8ec2ab758b56eb1036c8201e4a4ce18ce01beb67`  
**Workflow:** [P5 Tenant Isolation Catalog Audit — run 52927052280](https://github.com/blindmoon2020/NEXORA/actions/runs/52927052280)

Verified on PostgreSQL 16.16:
- **37** tenant-owned relations in `nexora`: all ENABLE RLS, FORCE RLS, and have at least one policy.
- **10** private-schema tenant metadata tables inventoried: no runtime role owns them and no runtime role has direct table grants.
- **30** SECURITY DEFINER functions inventoried: all have a pinned `search_path` beginning with `pg_catalog`; none grants EXECUTE to PUBLIC; none is owned by an application/runtime role.
- **51** triggers inventoried.
- **0** runtime-role memberships.
- **0** automated invariant findings.
- Integration test: **1 passed in 0.88s**.
- Evidence artifact ID: `18313693524`.
- Artifact ZIP SHA-256: `326272a79bb4f152d01f0b820550e141fdfac41393366f3909a1421bccf14745`.
- Catalog JSON SHA-256: `c6f4c4daf74216d3531734808beba9d8047fa3fa7844fda85d2b19f5ca07e11e`.

This closes only the current automated catalog-invariant check on an ephemeral CI database. It does not verify every SECURITY DEFINER function's business logic, dynamic SQL safety, every trigger's transition semantics, actual deployed role state, two-tenant adversarial access, or independent review. The next P5 work remains the adversarial two-tenant and connection-pool context tests, Outbox/audit-chain fault and replay tests, and review of function/trigger logic. P5 remains OPEN / NOT ACCEPTED.


## 18. P5 dedicated two-tenant adversarial gate — 2026-12-31

**Tested commit:** `de1ece59ac32ba926befa8a40457647950c4f909`  
**Workflow:** [P5 Tenant Isolation Catalog Audit — run 52933088588](https://github.com/blindmoon2020/NEXORA/actions/runs/52933088588)

The dedicated P5 PostgreSQL 16.16 workflow now executes the two-tenant adversarial cases together with the read-only catalog audit, rather than running only the catalog snapshot test.

Verified tests:
- `test_migration_applies_and_rls_isolates_tenant_rows`: Tenant A sees only A's portfolio/market observations; a cross-tenant insert is rejected by PostgreSQL RLS.
- `test_missing_tenant_context_fails_closed`: runtime role sees no tenant rows without a verified context.
- `test_postgres_portfolio_store_and_api_are_tenant_isolated`: authenticated portfolio API pagination remains tenant-scoped.
- `test_approval_rls_hides_other_tenant_approval`: approvals belonging to another tenant are not visible.
- `test_tenant_context_key_material_cannot_be_reused_across_tenants`: Tenant A's key cannot authenticate Tenant B's context; database uniqueness rejects key reuse.
- `test_postgres16_p5_catalog_audit_enforces_tenant_rls_and_runtime_role_baseline`: catalog invariant check.

**Result:** 6 passed in 1.08s on PostgreSQL 16.16; workflow and NEXORA CI succeeded. The expected negative-path database errors in the logs correspond to rejected cross-tenant writes, invalid context assertions and duplicate key material, not unexpected operational failures.

Evidence artifact:
- Artifact ID: `18316670938`.
- Artifact ZIP SHA-256: `7b91d823718f972b744fe6a1868150a9edd2379a70e9b7aae547e4f64fb6e34a`.

## 19. P5 Crash/Recovery evidence cross-reference — 2026-12-31

**PostgreSQL 16 worker recovery workflow:** [run 52927314069](https://github.com/blindmoon2020/NEXORA/actions/runs/52927314069)

- **78 passed, 0 failed** in 637.53 seconds.
- Covered process SIGKILL during claim/consumer/ACK boundaries, transaction rollback, lease reclaim and stale-token fencing, replay/idempotency, database restart, backend termination/reconnect, tenant-context clearing/reuse, multi-tenant worker-pool concurrency and recovery.
- The 10-minute tenant-context pool soak recorded 574,449 successful operations, 0 failed operations and 0.0 error rate (synthetic CI measurement).
- Recovery metrics JSON SHA-256: `7d21d0dcfdc0d78a1e65970aa858e9ebd8605893b2e510338cab7f36d13a086b`.
- Artifact ID: `18315020769`.

**Evidence boundary:** these results are reproducible ephemeral PostgreSQL 16 CI tests. They do not establish deployed Staging configuration, production availability/RPO/RTO, external durability, or independent Security/Database/Operations acceptance. Review of SECURITY DEFINER business logic and Trigger transition semantics, deployed catalog/ACL evidence, and independent review remain open. P5 remains OPEN / NOT ACCEPTED.


## 20. P5 SECURITY DEFINER search-path schema trust gate — 2026-12-31

**Tested commit:** `81f3b9d0b264bde43fa6e2323466debcd9ed4513`  
**Workflow:** [P5 Tenant Isolation Catalog Audit — run 52933883299](https://github.com/blindmoon2020/NEXORA/actions/runs/52933883299)

The catalog collector now records schema owners and CREATE grantees for non-system schemas. For each SECURITY DEFINER function it resolves every schema in the configured `search_path` after `pg_catalog` and fails closed if a schema is missing, owned by a runtime role, or grants CREATE to PUBLIC or an application runtime role. This closes a blind spot in the earlier check, which verified only that the first search-path entry was `pg_catalog`.

Negative-path unit coverage:
- PUBLIC CREATE on a referenced schema is rejected.
- Runtime-role CREATE grants are rejected.
- Runtime-role schema ownership is rejected.
- Unresolved search-path schemas are rejected.
- A pinned path to a non-writable schema is accepted.

**Result:** 12 passed in 0.70s on PostgreSQL 16.16; dedicated P5 workflow and NEXORA CI succeeded; catalog evidence SHA verification succeeded; 0 automated invariant findings. The 12 tests comprise the six P5 database adversarial/catalog tests and six SECURITY DEFINER search-path invariant tests.

- Evidence artifact ID: `18317650583`.
- Artifact ZIP SHA-256: `85bb6061270fefa9846ce9a99bd105e4aecef4616acfcea790ae3e0e0d5d2cbe`.
- Catalog snapshot schema version: 2.

**Scope:** This is catalog-level validation of search-path schema trust and CREATE grants. It does not replace manual review of all 30 function bodies, dynamic SQL at migration time, trigger transition semantics, all table/column/sequence ACLs, or deployed Staging state. P5 remains OPEN / NOT ACCEPTED.


## 21. P5 forged and expired tenant-context rejection — 2026-12-31

**Tested commit:** `6945b9ff44e1972c5781f1ae34225def6798709a`  
**Workflow:** [P5 Tenant Isolation Catalog Audit — run 52934854325](https://github.com/blindmoon2020/NEXORA/actions/runs/52934854325)

Two additional adversarial cases are now part of the dedicated PostgreSQL 16 gate:
- `test_forged_legacy_tenant_guc_does_not_authorize_rls`: setting the compatibility `nexora.tenant_id` GUC to a real tenant UUID without a signed transaction-bound context still returns no tenant rows.
- `test_expired_tenant_context_assertion_fails_closed`: a correctly signed context issued outside the database's 60-second freshness window is rejected.

**Result:** 14 passed in 0.96s on PostgreSQL 16.16; all focused two-tenant, missing/forged/expired context, catalog and SECURITY DEFINER search-path tests passed. Catalog output: 37 tenant-owned relations, 37 RLS policies, 10 private tenant tables, 30 SECURITY DEFINER functions, 51 triggers, 0 runtime-role memberships and 0 automated invariant findings.

- Evidence artifact ID: `18317900734`.
- Artifact ZIP SHA-256: `b81c161fba5f4de0bc382b8478199f8b492f478e2205f322dfa7d6231ca00ef2`.

This closes the focused synthetic CI cases for missing, forged legacy-GUC and expired signed context. It does not prove deployed Staging behavior, compromise of privileged roles, full function/trigger correctness, or independent review. P5 remains OPEN / NOT ACCEPTED.


## 22. Detailed SECURITY DEFINER and Trigger source review — 2026-12-31

See [P5_FUNCTION_TRIGGER_REVIEW_2026-12-31.md](P5_FUNCTION_TRIGGER_REVIEW_2026-12-31.md) for the per-function and per-trigger review matrix.

- Focused P5 PostgreSQL 16.16 run [52954304191](https://github.com/blindmoon2020/NEXORA/actions/runs/52954304191): **25 passed, 0 failed**.
- Live catalog artifact ID `18325888337`; ZIP SHA-256 `0033fa9374c2822f03fcabebb4931267eac8bef15f89758d28131851618617e8`; catalog JSON SHA-256 `fdc237180b16c21595cd0c8e4fba85565cfac5ba9924b29f46e4a20585163771`.
- PostgreSQL 16.16 snapshot: 37 tenant relations with 37 RLS policies; 10 private tenant metadata tables; 30 active SECURITY DEFINER functions; 50 application triggers; 28 distinct trigger functions; 6 SECURITY DEFINER trigger functions; 0 runtime-role memberships; 0 automated findings.
- All 30 active SECURITY DEFINER definitions have pinned search_path, no PUBLIC EXECUTE, no runtime owner, no dynamic SQL and no mutable legacy tenant GUC use.
- All 50 triggers are enabled; all trigger functions are in trusted application schemas. Catalog now captures full function and trigger-function definitions.
- Removed the test-only tenant-key provisioning trigger/function from fixture teardown; the previous 51 count included this test-only trigger.
- Hardened paper-account initialization actor/scope, paper-fill scope, membership audit writer tenant/actor binding, and paper lifecycle event actor binding. Added PostgreSQL regressions for each. Added a negative database test confirming a fill without the signed `paper_order:fill` scope is rejected.
- Read-only context key lookup by both key_id and tenant_id is covered with a shared-key-id/two-tenant regression.

**P5 remains OPEN / NOT ACCEPTED.** The full PostgreSQL 16 crash/recovery rerun is separate and still pending; Staging evidence, external immutable audit anchoring and independent review remain required.


## 23. Full PostgreSQL 16 Crash/Recovery rerun — 2026-12-31

- The first full PR-code run [52954087049](https://github.com/blindmoon2020/NEXORA/actions/runs/52954087049) completed **75 passed / 3 failed** in 651 seconds.
- All three failures were paper-order lifecycle event fixtures whose actor_subject values did not match the signed tenant-context subject after the new database trigger guard was introduced. The guard was retained; test fixtures were corrected to use the configured signed subject `outbox-test-service`.
- The clean P5 catalog workflow separately passed [52956697287](https://github.com/blindmoon2020/NEXORA/actions/runs/52957710133): **29 passed**, post-teardown catalog artifact verified, 50 triggers, 30 SECURITY DEFINER functions, 28 trigger functions and zero automated findings.
- Full PostgreSQL 16 reruns after fixture correction are queued: [52956697493](https://github.com/blindmoon2020/NEXORA/actions/runs/52956697493) and latest-head [52957108037](https://github.com/blindmoon2020/NEXORA/actions/runs/52957108037).

**No current-code Crash/Recovery pass is claimed yet.** P5 remains OPEN / NOT ACCEPTED pending successful rerun, Staging evidence, external audit anchoring and independent review.
