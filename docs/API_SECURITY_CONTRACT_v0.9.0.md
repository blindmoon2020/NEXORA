# NEXORA API Security Contract — v0.9.0

## Implemented surface
The current WSGI boundary intentionally exposes only:
- `GET /health`: liveness response; it does not imply database readiness or production availability.
- `GET /v1/session`: bearer-token verification and server-side tenant membership resolution.

Portfolio, customer, order, execution and administrative routes are not exposed yet.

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
