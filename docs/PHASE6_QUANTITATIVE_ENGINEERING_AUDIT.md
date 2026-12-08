# NEXORA Phase 6 — Quantitative Research Engineering Audit

**Date:** 2026-12-08  
**Baseline main commit:** `54556f6b04fe526f2d5631e6932587a1419750b5`  
**Engineering status:** 99% repository engineering implementation  
**Merged PRs:** #58, #59, #60

## 1. Audit scope

Phase 6 is the quantitative research input and market-series validation boundary. This audit covers strict registration metadata, numerical assumptions, return metrics, market-data quality, point-in-time calendar alignment, FX currency conversion and corporate-action adjustment evidence.

The score measures repository engineering implementation only. It is not an investment-performance, production-readiness, data-license or regulatory-compliance score.

## 2. Implemented controls

### 2.1 Research registration and numeric safety

- Rejects booleans, strings, NaN, infinity and numeric values that overflow during float conversion.
- Requires normalized non-empty research and instrument identifiers.
- Preserves pre-registration chronology and deterministic registration hashing.
- Rejects invalid or unrepresentable cost assumptions and return inputs.
- Fails closed when execution-cost aggregation, turnover impact, carry, compounding, volatility, drawdown or profit-factor calculations exceed finite numeric range.

### 2.2 Market-data quality

- Rejects malformed OHLCV values that cannot be represented as finite numbers.
- Rejects malformed input sequence types and invalid thresholds.
- Counts duplicate timestamps in linear time without reordering or mutating provider observations.
- Detects duplicate/out-of-order observations, missing expected intervals, zero-range bars and extreme returns.
- Rejects non-finite price ratios and exposes non-zero moves when the median absolute return is zero.

### 2.3 Calendar and point-in-time alignment

- Validates a series against an explicitly supplied, strictly increasing expected timestamp schedule.
- Rejects missing expected timestamps, unexpected observations, duplicate or unordered timestamps, stale observations and future-dated observations.
- Requires one consistent instrument, source, currency and calendar per series.
- Checks requested currency and calendar identifiers.

The expected schedule must come from an authoritative exchange/calendar source. NEXORA does not synthesize or certify exchange calendars in this module.

### 2.4 FX currency conversion

- Implements local-asset return conversion using an explicitly selected quote convention:
  - `base_per_local`: base currency units per one local currency unit.
  - `local_per_base`: local currency units per one base currency unit.
- Rejects invalid, non-finite, boolean and less-than-or-equal-to-minus-100% return inputs.
- Tests both conversion directions and invalid quote conventions.

### 2.5 Corporate-action adjustment evidence

- Requires evidence to identify the instrument, source and dataset version.
- Requires a strict completeness flag and an adjustment-through timestamp covering the latest research observation.
- Fails closed when required adjustment evidence is absent, incomplete, for another instrument or stale.

This validates the structure and coverage assertion supplied to NEXORA. It does not independently verify a vendor's corporate-action history or adjustment methodology.

## 3. Pull Requests and exact-head validation

| PR | Scope | Final exact-head result |
|---|---|---|
| #58 | Numeric overflow and normalized identifiers | 547 passed / 36 skipped; optimizer 6; PostgreSQL, Security and OIDC success |
| #59 | Market-data numeric quality and edge cases | 559 passed / 36 skipped; optimizer 6; PostgreSQL, Security and OIDC success |
| #60 | Calendar, FX and corporate-action alignment | 577 passed / 36 skipped; optimizer 6; PostgreSQL, Security and OIDC success |

All three PRs were merged only after their exact tested heads passed the applicable workflows.

The merged main commit `54556f6b04fe526f2d5631e6932587a1419750b5` was then verified:
- NEXORA CI: **577 passed, 36 skipped**.
- Optional Portfolio Optimizer: **6 passed**.
- Security Checks: **success**.
- OIDC/JWT Verification: **success**.

PostgreSQL Integration passed on the exact PR #60 head. The main-branch push workflow set did not include a PostgreSQL push run; no such main run is claimed.

## 4. Remaining 1% and external acceptance gates

1. Independent quantitative review of assumptions, formulas, edge cases and acceptance criteria, with findings and closure evidence.
2. Licensed point-in-time datasets with vendor-specific revision, survivorship and corporate-action provenance.
3. Venue- and instrument-calibrated spreads, slippage, commissions, financing, borrow, market impact and FX conversion costs.
4. Independent replication of quantitative research artifacts.
5. Crisis-regime, liquidity, concentration and correlation-break validation.
6. Operational validation against real approved exchange calendars and vendor feeds.

## 5. Safety boundary

- Paper mode only.
- No broker connectivity or live trading authorization.
- No customer or restricted data used in the tests.
- No profitability, predictive-edge or investment-return claim.
- A passing engineering gate does not establish real-world market-data correctness or production readiness.
