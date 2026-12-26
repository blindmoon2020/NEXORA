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


---

## 2026-12-23 — Implementation reassessment (supersedes stale findings where noted)

**Current engineering status:** PARTIALLY REMEDIATED; NOT ACCEPTED for production identity onboarding.

The original 2026-12-13 audit correctly described the implementation at that historical commit, but several findings are now stale against current main:

### Remediation verified in source

- `src/nexora/security/postgres_identity.py` now provides `PostgresTenantMembershipStore` backed by the `nexora_api_runtime` role and a signed, tenant-bound PostgreSQL context.
- The same module provides `PostgresTokenRevocationStore`. Raw JWT `jti` values are SHA-256 digested before storage; lookups are issuer-scoped and fail closed on database errors or malformed results.
- Migration `0026_identity_membership_and_token_revocation.sql` adds the membership scopes and private revocation ledger. Direct table privileges are revoked from runtime roles; narrow `SECURITY DEFINER` functions are exposed.
- Revocation rows reject UPDATE, DELETE and TRUNCATE. The revocation function requires the signed `identity:session:revoke` scope and derives the actor from the authenticated database context.
- `AuthenticationBoundary.authenticate()` now requires a configured revocation store and checks revocation before resolving tenant membership. `build_postgres_authentication_boundary()` composes the OIDC verifier, PostgreSQL membership store and revocation store.
- `require_step_up()` exists for action-specific scope and recent-MFA enforcement. It must be wired into any future sensitive write/administration route; the current API exposes read-only session, portfolio and market-data routes.

### New real PostgreSQL integration evidence

PR #336 adds `tests/test_postgres_identity.py` and includes it in `.github/workflows/postgres-integration.yml`. The isolated PostgreSQL 16 suite creates and drops a uniquely named disposable database and exercises:

1. Active and disabled tenant memberships through `nexora_api_runtime`.
2. Cross-tenant signing-key/context rejection.
3. Digest-only token identifier storage and revocation lookup.
4. Function-only runtime privileges (no direct SELECT/INSERT on the private revocation table).
5. Required signed revocation scope and append-only evidence.
6. Idempotent duplicate revocation and concurrent single-winner behavior.

The `NEXORA PostgreSQL Integration` workflow for PR #336 head `2ccb115ef95b139dbaef37e98b57a3902a9107ef` completed successfully (run `51337423648`). Other PR checks are tracked separately and must pass on the final exact head before merge.

### Remaining security and governance findings

- **P2-R-001 — Revocation target/tenant binding requires an explicit policy decision.** The current private revocation key is `(issuer, token_id_sha256)` and the ledger does not persist the target subject or the revoking tenant. The database checks that the actor has `identity:session:revoke`, but the function does not prove that the target token belongs to a member of that actor's tenant. Before exposing an administration endpoint, decide whether revocation is intentionally global across all memberships or must be tenant/subject-bound; then bind the API, database function, audit evidence and tests to that decision. Do not silently assume tenant isolation.
- **P2-R-002 — Membership lifecycle administration is not an end-to-end product workflow.** A PostgreSQL read adapter exists, but invitation/provisioning, role/scope changes, suspension, offboarding, recovery and appeal workflows are not exposed through a governed administration service/API. Direct database writes are not an acceptable production operating process.
- **P2-R-003 — Production IdP/JWKS trust and lifecycle remain unverified.** No live sandbox or production IdP, protected issuer/audience/JWKS configuration, key-rotation alerting or external account lifecycle has been independently tested.
- **P2-R-004 — MFA step-up is a primitive, not complete route enforcement.** The helper exists, but no sensitive membership-administration route is exposed. Future privileged routes must fail closed without recent MFA and explicit action scope.
- **P2-R-005 — Compliance workflows are not implemented or legally approved.** Consent capture/versioning, purpose limitation, retention/deletion, KYC/KYB/UBO, sanctions/PEP screening, manual review, appeal and jurisdiction-specific service classification remain blockers. No legal or regulatory approval is inferred from engineering tests.
- **P2-R-006 — Production operational evidence is absent.** No live identity provider, real customer identity, production secret manager, key rotation exercise, incident/offboarding drill or independent Security approval has been evidenced.

### Required next steps

