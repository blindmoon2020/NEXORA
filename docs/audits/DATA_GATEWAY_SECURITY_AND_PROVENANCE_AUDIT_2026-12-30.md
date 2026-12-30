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


## 6. Follow-up engineering evidence — 2026-12-30

**Implementation head reviewed:** \`947d9f359274386256f38f4d6901926668a777e8\`  
**Scope:** source changes and CI evidence for the Data Gateway PostgreSQL path and direct FX Decimal conversion. This remains an engineering review, not independent legal, compliance, security or quantitative sign-off.

### DG-02 — PostgreSQL retention and tenant enforcement

- Dedicated Data Gateway PostgreSQL 16 run: [52727626289](https://github.com/blindmoon2020/NEXORA/actions/runs/52727626289).
- PostgreSQL server major version was checked as 16 before executing the integration test.
- JUnit: **1 test, 0 failures, 0 errors, 0 skipped**; runtime 0.700 s.
- Test exercises the real \`nexora.ingest_market_observation\` SECURITY DEFINER function, signed tenant context, \`market_data:write\`, denied direct entitlement SELECT, active entitlement, persisted provenance, expired retention, cross-tenant non-reuse and NOT NULL retention.
- Artifact ID: \`18230953959\`; ZIP SHA-256: \`834244baacdfaca4ad2de0597d06d8d16c06466a08121617945f68cdda8373f8\`.
- Manifest \`tested_head_sha\` and \`workflow_sha\` both equal the implementation head above; manifest JUnit hash matches the extracted JUnit SHA-256.

The general PostgreSQL 16 worker workflow now correctly skips worker-soak evidence validation when the 10-minute worker suite is intentionally skipped on focused feature branches. Both push run [52727626325](https://github.com/blindmoon2020/NEXORA/actions/runs/52727626325) and PR run [52727635288](https://github.com/blindmoon2020/NEXORA/actions/runs/52727635288) completed successfully; the Data Gateway PostgreSQL 16 test passed, while the separate worker soak and its metrics validation were skipped by design. This is **not** evidence that the worker soak passed.

### DG-03 — Direct FX Decimal reference, direction and rounding

- FX quote bid/ask, input amount, selected rate, converted amount and spread are normalized to \`Decimal\`; spread and conversion use a 40-digit local context.
- Direct-pair direction is explicit: \`asset\` uses bid (liquidation value), \`liability\` uses ask (cover cost). Amounts remain absolute; the selected direction is retained in the result. The default remains \`liability\` to preserve the previous ask-side behavior.
- Spread acceptance is inclusive at the configured maximum; a quote is rejected only when spread is greater than the configured maximum. An exact-boundary reference test and just-below-boundary rejection test were added.
- The conversion path does not infer currency minor units or silently round. \`quantize_fx_amount\` requires explicit decimal places and a named Decimal rounding mode; tests cover HALF_EVEN, HALF_UP, DOWN and UP.
- The new direction, spread-boundary and explicit-rounding tests are included in the full test suite. The focused P4 job was subsequently expanded to include \`tests/test_fx.py\`; its exact-head rerun is required before final acceptance.
- The direction convention is an engineering contract, not yet an independently approved NEXORA accounting policy. Quant/Risk must confirm the treatment of signed positions, liabilities, fees, and cross rates before production use.
- No implicit currency-rounding policy has been selected. Currency-specific scale, cash rounding, accounting rounding and exposure-conservative rounding remain distinct policy decisions.

### DG-05 — Provider operational contracts: disposition

The inspected provider boundary remains a minimal \`fetch_candles(...)\` protocol returning a sequence. The HTTPS transport provides useful security controls (TLS verification, host allowlist, redirect rejection, response-size cap and JSON content-type checks), but it is a transport primitive, not a complete provider adapter.

| Contract capability | Evidence in current implementation | Audit disposition |
|---|---|---|
| Endpoint allowlist, TLS and redirect rejection | \`HttpsJsonTransport\` and TLS integration tests | Implemented at transport layer |
| Response-size and JSON validation | Bounded read and content-type/JSON checks | Implemented at transport layer |
| Pagination/cursors and partial pages | No provider-neutral pagination contract | Open |
| Rate-limit handling and Retry-After | No retry/backoff contract | Open |
| Retry budget, idempotency and outage recovery | No generic provider resilience policy | Open |
| Duplicate-page detection and schema version/drift | No provider contract suite covering these cases | Open |
| Circuit breaker/failover semantics | FX has explicit provider priority; market-data gateway has no equivalent operational contract | Open |

No provider-specific adapter, live endpoint or paid data source is enabled by this PR. These missing operational capabilities must be implemented and tested against a named provider contract before onboarding a feed; generic retries must never convert stale, partial or duplicated responses into accepted observations.

### DG-01 / DG-04 / DG-06 — Data Rights and source provenance: disposition

- Rights authorization is fail-closed and exact-match on provider, dataset, series, territory, purpose, validity and revalidation deadline.
- Storage, display, redistribution and external-AI permissions are separate; unapproved, conditional, unverified, expired or revalidation-due manifests are rejected.
- Terms and metadata hashes provide byte-level consistency only. They do not prove the identity or authority of the reviewer, authenticate the source, or establish that a licence legally permits a particular use.
- The manifest's \`third_party_rights_verified\` flag is supplied metadata; it is not an independently verified legal attestation.
- No terms-of-use interpretation, third-party-rights determination, territory clearance, redistribution permission or external-AI permission is granted by this engineering audit.

**Release gate:** keep real public-series and commercial-provider ingestion disabled until an authorized reviewer records exact evidence for provider, dataset, series, territory, intended use, storage/display/redistribution/AI permissions, attribution, retention, expiry and revalidation; obtain qualified Legal/Compliance and independent Data/Security review. Public accessibility and synthetic test fixtures are not a substitute.

### 7. Overall disposition

The PostgreSQL 16 Data Gateway integration and direct FX Decimal engineering tests have reproducible CI evidence on the implementation head cited above. Provider operational contracts and independent Data Rights verification are **not complete**. P4 is not approved for production or customer-facing use; research-only synthetic testing remains the permitted scope. The open worker soak is a separate acceptance item and is not covered by the focused feature-branch runs.


### Exact-head consolidated CI confirmation — head \`a22f48554a03afc26e7ae45ef80dac4d3e0e4ab7\`

- Full CI PR run [52727967617](https://github.com/blindmoon2020/NEXORA/actions/runs/52727967617): success; both \`test\` and \`portfolio-optimizer\` jobs passed.
- Full-suite JUnit: **1,511 collected; 1,324 passed; 0 failed; 0 errors; 187 skipped**. The skips are optional/integration/browser tests not enabled by this generic CI job; they are not counted as passing PostgreSQL tests.
- Focused P4 JUnit: **70 passed; 0 failed; 0 skipped**. This run explicitly includes \`tests/test_fx.py\`, including asset/liability side, exact spread threshold, and rounding policy tests.
- Artifact ID \`18231786140\`; ZIP SHA-256 \`7a39d92ca2fb4c2d1cee4778367b14fd2c66b45f4b2a2c97d5f484235216556e\`.
- Full-suite JUnit SHA-256: \`e777d6f819c63cf7f267692c332d632840c9313a0cb0444127551846c09b2e77\`.
- Focused JUnit SHA-256: \`d06482b29aea3961637555facfe2ee1ded3b5ccb45af256fcd1f207b0381a5f2\`.
- Manifest \`tested_head_sha\` matches the exact implementation head. \`workflow_sha\` is the GitHub PR merge ref SHA \`98fd983be69eec98365dbb6263b2da0280cc57c9\`; both are recorded separately and the manifest file hashes match the downloaded JUnit files.

Dedicated PostgreSQL 16 Data Gateway PR run [52727967682](https://github.com/blindmoon2020/NEXORA/actions/runs/52727967682) also succeeded on that same head:
- PostgreSQL major version check: success.
- Data Gateway integration: **1 passed; 0 failed; 0 errors; 0 skipped**.
- Artifact ID \`18231126577\`; ZIP SHA-256 \`3a3c62af5967ca3eaf57ebeb728302aa80d42ad56d80914585a6e2301d932e3d\`.
- Manifest \`tested_head_sha\` = \`a22f48554a03afc26e7ae45ef80dac4d3e0e4ab7\`; \`tested_merge_sha\` and \`workflow_sha\` = \`98fd983be69eec98365dbb6263b2da0280cc57c9\`. The JUnit hash matches the artifact's extracted test file.

PostgreSQL 16 Integration PR run [52727967727](https://github.com/blindmoon2020/NEXORA/actions/runs/52727967727) completed successfully. The Data Gateway test passed. The 10-minute worker soak and its recovery-metrics validator were skipped on this focused feature branch by design; no worker-soak acceptance is claimed.

## 8. Provider contract conformance and Data Rights review preparation — 2026-12-30

**Branch:** feat/p4-provider-contract-conformance-2026-12-30  
**Validation status:** implementation added; exact-head CI pending at the time of this report update.

### DG-05 — Provider-neutral operational contract implementation

Added a provider-neutral contract runner and deterministic tests:
- Normalized immutable page envelope with schema version, request ID, continuation cursor and explicit partial-page marker.
- Cursor-loop, repeated request ID, duplicate record, empty continuation page, unsupported schema and maximum-page rejection.
- Bounded retry budget for adapter-classified transient failures.
- Numeric or HTTP-date Retry-After parsing in HTTPS transport; 429, 500, 502, 503 and 504 are exposed as typed retryable provider errors. Permanent client errors are not retried.
- Circuit breaker with threshold, open interval, single half-open recovery probe and cooldown restart after a failed recovery probe.
- Stable record identity is mandatory to detect duplicates across pages.

The generic runner is deliberately network-agnostic. It does not silently repair partial or stale data and does not create an actual provider adapter. Each future provider adapter must map its response schema and HTTP errors to this contract and pass the same conformance suite before onboarding. No live provider is connected.

### DG-01 — Independent Data Rights review packet

Prepared:
- docs/audits/DATA_RIGHTS_INDEPENDENT_REVIEW_PACKET_2026-12-30.md

The packet specifies series-level evidence, purpose-separated permissions, reviewer independence, authority and conflict declarations, captured terms/metadata hashes, authenticated approval reference, revalidation and sign-off responsibilities.

**Status remains NOT REVIEWED / NOT APPROVED.** No independent reviewer is assigned. The current manifest boolean third_party_rights_verified is supplied metadata and is not an authenticated reviewer signature. Synthetic OECD-like test identifiers and terms references are not legal evidence and do not establish any conclusion about OECD licensing.

### Release boundary

Provider contract implementation and tests do not authorize any data source. Keep live ingestion, customer display, redistribution, external-AI processing and production storage disabled until exact provider/dataset/series/territory/purpose review and authenticated independent Data, Security and qualified Legal/Compliance approval are recorded. The review packet is preparation only; it is not an independent review.

### Exact-head CI evidence — provider contract branch

**Validated implementation/workflow head:** 9c38a50bb2baed14a14eaef17500976fea86f585  
**Workflow:** [NEXORA CI run 52735386940](https://github.com/blindmoon2020/NEXORA/actions/runs/52735386940) — all three jobs succeeded.

- Full suite: **1,532 collected; 1,345 passed; 0 failed; 0 errors; 187 skipped**.
- Focused P4 temporal/FX/Quant suite: **70 passed; 0 failed; 0 skipped**.
- Provider contract and HTTPS transport suite: **31 passed; 0 failed; 0 skipped**.
- Real PostgreSQL 16 Data Gateway integration: **1 passed; 0 failed; 0 errors; 0 skipped**. The job explicitly checked PostgreSQL major version 16.

**Artifact evidence**
- Full/Focused/Provider artifact ID: 18234766749; ZIP SHA-256: df8cb12b2f4ed28f29e8c95391a6b58c4f16229a4dcff1b41c74d246a99471f5.
- Full JUnit SHA-256: 20aadf5a518bab42afc51cebe4661ca67e609199cb18dfea66ef790b0674b814.
- Focused JUnit SHA-256: b7f52544bf0748c34d44e8bda820117a1c24be89024158eaa133b55c4b5a56f9.
- Provider contract JUnit SHA-256: 1a0bceed68df391f87e5a60caa0f6238d65d71df5a9c5e522312a8ac1459477c.
- PostgreSQL 16 artifact ID: 18233289560; ZIP SHA-256: 72f050ccb3aab9ff6a2af613ec3d32b7451cfe2ca204c0bd393424388f4181a4.
- PostgreSQL 16 JUnit SHA-256: 5d7b8f6536bfd7398913c9f82a332ba59c4e6e7bba8525e2192ee9170b572bc1.
- Both manifests bind tested_head_sha to 9c38a50bb2baed14a14eaef17500976fea86f585 and their JUnit hashes match the downloaded files. The CI workflow SHA and PR merge SHA are separately recorded in the PG16 manifest.

The first run exposed four defects in test fixtures/assertions; they were corrected and the successful exact-head run above supersedes that failed attempt. No production-source test failure remained.

**Remaining DG-05 scope:** no named provider adapter, provider-specific pagination parser, provider failover, real source authentication or live endpoint is enabled. The generic runner must be integrated and conformance-tested by each future provider adapter. This test suite does not establish a provider SLA or live-feed readiness.

**Data Rights status:** the independent review packet is prepared, but no independent reviewer is assigned and no production series is approved. The current manifest boolean is not authenticated approval. Legal/Compliance, Data and Security sign-off remain open.
