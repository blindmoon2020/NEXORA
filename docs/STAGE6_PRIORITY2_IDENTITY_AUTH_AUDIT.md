# Stage 6 — Priority 2 Identity Verification & Authentication Audit

**Status:** PARTIAL FILE-LEVEL REVIEW COMPLETE; production integration and remediation OPEN.  
**Audit date:** 2026-12-13  
**Base:** `main` at `b6d37465790103c15d50ee67d566a9cd8d177963`  
**Scope:** identity boundary, OIDC/JWKS adapter, API session route, tests and OIDC design record.

## 1. Outcome

Priority 2 is **NOT ACCEPTED** for production identity onboarding. The cryptographic adapter and boundary contain useful controls and focused negative tests. The repository documentation explicitly states that no production IdP, tenant directory or real integration is configured. The current evidence is contract-level and test-fixture based, not a live identity provider validation.

## 2. Files reviewed

- `src/nexora/security/identity.py`
- `src/nexora/security/oidc.py`
- `src/nexora/api/app.py`
- `tests/test_security_identity.py`
- `tests/test_oidc_jwt_verifier.py`
- `.github/workflows/oidc-verification.yml`
- `docs/OIDC_JWKS_VERIFICATION_v0.9.0.md`
- `pyproject.toml`

## 3. Findings

### P2-F-001 — No production TenantMembershipStore implementation or live identity directory is evidenced
- **Severity:** HIGH (production gate)
- **Evidence:** `AuthenticationBoundary` receives a `TenantMembershipStore` Protocol. The focused identity test uses `FakeMemberships`. The OIDC design record states that the owner must select/configure the production IdP and tenant membership source and that no identity provider or tenant directory is configured in the repository.
- **Risk:** Correct JWT signature validation does not prove that account status, tenant membership, role grants, suspension, offboarding and permission changes are backed by a trusted operational directory.
- **Decision:** **DEFER production acceptance.** Implement and wire a least-privilege tenant membership adapter (PostgreSQL or approved identity directory) with transaction-consistent membership and permission reads. Require fail-closed behavior on timeout, stale cache, unknown tenant and unavailable directory.
- **Tests:** PostgreSQL 16 integration for active/inactive membership, tenant mismatch, role/scope revocation, concurrent membership change, DB outage, stale cache and cross-tenant access.

### P2-F-002 — Token ID (jti) is validated but revocation/session invalidation is not consulted
- **Severity:** HIGH
- **Evidence:** `VerifiedTokenClaims` contains `token_id`; `AuthenticationBoundary.authenticate()` checks that it is non-empty but the reviewed method does not query a revocation/session store.
- **Risk:** A stolen, disabled or administratively revoked but not-yet-expired access token may remain accepted until expiry unless the IdP guarantees equivalent enforcement. This is especially important for account compromise and tenant offboarding.
- **Decision:** **FIX or prove equivalent IdP control.** Add a tenant-aware revocation/session check, or document and independently verify an IdP guarantee with appropriately short token lifetime and emergency revocation propagation.
- **Tests:** revoked jti; account disable; tenant membership revocation; logout; stolen session; IdP outage; replay after key rotation; cache propagation bounds.

### P2-F-003 — Real issuer/JWKS configuration and key lifecycle remain unverified
- **Severity:** HIGH (deployment gate)
- **Evidence:** `from_jwks_url()` requires HTTPS and configures timeout/cache, but issuer, audience, JWKS URL allowlisting, network egress restrictions, TLS trust, rotation alerting and actual IdP semantics are deployment-provided. The design record explicitly lists these as remaining gates.
- **Risk:** Cryptographic verification can still be misconfigured against an attacker-controlled or wrong issuer/JWKS endpoint if deployment trust anchors are not controlled.
- **Decision:** **DEFER.** Pin approved issuer/audience/JWKS hosts in protected deployment config; restrict outbound network access; monitor JWKS rotation and fetch failures; validate actual IdP token semantics before external onboarding.
- **Tests:** live sandbox IdP contract tests; wrong host/issuer/audience; key rollover; unknown kid; stale JWKS; timeout; TLS failure; issuer metadata drift.

### P2-F-004 — MFA freshness is not a general authentication requirement
- **Severity:** MEDIUM (scope-dependent)
- **Evidence:** The OIDC adapter maps `amr` and `auth_time` to `mfa_authenticated_at` when MFA is asserted. The generic authentication boundary accepts tokens with no MFA timestamp; it does not enforce freshness for all sessions.
- **Risk:** If privileged or sensitive routes are later added without an explicit step-up policy, a valid but non-MFA or stale-MFA session could be used.
- **Decision:** **KEEP generic read-only authentication; ADD route/action-specific step-up policies before privileged features.** Sensitive approvals already need separate MFA freshness enforcement; verify that integration end-to-end.
- **Tests:** no MFA, stale MFA, future auth_time, unsupported AMR, step-up challenge and expiry, role-specific freshness.

### P2-F-005 — Current CI proves cryptographic adapter behavior, not a live IdP or full authentication lifecycle
- **Severity:** MEDIUM (evidence gap)
- **Evidence:** The dedicated OIDC workflow uses ephemeral RSA keys and a fake JWKS resolver; identity tests use fake token verifier and fake membership store. The tests do exercise signature, issuer, audience, expiry, nbf, alg=none and malformed MFA paths, but do not validate actual IdP provisioning/offboarding or production JWKS behavior.
- **Decision:** **RETAIN tests as unit evidence; ADD integration suite.** Do not label live identity verification complete until sandbox IdP and directory lifecycle tests pass.

## 4. Strengths confirmed

- Only explicit asymmetric RS256/ES256 algorithms are allowed by default; `alg=none` is rejected.
- JWKS lookup is injected and URL factory requires HTTPS with bounded timeout and cache lifespan.
- Issuer, audience, subject, jti, iat, nbf and exp are required and validated.
- Server-side membership supplies roles/scopes; client-supplied role/scope claims are not trusted.
- Membership active flag and subject/tenant equality are checked.
- Generic auth failures avoid exposing token details.
- OIDC workflow installs the optional OIDC dependency and runs cryptographic tests on CI.

## 5. Acceptance gates

Priority 2 remains **NOT ACCEPTED** until:
1. A production membership source is implemented and wired.
2. Revocation/session invalidation behavior is implemented or independently evidenced at the IdP.
3. Issuer/audience/JWKS trust configuration and key lifecycle are secured and monitored.
4. MFA step-up policies are defined for sensitive actions and tested.
5. Live sandbox IdP lifecycle tests and PostgreSQL membership tests pass.
6. Independent Security review approves the integration.

No 99% score is assigned. A green OIDC unit workflow is not equivalent to production identity acceptance.

---
**Last updated:** 2026-12-13.
