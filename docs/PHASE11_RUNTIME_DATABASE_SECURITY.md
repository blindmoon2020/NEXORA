# Phase 11 — Runtime Database Security and Acceptance

**Branch:** `phase11/runtime-database-security`  
**Base:** `main` at `d2775e4b9db1ff81ada094e0b366e748e8fe313d`  
**Status:** implementation and validation in progress  
**Safety:** no production credentials, live provider connections or live trading are introduced.

## Objective

Close a concrete gap identified by the Phase 1–10 audit: prove that tenant-owned PostgreSQL tables are protected by forced Row-Level Security (RLS) when accessed through a non-owner, non-superuser role that cannot bypass RLS. Tighten CI coverage so cryptographic OIDC verification runs on main and on pull requests targeting main.

## Engineering scope

1. **Runtime-role test identity**
   - Create a dedicated non-login test role with `NOSUPERUSER` and `NOBYPASSRLS`.
   - Reset privileges on every test run to prevent stale grants from accumulating.
   - Grant only the CRUD operations required by the integration suite; do not grant DELETE, TRUNCATE, REFERENCES or TRIGGER.
   - Keep this test role distinct from any production database identity.

2. **Dynamic RLS inventory**
   - Enumerate every tenant-owned table/partition that has a `tenant_id` column, excluding the tenant registry root.
   - Assert RLS is enabled and forced on every enumerated relation.
   - Assert the runtime test role owns none of those relations and has neither superuser nor RLS-bypass privileges.

3. **Append-only evidence permissions**
   - Assert DELETE is not granted to the runtime test role on audit, paper-fill and Phase 10 research evidence tables.
   - Existing immutable triggers remain a second line of defense for update attempts.

4. **Tenant-context negative path**
   - Verify no tenant rows are visible without transaction-local tenant context.
   - Verify only the selected tenant's rows are visible after context is set.

5. **OIDC workflow coverage**
   - Run signed JWT/JWKS rejection tests on main, current Phase 8–11 branches and pull requests targeting main.
   - Keep workflow permissions read-only and dependencies pinned as in existing workflows.

6. **Status and audit records**
   - Correct stale Phase 8 and Phase 10 merge status.
   - Publish the Phase 1–10 evidence-based audit and keep software-foundation scores separate from external production gates.

## Acceptance criteria

- [ ] New PostgreSQL runtime-role tests pass against PostgreSQL 16.
- [ ] Every tenant-owned relation has forced RLS.
- [ ] Runtime test role is non-owner, NOSUPERUSER and NOBYPASSRLS.
- [ ] Runtime test role has no DELETE privilege on append-only evidence tables.
- [ ] Tenant context is required and cross-tenant rows remain invisible.
- [ ] OIDC/JWKS workflow passes on the exact Phase 11 head.
- [ ] NEXORA CI, Security, PostgreSQL Integration and Browser E2E pass on the exact Phase 11 head.
- [ ] Documentation accurately records the merged Phase 8/10 status and test evidence.

## External gates not counted as engineering completion

- Production IdP, tenant directory, KMS/HSM, managed secrets and backup provider.
- Staging verification with actual non-owner deployment credentials and least-privilege grants.
- Independently witnessed encrypted backup restore drills and measured RPO/RTO.
- Independent security penetration test and operational approval.

Passing CI does not authorize production deployment. Live execution remains disabled.
