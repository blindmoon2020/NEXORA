# ADR-0037 — OIDC Signing-Key Rotation and JWKS Overlap

- Status: Live Keycloak rotation/overlap CI verified and merged in PR #348; production key custody, trust configuration and operational acceptance remain open.
- Date: 2026-12-25
- Scope: OIDC access-token verification and issuer JWKS key lifecycle.

## Context

P2 requires a real identity-provider integration, HTTPS JWKS verification and key-rotation evidence. Synthetic JWT tests cannot prove that NEXORA's JWKS resolver refreshes its key set when a provider rotates signing keys, nor that previously issued tokens remain verifiable during an overlap window.

## Proposed acceptance contract

1. Pin the expected issuer and HTTPS JWKS endpoint; never derive trust from an unverified token claim.
2. Verify a signed access token using the currently published signing key.
3. When a token presents an unknown `kid`, perform a bounded JWKS refresh and retry verification once; reject if the key remains unknown.
4. A newly activated signing key must be published before tokens are signed with it.
5. Keep the previous public key published for at least the maximum access-token lifetime plus the configured clock-skew allowance. Do not remove old keys while unexpired tokens may still depend on them.
6. Verify that a token signed by the new key passes after JWKS refresh and that a token signed by the previous key remains valid during overlap.
7. Record issuer, key ID, verification outcome and correlation ID in security audit evidence without storing bearer tokens or private key material.

## Test design

The dedicated CI workflow uses an ephemeral Keycloak 26.3.3 realm over TLS. It obtains a user access token through authorization-code + PKCE, verifies the token through live HTTPS JWKS, creates a new `rsa-generated` key provider with a higher priority, and then obtains a second token. The test reuses the verifier with a populated JWKS cache, expects the unknown new `kid` to trigger refresh, and verifies both new and old tokens while both public keys remain published.

All users, passwords, private keys, certificates and realms are disposable CI fixtures. No production IdP, trust anchor, key vault or credential is configured by this ADR.

## Production constraints

- The production overlap duration must be derived from approved token lifetimes, clock skew and incident-response policy; this ADR does not select a production duration.
- Production private-key custody, HSM/KMS integration, key-generation authorization, rotation operator identity, rollback, emergency compromise response and independent Security approval remain open.
- No production issuer is trusted merely because the ephemeral Keycloak test passes.
- Key rotation does not authorize global emergency revocation or weaken tenant-bound session controls.

## Consequences

The live integration test will provide reproducible evidence for JWKS cache refresh and key overlap. It does not certify production key custody, key compromise response, availability or legal compliance.
