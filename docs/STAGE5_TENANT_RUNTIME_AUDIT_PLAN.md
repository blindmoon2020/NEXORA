# Stage 5 — Tenant Isolation, Runtime Permissions and Audit Integrity

**Final status: COMPLETE — repository implementation and CI-verifiable engineering scope.** Production deployment, independent sign-off and external trust-boundary controls remain open. No source-line coverage percentage is claimed because no coverage report was generated.

Final verified main commit: b88447c6bcb09f5bb1333c658a6932c02bb634f7.

## Threat model and acceptance boundary

Stage 5 treats a compromised shared application database credential as capable of arbitrary SQL under its granted runtime role. The controls must not depend on the caller voluntarily preserving a tenant GUC, supplying an honest audit payload, or refraining from direct state updates.

The database superuser, database host administrator and compromise of the trusted tenant-context signing service remain privileged trust boundaries. Production controls for those boundaries require independent KMS/HSM custody, database administrator separation, monitored key rotation and externally anchored audit evidence.

## Baseline findings

| ID | Severity | Finding | Remediation |
|---|---|---|---|
| ST5-001 | High | Caller-mutable nexora.tenant_id GUC could be changed by a shared runtime SQL role and alter RLS visibility. | Replace every tenant policy with a protected backend/transaction-bound signed context. |
| ST5-002 | High | Runtime role could insert a forged delivered audit entry while the outbox event remained pending. | Remove direct audit INSERT and append audit only from validated database state-transition triggers. |
| ST5-003 | Medium/High | Worker and operations roles had broader-than-needed UPDATE permissions. | PR #205 reduced grants; Stage 5 adds database-enforced transition checks. |
| ST5-004 | Medium | SECURITY DEFINER routines must not be executable by PUBLIC or run with mutable search paths. | Existing ACL migration plus Stage 5 regression checks. |
| ST5-005 | High, external | A hash chain stored only in the same database is not tamper-proof against database superuser/schema-owner compromise. | Requires independent signing custody and off-database immutable/WORM anchoring. |

## Acceptance work packages

1. **Tenant inventory and RLS completeness**
   - Inventory every tenant-owned relation and every policy.
   - Require ENABLE and FORCE ROW LEVEL SECURITY for every tenant-owned table.
   - Reject policies or SECURITY DEFINER functions that use caller-mutable tenant GUC as an identity proof.
   - Test no-context denial, cross-tenant read/write denial, transaction context switching and GUC spoofing.

2. **Authenticated tenant context**
   - Sign tenant ID, authenticated subject, authorization scopes, backend PID, transaction ID, issue time, nonce and key ID.
   - Verify HMAC-SHA256 inside a SECURITY DEFINER function with fixed search path and a non-login, non-superuser, NOBYPASSRLS owner.
   - Bind context to the current backend and transaction; enforce a short issue-time window and one context per transaction.
   - Keep the private key table inaccessible to runtime and operations roles.
   - Support key provisioning, overlapping rotation and revocation without storing secrets in Git.

3. **Runtime permission separation**
   - Separate NOLOGIN worker, operations and security-owner roles.
   - Require distinct LOGIN identities and SET ROLE membership in deployment.
   - Worker may process outbox/inbox and create quarantine only for a matching terminal dead event.
   - Operations may attest a quarantine release only with a signed subject and outbox:quarantine:release scope.
   - Neither role may insert audit rows or advance the audit sequence.
   - Security owner must remain NOLOGIN, NOSUPERUSER and NOBYPASSRLS.

4. **Database-enforced state transitions and audit**
   - Validate every outbox state transition in PostgreSQL, including lease claim, reclaim, renewal, acknowledgement, retry, dead-letter and release.
   - Append audit rows from a SECURITY DEFINER trigger owned by the dedicated security role.
   - Record session_user as the authenticated database LOGIN actor; keep application worker/subject labels separate.
   - Serialize chain appends per tenant and use versioned, deterministic SHA-256 chain encoding.
   - Keep audit evidence append-only and deny direct INSERT/UPDATE/DELETE/TRUNCATE to runtime roles.
   - Bind quarantine release evidence and authorization scope into the database transition.

5. **Restore and reconciliation**
   - Verify both legacy audit hash version 1 and new database-generated version 2.
   - Compare tenant-scoped outbox/quarantine state, payload digests, audit continuity and sequence state after restore.
   - Fail closed if authenticated tenant context cannot be established.

6. **Adversarial and regression testing**
   - Use PostgreSQL 16 with separate non-superuser LOGIN identities for worker and operations.
   - Test spoofed GUC, invalid/expired/replayed signatures, scope forgery, key rotation/revocation, cross-tenant reads/writes, direct audit forgery, invalid state transitions, stale lease use, direct quarantine release, audit tampering and concurrent chain append.
   - Re-run the complete existing regression, PostgreSQL, security, OIDC/JWT and browser test workflows on the exact PR head.