1. Decide and document the tenant/subject semantics for global versus tenant-scoped token revocation before adding administration routes.
2. Implement a governed membership-administration service with least-privilege DB functions, immutable actor/tenant/target audit evidence, idempotency, dual control for privileged role grants and immediate session invalidation on suspension.
3. Add end-to-end tests for membership provisioning, role/scope changes, suspension/offboarding, revocation propagation, concurrent administration, DB outage and tenant-crossing attempts.
4. Define versioned consent and retention/deletion controls with jurisdiction-specific legal review; do not invent KYC/AML requirements or claim compliance.
5. Complete live sandbox IdP/JWKS contract tests and independent Security review before production onboarding.

**Acceptance remains OPEN.** Green CI demonstrates only the tested code paths in an ephemeral PostgreSQL 16 environment. It does not certify a production identity provider, compliance program, customer onboarding or legal authorization.


### Final pre-rebase CI checkpoint — 2026-12-23

- PR #336 head `9411e40b9f73863289499ce1c97ede54ce9579a5` completed 9/9 required workflows successfully, including PostgreSQL identity integration run `51338132938` and PostgreSQL 16 worker soak run `51338132915`.
- PR #335 subsequently merged to main as `7dfe0126aec9638272ca5f54535cf94d3bb94044`. PR #336 must incorporate that main commit and rerun the full required workflow set against the combined tree before merge.
- The remaining revocation target/tenant-binding and governed membership administration work is tracked in issue #337: https://github.com/blindmoon2020/NEXORA/issues/337.
- This successful CI is limited to ephemeral PostgreSQL 16 test databases and synthetic identities. It does not certify live IdP/JWKS, customer onboarding, KYC/AML, consent/retention compliance or production operations.


---

## 2026-12-23 — Tenant-bound session revocation remediation (PR #341; acceptance pending)

This section supersedes the earlier statement that authentication checks revocation before membership lookup.

### Implemented on the isolated PR branch

- Authentication order is now: cryptographic JWT verification → active tenant membership → signed tenant session registration and revocation check.
- Migration 0033 adds a private verified-session registry keyed by issuer, SHA-256 token identifier and tenant. It binds the verified subject and expiry without storing raw JWTs or raw jti values.
- Tenant revocation derives actor/tenant from the signed transaction context and derives target subject/expiry from the registered session. The caller cannot nominate another subject or tenant.
- The database requires an active tenant_admin membership with the persisted identity:session:revoke scope and a transient signed identity:session:revoke:mfa marker. The latter must be set only after the trusted API validates recent MFA.
- A session registered only in tenant B cannot be revoked from tenant A. The same issuer/token identifier can be registered independently in multiple tenant memberships.
- Legacy global revocation rows remain global deny entries for backward safety. The runtime role loses direct execution on the legacy issuer-wide lookup; the old four-argument revocation function is removed and no tenant API can create a global revocation.
- Tenant revocation evidence is append-only and stores a bounded reason code, request correlation UUID, signed transaction context nonce and key ID; runtime roles have function-only access to the private registry and revocation tables.

### Evidence in progress

- PR #341 adds PostgreSQL 16 integration tests for migration 0033, same-tenant idempotent registration/revocation, cross-tenant denial, same-token multi-tenant isolation, non-admin denial despite a misassigned scope, missing-MFA rejection, expired/nonmember session registration rejection, reason/correlation evidence, append-only evidence and ACLs.
- Authentication unit tests verify membership is resolved before session registration and fail-closed behavior on revocation-store errors.
- The exact PR-head workflows and PostgreSQL 16 disposable-database tests must pass before this remediation is accepted or merged.

### Remaining P2 blockers

- Governed invitation/provisioning, role/scope changes, suspension/offboarding, recovery and appeal workflows are not implemented.
- Session registry retention/cleanup policy is not yet defined or implemented.
- Global emergency revocation remains a separate unimplemented security-authority workflow requiring dual control.
- Live IdP/JWKS lifecycle, key rotation, production secret custody, operational offboarding drills, independent Security review and jurisdiction-specific legal/compliance approval remain BLOCKED / NOT MEASURED.
- No production identity onboarding or regulatory compliance claim is inferred from this code or CI.


---

## 2026-12-23 — PR #341 merged; lifecycle administration remains open

### Verified implementation state

