# External Egress and Identity Security Review — 2026-12-14

**Scope:** 9 source modules and 5 focused tests inspected on main; migration 0026 and targeted PostgreSQL integration-test sections were cross-checked. The large integration test file is not marked fully reviewed.
**Review type:** focused static code/test review with PostgreSQL 16 integration evidence present in CI.
**Decision:** core controls are fail-closed and technically integrated; provider approval governance and real IdP/production operations remain open.

## File-by-file results

| File | Result | Evidence / limitation |
|---|---|---|
| `src/nexora/security/egress.py` | PASS — fail-closed gateway | Requires an audit sink; calls trusted approval verifier for public external AI; caller booleans do not establish approval; persists allow/deny before transmission; sink failure denies. |
| `src/nexora/security/data_policy.py` | PASS — non-public external deny | Public external use still requires license and verifier at the gateway. Internal need-to-know is separate. Caller-supplied approval/de-identification flags are not treated as proof for non-public egress. |
| `src/nexora/security/identity.py` | PASS — authentication boundary | Verifies issuer/audience/time claims, requires revocation lookup and active server-side membership; membership/revocation outages fail closed; action-specific step-up checks require scope and recent MFA. |
| `src/nexora/security/oidc.py` | PASS with operational gate | RS256/ES256 only, signed JWT verification, issuer/audience and time checks, bounded token size, HTTPS JWKS factory, bounded timeout/cache, no credentials/query/fragment. Real provider rotation and operational JWKS trust remain unproven. |
| `src/nexora/security/postgres_identity.py` | PASS — PostgreSQL identity stores | Tenant membership read uses signed tenant context and API role; revocation stores SHA-256 jti only, queries private SECURITY DEFINER function, and writes require signed revocation scope. |
| `src/nexora/security/postgres_egress_audit.py` | PASS — durable audit adapter | Persists through authenticated tenant transaction; tenant mismatch and DB outage fail closed. Separate PostgreSQL 16 integration test exercises actual persistence. |
| `src/nexora/ai/postgres_runtime.py` | PASS — composition root | Builds request-scoped orchestrator with PostgreSQL audit sink and required approval verifier; token is documented as server-verified middleware context. |
| `src/nexora/ai/orchestrator.py` | PASS — adapter ordering | Provider allowlist, classification, correlation and egress authorization precede adapter invocation; adapter failures are represented without exposing exception messages. |
| `src/nexora/data/entitlements.py` | PASS — data-use rights boundary | Tenant/provider/instrument/purpose/time/storage/retention/display/redistribution/external-AI checks; provider is not called when entitlement is missing or denied. |
| `tests/test_security_egress.py` | PASS — adversarial policy cases | Covers trusted verifier missing/denied, caller flags, audit failure and classification mismatch. |
| `tests/test_security_identity.py` | PASS — identity rejection cases | Covers issuer/audience/time, membership, jti revocation, revocation outage, malformed result and recent-MFA step-up. |
| `tests/test_oidc_jwt_verifier.py` | PASS — cryptographic negative cases | Uses ephemeral RSA and fake JWKS resolver; rejects invalid signature, wrong issuer/audience, expiry, nbf, missing auth_time, alg=none and unsafe JWKS URLs. This is not a real IdP/JWKS rotation test. |
| `tests/test_postgres_egress_audit.py` | PASS — adapter contract cases | Covers authenticated persistence call, tenant mismatch, invalid identifiers/clock and database outage using a test double; actual PostgreSQL persistence is covered in the separate PostgreSQL integration suite. |
| `tests/test_data_entitlements.py` | PASS — tenant/provider licensing cases | Covers fail-before-provider-call, rights/retention and PostgreSQL resolver behavior; synthetic fixture entitlements do not prove any vendor's legal rights. |

## Findings

1. **EGRESS-APPROVAL-001 — High, implementation/operations gate:** `EgressApprovalVerifier` is currently a protocol injected into the composition root; no concrete production PostgreSQL verifier or approval-record lifecycle is present in the inspected source tree. This is fail-closed: without an independently trusted verifier, even PUBLIC external-AI requests are denied. Do not enable external AI until provider-, tenant-, purpose- and data-rights-bound approvals have a governed, revocable, auditable source.
2. **EGRESS-DATA-002 — High, privacy gate:** non-public data remains denied for external processing. The code does not itself de-identify payloads, verify no-retention contracts, execute deletion or prove vendor-side deletion. Caller booleans are not evidence. Keep INTERNAL/CONFIDENTIAL/RESTRICTED egress blocked.
3. **IDENTITY-IDP-003 — High, operational:** cryptographic tests use ephemeral keys and a fake JWKS resolver. Production issuer/JWKS allowlist, key rotation, revocation latency, outage behavior and provider change notifications require a real approved IdP in controlled Staging.
4. **IDENTITY-MFA-004 — Medium, integration:** action-level `require_step_up` exists and is unit-tested; actual API route/action wiring and real MFA assurance from an approved IdP are not established by these modules alone.
5. **IDENTITY-ROLE-005 — High, operational:** PostgreSQL stores and private revocation functions have actual integration coverage, but deployed role membership, pooler session reset, service-specific grants and emergency revocation drills remain external Staging acceptance gates.

## Acceptance boundary

- P1 egress controls are fail-closed and audit composition exists; external AI is not operationally enabled because a production trusted approval verifier is absent.
- P2 PostgreSQL membership and token-revocation stores are implemented and covered by PostgreSQL integration tests; real IdP/JWKS and deployed role/MFA acceptance remain open.
- No customer, KYC, restricted or non-public data may be sent to external AI/vendor services.
- Stage 6 remains open; 99% engineering acceptance is not established; Stage 7 remains blocked.
- Paper-only execution remains mandatory.
