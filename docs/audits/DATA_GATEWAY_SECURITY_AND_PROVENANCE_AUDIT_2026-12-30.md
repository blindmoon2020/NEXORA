# Data Gateway — Security, Rights and Provenance Audit (Initial)

**Date:** 2026-12-30  
**Audit branch:** `audit/data-gateway-source-review-2026-12-30`  
**Base:** P3 engineering head `399fa28adf3f95a96d8eaacac392a72325e1cca7`  
**Review type:** source and focused-test inspection; implementation review only, not independent Data/Quant/Security approval  
**Status:** initial audit in progress; no production data-source acceptance

## 1. Scope inspected

Source:
- `src/nexora/data/gateway.py`
- `src/nexora/data/entitlements.py`
- `src/nexora/data/public_series_rights.py`
- `src/nexora/data/public_series_gateway.py`
- `src/nexora/data/temporal_integrity.py`
- `src/nexora/data/https_transport.py`
- `src/nexora/data/fx.py`
- `src/nexora/data/postgres_store.py`
- `db/postgresql/0002_data_entitlements.sql`
- `db/postgresql/0008_entitlement_territory_retention.sql`
- `db/postgresql/0029_least_privilege_market_ingestion.sql`

Focused tests inspected:
- `tests/test_data_gateway_security_probes.py`
- `tests/test_data_entitlements.py`
- `tests/test_data_entitlement_rights_matrix.py`
- `tests/test_public_series_gateway.py`
- `tests/test_public_series_rights.py`
- `tests/test_temporal_integrity.py`
- `tests/test_https_data_gateway_transport.py`
- `tests/test_fx.py`
- `tests/test_fx_conversion_edge_cases.py`
- `tests/test_postgres_market_store.py`
- `tests/test_p4_fx_temporal_independent_reference.py`

This document records static inspection only. No test execution is claimed by this audit branch yet.

## 2. Positive controls observed

### Data quality and freshness
- Gateway validates request bounds, rejects empty/out-of-range/future/stale observations, preserves provider order and delegates duplicate/order/interval checks to the quality layer.
- Provider rows are not silently sorted or repaired.
- Temporal records bind source, series, instrument, event timestamp and a canonical candle-content digest.

### Entitlements and tenant boundary
- Entitlement decisions bind tenant, provider, instrument, purpose, validity window, status, storage and purpose-specific display/redistribution/external-AI rights.
- PostgreSQL entitlement resolution uses `PostgresTenantDatabase.tenant_transaction`, authenticated token/membership context and `market_data:read` scope.
- PostgreSQL observation reads replace the caller's tenant parameter with the authenticated principal's tenant.
- Writes use a narrow `SECURITY DEFINER` ingestion function; migration 0029 gives the runtime role EXECUTE rather than direct table-write access, and the function checks signed tenant context, `market_data:write`, active entitlement and retention.
- Migration 0008 blocks migration if existing entitlement rows lack retention deadlines, then makes `retention_until` NOT NULL.

### Rights and transport
- Public-series rights are exact-match by provider, dataset, series, territory, purpose and validity; unapproved, conditional, unverified, expired or due-for-revalidation manifests fail closed.
- Storage, display, redistribution and external-AI permissions are separate.
- HTTPS transport uses an explicit host allowlist, certificate/hostname verification, no proxy inheritance, redirect rejection, response-size limits and JSON content-type validation.

### FX and multi-currency research
- Direct FX pair and provider identity are checked; stale, future, wide-spread and overflow quotes are rejected.
- FX provider registry is explicit; there is no implicit provider discovery or synthetic fallback.
- Portfolio multi-FX tests include a separate Decimal reference for compounded local and FX returns. This reference does not independently validate the direct quote conversion service itself.

## 3. Findings and limitations requiring follow-up

### DG-01 — Rights approval is represented as metadata, not authenticated evidence
**Observation:** `PublicSeriesRightsManifest` contains `decision`, `third_party_rights_verified`, terms/metadata hashes and URLs. The inspected model does not itself verify a reviewer identity, cryptographic approval signature, external evidence receipt or immutable approval record.

**Risk:** a correctly shaped manifest and matching hashes establish consistency of supplied bytes, not that the terms were legally interpreted, that third-party rights were verified by an authorized reviewer, or that the approval came from an independent person.