- PR #341 merged to `main` as `a1a645c80b4f53fd00657466be730d4f9d02a05e`.
- Exact PR head `942d117bad16f4a1bbb727ac6c3c3cf88ef34b25` passed 12/12 checks, including PostgreSQL 16, PostgreSQL Integration, Security, OIDC/JWT, CI, S3 Object Lock, Local R2, Chromium E2E and Worker Smoke.
- Migration 0033 implements tenant-bound verified-session registration and tenant-scoped revocation. Same-tenant authorization, cross-tenant denial, same-token multi-tenant isolation, missing-MFA rejection, nonmember/expired registration rejection, append-only evidence and least-privilege ACLs are covered by PostgreSQL 16 integration tests.
- Revocation evidence contains a bounded reason code, correlation UUID and signed transaction context nonce/key ID. Raw JWT and raw `jti` are not stored.
- Tenant administrators cannot create global revocations. Legacy global deny rows remain in place; a separate global emergency security-authority process is not implemented.

### Post-merge verification

The merge commit triggered independent main-branch workflows. At the time of this audit update, PostgreSQL Integration, PostgreSQL 16 and Security were still running; CI, OIDC/JWT, Local R2 and Worker Smoke had completed successfully. These in-progress workflows must be rechecked against the exact merge commit before the post-merge gate is marked PASS.

### Important route-level gap

- `src/nexora/security/oidc.py` recognizes `amr` containing `mfa` and validates `auth_time`; `require_step_up` enforces a configured freshness window.
- Migration 0033 requires the signed `identity:session:revoke:mfa` marker. The database boundary rejects a missing marker.
- The current `src/nexora/api/app.py` dispatches only GET routes and has no membership-administration or session-revocation endpoint. No production service route currently performs the complete trusted recent-MFA -> signed marker -> revocation transaction path.
- Therefore MFA enforcement is tested at the database contract boundary, but route-level MFA wiring is NOT IMPLEMENTED. Do not claim operational session revocation is exposed.

### Remaining P2 blockers

1. Invitation/provisioning and membership lifecycle state transitions.
2. Server-owned role/scope policy and privileged grants with distinct initiator/approver, recent MFA and one-time approval consumption.
3. Suspension/offboarding with atomic tenant-scoped session invalidation and race tests.
4. Recovery and appeal with human review; no automatic reinstatement.
5. Trusted API routes for membership administration and session revocation.
6. Session/invitation retention and deletion policy, pending accountable legal/compliance approval.
7. Global emergency revocation authority and dual-control design, separate from tenant administrators.
8. Live IdP/JWKS lifecycle, key rotation, production secret custody, operational drills, independent Security review and jurisdiction-specific legal/compliance approval.

### Proposed architecture

ADR-0034 defines a versioned lifecycle state machine, hashed single-use invitations, server-owned role-to-scope policy, dual control for privileged grants, atomic suspension/offboarding and session invalidation, append-only audit evidence, and explicit retention/legal boundaries.

ADR-0034 is a design proposal, not implementation or production authorization. No email delivery, external IdP provisioning, KYC/KYB/AML service, global revocation, paid provider or legal compliance claim is implied.


---

## 2026-12-23 — Governed membership lifecycle implementation (PR #343)

**Branch:** `feature/p2-governed-membership-lifecycle-2026-12-23`  
**Base:** `46799d9f006e72b908de648490e2f8156686ec23`  
**Status:** PR #343 open; implementation committed to branch; exact-head CI and independent review NOT YET PASSED.

### Implemented in this branch

