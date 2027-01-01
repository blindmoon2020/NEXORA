# Local Web Staging Plan

**Status:** implementation plan on an isolated feature branch; not a production deployment.
**Branch:** `feature/local-staging-web-2027-01-01`
**Base:** `main` at `aec7392cd9d9d7de43ff2cbaa9e51ae52b884d77`
**Related audit:** P5 PR #427 remains separate, Draft, open and unmerged.

## Objective

Turn the existing static dashboard prototype into a local, testable NEXORA web workspace while preserving the main product roadmap. The first environment is the product owner's Windows workstation. The target spend is USD 0; no paid hosting, API subscription, broker, KMS, cloud resource or billing activation is authorized.

## Repository inspection findings

- `web/index.html`, `web/app.js` and `web/styles.css` are a static Persian RTL dashboard prototype.
- The dashboard explicitly states that live data and live execution are not connected.
- `src/nexora/api/app.py` already provides a dependency-injected WSGI API boundary, including authentication, revocation, tenant scope, rate limiting, request bounds and read-only market-data/portfolio routes.
- The API cannot safely be started as a production-like service without explicitly configured authentication, revocation, tenant membership, rate-limit and persistence dependencies. Do not invent or bypass those dependencies.
- Existing provider-neutral Data Gateway, public-series rights manifest, tenant entitlements, temporal provenance and quality controls should be reused; do not build a parallel ungoverned data path.
- Existing local PostgreSQL 16 compose profile binds only to loopback. It is a database template, not a complete application deployment.
- Existing generic CI and PostgreSQL 16 workflows must remain intact.

## Delivery phases

### W0 — Safe local baseline
1. Confirm Windows, Python, Git and optional Docker/PostgreSQL availability.
2. Run the existing static dashboard locally without external network dependencies.
3. Record browser and command output; keep secrets out of the repository.
4. Confirm that no live orders, customer data or production credentials are used.

### W1 — Web/API integration foundation
1. Define an explicit local-only application entrypoint and configuration contract.
2. Expose health/readiness diagnostics separately; readiness must fail closed when required dependencies are absent.
3. Serve static assets with safe response headers and same-origin API routing.
4. Add tests for route behavior, missing configuration, unsafe methods, request limits, CORS/CSRF boundaries and error disclosure.
5. Do not create a mock authentication shortcut or weaken the existing API boundary.

### W2 — Data Gateway integration
1. Start with approved public macro/reference series only.
2. Review each provider/dataset entitlement, permitted purpose, display/storage/cache/AI rights and attribution.
3. Keep credentials in local environment variables; never commit keys.
4. Display source, dataset, event/publication/ingestion timestamps, freshness, quality and rights status.
5. Reject stale, malformed, future-dated, unlicensed or ambiguous observations.
6. Do not represent reference/macro series as executable market prices.

### W3 — Portfolio, Risk and Paper workflow
1. Connect read-only portfolio views to the existing tenant-scoped API and stores.
2. Run Risk Gate against explicitly identified synthetic or authorized research inputs.
3. Keep paper execution isolated and auditable.
4. Live broker/order connectivity remains disabled.

### W4 — Reliability and prolonged test
1. Add deterministic unit, integration, browser and PostgreSQL 16 tests.
2. Exercise two-tenant isolation, restart, crash/replay, idempotency, reconciliation and restore.
3. Record uptime, API error rate, freshness/quality failures, latency percentiles, worker throughput, retry/replay counts and reconciliation differences.
4. Start a 30-day observation period only after the local acceptance checklist is met; do not call a CI run a 30-day soak.

## Acceptance and governance

- Synthetic tenants and synthetic investor profiles only until P2/P3 production gates are accepted.
- No customer PII/KYC, real suitability decision, customer-facing allocation or production recommendation.
- No live trading, broker credentials or external order transmission.
- No paid provider, paid cloud service or billing activation without explicit approval.
- Fail closed when identity, tenant context, revocation, data rights, provenance, freshness or persistence is missing.
- Every implementation phase gets tests and evidence on this branch; changes are proposed through a Draft PR and are not merged without approval.

## Main roadmap remains active

This web branch is an enabling workstream, not a replacement for the core NEXORA roadmap. Continue P1/P2 security and identity gates, P3 suitability governance, P4 data/quant validation, P5 tenant isolation/audit/recovery, P6 portfolio/paper execution/accounting, P7 independent Risk Gate/human approval and P8 backup/disaster recovery. P5 PR #427 is not modified by this work.
