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
