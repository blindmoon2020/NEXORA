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