- Migration 0034 adds versioned server-owned role policies for newly provisioned memberships. Existing memberships are not silently expanded or rewritten.
- Invitation tokens are generated using cryptographic randomness; only SHA-256 digests are persisted. Invitations are tenant-bound, target-subject-bound, expiring and single-use. Creation requires a tenant/initiator-scoped idempotency key and canonical request digest; concurrent retries return the prior invitation ID without disclosing the raw token again. Expired invitations emit an append-only `invitation_expired` event when a replacement invitation reclaims the target slot.
- Roles carrying `portfolio:write`, `paper:submit`, `risk:approve` or tenant-administration scopes require a second, distinct active tenant administrator with a fresh-MFA step-up. A database constraint prevents write-capable policies from being marked non-privileged. The initiator cannot approve their own invitation.
- Invitation acceptance verifies the OIDC token cryptographically before membership exists, binds the verified subject to the invitation target and registers the verified session in the same transaction. A revoked token causes the transaction to roll back.
- Administrative operations re-verify the bearer token and register/check the actor session inside the same transaction as the lifecycle write. This serializes the action against concurrent token revocation.
- Suspension/offboarding uses an expected membership version and row lock, updates membership state, writes immutable audit evidence and revokes registered sessions in the same transaction.
- Session registration now takes a shared membership-row lock. Suspension/offboarding takes an exclusive row lock. This serializes the race so a session cannot remain live after a committed suspension.
- Lifecycle audit stores event evidence, SHA-256 evidence hash, request correlation UUID and signed tenant-context nonce/key ID. Runtime has function-only access to private lifecycle tables.
- WSGI routes are added for invitation creation, approval, acceptance, suspension and offboarding. Write bodies are bounded JSON, duplicate keys and unknown fields are rejected, cookie authentication is rejected, and writes are rate-limited per tenant.
- PostgreSQL 16 integration tests cover invitation digest storage, distinct approver, approval replay, OIDC acceptance, role-policy derivation, cross-tenant acceptance denial, session invalidation, stale membership versions, append-only audit and concurrent session-registration/suspension.

### Explicit constraints and remaining gaps

- This branch does not update or broaden existing tenant-admin scopes. Existing deployments need a separately reviewed and dual-controlled bootstrap/provisioning procedure before these routes are operational.
- Role/scope change after initial provisioning is not yet implemented.
- Recovery/appeal and reinstatement are not implemented; no suspended/disabled member can self-reactivate.
- Invitation delivery is not implemented. The raw invitation token is returned once to the trusted caller; no email provider or external IdP provisioning is activated.
- Retention/cleanup policy is undefined and no lifecycle or audit rows are automatically purged.
- Global emergency revocation remains a separate security-authority workflow.
- No KYC/KYB/AML, sanctions, legal compliance, production IdP, production secret custody or customer-readiness claim is implied.

### Acceptance gates

1. Exact-head Python/unit/API CI and PostgreSQL 16 disposable-database integration tests pass.
2. Race, replay, tenant-isolation, MFA and database ACL tests pass on the same exact commit.
3. Independent Security review verifies that the application composition injects the trusted verifier and tenant-context key only into the server-side lifecycle store.
4. Production remains blocked until existing-admin bootstrap, role-change, recovery/appeal, retention, operational drills and independent legal/Security approvals are resolved.



## P2 continuation audit — 2026-12-25

PR #343 (Migration 0034) is merged. It provides governed invitations, privileged invitation approval, acceptance, suspension and terminal offboarding. It does NOT implement role/scope change, invitation cancellation, recovery, appeal, or administrator reconstitution.

ADR-0035 defines the next implementation boundary. These gaps remain open until PostgreSQL 16 implementation tests, concurrency/rollback/replay tests, API security tests and independent review pass. Existing administrator recovery must fail closed if two eligible administrators are unavailable; no break-glass authority is assumed.


---

## 2026-12-25 — PR #344 merged; P2 governance checkpoint

**Merge:** PR #344 merged to `main` at `3df6e10fd085115e931f30f174e46b859ccdbb18`; exact PR head `cc56b779399b4927cdda8aeb83c51ecafb1c6f60`. Nine of nine PR workflows passed on that exact head, including PostgreSQL Integration, PostgreSQL 16 Integration, Security, OIDC/JWT, NEXORA CI, Local R2, S3 backup, Browser E2E and Stage 7 Worker Smoke.

### New remediation evidenced by migration 0035 and PR #344

- Tenant-bound invitation cancellation records an audit event and rejects later token acceptance.
- Role/scope change requests derive scopes and policy version from active server-owned role policy rows, lock/check expected membership version, and require distinct initiating and approving active tenant administrators with recent MFA/signed tenant context.
- Governance decision SHA-256 is computed by PostgreSQL over canonical persisted fields and recomputed at approval; the caller-provided digest is not trusted as the stored decision. Initiator authority is revalidated at approval time.
- Suspended-member reinstatement follows the same dual-admin governance path. Disabled/offboarded memberships remain terminal and require a new governed invitation.
- Active or suspended members can submit OIDC-verified recovery/appeal cases through a narrowly scoped signed context. A separate independent human reviewer records a single decision; case approval does not itself reinstate the membership.
- PostgreSQL lifecycle tests cover cancellation, replay/one-time consumption, independent role approval, initiator privilege loss, appeal self-review denial, audit decision semantics, suspended-member reinstatement and two-admin administrator reinstatement.

