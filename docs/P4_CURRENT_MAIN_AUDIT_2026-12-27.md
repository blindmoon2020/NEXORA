# P4 Data Gateway and Quant — Current Main Audit and Execution Plan

**Audit date:** 2026-12-27  
**Base commit:** `3669c79a84afb556e61e5a98fdb3897785e64f8f`  
**Branch:** `audit/p4-data-quant-entry-2026-12-27`  
**Status:** P4 engineering work initiated; no 99% or production acceptance claimed.  
**Data boundary:** deterministic synthetic fixtures and explicitly rights-cleared public statistical series only. No customer/investor data, live broker, or execution authority.

## 1. Source inspection performed

The following current-main files were inspected:

- Data: `src/nexora/data/gateway.py`, `providers.py`, `quality.py`, `entitlements.py`, `fx.py`.
- Portfolio/Quant: `src/nexora/portfolio/multi_asset_risk.py`, `risk_gate.py`.
- Independent reference: `tools/independent_quant/p4_reference_reproduction.py`.
- Tests: `tests/test_data_gateway_security_probes.py`, `tests/test_p4_external_reference_reproduction.py`, plus repository test inventory for FX, entitlement, calendar, market-store, multi-asset, and stress coverage.
- Governance: `docs/STAGE6_PRIORITY4_DATA_QUANT_AUDIT.md`, `docs/PRIORITY4_REAUDIT_2026-12-09.md`, `docs/PRIORITY4_STAGING_DATA_VALIDATION_PLAN.md`, `docs/PRIORITY4_QUANTITATIVE_KNOWN_ANSWER_BENCHMARK.md`, `docs/data/FREE_DATA_SOURCE_RIGHTS_REVIEW_2026-12-14.md`, and `docs/quant/independent-reference-validation.md`.

## 2. Verified engineering strengths

1. Candle ingestion rejects empty, out-of-range, stale/future, duplicate, out-of-order and structurally unacceptable observations; it preserves provider order rather than silently repairing rows.
2. Provider routing uses an explicit adapter allowlist, checks returned provider and instrument identity, enforces event-time freshness, records failover attempts, and does not average conflicting provider quotes.
3. Data-quality inspection is non-mutating and reports missing intervals, duplicates, ordering, zero-range bars and extreme returns.
4. Entitlements are tenant/provider/instrument/purpose/time scoped, include separate storage/display/redistribution/external-AI flags, and fail closed before provider fetch when no matching entitlement resolves.
5. FX conversion accepts explicitly configured direct pairs, checks provider identity, quote direction, event/receive timestamps, freshness and spread, and uses the ask rate for conservative risk conversion. It does not synthesize inverse/cross rates.
6. Multi-asset risk requires exact timestamp alignment across asset and FX series, rejects stale/future data, and compounds local and FX returns into base currency.
7. Portfolio Risk Gate is separate from optimizer logic, checks policy/evidence, and its decision model defaults to `execution_authorized=False`.
8. A standalone Quant reproduction script imports no NEXORA package and checks two-asset covariance/volatility, three-asset/two-FX calculations and risk-contribution reconciliation.

## 3. P4 findings to resolve

### P4-01 — No approved commercial real-time price feed or deployed Staging feed
**Severity: HIGH / external acceptance blocker.** The current rights review identifies ECB/ESCB and selected OECD public statistics as bounded research candidates after series-level checks; it does not approve a real-time/executable multi-asset feed. No provider activation or licensed Staging ingestion is evidenced. Free API access alone is not a commercial data licence.

**Action:** keep real-time market prices disabled; prepare a series-level rights manifest for any public-statistics pilot; require source ownership, licence version, attribution, revision/vintage, territory, storage and downstream use approvals before activation.

### P4-02 — Entitlement enforcement must be proven end-to-end
**Severity: HIGH / security and rights blocker.** The current entitlement-aware gateway and candle-store wrappers are present, but repository review must trace every downstream read, derived-data export, display, backup and external-AI boundary. A caller-supplied tenant or purpose must never become authoritative without trusted authenticated context.

**Action:** test cross-tenant resolution, expired/revoked rights, purpose escalation, storage/display/redistribution/external-AI denial, retention expiry, provider identity mismatch, and attempts to bypass the entitlement-aware wrappers. Verify database RLS and append/read boundaries on PostgreSQL 16.

