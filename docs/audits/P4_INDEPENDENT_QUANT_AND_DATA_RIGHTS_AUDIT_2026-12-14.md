# P4 — Independent Quant and Data Rights Audit (2026-12-14)

**Audit base:** `main` at `78379be6f9fd37f4eb8cfc9e326842ab5e49d6bf`  
**Working branch:** `p4/independent-quant-data-rights-ecb-live-2026-12-14`  
**Decision:** P4 remains OPEN; no 99% acceptance is claimed.

## 1. Independent repository review

The audit reviewed the current Data Gateway, provider registry, FX conversion, entitlement resolver, multi-asset return panel, covariance validation, stress engine, known-answer tests, market-calendar tests, Staging gate and current free-source rights assessment.

### Confirmed engineering strengths

- Data Gateway rejects empty, stale, future-dated, out-of-range, duplicate and out-of-order observations; it does not silently repair provider output.
- Provider routing is explicit and allowlisted. Provider identity, instrument identity and event/receive timestamps are checked.
- FX conversion requires a configured direct pair, preserves event/receive provenance, applies freshness and spread limits, and has no implicit synthetic fallback.
- Multi-asset returns use exact timestamp alignment and explicit base-currency FX return semantics; missing observations are not silently forward-filled or dropped.
- Covariance and portfolio-risk tests include independently recomputed known answers, near-singular PSD/indefinite cases, multi-FX conversion and joint asset/FX stress.
- Data entitlements are tenant/provider/territory/instrument/purpose/time scoped, and storage, display, redistribution and external-AI rights are separate flags.

These are internal engineering controls and test evidence, not external model validation.

## 2. P4 findings

### P4-2026-001 — No approved real-time or historical market-price feed
**Severity:** HIGH — acceptance blocker.

No commercially cleared, free multi-asset OHLCV/quote provider is configured or evidenced. The ECB source is an official daily statistical reference series, not an executable quote, intraday feed, bid/ask or liquidity observation. This branch adds an opt-in live ECB smoke test for the exact series `EXR/D.USD.EUR.SP00.A`; it is limited to schema, series identity, numeric validity, date ordering and freshness. It does not authorize client display, redistribution, external-AI processing or trading use.

### P4-2026-002 — Dataset-specific rights remain an activation prerequisite
**Severity:** HIGH — legal/data governance blocker.

The 2026-12-14 rights screen treats ECB/ESCB public statistics as a candidate for bounded research ingestion subject to exact series ownership, source attribution and unmodified reproduction. Third-party components remain excluded unless separately licensed. No entitlement is activated by a code test. The ECB live test is non-persistent and non-redistributive and carries no client data.

OECD remains per-dataset review only. FRED is not approved for commercial client use or AI training absent written series-specific permission and legal review. The community exchange-api is not an institutional source of record.

### P4-2026-003 — Entitlement use matrix needs direct regression evidence
**Severity:** MEDIUM/HIGH.

The existing entitlement tests covered storage and external-AI denial, but lacked a compact explicit matrix for suspended/expired/revoked states and the separate display/redistribution flags. This branch adds direct positive and negative tests for each boundary. Passing these tests validates the evaluator, not every downstream display/export/storage call site. End-to-end egress review remains required.

### P4-2026-004 — Quant references are internal, not external independent sign-off
**Severity:** HIGH — model governance blocker.

Known-answer tests independently recompute sample covariance, portfolio variance, risk contributions, FX conversion and stress outputs. They are still maintained in the same repository and may share assumptions with production code. External Quant reproduction in a separate environment, with signed/versioned evidence, remains outstanding.

### P4-2026-005 — Calendar and instrument metadata are not authoritative live feeds
**Severity:** HIGH — data correctness blocker.

Calendar alignment tests use deterministic fixtures. No authoritative, licensed and versioned production calendar/instrument master, contract multipliers, corporate-action/correction feed or settlement metadata is evidenced. Real-data Staging cannot be accepted until those dependencies are approved and reconciled.

## 3. Live ECB smoke-test contract

