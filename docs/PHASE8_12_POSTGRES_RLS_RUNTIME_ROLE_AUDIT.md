# NEXORA Phase 8–12 PostgreSQL Migration, RLS and Runtime-Role Audit

**Audit date:** 2026-12-08  
**Audit base:** `main` after PR #69  
**Audit branch:** `phase9/operational-evidence-guards`  
**Scope:** PostgreSQL migrations 0001–0013, tenant Row-Level Security (RLS), database roles, immutable evidence and application persistence boundaries.  
**Execution safety:** paper-only; no broker/live-trading permissions are introduced.

## Executive result

The migration and runtime-role audit confirms that the platform uses transaction-local tenant context and forced RLS across tenant-owned tables. Phase 12's new accounting tables are included in the dynamic RLS inventory. A separate NOLOGIN function-owner role is used for SECURITY DEFINER accounting functions, with a pinned search path and PUBLIC execution revoked.

The audit also found Phase 9 transition controls that were previously enforced mainly in application code. Migration 0010 adds database-level guards for immutable backup evidence, monotonic kill-switch generations, managed-key lifecycle transitions and evidence-backed reconciliation closure. Migration 0011 makes tenant territory mandatory and blocks rollout if existing tenant records have not been provisioned from authoritative legal/contract evidence.

## Phase-by-phase findings

### Phase 8 — API security and shared rate limiting

- Migration 0005 creates tenant-scoped rate-limit state with ENABLE and FORCE RLS and a policy bound to transaction-local `nexora.tenant_id`.
- `PostgresRateLimitStore.consume` sets tenant context inside a database transaction, uses PostgreSQL's clock rather than trusting caller time for window rollover, and serializes conflicting updates.
- `prune_expired` is tenant-scoped and validates its retention period.
- API security helpers validate tenant identifiers, request size, pagination and correlation identifiers.
- PostgreSQL integration coverage includes concurrent shared-rate-limit updates; the Phase 11 dynamic RLS inventory covers the rate-limit table.

**Remaining external gates:** staging reverse-proxy/TLS/HSTS verification, production identity and grants, institutional load/abuse testing, penetration test and production observability.

### Phase 9 — Operational resilience

- Migration 0006 creates managed-key metadata, tenant kill-switch state, reconciliation breaks and backup/restore evidence; all tenant-owned relations are included in forced RLS.
- `PostgresOperationsStore` uses authenticated `PostgresTenantDatabase.tenant_transaction`, sets transaction-local tenant context and checks action-specific scopes.
- Migration 0010 adds database-level transition guards:
  - backup/restore evidence cannot be updated or deleted;
  - kill-switch state cannot be deleted; each update must increment generation exactly once; resume requires an active halt and a separate clearance digest;
  - managed-key history cannot be deleted; active keys can only transition to retired/revoked with reason and timestamps;
  - reconciliation breaks cannot be deleted or rewritten and can only reach resolved/accepted_risk with a resolution-evidence digest.
- `RecoveryEvidence` requires strict boolean integrity and tenant-scope attestations, but the application does not independently verify the external backup provider or cryptographic manifest. The record is an attestation, not proof of an independently witnessed restore.

**Remaining external gates:** actual KMS/HSM integration, provider retention/immutability evidence, encrypted offsite backups, witnessed restore drills, measured RPO/RTO, staging kill-switch interlock and independent operational sign-off.

### Phase 10 — Point-in-time quantitative research

- Migration 0007 applies ENABLE and FORCE RLS to dataset snapshots, PIT universe membership, corporate-action revisions, experiment registrations and evaluations.
- Immutable triggers protect snapshot, universe, corporate-action and experiment evidence.
- Database checks enforce timestamp ordering, embargo windows, hash formats and distinct independent replication reviewers.
- Phase 10 application code and tests cover as-of selection and source/revision lineage.

**Remaining external gates:** licensed PIT datasets, vendor-specific corporate-action verification, independent quantitative replication, venue-calibrated costs and crisis/liquidity validation.

### Phase 11 — Runtime database security

- `tests/test_phase11_runtime_role.py` dynamically enumerates tenant-owned relations and asserts RLS is both enabled and forced.
- The disposable runtime role is NOLOGIN, NOSUPERUSER, NOBYPASSRLS and NOINHERIT; it owns no tenant tables and has no inherited memberships.
- Actual DELETE statements are rejected for append-only evidence tables, including the Phase 12 accounting evidence and Phase 9 backup/restore evidence.
- New tests verify the Phase 12 function-owner role is non-login/non-privileged/non-inheriting, owns no tables, has no memberships, cannot CREATE in the application schema, and owns only the pinned-search-path SECURITY DEFINER functions. PUBLIC EXECUTE is revoked.

**Remaining external gates:** repeat the checks with the actual staging runtime identity and its effective grants; production IdP, secrets, KMS/HSM and independent penetration testing.

