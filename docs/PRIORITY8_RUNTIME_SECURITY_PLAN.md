# Priority 8 — Runtime & Security

**Status:** engineering foundations are implemented and automated controls are expanding; independent staging and provider-backed operational acceptance remain open.  
**Safety:** paper-only. No production KMS credentials, broker credentials or live trading path are enabled.

## Verified engineering foundations

1. **Tenant database boundary:** `PostgresTenantDatabase` authenticates token claims and tenant membership, starts tenant-scoped transactions and sets transaction-local `nexora.tenant_id`. PostgreSQL migrations enable and FORCE RLS on tenant-owned tables.
2. **Runtime-role tests:** `tests/test_phase11_runtime_role.py` dynamically enumerates tenant-owned relations and verifies forced RLS, a NOLOGIN/NOSUPERUSER/NOBYPASSRLS/NOINHERIT test role, no table ownership or role memberships, and denied DELETE on append-only evidence.
3. **Outbox audit:** migration 0013 adds forced RLS to `transactional_outbox` and `outbox_audit`; the audit table is append-only and hash-linked. Phase 11 runtime-role tests now include `outbox_audit` in DELETE-denial coverage.
4. **API controls:** request validation, bounded pagination, shared tenant rate limits, authentication scopes and correlation identifiers are implemented and tested.
5. **Managed signing:** `security/signing.py` defines a provider-neutral KMS/HSM boundary with non-exportable key expectations, lifecycle metadata, rotation and revocation validation. No home-grown production cryptography or local production fallback is used.
6. **Recovery evidence:** `operations/resilience.py` validates backup/restore evidence, integrity and tenant-scope attestations, and calculates measured RPO/RTO from recorded evidence.

## Verified recent evidence

- PR #127 merged: PostgreSQL paper-order creation now checks the durable tenant kill switch under `FOR SHARE` in the same authenticated transaction; missing/active state fails closed.
- Exact-head NEXORA CI: **833 passed, 58 skipped**.
- PostgreSQL Integration, PostgreSQL 16 Integration, Security Checks, Browser E2E and OIDC/JWT Verification all succeeded on the exact PR head.
- PR #124 merged: outbox/audit tables use UUID tenant identity and forced RLS; paper-fill outbox event is committed atomically with accounting.

## Remaining engineering and operational gates

1. **Actual runtime identity:** verify deployed grants and all RLS policies using the real non-owner NOBYPASSRLS application role in isolated Staging, not only disposable CI roles.
2. **Transport and edge:** verify TLS, certificate rotation, HSTS, reverse-proxy trust, request-size limits and rate limits in the deployed topology.
3. **Secrets and key management:** select and approve a KMS/HSM provider; provision tenant IAM, non-exportable keys, rotation, revocation propagation, audit export and disaster recovery.
4. **Backups:** provision encrypted, immutable/off-site backup storage; run independently witnessed restore drills; record manifest verification, tenant-scope verification and measured RPO/RTO.
5. **Operations:** complete SIEM/audit export, alerting, incident response, key compromise, data breach, restore and kill-switch runbooks.
6. **Independent validation:** security architecture review, penetration test, dependency/SBOM review and operational sign-off.

## Acceptance boundary

Passing CI and storing recovery-evidence records do not prove that a production KMS/HSM or encrypted immutable backup provider is configured. No production-readiness or live-trading claim is made until the external gates above are evidenced in Staging and independently reviewed.


## 2026-12-10 — runtime composition and worker controls

PR #153 merged at `e9cb7c5b9c7eef2a060410b9b3ee93a5cbd5f2cf` (tested head `e045fec6e595b89ad25ce3a5dc4cde00da5b3af9`). It adds a PostgreSQL paper-runtime composition root and a per-tenant outbox worker. Each worker connection verifies the effective current role is non-superuser, NOBYPASSRLS, NOINHERIT, has no memberships and owns no tenant tables. PostgreSQL 16 integration tests cover DB-local idempotent processing, handler rollback/retry and the existing process crash/restart lease reclaim suite. DataGateway fail-closed probes were added, but they exercise the in-process provider boundary rather than a deployed edge/API endpoint.