## Merged implementation baseline

- Migration 0021_authenticated_tenant_context.sql introduces a protected backend/transaction-bound context table, HMAC verification, subject/scope lookups, and migrates existing tenant RLS policies away from the mutable GUC. It also replaces the paper-fill and paper-order lifecycle SECURITY DEFINER trigger functions that previously trusted the GUC.
- src/nexora/security/tenant_context.py signs and establishes the context. PostgresTenantDatabase requires an injected signing key and binds the authenticated principal's subject and scopes. The outbox worker can load its key from a protected file credential.
- Migration 0022_validated_outbox_audit_transitions.sql validates state changes, creates database-generated version-2 audit entries, removes direct audit INSERT and operations outbox UPDATE, validates quarantine inserts, and makes release an atomic scope-bound trigger operation.
- scripts/provision_tenant_context_key.py provisions or revokes key IDs from an administrative shell without printing secrets.
- PostgreSQL outbox tests provision distinct temporary worker and operations LOGIN identities and verify the database LOGIN actor recorded in audit rows.

## Required external controls

- Provisioned, monitored secret manager/KMS/HSM for the tenant-context signing key and independent signer custody.
- Production LOGIN identities, role memberships and credential rotation.
- Real TLS/CA validation, network restrictions, database administrator separation and audit export to independently controlled immutable storage.
- Independent Security, Database and Risk sign-off.
- Production Staging, load/concurrency measurements, incident response and key-compromise drills.

## Measurement rules

- Report exact successful/failed/skipped test counts from exact-head CI.
- Measure source coverage only when an actual coverage report is generated; test pass count is not line coverage.
- Do not claim production security, 99% coverage, regulatory compliance or Live Trading approval from ephemeral CI alone.


## Stage 5 hardening addendum — read-only context and complete relation inventory

Migration `0023_stage5_tenant_context_hardening.sql` extends the signed-context design without weakening the legacy-GUC boundary:

- Every transaction uses a signed assertion in transaction-local GUCs; `verified_tenant_context()` re-verifies its HMAC, backend PID, transaction ID, key status, scopes and canonical payload on every RLS lookup. The original issue-time window is checked when the assertion is established. The transaction-bound assertion remains valid for the duration of a long-running transaction and cannot be replayed into another backend or transaction.
- Normal read-write transactions also record a private `nexora_private.tenant_contexts` row for one-context enforcement and bounded cleanup. REPEATABLE READ READ ONLY restore snapshots cannot insert that row, so they rely on the same cryptographically verified assertion without a database write. A forged or replayed assertion returns no tenant context.
- Completed read-write context rows are pruned in bounded batches using PostgreSQL transaction status, preventing unbounded context-table growth.
- The `nexora.tenants` registry itself now has ENABLE + FORCE RLS and a signed-context tenant policy. It is included in the tenant-owned relation inventory.
- Migration 0023 rewrites any remaining application routine that reads the legacy mutable `nexora.tenant_id` GUC, then fails migration if any such routine remains.
- Scope arrays are canonicalized with PostgreSQL `COLLATE "C"`, matching Python's deterministic code-point ordering before HMAC signing; locale-dependent database collation cannot change the signature payload.
- SECURITY DEFINER search paths are pinned without the `public` schema; helper execution is not granted to PUBLIC. Runtime roles cannot CREATE objects in trusted application schemas.
- Regression inventory now covers every permissive RLS policy, tenant-data views (security-invoker required), materialized-view runtime access, role membership direction, SECURITY DEFINER owner flags, and direct audit INSERT/UPDATE/DELETE/TRUNCATE/sequence privileges.

### Identity and key-custody boundary

The signed tenant context proves that a trusted NEXORA signer authorized a tenant/subject/scope assertion for this exact PostgreSQL transaction. It is **not** a substitute for user authentication or tenant-membership verification. The API `AuthenticationBoundary` must validate token signature, issuer, audience, expiry, subject and active tenant membership before it asks the signer to issue the context.

The current PostgreSQL HMAC verifier protects against ordinary runtime roles that cannot read the private key table. A database superuser/administrator can read that shared secret and forge a context. The CI key is synthetic; before any customer-data deployment, production key custody must move to a separately controlled KMS/HSM or an asymmetric signing/verification design in which the database does not store the signing secret. Independent Security approval is required.

### Audit evidence boundary