### Phase 12 — Paper accounting and execution

- Migration 0009 creates tenant-isolated accounting accounts, positions, fills and audit tables with forced RLS.
- SECURITY DEFINER functions are owned by `nexora_paper_execution_owner`, a NOLOGIN/NOSUPERUSER/NOBYPASSRLS/NOINHERIT role.
- Function search paths are pinned; PUBLIC EXECUTE is revoked; the integration test grants EXECUTE explicitly to its disposable authenticated test role.
- The function owner has only the required table/sequence privileges, including position INSERT/UPDATE/DELETE needed for atomic position lifecycle.
- SQLite blocks new fills while legacy order fills lack accounting evidence; reviewer-attributed reconciliation requires exact economic-event matching. Hash-chain verification includes accounting-fill coverage. Fill and accounting evidence are append-only and backup/restore is integrity-checked.

**Remaining external gates:** independent code review, actual staging role grants, external immutable/WORM audit storage, encrypted backup and witnessed restore, legacy reconciliation approval for any real historical records.

## Migration and RLS inventory

| Migration | Primary scope | RLS / database controls |
|---|---|---|
| 0001 | Core tenants, portfolios, audit, approvals, paper orders/fills | Dynamic tenant ENABLE/FORCE RLS; immutable audit/model/fill triggers; approval and order transition guards |
| 0002 | Data entitlements | Forced tenant RLS; scope, territory, validity and retention constraints |
| 0003–0004 | Keyset indexes | Query-performance indexes; no policy changes |
| 0005 | Tenant rate limits | Forced tenant RLS |
| 0006 | Resilience, keys, kill switch, reconciliation, backup evidence | Forced tenant RLS; approved-order function |
| 0007 | PIT and research evidence | Forced tenant RLS; immutable evidence triggers |
| 0008 | Entitlement territory and retention | Mandatory entitlement retention; tenant territory field |
| 0009 | PostgreSQL paper accounting | Forced tenant RLS; constrained SECURITY DEFINER owner; PUBLIC execute revoked |
| 0010 | Phase 9 transition hardening | Immutable backup evidence; kill-switch, key lifecycle and reconciliation transition guards |
| 0011 | Tenant territory provisioning | NOT NULL territory; migration fails if authoritative territory is missing |

| 0012 | Existing tenant/control-state migration | Versioned schema prerequisite for current outbox migration |
| 0013 | Transactional outbox and paper-fill event integration | Forced tenant RLS; append-only outbox audit; constrained SECURITY DEFINER trigger on paper_fills |

### Migration 0013 outbox controls

- `transactional_outbox` uses UUID tenant identity, a tenant/event composite primary key and forced RLS.
- `outbox_audit` is tenant-scoped, hash-linked and protected against UPDATE/DELETE; Phase 11 runtime-role tests now include it in append-only privilege denial checks.
- Migration 0013 adds a SECURITY DEFINER trigger owned by the constrained `nexora_paper_execution_owner` role. It emits `paper.fill.recorded` inside the same transaction as the existing paper fill/accounting function.
- PostgreSQL 16 integration tests verify one event for concurrent duplicate fills and rollback on conflicting event identity.

## Findings and closure

1. **Closed in code:** Phase 9 backup evidence mutability and weak state-transition enforcement — migration 0010 plus PostgreSQL integration tests.
2. **Closed in code:** Phase 12 function-owner role hardening and runtime-role inventory — NOINHERIT, no table ownership/memberships, pinned search path and PUBLIC execute denial.
3. **Closed in code:** tenant territory was previously nullable — migration 0011 now blocks on unprovisioned tenants and makes the column NOT NULL.
4. **Not independently proven:** production role grants, KMS/HSM, vendor licensing, external WORM backup, actual restore drills, penetration testing and production operations.
5. **No live trading:** broker connectivity and live execution remain disabled.

## Acceptance evidence

The exact PR head must pass NEXORA CI, Security Checks, PostgreSQL Integration, Browser E2E and OIDC/JWT. PostgreSQL integration must apply all migrations 0001–0011 on PostgreSQL 16 and execute the negative RLS/transition paths. This report must not be interpreted as production readiness or independent operational certification.

## Final exact-head evidence — PR #70

PR #70 merged as `b6ea7f1d5b23287a3cdd35a81c872006f4a26ec2`. Exact PR head `ff26415f64d6614c473bc80bc2f2a0aaa3b4425` passed all five required workflows:
- NEXORA CI: **658 passed, 43 skipped**
- Security Checks: success
- PostgreSQL Integration on PostgreSQL 16: success
- Browser E2E: success
- OIDC/JWT Verification: success

The merged `main` commit also passed NEXORA CI, Security Checks and OIDC/JWT push workflows. The exact PR head is the evidence for PostgreSQL and Browser acceptance.