**Required work:** define a versioned rights-review record with reviewer principal, role/scope, evidence references, approval time, terms digest, exact use/territory, expiry/revalidation and tamper-evident audit. Keep production series disabled until qualified Legal/Compliance and Data review.

### DG-02 — SQL retention predicate contains a legacy NULL allowance
**Observation:** `PostgresMarketObservationStore._SELECT` contains `retention_until IS NULL OR retention_until > now`. Migration 0008 subsequently requires `retention_until NOT NULL` and aborts if legacy rows are NULL.

**Assessment:** no current bypass is established when the complete migration chain is applied. The read predicate is nevertheless weaker than the current schema invariant and should be aligned to require a non-NULL, unexpired retention deadline explicitly. Add a real PostgreSQL 16 negative test for missing/expired retention and verify the applied schema constraint.

### DG-03 — FX direct conversion uses binary floating-point
**Observation:** `FxQuote`, `FxConversionResult` and `FxConversionService` use Python float for amounts, bid/ask, spread and converted amounts. The inspected independent Decimal reference tests portfolio return compounding, not the direct quote conversion and rounding path.

**Risk:** binary floating-point can introduce rounding differences in financial calculations; additionally, selecting ask as the conservative side is not universally conservative for every asset/liability direction.

**Required work:** add independent Decimal reference vectors for direct/inverse direction, positive and negative exposures, spread boundaries, large/small values and rounding. Quant must define whether conversion is valuation, risk sizing or executable pricing and select side/rounding by exposure semantics. Do not silently change the current API in this audit-only step.

### DG-04 — Content digest does not establish source authenticity
**Observation:** temporal provenance validates timestamps, identity fields and payload SHA-256, while module documentation correctly states that a digest is not source authentication.

**Required work:** provider-specific authentication/signature or independently verifiable source receipt where available; provenance tests for source identity, revisions, late publication, correction and replay. A public URL or hash alone is insufficient.

### DG-05 — Provider operational contract coverage is incomplete in the inspected focused tests
**Observation:** HTTPS transport tests cover TLS, hostname, host allowlist, redirect, size and content-type rejection. The reviewed focused suite does not establish provider-specific pagination, rate-limit/backoff, retry budget, partial-page handling, schema drift, outage recovery or circuit-breaker behavior.

**Required work:** provider adapter contract suite with deterministic fixtures for pagination, throttling, retry-after, partial/duplicate pages, malformed schema, timeouts and provider failover. Retries must not turn stale or incomplete data into accepted data.

### DG-06 — Research and execution price purposes must remain separated
**Observation:** public-series gateway is research/portfolio purpose gated and PostgreSQL ingestion records the research purpose. Existing docs and tests do not establish that a historical public series is an execution-grade quote.

**Required work:** maintain explicit purpose and quality separation. Historical ECB/other public series may support research and backtesting only where licensed; they must not be promoted to executable prices without separate source, latency, market-hours, bid/ask and entitlement validation.

## 4. Test and database evidence still required

1. Run focused Data Gateway, rights, temporal, FX and PostgreSQL market-store tests on this audit branch after any code change.
2. Run the relevant PostgreSQL 16 migration and real-database tests; mocks in `test_postgres_market_store.py` are not a substitute for live PG16 behavior.
3. Add a negative PG16 test proving retention NULL cannot exist after migration 0008 and cannot authorize reads/writes.
4. Add Decimal reference tests for `FxConversionService` itself.
5. Add provider contract tests for pagination, rate limits, retries, schema drift, partial responses and outage behavior.
6. Obtain independent Data/Quant/Security and qualified Legal/Compliance review for exact data series and uses.

## 5. Disposition and safety

- Data Gateway source foundations are promising, but this initial static review does not accept P4 or any real provider/series.
- No live data feed, client display, redistribution, external AI use or execution-grade pricing is approved by this document.
- Do not infer data rights from public accessibility, a content hash or a synthetic test manifest.
- Keep provider fixtures synthetic until exact rights, provenance and security evidence is approved.
- Continue with demonstrated hardening and reproducible tests only; no paid data service is introduced.
- P3 remains internally verified for synthetic engineering only on PR #416 head `399fa28adf3f95a96d8eaacac392a72325e1cca7`; independent human review and P2 production identity/authorization remain open.