The PostgreSQL 16 transition trigger remains the sole normal application append path for outbox audit version 2. It derives audit facts from validated row transitions and records the database LOGIN actor separately from application worker/subject labels. Restore verification checks both hash versions and chain continuity. This protects against compromised ordinary runtime roles; it does not make same-database audit rows immutable against a superuser or database administrator. Independent off-database immutable anchoring and KMS/HSM custody remain production gates.

### Read-only restore integration

The PostgreSQL backup/restore integration test now provisions the complete migration set in an isolated source database, captures a signed tenant snapshot under a real REPEATABLE READ READ ONLY transaction, restores the custom archive into a separate database, verifies the signed tenant digest, and detects same-row-count tampering after restore. The test does not use a mutable tenant GUC as an identity substitute.

**Historical checkpoint:** this was the status before PR #210 and #211. Final exact-head and post-merge CI evidence is recorded in the closure section below.


## Stage 5 adversarial runtime-role audit — 2026-12-13

The merged implementation was re-audited against effective PostgreSQL permissions, not only migration text. The following additional tests are added on `security/stage5-runtime-role-adversarial-audit`:

1. **Tenant registry RLS completeness:** the dynamic tenant-owned relation inventory now includes `nexora.tenants` instead of excluding it. Every tenant-id relation must have ENABLE + FORCE RLS and tenant-scoped permissive policies.
2. **Private context confidentiality:** all three runtime roles (`nexora_runtime`, `nexora_operations_runtime`, `nexora_api_runtime`) are tested with actual SELECT attempts and catalog privilege checks against `tenant_context_keys` and `tenant_contexts`.
3. **Audit immutability as SQL behavior:** each runtime role is tested against direct INSERT, UPDATE, DELETE, TRUNCATE, `nextval` and `setval` on the outbox audit chain. The same UPDATE/DELETE/TRUNCATE and sequence advancement denials are exercised across the complete append-only evidence table inventory, including paper fills/accounting, model decisions, backup/restore and research evidence.
4. **Role-escalation resistance:** each runtime role must be unable to `SET ROLE nexora_security_owner` or `SET SESSION AUTHORIZATION nexora_security_owner`.
5. **Application boundary under an actual LOGIN:** PostgreSQL 16 tests now run `PostgresTenantDatabase` through a distinct `nexora_api_ci` LOGIN identity that can only assume `nexora_api_runtime`. The test verifies session_user/current_user and non-superuser/NOBYPASSRLS flags, then performs authenticated tenant reads and negative cross-tenant writes.
6. **Signed assertion tampering:** under that real API role, tests alter the signed tenant, subject, scope and signature GUCs while retaining the original signature. The database must return no tenant context, no scope and no visible tenant rows.

### Exact evidence boundary

These are PostgreSQL 16 service-container integration tests and CI role identities, not deployed customer identities or a live Staging database. The test HMAC key is synthetic. Production key custody, real IAM/LOGIN identities, DB administrator separation and off-database immutable audit anchoring remain external gates. A same-database hash chain cannot protect against a privileged database superuser or administrator.

**Historical checkpoint:** exact-head CI was pending at this point; PR #210 and PR #211 subsequently passed and merged. See final closure below.


## Stage 5 — one-shot READ ONLY context and operator audit tooling (2026-12-13)

- PR #210 merged a new PostgreSQL migration 0024. It wraps the previously reviewed signed-context establishment function with a transaction-level advisory-lock marker derived from the actual backend PID and xid8. The lock survives clearing mutable custom GUCs and is released only at transaction end. The wrapper preserves the original function's validation and fails closed on a second context establishment.
- A real PostgreSQL 16 READ ONLY transaction test establishes tenant A, clears both assertion/signature GUCs, attempts a valid signed tenant B/admin-scope context, verifies SQLSTATE 25001, and restores only the original tenant A assertion. The test passed in PostgreSQL Integration.
- PR #210 also added actual LOGIN-based role escalation tests for API, Worker and Operations identities; all three cannot SET ROLE or SET SESSION AUTHORIZATION to nexora_security_owner.
- PR #211 added a read-only catalog/ACL audit script, operator runbook, and a non-superuser integration test proving the script passes on the reviewed schema and detects a dangerous audit UPDATE grant. Exact-head CI passed 7/7.

**Final status:** Stage 5 repository implementation and CI-verifiable engineering scope are complete. The read-only audit tool is not a substitute for deployed Staging or independent review. Production KMS/HSM custody, externally anchored immutable audit, TLS/ingress, real IAM/LOGIN management, monitoring, and independent Security/Database/Risk sign-off remain external gates. No source-line coverage percentage is claimed; only measured test results and explicit acceptance cases are reported.


---

## Final Stage 5 closure — 2026-12-13

**Disposition: CLOSED for repository implementation and CI-verifiable engineering behavior.** This does not certify Production Readiness, regulatory compliance, or permission to enable Live Trading.