### P4-03 — Quant independent reproduction is internal, not external
**Severity: HIGH / model governance blocker.** The standalone script is independently implemented relative to the NEXORA package, but it remains repository-authored evidence. It is not an external reviewer sign-off.

**Action:** retain fixed known answers; add independently sourced cases for near-singular and indefinite covariance, missing observations, multiple FX currencies, factor/specific variance reconciliation, look-through and joint asset/FX stress. Require a separate reviewer environment and signed evidence before quantitative acceptance.

### P4-04 — Instrument master, calendar, correction and point-in-time lineage
**Severity: HIGH / data correctness blocker.** Current calendar alignment consumes a supplied valuation grid; it does not itself certify an authoritative exchange calendar. Production-grade instrument multipliers, tick/lot rules, expiry/settlement metadata, corporate actions and correction/revision history need approved sources and versioned lineage.

**Action:** bind every observation to instrument-master version, venue/calendar version, source event time, receive time, valuation time, correction identifier and transformation digest. Reject unknown or ambiguous metadata.

### P4-05 — Model scope must remain explicit
**Severity: MEDIUM / model limitation.** Current covariance-based risk is historical and linear. It does not by itself establish nonlinear derivative repricing, liquidity horizons, market impact, funding/collateral stress, path dependence or regime robustness.

**Action:** surface unsupported instruments and model limitations in every report; add model extensions only with independently validated pricing and Risk approval. No profitability or loss-bound claims.

## 4. P4 implementation started

The branch now contains an immutable `PublicSeriesRightsManifest`, an exact provider/dataset/series authorization function, and gateway/storage wrappers that enforce the series rights decision before the existing tenant entitlement checks. Tenant entitlement territory is compared to the requested territory at both fetch and persistence boundaries. Deterministic tests cover unapproved/conditional rights, third-party uncertainty, exact series mismatch, territory mismatch, storage/display/redistribution/external-AI restrictions and mandatory revalidation. This is a fail-closed engineering primitive; it is not legal approval of any real series and does not activate a public API connection.

## 5. Ordered engineering work

1. **P4-A Data contract hardening:** canonical provider observation envelope; source identity, event/receive/valuation timestamps, units, currency, instrument/calendar versions, correction lineage and content digest.
2. **P4-B Entitlement boundary tests:** negative tests for cross-tenant, revoked/expired, purpose escalation, storage/display/export/AI and retention paths; PostgreSQL 16 RLS and concurrent entitlement-change tests.
3. **P4-C Temporal and instrument integrity:** DST, leap day, session gaps, corrections, late arrivals, symbol collisions, effective dates, corporate actions and contract metadata.
4. **P4-D FX correctness:** direct-pair orientation, bid/ask semantics, stale/wide/missing quotes, provider failover, multi-currency alignment and independent base-currency reconciliation. ECB reference rates remain research-only, never executable FX prices.
5. **P4-E Quant regression:** independent covariance/factor/contribution/look-through/stress references; near-singular conditioning; PSD and indefinite rejection; deterministic tolerances and reproducible manifests.
6. **P4-F PostgreSQL 16 persistence:** tenant RLS, immutable source lineage, idempotent ingest, correction versioning, keyset pagination and crash/replay behavior.
7. **P4-G Acceptance dossier:** exact commit, commands, passed/failed/skipped counts, raw artifact hashes, independent Security and Quant findings, rights approvals and remaining limitations.

## 6. Public-data rights register

See [P4_PUBLIC_DATA_SOURCE_RIGHTS_REGISTER_2026-12-28.md](data/P4_PUBLIC_DATA_SOURCE_RIGHTS_REGISTER_2026-12-28.md). OECD and ECB/ESCB are conditional statistical research candidates only; no series is enabled until its exact source metadata, third-party rights, attribution, permitted purposes and retention terms are reviewed. Public access or a free API is not sufficient licence evidence.

## 7. Test commands and evidence policy

Focused suites to run on the exact candidate commit:

- `pytest -q tests/test_data_gateway_security_probes.py tests/test_data_entitlements.py tests/test_data_entitlement_rights_matrix.py tests/test_public_series_rights.py tests/test_public_series_gateway.py tests/test_public_series_store.py`
- `pytest -q tests/test_fx.py tests/test_fx_conversion_edge_cases.py tests/test_three_asset_multifx_benchmark.py`
- `pytest -q tests/test_market_calendar_alignment.py tests/test_phase10_point_in_time.py tests/test_postgres_market_store.py`
- `pytest -q tests/test_multi_asset_quant_benchmark.py tests/test_independent_quant_reference.py tests/test_p4_external_reference_reproduction.py tests/test_stress_engine.py tests/test_portfolio_risk_gate.py`
- PostgreSQL 16 integration and security suites, including RLS, concurrency, migration and rollback cases.

