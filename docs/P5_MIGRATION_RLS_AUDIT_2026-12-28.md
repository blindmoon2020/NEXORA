# P5 Migration / RLS Audit — 2026-12-28

**Scope:** PostgreSQL migrations 0001–0037 and the staging runtime-role grant script.  
**Status:** source audit finding confirmed; remediation migration 0038 is proposed in this branch.  
**Boundary:** this is not independent Security approval or production acceptance.

## 1. High-severity finding — mutable tenant GUC remained in RLS policies

The initial migration set correctly enabled and forced RLS on many tenant-owned tables, but several policies used the caller-settable custom setting current_setting('nexora.tenant_id', true) as the tenant authorization source.

Confirmed policy families include:
- 0001_core.sql: memberships, market observations, portfolios, positions, audit events, research runs, model decisions, risk snapshots, approvals, paper orders and fills.
- 0002_data_entitlements.sql: data entitlement rows.
- 0005_tenant_rate_limits.sql: tenant rate-limit counters (text tenant key).
- 0006_operational_resilience.sql: managed keys, tenant control state, reconciliation breaks and backup/restore evidence.
- 0007_point_in_time_research.sql: snapshots, PIT universe, corporate actions and research experiments/evaluations.
- 0009_paper_accounting.sql: paper accounting tables.
- 0012_risk_state_store.sql: risk state snapshots.
- 0013_transactional_outbox.sql, 0014_paper_lifecycle_reconciliation.sql, and 0019_outbox_quarantine.sql: outbox, inbox, lifecycle, reconciliation and quarantine policy families.

Migration 0023_stage5_tenant_context_hardening.sql rewrites routine bodies in schema nexora that read the mutable GUC and replaces the tenant registry policy with nexora_private.current_tenant_id(). It does not rewrite existing pg_policies expressions. Consequently, the table policies listed above continue to trust the mutable GUC unless a later migration changes them.

This is security-relevant because runtime roles have direct table grants on selected relations. For example, 0026_identity_membership_and_token_revocation.sql grants SELECT on nexora.tenant_memberships to nexora_api_runtime, while the membership table's RLS policy originated in 0001. The outbox runtime also has scoped table grants in ops/staging/free/worker-roles.sql. FORCE RLS alone does not make a caller-settable tenant GUC trustworthy.

**Severity:** HIGH. This finding blocks P5 acceptance and any production tenant-data use until the policy expressions are corrected and independently tested.

## 2. Proposed remediation — migration 0038

0038_signed_tenant_rls_policies.sql:
- enumerates all nexora policies whose USING or WITH CHECK expression references the mutable tenant GUC;
- rewrites only that expression to nexora_private.current_tenant_id(), preserving policy name, table, command, roles and all other predicates;
- fails closed if any mutable tenant-GUC policy remains;
- fails closed if any nexora relation with a tenant_id column does not both ENABLE and FORCE RLS.

The signed-context verifier is transaction/backend-bound and resolves the authenticated tenant; a raw SET LOCAL / set_config value is not sufficient.

## 3. Other verified controls

- 0020_stage5_security_definer_acl.sql revokes default PUBLIC EXECUTE from existing nexora SECURITY DEFINER routines.
- 0021/0023 place tenant-context key and context tables under the dedicated nexora_security_owner, with restricted schema/table ACLs and signed context verification.
- 0022 binds outbox state transitions and audit append to transaction-bound tenant context; the audit table is append-only and uses a separate owner.
- 0025 creates tenant-scoped append-only egress audit and uses the signed tenant verifier in its RLS policy.
- 0029 defines a dedicated nexora_market_data_owner and nexora_market_data_runtime, both NOLOGIN/NOSUPERUSER/NOBYPASSRLS/NOINHERIT; the runtime receives EXECUTE rather than direct market-table DML.
- 0033 adds tenant-bound token revocation and append-only evidence.
- 0034–0036 add versioned membership lifecycle, dual-control recovery and append-only session-retention evidence.
- ops/staging/free/worker-roles.sql explicitly resets runtime role attributes and narrows outbox/market-data grants. It is provisioning SQL, not proof of deployed catalog state.

## 4. New PostgreSQL 16 verification

tests/test_postgres_rls_policy_integrity.py checks:
- no tenant RLS policy still references current_setting('nexora.tenant_id', ...);
- tenant policy expressions use nexora_private.current_tenant_id();
- a deliberate SET LOCAL nexora.tenant_id spoof to another tenant cannot change the visible tenant_memberships rows under nexora_api_runtime;
- every tenant-owned relation in schema nexora both enables and forces RLS;
- runtime roles remain NOLOGIN, NOSUPERUSER, NOBYPASSRLS, NOINHERIT, NOCREATEROLE and NOCREATEDB;
- every SECURITY DEFINER routine has a pinned non-public search_path, a non-login/non-superuser/non-BYPASSRLS/non-inheriting owner, and no PUBLIC EXECUTE grant.

The PostgreSQL 16 workflow now runs this test after the migration/outbox suite so the migration is applied before catalog assertions.

## 5. Remaining P5 audit work

1. Complete per-function review of every SECURITY DEFINER routine: fixed search_path, owner, EXECUTE grants, dynamic SQL, transaction semantics and exception behavior.
2. Enumerate all table, sequence and column ACLs against the deployed role catalog; source SQL alone is not staging evidence.
3. Verify membership read isolation and cross-tenant denial under independent logins, including deliberate custom-GUC spoof attempts.
4. Verify audit chain continuity, append-only controls, backup/restore and tenant isolation after recovery.
5. Run crash/replay and stale-worker fencing against PostgreSQL 16 with independent connections and inspect artifacts.
6. Obtain independent Security and Database/Operations review.

**P5 remains OPEN / NOT ACCEPTED.** The remediation migration is proposed, not accepted. No production tenant data, real investor data or live execution is authorized by this source audit.
