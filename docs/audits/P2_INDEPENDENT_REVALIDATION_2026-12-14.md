# P2 Identity and Access — Independent Revalidation Report

**Review date:** 2026-12-14  
**Repository:** `blindmoon2020/NEXORA`  
**Reviewed baseline:** `66b626944c3017ad73c4f550bf5237b35f241ae0`  
**Decision:** P2 implementation tests pass in GitHub CI, but P2 is **NOT ACCEPTED** because the dependent tenant-context signing-key boundary has a verified Critical cross-tenant isolation defect and production IdP/MFA operation is not evidenced.

> This is an independent source re-review and CI evidence reconciliation. It is not a third-party penetration test, an independent external assessor's sign-off, or a test run performed on production/Staging credentials.

## 1. Scope reviewed

- `src/nexora/security/identity.py` — authentication boundary, revocation fail-closed behaviour and action-specific step-up MFA.
- `src/nexora/security/postgres_identity.py` — PostgreSQL tenant membership and issuer/JTI-hash revocation stores.
- `src/nexora/security/tenant_context.py` — signed tenant-context generation and database hand-off.
- `db/postgresql/0021_authenticated_tenant_context.sql` and `0023_stage5_tenant_context_hardening.sql` — private key storage and SECURITY DEFINER context verification.
- `db/postgresql/0026_identity_membership_revocation.sql` — membership scopes and private token-revocation ledger (introduced by PR #227).
- `tests/test_security_identity.py`, `tests/test_tenant_context.py`, and the PostgreSQL identity integration test in `tests/test_postgres_integration.py`.

## 2. P2 implementation findings

| Control | Re-review result |
|---|---|
| Token issuer/audience/time/identity validation | Implemented; existing unit and OIDC checks pass |
| Tenant membership lookup | PostgreSQL store uses signed tenant context and API runtime role |
| Membership authorization | Active status, role and scopes are resolved from stored membership |
| JWT revocation | Issuer + SHA-256(JTI) lookup; raw JTI is not stored |
| Missing/unavailable revocation store | Authentication fails closed |
| Invalid revocation return type | Authentication fails closed |
| Revocation authorization | Database function requires signed `identity:session:revoke` scope |
| Revocation evidence integrity | Private append-only ledger rejects update/delete/truncate |
| API/database composition | Requires configured revocation enforcement |
| JWKS policy | HTTPS required; host constrained to issuer or explicit allowlist |
| Step-up MFA | Action-specific scope and freshness helper exists; callers must actually enforce it on sensitive routes |

## 3. Executed CI evidence

### Original P2 implementation commit

Commit `3196cbe40a8fdd5179f08f30a954c49db70cc9d4` (PR #227) has completed successful GitHub Actions runs:

- NEXORA CI: [run 2108](https://github.com/blindmoon2020/NEXORA/actions/runs/49116330296) — success.
- NEXORA Security Checks: [run 1867](https://github.com/blindmoon2020/NEXORA/actions/runs/49116330291) — success.
- PostgreSQL 16 Integration: [run 479](https://github.com/blindmoon2020/NEXORA/actions/runs/49116330304) — success.
- NEXORA PostgreSQL Integration: [run 1358](https://github.com/blindmoon2020/NEXORA/actions/runs/49116330369) — success.
- NEXORA OIDC JWT Verification: [run 1268](https://github.com/blindmoon2020/NEXORA/actions/runs/49116330312) — success.

The PostgreSQL 16 job executed its PostgreSQL service-container integration step. The PostgreSQL integration job executed migration/RLS and backup/restore plus WAL/PITR steps. The general CI, Security and OIDC workflows executed their named test steps.

### Latest reviewed main baseline

At baseline `66b626944c3017ad73c4f550bf5237b35f241ae0`, the latest push-triggered workflows also completed successfully:

- NEXORA CI: [run 2243](https://github.com/blindmoon2020/NEXORA/actions/runs/49219510381) — success.
- NEXORA Security Checks: [run 1964](https://github.com/blindmoon2020/NEXORA/actions/runs/49219510350) — success.
- PostgreSQL 16 Integration: [run 576](https://github.com/blindmoon2020/NEXORA/actions/runs/49219510424) — success.
- NEXORA PostgreSQL Integration: [run 1455](https://github.com/blindmoon2020/NEXORA/actions/runs/49219510469) — success.
- NEXORA OIDC JWT Verification: [run 1365](https://github.com/blindmoon2020/NEXORA/actions/runs/49219510416) — success.

These are real hosted CI executions on GitHub Actions. They are not a separate third-party assessment and do not prove a deployed IdP, production MFA enforcement, or production role configuration.

## 4. Critical dependent finding: TENANT-KEY-001

The source re-review confirms the Critical finding already recorded in [TENANT_CONTEXT_KEY_SCOPE_REVIEW_2026-12-14.md](TENANT_CONTEXT_KEY_SCOPE_REVIEW_2026-12-14.md):

- `nexora_private.tenant_context_keys` is keyed by `key_id` and does not store a tenant binding.
- Both context establishment and read-only assertion verification resolve an active HMAC secret by `key_id` only.
- The signed payload contains `tenant_id`, but the database does not assert that the selected key is authorized for that tenant.
- Existing tests cover signature integrity, key rotation/revocation, tenant RLS and transaction binding; they do not prove that a key provisioned for tenant A is rejected for tenant B.

**Security consequence:** possession of a shared service key can allow a compromised/misconfigured process to construct a valid signed context for another tenant through the SECURITY DEFINER boundary. Application-side tenant pinning does not replace a database-enforced key-to-tenant binding.

This is a cross-cutting P2/P5 prerequisite. P2 cannot be accepted as tenant-safe while this invariant is absent.

## 5. Required next actions

1. Keep P2 and Stage 5 acceptance blocked; do not describe the platform as tenant-isolated.
2. Obtain explicit owner authorization for the security-sensitive key schema change and the required per-tenant key re-provisioning. Existing unbound keys must not be silently mapped to all tenants.
3. On approval, implement tenant UUID binding, FK/constraints, immutable key-to-tenant binding, and require key ID + tenant ID equality in both establishment and verification functions.
4. Add real PostgreSQL 16 negative tests: tenant A key works for A; same key fails for B; changed binding fails; revoked key fails; rotation remains tenant-local.
5. Update provisioning and worker credentials to use a distinct key bound to the exact tenant/service identity.
6. Re-run all CI on the exact PR head and main after merge; require independent Security and Database review.
7. Separately verify production IdP/JWKS issuer configuration, MFA route enforcement, role grants and live Staging behaviour. Do not invent a global MFA age; use approved per-action policy.

## 6. P2 acceptance decision

**P2 implementation tests:** PASS in hosted CI.  
**Independent source re-review:** completed; Critical dependent finding confirmed.  
**Tenant-bound key negative test:** not present in the current suite; remediation requires approved schema work.  
**Production IdP / MFA / deployed Staging verification:** NOT EVIDENCED.  
**P2 final acceptance:** **BLOCKED / NOT ACCEPTED**.  
**Live trading:** remains disabled; paper-only.

No schema migration, key invalidation, credential rotation or production configuration was changed by this audit.


## Superseding repository finding — 2026-12-15

The Critical tenant-context key binding finding (TENANT-KEY-001) is remediated in repository code by PR #281, merged at `787e21216aee3a74344363414ba8f473cd96effa`. PR #282, merged at `4a4713fd01dd242af8f14d3cf810810063a995d0`, aligns the administrative provisioner with the tenant-derived signing key and adds deterministic derivation/UUID tests. All six exact-head workflows passed on both PRs.

This supersedes the earlier statement in this report that tenant-bound key schema/remediation was absent. It does **not** close P2: production IdP/JWKS configuration, tenant membership directory, jti/session revocation, MFA/step-up lifecycle, KMS/HSM custody, actual deployed grants and independent Security review remain unverified. P2 remains NOT ACCEPTED for production.


## Additional authentication recheck — 2026-12-15

The earlier P2-F-002 statement that the token ID is not consulted is superseded by current source. `AuthenticationBoundary.authenticate()` requires a configured revocation store, calls `is_revoked(issuer, token_id)`, and fails closed on missing, unavailable or invalid revocation results. PostgreSQL tenant membership and token-revocation stores and real PostgreSQL integration tests exist. The repository-level jti/revocation boundary is therefore implemented.

The remaining P2 production gaps are actual IdP/JWKS/issuer/audience configuration, production membership provisioning, logout/account-disable propagation into the revocation store, revocation latency/SLA and incident response, role-specific MFA/step-up policy, production key custody and independent Security acceptance. P2 remains NOT ACCEPTED for production.