No test result is claimed by this planning/audit document. Only exact-commit CI or a recorded local run may be reported as executed. Skipped tests are not passes.

## 8. Acceptance gates

P4 remains **OPEN / NOT ACCEPTED** until:
- source rights and data lineage are approved for each enabled series;
- licensed/authorized data is validated in isolated Staging where available;
- PostgreSQL 16 tenant and entitlement boundaries pass;
- independent Quant reproduces the benchmark from a separate implementation/environment;
- independent Security reviews the full ingestion-to-output path;
- calendar/instrument provenance and model limitations are evidenced;
- exact-head CI, regression, fault and negative tests pass.

P2 remains OPEN pending its independent Security, Legal/Compliance and Database/Operations approvals and operational evidence. P3 remains synthetic-only. P4 work here does not authorize real investor data, client-facing suitability, investment allocation, broker connectivity or live trading.


## 9. P4 temporal, FX and independent Quant validation increment — 2026-12-28

A new branch-level increment adds `src/nexora/data/temporal_integrity.py`:
- immutable source/series/instrument provenance envelope;
- event, publication, revision, receive and ingestion chronology validation;
- mandatory SHA-256 payload digest syntax;
- deterministic point-in-time selection of the latest visible revision per source/series/event;
- fail-closed rejection of duplicate revision identities and malformed timestamps.

New tests:
- `tests/test_temporal_integrity.py`: chronology, digest, future visibility, revision selection and duplicate identity.
- `tests/test_p4_fx_temporal_independent_reference.py`: Decimal-based independent reproduction of three-asset/two-FX compounding, covariance, volatility and risk contributions.

These are synthetic-only tests. A SHA-256 digest proves only content identity, not source authenticity. The new temporal envelope is not yet wired into every ingestion/storage/export path; that end-to-end integration, instrument/calendar version binding, FX stress/failover and PostgreSQL persistence remain follow-up work. The Decimal test is an independent in-repository implementation, not external Quant approval.

Focused validation commands for the candidate branch:
- `pytest -q tests/test_temporal_integrity.py tests/test_phase10_point_in_time.py`
- `pytest -q tests/test_p4_fx_temporal_independent_reference.py tests/test_three_asset_multifx_benchmark.py tests/test_fx.py tests/test_fx_conversion_edge_cases.py`
- `pytest -q tests/test_multi_asset_quant_benchmark.py tests/test_independent_quant_reference.py tests/test_p4_external_reference_reproduction.py`

No test result is claimed until exact-head CI completes.


## 10. Temporal provenance wired into the public-series gateway/storage contract — 2026-12-28

The P4 branch now extends the public-series ingestion path:
- A trusted provider adapter must implement `fetch_temporal_candles` when the public-series gateway is used. It returns each Candle with a `TemporalObservation`; the generic provider path remains backward compatible but does not claim temporal provenance.
- The gateway validates exact provider, dataset/series, instrument and event-time identity, monotonic unique candle timestamps, and a canonical SHA-256 digest of OHLCV content before returning the batch.
- `GatewayResult.temporal_observations` carries the validated immutable provenance alongside candles.
- The public-series storage wrapper revalidates the metadata and passes it through the tenant entitlement boundary only to a delegate implementing `append_with_provenance`. A legacy delegate without this method is rejected; it cannot silently discard provenance.
- Synthetic tests cover valid propagation, digest mismatch and rejection of storage delegates that cannot persist provenance.

**Important remaining gap:** no production PostgreSQL candle-store adapter implementing `append_with_provenance` has yet been evidenced. This increment wires and tests the provider-to-tenant-storage contract, but does not claim durable PostgreSQL lineage persistence. A future adapter must atomically persist candle, provenance and audit evidence under authenticated tenant RLS, with idempotent correction/revision handling and PostgreSQL 16 integration tests.

## 11. FX stress and covariance conditioning diagnostics — 2026-12-28

