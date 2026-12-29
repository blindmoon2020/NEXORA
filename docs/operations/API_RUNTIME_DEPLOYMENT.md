# NEXORA API Runtime and Dashboard Connection

**Status:** implementation and configuration contract; deployment is not yet
approved or active. This API is read-only. Live execution remains disabled.

## Runtime composition

`nexora.api.runtime:create_app()` composes the existing API with:
- HTTPS OIDC/JWKS JWT verification;
- PostgreSQL-backed tenant membership and token-revocation stores;
- tenant-context signing and verification;
- PostgreSQL portfolio and market-observation stores;
- bounded database pools and the API's request-size/quota controls.

The runtime fails closed if required configuration is missing, if the signing
key is invalid, or if PostgreSQL does not use `sslmode=verify-full`. There is
no fake-authentication, demo-database, or plaintext fallback.

Install the required extras:

```bash
python -m pip install -e ".[postgres,oidc,api]"
```

Required environment variables (values are deployment secrets/configuration;
never commit them):

| Variable | Requirement |
|---|---|
| `NEXORA_DATABASE_URL` | PostgreSQL DSN with `sslmode=verify-full`, trusted CA and hostname validation |
| `NEXORA_OIDC_ISSUER` | Exact HTTPS issuer configured in the identity provider |
| `NEXORA_OIDC_AUDIENCE` | Audience expected in signed API access tokens |
| `NEXORA_OIDC_JWKS_URL` | HTTPS JWKS endpoint |
| `NEXORA_TENANT_CONTEXT_SIGNING_KEY_B64` | Strict Base64 encoding of at least 32 random bytes |
| `NEXORA_TENANT_CONTEXT_KEY_ID` | Non-secret key version identifier |
| `NEXORA_OIDC_JWKS_ALLOWED_HOSTS` | Optional comma-separated lowercase hostname allowlist when JWKS is hosted separately |

Optional bounded settings:
- `NEXORA_API_POOL_MIN_SIZE` (default 1, maximum 10)
- `NEXORA_API_POOL_MAX_SIZE` (default 4, maximum 20)
- `NEXORA_API_RATE_LIMIT_REQUESTS` (default 120 per 60 seconds)

## Process and network boundary

The current API rate limiter is process-local. Until a shared atomic rate-limit
store is implemented, run exactly one Gunicorn worker and one thread:

```bash
gunicorn --workers 1 --threads 1 --worker-class sync --timeout 30 \
  --bind 127.0.0.1:8000 'nexora.api.runtime:create_app()'
```

Bind only to loopback behind an approved TLS reverse proxy. Serve the static
dashboard and `/health`, `/v1/*` API routes from the same HTTPS origin. Do not
enable permissive CORS. The identity provider must register the dashboard as a
public Authorization Code + PKCE (S256) client, without a client secret. Its
token endpoint must permit the dashboard origin if browser token exchange is
cross-origin. The dashboard client stores the PKCE verifier/state in
`sessionStorage`; access tokens remain in memory only and are cleared on
disconnect or page reload.

The API's identity and data pools are separate, bounded pools. Monitor both
pools and PostgreSQL connection capacity before increasing worker count.
Horizontal scaling is blocked until rate limiting is backed by a shared,
atomic store.

## Dashboard runtime configuration

Copy the public template `apps/demo-web/runtime-config.js` into the approved
deployment configuration and set:
- `apiBaseUrl`: blank or the dashboard's own HTTPS origin;
- `tenantId`: the tenant UUID configured in PostgreSQL membership;
- `oidcIssuer`: exact issuer URL;
- `oidcClientId`: public SPA client ID;
- `oidcScope`: scope that obtains a signed JWT access token for the configured
  API audience (default `nexora-api`);
- `redirectUri`: exact registered callback URL.

No secret, signing key, database DSN or access token belongs in this file.
The dashboard authenticates through Authorization Code + PKCE, calls
`GET /health`, `GET /v1/session` and `GET /v1/portfolios`, and renders only
the returned tenant-scoped portfolio metadata. It suppresses synthetic metrics
after connection. Risk, suitability, valuation, positions, research and audit
panels remain explicitly unavailable until their corresponding read APIs and
data contracts are implemented and independently tested.

## Current API surface and limitations

- `GET /health`: process health only; not a database readiness proof.
- `GET /v1/session`: verified subject, tenant, roles and scopes.
- `GET /v1/portfolios`: tenant-scoped portfolio metadata.
- `GET /v1/market-data/observations`: tenant- and purpose-scoped observations;
  requires `market_data:read` at both API and storage boundaries.

No endpoint in this change places orders, changes allocations, mutates risk
limits, or executes trades. Production deployment, live identity-provider
registration, TLS proxy validation, PostgreSQL 16 acceptance and independent
Security/Operations approval remain separate gates.