### Merged implementation

| PR | Scope | Result |
|---|---|---|
| [#205](https://github.com/blindmoon2020/NEXORA/pull/205) | Initial runtime ACL, RLS and adversarial baseline | Merged |
| [#207](https://github.com/blindmoon2020/NEXORA/pull/207) | Signed transaction-bound tenant context and DB-enforced audit transitions | Merged |
| [#210](https://github.com/blindmoon2020/NEXORA/pull/210) | Adversarial runtime role checks, read-only context one-shot fix and complete audit mutation tests | Merged |
| [#211](https://github.com/blindmoon2020/NEXORA/pull/211) | Read-only PostgreSQL catalog/ACL audit tool and drift-detection integration test | Merged |

### Acceptance matrix

All nine repository-level acceptance groups have implementation and CI evidence:

1. **Tenant inventory/RLS:** every tenant_id relation, including nexora.tenants, has ENABLE + FORCE RLS and tenant-context-bound permissive policies.
2. **Signed identity context:** tenant, authenticated subject, scopes, backend PID, transaction ID, issue time, nonce and key ID are HMAC-verified inside PostgreSQL; legacy mutable tenant GUCs are not trusted.
3. **One context per transaction:** migration 0024 uses a PostgreSQL transaction-level advisory lock so clearing custom GUCs cannot replace the context in a READ ONLY transaction. Negative test confirms SQLSTATE 25001 on a second tenant/elevated-scope assertion.
4. **Runtime role separation:** worker, operations, API and security-owner roles are NOLOGIN/NOSUPERUSER/NOBYPASSRLS/NOINHERIT capability roles. Separate non-superuser LOGIN identities are exercised; role/session-authorization escalation is denied.
5. **Least-privilege ACLs:** worker and operations UPDATE column allow-lists are exact; private tenant-context key/assertion storage is inaccessible to all runtime roles.
6. **Database-enforced outbox transitions:** invalid state changes, stale lease operations, unauthorized quarantine release and forged audit payload paths are rejected by PostgreSQL triggers/privileges.
7. **Append-only audit/evidence:** runtime roles cannot directly INSERT/UPDATE/DELETE/TRUNCATE protected audit/evidence tables or advance their sequences. Audit version 2 is generated from validated state transitions; restore verification checks chain continuity.
8. **Restore and reconciliation:** PostgreSQL 16 backup/restore and WAL/PITR integration tests cover tenant-scoped outbox/quarantine state, audit continuity and tamper detection.
9. **Operational audit:** ops/staging/free/audit-runtime-security.sql performs a READ ONLY catalog/ACL audit under a separate non-superuser LOGIN. Its integration test proves both a clean pass and fail-closed detection after an unsafe UPDATE grant is injected.

### Exact CI evidence

- PR #210 exact tested head: 3e50eef2c65e26350d470356ebd5d64e80800a31; all seven required checks completed successfully.
- PR #211 exact tested head: 476fbbfbe74ae93477e2ca944e793913efe5b9fe; all seven required checks completed successfully: NEXORA CI, portfolio optimizer, Browser E2E, PostgreSQL Integration, PostgreSQL 16 Integration, Security Checks and OIDC/JWT Verification.
- PR #211 NEXORA CI: **934 passed, 131 skipped**. Skipped tests are not counted as passed.
- Post-merge main commit b88447c6bcb09f5bb1333c658a6932c02bb634f7: NEXORA CI, PostgreSQL Integration, PostgreSQL 16 Integration, Security Checks and OIDC/JWT Verification all completed successfully.
- The PostgreSQL 16 workflows used real service containers and separate CI LOGIN identities. These are repeatable CI integration tests, not customer production infrastructure.

### External production gates — still open

1. Production KMS/HSM or independently controlled asymmetric signing/key custody; CI HMAC keys are synthetic.
2. External immutable/WORM audit anchoring and separation from database administrators. A same-database hash chain cannot withstand a privileged DBA/superuser.
3. Real production IAM/LOGIN identities, credential rotation and access reviews.
4. Real TLS/CA validation, ingress/WAF/network restrictions and database administrator separation.
5. Persistent Staging with customer-data isolation, load/failover and physical infrastructure failure drills.
6. Metrics, alert routing, on-call ownership, incident response and key-compromise/revocation drills.
7. Independent Security, Database and Risk sign-off.

### Completion boundary

- **Stage 5 repository/CI engineering:** complete; 9/9 acceptance groups have evidence.
- **Source-line coverage:** not measured; no 99% line-coverage claim.
- **Production infrastructure/security certification:** not complete because the external gates above are not provisioned or independently witnessed.
- **Execution policy:** Paper Trading only. Live Trading remains disabled pending independent validation and human approval.
