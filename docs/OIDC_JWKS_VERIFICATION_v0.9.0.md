# NEXORA — OIDC/JWKS Verification Adapter v0.9.0

## Implemented
`src/nexora/security/oidc.py` provides `PyJWTJWKSVerifier`, a cryptographic token-verifier adapter for the existing `AuthenticationBoundary`.

- Accepts only explicitly allowed asymmetric algorithms (RS256 and ES256 by default); rejects `alg=none`.
- Resolves signing keys through a PyJWKClient-compatible JWKS resolver, supporting key identifiers and key-set caching/rotation.
- `from_jwks_url` requires HTTPS and configures bounded network timeout and JWKS cache lifespan.
- Requires issuer, audience, subject, token ID, issued-at, not-before and expiry claims.
- Enforces clock-skew, token age, expiry and not-before using the caller-supplied trusted clock.
- Maps `amr` containing `mfa` plus `auth_time` into `VerifiedTokenClaims.mfa_authenticated_at`.
- Returns generic verification failures without exposing token contents or cryptographic diagnostics to API clients.

## Configuration boundary
The application owner must provide the exact trusted OIDC issuer, audience and HTTPS JWKS URL in deployment configuration. No identity provider, tenant directory, client secret or production key is configured in this repository. JWKS URL allowlisting, outbound egress restrictions, TLS trust, timeout monitoring and key-rotation alerting must be completed in deployment.

## Tests
The optional OIDC CI workflow generates ephemeral RSA keys and tests valid signatures, invalid signatures, issuer/audience mismatch, expiry, future not-before, MFA claim handling, `alg=none` rejection and HTTPS JWKS factory configuration. These tests validate the cryptographic adapter contract, not a live third-party IdP integration.

## Remaining production gates
- Select and configure the production IdP and tenant membership source.
- Validate access-token format and claim semantics with the actual IdP.
- Configure JWKS egress allowlist, TLS, timeout, cache and rotation alerting.
- Enforce role-specific MFA freshness and privileged-session policies.
- Conduct independent security review and penetration testing.