- Source: European Central Bank Data Portal SDMX API.
- Exact series: `EXR/D.USD.EUR.SP00.A` (daily USD reference rate against EUR).
- Transport: public read-only CSV endpoint; no API key or secret.
- Use: transient engineering smoke test only; no persistence or redistribution.
- Validation: HTTP status/content type, bounded response size, required SDMX CSV columns, exact series/currency identity, finite positive values, unique ascending observation dates and maximum seven-calendar-day age.
- Attribution for any later permitted reproduction: `Source: ECB statistics`; preserve observations accurately and disclose transformations.
- Important limitation: the ECB rate is a daily reference statistic, not executable bid/ask, intraday price, or liquidity evidence.

The live test is opt-in and runs only in the dedicated scheduled/manual GitHub Actions workflow. A skipped opt-in test is not a pass. No successful live-data run is claimed until GitHub Actions records a successful run against an exact commit.

## 4. Test plan and acceptance

1. Run the new entitlement rights matrix and existing Data Gateway/FX/Quant/calendar regression tests.
2. Run the opt-in live ECB smoke test in GitHub Actions and archive its exact run/commit evidence.
3. Independently reproduce the published Quant known answers outside this repository.
4. Review all downstream data-use paths: storage, display, export/redistribution, derived data, logs, backups and external AI.
5. Approve authoritative calendar/instrument metadata and a licensed market-price source before real-price Staging.
6. Obtain independent Quant, Security, Data Governance, Risk and Operations sign-offs.

**P4 status remains OPEN** until these gates are evidenced. No performance claim, client-data entitlement, real-time-data readiness or live-trading authorization follows from this work.

## References

- ECB reuse policy: https://www.ecb.europa.eu/stats/ecb_statistics/governance_and_quality_framework/html/usage_policy.en.html
- ECB SDMX API: https://data.ecb.europa.eu/help/api/data
- ECB SDMX technical query guidance: https://docs.sdmx.org/latest/rest_api/data/


## 5. Follow-through audit — storage, egress and independent reproduction

### P4-2026-006 — Low-level SQLite persistence can bypass licence evaluation
**Severity:** HIGH — integration/architecture gate.

- `SQLiteCandleStore.append()` is a raw low-level persistence API and does not itself resolve a tenant entitlement, check `allow_storage`, or enforce `retention_until`.
- The tenant-scoped PostgreSQL market-observation read path does query active entitlements and storage/display/redistribution/external-AI flags, with a retention predicate. The tenant transaction and RLS boundary remain separate controls.
- This follow-through adds `EntitlementAwareCandleStore`, which resolves tenant/provider/instrument/research/storage rights, checks the observation validity/retention timestamps and passes `tenant_id` to a tenant-aware persistence delegate. Tests assert denied/missing/expired/mismatched entitlements never reach storage.
- The current `SQLiteCandleStore` schema has no tenant key. The wrapper deliberately passes `tenant_id`; therefore the raw SQLite adapter is incompatible and fails before writing rather than silently dropping tenant scope. It must not be used for multi-tenant licensed observations.
- **Residual:** no production tenant-aware SQLite candle adapter or ingestion composition wiring is yet evidenced. Direct raw SQLite access remains a non-tenant-isolated low-level path; keep it limited to isolated tests/local synthetic data until a tenant-keyed schema and tenant-scoped reads are implemented.

### P4-2026-007 — External AI approval remains fail-closed but not operational
**Severity:** HIGH — privacy and data governance gate.

- `EgressGateway` requires a trusted server-side approval verifier and a durable audit sink before an outbound model adapter is called.
- The production composition root accepts an `EgressApprovalVerifier` protocol, but the reviewed source tree does not provide a production verifier backed by a governed, revocable provider/tenant/purpose entitlement record.
- Consequently, no external-AI use should be enabled in production. Non-public data remains denied; PUBLIC requests are also denied unless the trusted verifier and durable audit path are configured.
- The code does not prove vendor-side no-retention, deletion, or de-identification. Caller booleans are not evidence.

### P4-2026-008 — Backups and derived artifacts need dataset-level retention lineage
**Severity:** HIGH — lifecycle gate.

- PostgreSQL backup/restore and archive integrity controls are present, but the reviewed backup interfaces do not carry per-dataset entitlement expiry/retention metadata into an independently verifiable deletion workflow.
- A backup's technical integrity does not prove every contained dataset remains licensed for retention. Backup expiry, legal hold, restoration filtering and deletion verification need a governed policy before customer/vendor datasets are stored.