Added `src/nexora/portfolio/quant_diagnostics.py`:
- symmetric Jacobi eigenvalue diagnostic for validated covariance matrices;
- explicit near-singular relative tolerance and ill-conditioning threshold;
- no eigenvalue clipping, shrinkage, silent regularization or matrix repair;
- joint local-asset/FX shock compounding using `(1+r_local)(1+r_fx)-1`;
- tests for near-singular, finite ill-conditioned, indefinite/asymmetric matrices and combined currency shocks.

Thresholds are diagnostic inputs, not approved portfolio risk limits. The module does not claim model calibration or independent external Quant approval.


## 12. Exact-head regression evidence — 2026-12-28

Candidate head: `574ed5f3eea82749cfbb096597fb1bf2812dafa5`.

- NEXORA CI push run: `52231373243` — test and portfolio-optimizer jobs succeeded.
- Full Python suite: **1,308 passed, 186 skipped, 0 failures, 2 warnings**, 6.45 seconds.
- Focused temporal/FX/Quant suite: **49 passed, 0 skipped, 0 failures**, 0.20 seconds.
- Artifact: `p4-temporal-fx-quant-evidence`, ID `18022899740`.
- Artifact ZIP SHA-256, independently recomputed after download: `edc46e9170eab8c0db4ac32ad4fa1c20f1616c885a4aba46aa4c30900820e743`.
- Artifact manifest records exact tested head `574ed5f3eea82749cfbb096597fb1bf2812dafa5` and internal JUnit SHA-256 values.
- Official ECB daily reference live smoke: run `52231373204` — success; read-only bounded fetch, no persistence or redistribution.

The 186 skipped tests include PostgreSQL suites because the generic CI job did not configure `NEXORA_TEST_POSTGRES_DSN`. This is not PostgreSQL 16 acceptance. A dedicated P4-head PostgreSQL 16 run and a durable PostgreSQL adapter for `append_with_provenance` remain required. P4 remains OPEN / NOT ACCEPTED.


## 13. Durable PostgreSQL temporal provenance storage — 2026-12-28

The P4 storage increment is now implemented on the stacked branch:
- Migration 0037 adds source-series and revision identity to market observations and a separate append-only market-observation temporal-provenance table.
- The provenance table records source, series, instrument, event/publication/revision/receive/ingestion/valuation timestamps, revision identifier and canonical OHLCV SHA-256 digest.
- The table uses ENABLE + FORCE RLS, a tenant policy bound to the signed-context verifier, and an UPDATE/DELETE rejection trigger.
- A fixed SECURITY DEFINER ingestion function rechecks authenticated tenant context, market_data:write scope, active tenant/source/instrument research-storage entitlement, territory, validity and retention.
- Candle and provenance rows are inserted in one database transaction. Same-revision/same-content retries return idempotently; same-revision/different-content retries raise a conflict.
- PostgresTemporalMarketObservationWriter is the concrete append_with_provenance adapter. build_public_series_postgres_store wires the exact-series rights gate -> tenant entitlement boundary -> PostgreSQL provenance writer; there is no non-temporal fallback in this composition.
- The entitlement wrapper now passes the authenticated bearer token and authorization cutoff to the storage adapter rather than dropping those inputs.

New verification:
- tests/test_postgres_temporal_store.py contains unit/contract tests plus a PostgreSQL 16 integration case that writes, replays, conflicts on changed revision content, verifies persisted provenance, and rejects a second tenant without a matching database entitlement.
- The dedicated PostgreSQL 16 workflow now runs this test after the migration/outbox suite.

**Important remaining controls:** exact series rights are currently enforced by the immutable application-level PublicSeriesRightsManifest before storage; migration 0037 independently enforces the tenant/provider/instrument/purpose/territory/storage/retention entitlement, but it does not yet persist and independently re-evaluate the exact series rights manifest in PostgreSQL. The DB function is execute-only for the runtime role, but a direct caller with that role can bypass the application manifest gate if it has an otherwise valid tenant entitlement. A database-backed, versioned series-rights approval or equivalent signed-manifest binding is therefore still required before accepting this path for production. The SHA-256 digest proves payload identity, not source authenticity. No provider is activated, no real investor data is used, and no commercial licence is inferred.

Exact-head PostgreSQL 16 and generic CI results are pending for the latest candidate commit. Until those complete and independent Security/Database review signs off, P4 remains OPEN / NOT ACCEPTED.