### Evidence boundary and remaining findings

PostgreSQL 16 integration on the exact PR head successfully applied the full migration chain including migration 0035 and passed lifecycle/backup recovery steps. The separate PG16 recovery artifact reports 78/78 tests, 1,240 successful events, 51.628438 events/sec, claim-to-ack P95/P99 601.510102/836.769445 ms, 0 unexpected operational errors and 0 test failures. ZIP SHA-256: `37fb2d52b91d6e72e1a59ac09d7afbdbdf131186e1c1b010886c244211c65467`. Metrics are CI/synthetic and must not be represented as production SLO or RPO/RTO.

**P2 remains NOT ACCEPTED for production.** Still outstanding: live sandbox IdP/JWKS configuration and key rotation; production secret/key custody; session-registry retention and cleanup; operational drills for suspension/offboarding/recovery and incident response; an explicitly governed global emergency revocation authority; independent Security review and qualified legal/compliance approval for jurisdiction, consent and retention; external identity-provider integration evidence. Issue #337 remains OPEN. P3 implementation must not begin until these P2 acceptance gates are independently signed off. No live trading or production onboarding is authorized by these CI results.

**Post-merge main CI:** started on merge SHA `3df6e10fd085115e931f30f174e46b859ccdbb18`; this entry is intentionally pending until exact-main workflows complete.


---

## 2026-12-25 — Post-merge main CI and PostgreSQL 16 artifact verification

Exact merge SHA: `3df6e10fd085115e931f30f174e46b859ccdbb18`. All 8 observed post-merge main workflow runs completed successfully (including PostgreSQL 16 Integration, PostgreSQL Integration, Security, OIDC/JWT, NEXORA CI, Worker Smoke and Local R2).

- Worker recovery artifact `17836426213`, run `51752403705`: 78/78 tests; 1,192 benchmark events; 34.582411 events/sec; claim-to-ack P95/P99 1220.646690/1593.684527 ms; pool wait P95/P99 0.012775/0.028478 ms; 403,934 operations; 20 expected negative paths; 0 unexpected operational errors; 0 failures; 27 takeovers, 7 replays, 4 retries; duplicate suppression 1/7. ZIP SHA-256 `a9cfdb32359f7f9fce2619170728e378c24d1d366abf9eba918769f6dfddcf8a`; JSON SHA-256 `4216457b28523a4b20ce79642f88afd88da2cb820d1d0eb0e3c3d7250a327d68`.
- Backup/PITR artifact `17834588571`, run `51752403709`: logical backup 1,894 bytes; backup/restore 0.121276/0.095150 s; restore validation passed; backup-window proxy 0.202574 s; RPO not measured by this logical test. Physical base backup 40,401,472 bytes; manifest verification passed; 4 archived WAL segments; synthetic PITR loss window 0.271609 s; A/B markers restored, C excluded; local recovery-to-query 1.138727 s. ZIP SHA-256 `ac3e30aee37e85c7aa002188b93855e6bbcd3cc379a66b8819909cf66f5075d7`; JSON SHA-256 `a82d40c0c6105f291d9d58fb43072df584cc07c6d911260eba8f74bb3ad47c51`.

Both ZIP hashes matched GitHub artifact digests and both JSON hashes were recomputed from extracted bytes. This is ephemeral CI evidence, not proof of off-site backup, independent restore witness, production RPO/RTO, remote KMS or production SLO. Issue #320 remains open.

**P2 remains OPEN / NOT ACCEPTED.** Passing post-merge CI does not replace live external IdP integration, production secret custody, operational drills, approved retention policy, global emergency revocation authority decision, or independent Security/legal acceptance. Issue #337 remains open.


---

## 2026-12-25 — Session registry retention guard (PR #347; validation pending)

Migration 0036 introduces a safe cleanup boundary for `verified_token_sessions`:

