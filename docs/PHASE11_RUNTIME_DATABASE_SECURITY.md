# Phase 11 — Runtime Database Security and Acceptance

**Branch:** `phase11/runtime-database-security`  
**Base:** `main` at `d2775e4b9db1ff81ada094e0b366e748e8fe313d`  
**Status:** PR #46 merged; expanded runtime-role hardening passed all five push and five pull-request workflows on exact head `76f63f49c4184607589988e16b4f8096932fd0a2`  
**Safety:** no production credentials, live provider connections or live trading are introduced.

## Objective

Close a concrete gap identified by the Phase 1–10 audit: prove that tenant-owned PostgreSQL tables are protected by forced Row-Level Security (RLS) when accessed through a non-owner, non-superuser role that cannot bypass RLS. Tighten CI coverage so cryptographic OIDC verification runs on main and on pull requests targeting main.

## Engineering scope

1. **Runtime-role test identity**
   - Create a dedicated non-login test role with `NOSUPERUSER`, `NOBYPASSRLS` and `NOINHERIT`.
   - Reset privileges on every test run to prevent stale grants from accumulating.
   - Grant only the SELECT permission needed by the RLS test; no DELETE, TRUNCATE, REFERENCES or TRIGGER grant is given.
   - Keep this test role distinct from any production database identity.

2. **Dynamic RLS inventory**
   - Enumerate every tenant-owned table/partition that has a `tenant_id` column, excluding the tenant registry root.
   - Assert RLS is enabled and forced on every enumerated relation.
   - Assert the runtime test role owns none of those relations, has no inherited role memberships, and has neither superuser nor RLS-bypass privileges.

3. **Append-only evidence permissions**
   - Assert DELETE is not granted and issue actual DELETE statements under `SET LOCAL ROLE` against audit, model-decision, paper-fill, dataset snapshot, PIT universe, corporate-action and experiment evidence tables; PostgreSQL must reject every statement.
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

- [x] New PostgreSQL runtime-role tests pass against PostgreSQL 16 (25 integration tests in the combined PostgreSQL suite).
- [x] Every tenant-owned relation has forced RLS.
- [x] Runtime test role is non-owner, NOSUPERUSER and NOBYPASSRLS.
- [x] Runtime test role has no DELETE privilege on append-only evidence tables.
- [x] Tenant context is required and cross-tenant rows remain invisible.
- [x] OIDC/JWKS workflow passes on the exact Phase 11 head.
- [x] NEXORA CI, Security, PostgreSQL Integration and Browser E2E pass on the exact Phase 11 head.
- [x] Documentation accurately records the merged Phase 8/10 status and test evidence.

## External gates not counted as engineering completion

- Production IdP, tenant directory, KMS/HSM, managed secrets and backup provider.
- Staging verification with actual non-owner deployment credentials and least-privilege grants.
- Independently witnessed encrypted backup restore drills and measured RPO/RTO.
- Independent security penetration test and operational approval.

**Engineering foundation estimate: 99%.** PR #46 is merged (`c7e7a6a2fb03a68f78b6981067d68e49a0ea9f67`). The final 1% is reserved for independent security review and verification against the actual staging runtime identity and effective grants. This is not a production-readiness score.

Exact-head validation on `7a44cd6de67adff258586faa22d729a9db16ec85`:

- [NEXORA CI #47810646913](https://github.com/blindmoon2020/NEXORA/actions/runs/47810646913) — success; 478 passed, 20 skipped; optional optimizer 6 passed.
- [Security #47810646773](https://github.com/blindmoon2020/NEXORA/actions/runs/47810646773) — success.
- [PostgreSQL Integration #47810646795](https://github.com/blindmoon2020/NEXORA/actions/runs/47810646795) — success; combined integration suite completed against PostgreSQL 16.
- [Browser E2E #47810646922](https://github.com/blindmoon2020/NEXORA/actions/runs/47810646922) — success.
- [OIDC/JWKS #47810646859](https://github.com/blindmoon2020/NEXORA/actions/runs/47810646859) — success.

Passing CI does not authorize production deployment. Live execution remains disabled.

## Expanded Phase 8–12 runtime-role audit

The dynamic tenant-table inventory now includes the Phase 12 accounting tables and Phase 9 immutable backup evidence. The test suite also verifies that the dedicated `nexora_paper_execution_owner` role is NOLOGIN, NOSUPERUSER, NOBYPASSRLS and NOINHERIT; owns no tables; has no role memberships; cannot CREATE in the application schema; and owns only the pinned-search-path SECURITY DEFINER accounting functions. PUBLIC EXECUTE is revoked.

## Final expanded runtime-role acceptance — PR #70

PR #70 merged as `b6ea7f1d5b23287a3cdd35a81c872006f4a26ec2`. Exact PR head `ff26415f64d6614c473bc80bc2f2a0aaa3b4425` passed NEXORA CI (658 passed, 43 skipped), Security Checks, PostgreSQL Integration on PostgreSQL 16, Browser E2E and OIDC/JWT. The test inventory includes the Phase 9 backup evidence and Phase 12 accounting tables and checks the dedicated function-owner role's effective security attributes and function ACLs.