Exact-head PR checks passed: NEXORA CI 852 passed / 86 skipped, Portfolio Optimizer 6 passed, PostgreSQL Integration, PostgreSQL 16 Integration, Security, Browser E2E and OIDC/JWT all successful. Actual staging role credentials, TLS/network topology, deployed worker supervisor, encrypted backup provider, witnessed restore drills and measured RPO/RTO remain external gates. This is not production certification.


## 2026-12-13 — Stage 5 tenant/runtime/audit hardening

PR #205 and PR #207 are merged. The repository now has signed tenant assertions bound to PostgreSQL backend PID and transaction ID, protected from legacy GUC spoofing; tenant RLS policies use verified context; the tenant registry has forced RLS; worker/operations/API roles are separate NOLOGIN/NOBYPASSRLS identities; and outbox state transitions append database-generated version-2 audit rows.

The active Stage 5 adversarial branch adds:
- actual PostgreSQL denial tests for all three runtime roles against private context key/context storage;
- actual denial tests for audit INSERT/UPDATE/DELETE/TRUNCATE and sequence nextval/setval;
- tests that runtime roles cannot assume the security-owner role or alter session authorization;
- a real non-superuser API LOGIN test through PostgresTenantDatabase, including legacy GUC spoofing, signed tenant/subject/scope/signature tampering and cross-tenant write denial;
- complete tenant-table RLS inventory including nexora.tenants.

**Status remains IN PROGRESS until exact-head CI succeeds and any failure is resolved.** Synthetic CI credentials do not prove production IAM or key custody. A same-database hash chain cannot protect against a privileged DBA; independent immutable audit anchoring and KMS/HSM remain external production gates.


## 2026-12-13 — Read-only transaction context and operator audit

PR #210 merged migration 0024, which enforces one signed tenant context per PostgreSQL transaction using a transaction-level advisory lock. This closes the READ ONLY transaction gap where a caller could clear the assertion/signature GUCs and attempt to establish a second tenant context. PostgreSQL 16 integration passed the GUC-clear / second-tenant / elevated-scope negative test.

The API, Worker and Operations service LOGIN identities were tested as non-superuser identities and could not SET ROLE or SET SESSION AUTHORIZATION to nexora_security_owner.

PR #211 adds ops/staging/free/audit-runtime-security.sql and its runbook. The script runs in a READ ONLY transaction and checks effective PostgreSQL role flags/membership options, tenant RLS, signed-context policies, SECURITY DEFINER ownership/search_path/PUBLIC ACLs, private context access, audit and append-only evidence mutation privileges, sequences, and narrow worker/operations UPDATE allow-lists. Its integration test intentionally grants UPDATE on outbox_audit and expects the audit script to fail closed.

PR #211 exact-head CI passed all seven required checks and was merged. The Stage 5 repository/CI engineering scope is complete; production KMS/HSM, external immutable audit anchoring, persistent Staging, TLS/network controls, monitoring, and independent sign-offs remain external gates.


## Stage 5 final engineering disposition — 2026-12-13

PRs #205, #207, #210 and #211 are merged. Nine repository-level acceptance groups now have implementation and exact CI evidence. The final main commit after PR #211 is b88447c6bcb09f5bb1333c658a6932c02bb634f7; all five post-merge workflows passed. PR #211 exact head 476fbbfbe74ae93477e2ca944e793913efe5b9fe passed all seven required checks; NEXORA CI reported 934 passed / 131 skipped.

The operator audit at ops/staging/free/audit-runtime-security.sql is designed to run under a separate non-superuser audit LOGIN in a READ ONLY transaction. Its PostgreSQL integration test proves clean-state acceptance and detection of an intentionally injected audit-table UPDATE grant.

Stage 5 is closed only for repository implementation and CI-verifiable behavior. Source-line coverage was not measured. Production signer/KMS custody, external WORM audit anchoring, persistent Staging, TLS/ingress, real IAM/LOGIN lifecycle, monitoring/incident response, and independent Security/Database/Risk sign-off remain open. Paper Trading only; Live Trading remains disabled.