### Standalone Quant reproduction performed

A separate standard-library-only script was added at `tools/independent_quant/p4_reference_reproduction.py`. It imports no NEXORA production module and independently computes sample covariance, portfolio variance, risk contributions, cross-currency simple returns and a three-asset/two-FX covariance result.

Independent calculation results reproduced:

| Benchmark | Reproduced value |
|---|---:|
| Two-asset sample covariance A/A | 0.01666666666666667 |
| Two-asset sample covariance B/B | 0.001666666666666667 |
| Two-asset sample covariance A/B | 0.005 |
| Two-asset volatility | 0.09309493362512627 |
| Two-asset risk contribution A | 0.8307692307692308 |
| Two-asset risk contribution B | 0.16923076923076927 |
| Three-asset / two-FX volatility | 0.005580467983661091 |
| US equity risk contribution | 1.4677569456044897 |
| EU equity risk contribution | -0.27326951690258844 |
| UK bond risk contribution | -0.1944874287019014 |

The independent reproduction matches the published deterministic reference outputs. This is a technical cross-check, not an external qualified Quant review, and does not validate live-market assumptions, estimation windows, tail risk or predictive performance.

### New test coverage

- `tests/test_entitlement_aware_candle_store.py`: missing, suspended, tenant-mismatched, provider-mismatched, storage-denied and expired-retention cases are denied before the persistence adapter is called; a valid entitlement permits the write.
- `tests/test_p4_external_reference_reproduction.py`: executes the standalone independent benchmark with no imports from the production package.
- Tests additionally prove the storage delegate receives tenant_id and that a non-tenant-aware raw adapter is rejected before its append method executes.
- Exact PR #272 head `342cb06fd4871898cf515e32297f27bfebbd8902`: NEXORA CI **1012 passed, 145 skipped**; Security Checks, PostgreSQL 16 Integration, NEXORA PostgreSQL Integration, Browser E2E and OIDC/JWT all succeeded.
- Post-merge commit `5b80b5d653e4957ffad600bb5acb26fecdbb0f6c`: NEXORA CI **1012 passed, 145 skipped**; Security Checks, PostgreSQL 16 Integration, NEXORA PostgreSQL Integration and OIDC/JWT all succeeded. Browser E2E passed on the exact PR head.
- Post-merge live ECB workflow run [49236195742](https://github.com/blindmoon2020/NEXORA/actions/runs/49236195742) also succeeded.

### Updated P4 decision

P4 remains **OPEN / NOT 99% ACCEPTED**. The next engineering gates are: wire the entitlement-aware store into every ingestion composition path; establish a production trusted egress approval verifier or keep external AI disabled; define backup retention/deletion lineage; record a successful live ECB workflow; obtain external Quant sign-off; and approve a licensed real market-price feed plus authoritative instrument/calendar metadata before Staging.


### Live ECB evidence — 2026-12-14

- Workflow run: [49235799627](https://github.com/blindmoon2020/NEXORA/actions/runs/49235799627)
- Tested commit: `2dabe280ecd70515cc29a6ae07359f4f48cfd988`
- Job: `ecb-live-reference` / `151470220177`
- Result: **success — 1 passed**.
- Validations: HTTP 200, CSV content type, bounded payload, required columns, exact fully qualified series key `EXR.D.USD.EUR.SP00.A`, currency/denominator identity, finite positive observations, unique ascending dates and freshness within seven calendar days.
- Initial attempt failed because the CSV `KEY` field includes the `EXR.` dataset prefix; this assertion was corrected and the subsequent live run passed.
- No response body or observations are persisted by this test; the check is transient and non-redistributive.


### P4-2026-009 — No atomic licensed PostgreSQL market-data write boundary
**Severity:** HIGH — ingestion acceptance blocker.

- The existing PostgreSQL market-observation store was read-only. The new `PostgresMarketObservationWriter` adds a write boundary that requires `market_data:write`, authenticated tenant context and a matching active provider/instrument/territory/research/storage entitlement.
- The entitlement row is selected `FOR SHARE` inside the same transaction as the insert. This prevents a concurrent entitlement revocation/update from racing between the authorization decision and the persistence operation.
- The insert stores the entitlement ID and agreement hash in provenance, uses Decimal values, and is atomic across a bounded batch. If any observation lacks rights, the transaction fails rather than partially persisting the batch.
- Real PostgreSQL 16 integration coverage provisions a tenant, instrument and entitlement, persists an accepted observation, verifies provenance under RLS, and rejects an unlicensed provider.
- PR #274 merged as `d0b8324fb0049628528262cc232c3cc8e58ebefe`; exact PR head `f55feca6fbacc6fc39f7ca59e5b623ed6b2e7d5b`. Exact-head CI: **1018 passed, 146 skipped**; PostgreSQL 16 Integration, NEXORA PostgreSQL Integration, Security Checks, Browser E2E and OIDC/JWT all succeeded. The live ECB workflow also succeeded.
- Post-merge main CI: **1018 passed, 146 skipped**; PostgreSQL 16 Integration, NEXORA PostgreSQL Integration, Security Checks, OIDC/JWT and live ECB all succeeded. Browser E2E passed on the exact PR head.
- The first PostgreSQL integration attempt exposed a test helper signature mismatch; it was corrected and the rerun passed. No production defect was hidden or waived.
- **Residual:** the writer requires an authorized `market_data:write` scope. No production API/worker composition path is yet wired to it; this PR establishes the storage boundary and test evidence only. Raw SQLite remains unsuitable for licensed multi-tenant observations.



### Live-data transport reliability note — 2026-12-14

- A post-merge ECB workflow run timed out during TLS response reading. This was an external transport failure, not a schema/data validation failure.
- The smoke test now retries bounded transient network failures and retryable HTTP statuses up to three attempts with short backoff. Non-retryable HTTP status, schema, series identity, stale data and numeric validation failures still fail immediately.
- The live workflow no longer runs on every push to `main`; it remains manual, scheduled weekdays, and runs on P4 branch pushes. This prevents a third-party endpoint outage from making unrelated main-branch CI appear broken.
- Prior live success remains evidenced; the new retry behavior must pass a fresh exact-commit live run before it is treated as verified.


## 6. Public provider rights screen — 2026-12-14

This is a public-terms screen, not legal advice or a signed licence review. No provider is activated by this table.

| Provider/source | Public terms and technical scope | NEXORA decision |
|---|---|---|
| ECB Data Portal | Official daily statistical reference series; reuse subject to ECB policy, accurate reproduction and attribution. Not executable bid/ask or intraday market data. | **APPROVED FOR BOUNDED REFERENCE-STATISTICS RESEARCH** only. The live smoke test validates one USD/EUR series. |
| biquote | Terms dated 2026-09-30 say commercial product use, display to paying users and storage may be allowed to the extent biquote can grant the rights; raw-feed resale/redistribution/public API/bulk data product are prohibited. The feed aggregates third-party broker, crypto/derivatives venue and dealer sources; original-source terms may also apply. Data is indicative and may be delayed, interrupted, incomplete or wrong; no SLA or accuracy warranty. | **CONDITIONAL CANDIDATE — NOT APPROVED FOR CLIENT/PRODUCTION USE.** No source-level chain-of-rights evidence or written confirmation for each instrument/territory/use has been obtained. No raw redistribution, AI transfer, production decisioning or execution. |
| Financial Modeling Prep Free/Individual | Terms effective 2026-11-17 restrict the individual agreement to personal capacity; organizational/commercial use requires a separate commercial or enterprise agreement. Display/redistribution require a specific data display/licensing agreement. | **REJECT FREE TIER FOR NEXORA INSTITUTIONAL USE.** Reconsider only after a signed commercial agreement covering the datasets, users, use and territory. |
| Alpaca default access | Published terms default to personal/non-commercial use. Commercial use or a user application requires 30 days' advance written notice; Alpaca may restrict or disallow connectivity. Exchange/third-party market data terms may add restrictions. | **NOT APPROVED FOR CLIENT USE** until written approval and exchange-level entitlements are evidenced. |
| Wiener Börse market data | Market Data Agreement effective 2026-10-01 states that redistribution and non-display use require an agreement; real-time feed/API dissemination requires prior written permission. | **NOT A FREE APPROVED SOURCE** for institutional redistribution or non-display use. |

### Required evidence before activating a commercial provider

1. Legal entity and contractual counterparty; upstream exchange/broker/data-vendor chain.
2. Exact symbols, asset classes, venues, countries/territories and data types (tick, quote, OHLCV, EOD, fundamentals).
3. Written rights for internal research, algorithmic/non-display use, customer display, storage/cache, historical retention, backups, derived outputs and external AI separately.
4. Explicit raw-data redistribution/API/download permissions and any end-user/device/user-class limits.
5. Attribution, delay, rate limits, audit/reporting, retention/deletion, termination and change-notice requirements.
6. SLA, correction policy, outage handling, data quality guarantees (or explicit lack thereof), and liability terms.
7. Approved entitlement records per tenant/provider/instrument/purpose/territory/time before ingestion.

**Decision:** As of this screen, no free multi-asset source is approved as an institutional client-facing source of executable or authoritative market prices. biquote is a conditional indicative-data candidate only. ECB remains a bounded statistical reference source. Personal/free tiers from commercial data vendors are not a substitute for a commercial licence.


### P4-2026-010 — Application role had no least-privilege path to atomic entitlement locking
**Severity:** HIGH — production database ACL blocker.

- The first PostgreSQL writer prototype performed `SELECT ... FOR SHARE` and INSERT directly from the application role. The reviewed staging role template intentionally grants no broad DML on entitlement/market tables; `FOR SHARE` also requires UPDATE privilege on the locked table. Granting table-wide UPDATE to the application would be an unacceptable privilege expansion.
- Migration `0029_least_privilege_market_ingestion.sql` introduces a fixed SECURITY DEFINER function `nexora.ingest_market_observation(...)`. It reads the signed transaction tenant and `market_data:write` scope, locks the matching entitlement `FOR SHARE`, checks provider/instrument/territory/research/storage/validity/retention, then inserts the observation and entitlement provenance in the same transaction.
- Dedicated `nexora_market_data_owner` is NOLOGIN/NOSUPERUSER/NOBYPASSRLS/NOINHERIT, owns no tables, and receives only the fixed function's required table privileges. Its only UPDATE privilege is column-level on `data_entitlements.created_at`, required by PostgreSQL for row locking; it cannot update status, scopes, validity, agreement hash or other entitlement columns.
- Dedicated `nexora_market_data_runtime` is NOLOGIN/NOSUPERUSER/NOBYPASSRLS/NOINHERIT and receives EXECUTE on the ingestion function plus signed tenant-context functions only; it receives no direct table SELECT/INSERT/UPDATE/DELETE.
- `nexora_api_runtime` receives SELECT-only access to market observations, entitlements and tenant/instrument metadata. Forced RLS and application `market_data:read` scope remain required.
- The worker role template now requires a separate LOGIN identity for the market-data ingestion service, provisioned outside GitHub. No LOGIN/password/secret was created here.
- The real PostgreSQL integration test uses `SET LOCAL ROLE nexora_market_data_runtime`, verifies it has no direct table privileges, and exercises allowed persistence, provenance and unlicensed-provider rejection under PostgreSQL 16.

**Verification:** PR #278 merged as `77cdd1caae6c0f5a1e5e2d423368e1092dc53009`; exact PR head `4b6de027861439340b58c9740c5e9eecb29fd3cd`. Exact-head NEXORA CI: **1018 passed, 148 skipped**; PostgreSQL 16 Integration, NEXORA PostgreSQL Integration, Security Checks, Browser E2E and OIDC/JWT all succeeded. The real PG16 test exercised the writer under `nexora_market_data_runtime`, which had EXECUTE only and no direct table privileges. The retry-enabled ECB live workflow passed on the same P4 branch (run `49240429137`). Post-merge main CI: **1018 passed, 148 skipped**; PostgreSQL 16 Integration, NEXORA PostgreSQL Integration, Security Checks and OIDC/JWT all succeeded.

**Residual:** the role/function/migration have not been deployed to an actual Staging service database; the service login, secret, API/worker composition and authorized scope assignment are not provisioned. CI success is not Staging deployment or production activation.
