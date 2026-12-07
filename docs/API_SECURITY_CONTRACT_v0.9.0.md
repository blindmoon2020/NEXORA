# NEXORA API Security Contract — v0.9.0

## Implemented surface
The current WSGI boundary exposes:
- `GET /health`: liveness response; it does not imply database readiness or production availability.
- `GET /v1/session`: bearer-token verification and server-side tenant membership resolution.
- `GET /v1/market-data/observations`: available only when the PostgreSQL market-observation store is configured; returns accepted market observations only when tenant RLS, `market_data:read` scope and active provider/instrument/purpose/retention entitlements permit customer display.
- `GET /v1/portfolios`: available only when the PostgreSQL portfolio store is configured; returns tenant-owned portfolio summary fields under RLS and `portfolio:read` scope with stable keyset pagination.

Portfolio mutation, customer administration, order, execution and trading routes are not exposed.

## Authentication and tenant boundary
- Require a bearer token; verify issuer, audience, signature, time claims and token age in the configured authentication adapter.
- Resolve active tenant membership and permissions from trusted server-side storage.
- Never trust client-supplied roles, scopes or tenant membership.
- Return generic authentication failures; do not reveal token, user or membership details.
- Every tenant data query must run in a transaction with verified transaction-local PostgreSQL RLS context.

## Response hardening
The API emits no-store, MIME-sniffing, referrer, frame, CSP, permissions, cross-origin resource and opener policies. CORS is not enabled. HSTS is deliberately left to a verified TLS-terminating reverse proxy; do not emit HSTS over plain HTTP development endpoints.

## Deployment requirements before external exposure
- Production OIDC/JWKS adapter with key rotation, audience/issuer pinning and MFA policy.
- TLS termination, HSTS, request/body/header limits, bounded worker pools and graceful shutdown.
- Shared distributed rate limiting and per-tenant quotas; do not rely on process-local counters in a multi-worker deployment.
- Explicit CORS allowlist only if browser clients require cross-origin access; add CSRF protection for cookie-authenticated flows.
- Centralized redacted logs, request correlation, metrics, tracing, alerting and incident response.
- API contract versioning, schema validation, pagination, idempotency and authorization tests for every endpoint.
- Browser E2E, accessibility, load, abuse and penetration tests.

## Current limitations
This is a minimal security boundary, not a production API deployment. The app does not yet include business endpoints, distributed rate limiting, CORS, CSRF, a production reverse proxy, real IdP/JWKS or production observability. Live execution remains disabled.


## Market-data display endpoint — Phase 5
- Requires bearer token and tenant context; the underlying PostgreSQL repository independently verifies membership and the `market_data:read` scope.
- The endpoint fixes the usage purpose to `display`; clients cannot override it to research, redistribution or external-AI purposes.
- Provider/instrument licensing, `allow_storage`, `allow_display`, active validity window and retention expiry are enforced in the SQL query.
- Uses timezone-aware start/end timestamps and stable keyset cursor fields; page size is bounded by the repository to 1–1,000.
- Rejects unknown/repeated parameters, query strings over 4 KiB and more than 20 query fields.
- Returns PostgreSQL numeric values as decimal strings to avoid binary floating-point conversion.
- Responses remain `no-store`; authentication, authorization, malformed request and backend errors use generic response bodies.

The endpoint is not exposed unless a configured `PostgresMarketObservationStore` is injected. It does not provide portfolio recommendations, customer writes or trading. Distributed rate limiting, per-tenant quotas, production deployment, TLS reverse proxy, browser E2E and load/abuse testing remain mandatory before external exposure.


## Portfolio summary endpoint — Phase 5
- Read-only `GET /v1/portfolios`; absent unless a configured `PostgresPortfolioStore` is injected.
- Requires bearer token, tenant context and the tenant's `portfolio:read` scope.
- PostgreSQL RLS enforces tenant isolation; response contains only portfolio identifier, display name, base currency, version and timestamps (not mandate or position details).
- Stable keyset pagination uses `(updated_at, portfolio_id)`, with a page size capped at 100 and an index matching the ordering.
- Cursor values must be paired and timezone-aware; unknown/repeated parameters and oversized query strings are rejected.
- No portfolio creation, update, deletion, allocation or execution endpoint is provided.