- No default or active retention policy is inserted. An explicit per-tenant versioned policy must contain an accountable approver identifier, an external approval evidence SHA-256 and a non-future approval timestamp. Policy provisioning is privileged governance-only; the operations runtime cannot read or insert policy rows.
- Policy versions are monotonic and immutable. The latest disabled version blocks cleanup.
- The cleanup function is callable only by `nexora_operations_runtime`, requires a signed tenant context plus `identity:session:cleanup`, and deletes only expired verified-session registry rows after the approved post-expiry retention interval.
- Batch size is bounded to 1–1000; rows are locked with `SKIP LOCKED`; each run writes append-only audit evidence.
- The function does not purge tenant revocation records, membership lifecycle audit, invitation records or other compliance evidence. No scheduler is enabled.

**Validation status:** PR #347 PostgreSQL 16, migration-chain, non-superuser role and negative-path tests are pending. Do not treat the retention policy as configured or approved. A qualified legal/compliance reviewer and independent Security reviewer must approve the duration and evidence before a policy row is activated. P2 remains OPEN / NOT ACCEPTED.

See `docs/ADR-0036-SESSION-REGISTRY-RETENTION.md`.


---

## 2026-12-25 — Live Keycloak OIDC evidence and rotation follow-up

PR #346 is merged at `11c17465279b72862e7240dd3c456c21fd388e31`. Its exact PR head `72daba26a915c7941073985630923c9b325f387a` passed 9/9 required workflows, including PostgreSQL 16 Integration. The live OIDC workflow used Keycloak 26.3.3 over TLS, authorization-code + PKCE, state validation and real HTTPS JWKS verification. The access token satisfied `iss`, `aud`, `sub`, `jti`, `iat`, `nbf`, and `exp`; no NEXORA verifier rule was weakened.

**Not yet proven:** live key rotation, JWKS cache refresh on unknown `kid`, and overlap acceptance of old/new tokens. PR #348 and ADR-0037 address this. Production key custody, HSM/KMS, approved overlap duration, compromise response and independent Security approval remain open.


---

## 2026-12-26 — PR #348 merged; live signing-key rotation CI evidence

- PR #348 merged to `main` at `c9dfe640b671da964e46f8a0fa745c87651f0cd1` after all 9/9 required exact-head workflows passed on `81824b260a2445e18aadbb0ab9c5724cb7709c53`.
- The live TLS Keycloak 26.3.3 OIDC workflow passed 2/2 tests: authorization-code + PKCE, ID/access-token signature verification, nonce/issuer/audience checks, signing-key rotation, JWKS cache refresh on new `kid`, and old/new key acceptance while both public keys are published.
- PostgreSQL 16 Integration run [51899803843](https://github.com/blindmoon2020/NEXORA/actions/runs/51899803843) passed, including the 10-minute worker-pool soak and recovery-artifact validation. 78/78 tests passed; 1,208 successful benchmark events; 40.405645 events/sec; event claim-to-ACK P50/P95/P99 115.806847/888.846311/1345.867557 ms; pool wait P50/P95/P99 0.008091/0.011321/0.02354 ms; 442,831 instrumented operations; zero unexpected operational errors; zero test failures; 27 lease takeovers, 7 replays, 4 retries; duplicate suppression 1 Outbox / 7 Inbox. Artifact ZIP SHA-256 `6eda1d982f866f5080ab989933192565b86b479d99e40cc3de2e179b88d98711`; metrics JSON SHA-256 `19ef115c9b168cdbaa1efc37461be57a7a60efcd298816aa11ce2e736892e46c`.
- These are ephemeral CI results only; they do not establish production throughput, availability, RPO/RTO, production HSM/KMS custody or legal/compliance approval.
- Post-merge `main` workflows were triggered on the exact merge SHA. At this update they are still running; the post-merge gate remains PENDING until all required runs complete successfully.

### Current P2 disposition

**Engineering implementation materially advanced; P2 remains OPEN / NOT ACCEPTED for production.** Remaining external/operational gates are: approved production IdP issuer/audience/JWKS trust configuration; production key custody and HSM/KMS/operator governance; approved key-overlap and compromise-response runbook/drill; approved session retention duration and evidence (no cleanup scheduler or active policy until approval); witnessed independent-actor drills for suspension/offboarding/recovery/appeal/dual control; explicit global emergency-revocation authority decision; and independent Security plus qualified Legal/Compliance approval. CI fixtures do not satisfy these approvals. Issue #337 remains open. P3 implementation remains gated on independent P2 acceptance.
