# Priority 4 — Authorized Real-Data Staging Validation Plan

**Branch:** `priority4/real-data-staging-validation`  
**Status:** Planning contract only. No external provider has been connected and no credentials are stored.

## 1. Why this is the next gate

The portfolio risk engine now has deterministic synthetic benchmarks and an explicit market-calendar alignment contract. To reach 99% engineering acceptance, it must be validated with authorized, licensed, source-backed market and FX observations in an isolated Staging environment.

This must not be simulated by relabeling synthetic fixtures as real data.

## 2. Inputs required before provider integration

The following must be selected and approved before implementing a provider-specific adapter:

1. Market-data provider and permitted asset classes/instruments.
2. FX provider and quote convention (base/quote orientation, bid/ask/mid, timestamp semantics).
3. Exchange-calendar provider and versioned calendar identifiers.
4. Data license and permitted use for internal research, customer reports and storage/retention.
5. Authentication method, secret storage, rotation and network allow-list.
6. Staging environment owner, tenant model and test-account data.
7. Risk Policy limits for source freshness by asset class, market session and FX pair.

Do not place API keys, passwords, private certificates or customer data in GitHub source code, issues, PRs or test fixtures.

## 3. Provider-neutral adapter contract

A provider adapter must return, at minimum:
- stable source and instrument identifiers;
- observation value and quote currency;
- event/source timestamp and received timestamp in UTC;
- calendar identifier/version;
- price/return type and adjustment status;
- sequence/correction identifier where the source provides it;
- provenance and license/entitlement metadata.

The adapter must not silently fill missing observations, infer instrument identity from ticker text alone, or discard corrections.

## 4. Staging test scenarios

- Valid observations for instruments across different exchange time zones.
- Exact expected valuation grid from the approved calendar provider.
- Exchange holiday and early-close sessions.
- Delayed, stale, future-dated and out-of-order observations.
- Missing sessions and duplicate/corrected messages.
- FX direct, inverse and cross-currency quote semantics.
- Bid/ask spread, source disagreement and valuation cutoff behavior.
- Instrument metadata expiry and source provenance mismatch.
- Data-provider outage, rate limit, authentication failure and recovery.
- Tenant separation and prevention of cross-customer data leakage.

Each test must record the source fixture or permitted provider response identifier, exact time, expected result and audit evidence. Synthetic fixtures remain labeled synthetic.

## 5. Acceptance evidence

- Provider contract and license approved.
- Source/received/event timestamps reconciled and preserved.
- Calendar mapping independently verified.
- Stale/missing/future data rejected according to approved policy.
- FX conversion independently reproduced.
- End-to-end source-to-risk-report lineage verified.
- Security review of credentials, transport, tenant boundaries and retention.
- No unresolved critical/high findings.
- Test evidence tied to exact Staging build and Git commit.

## 6. Explicit exclusions

This plan does not authorize:
- connecting to a broker or custodian for live order routing;
- using customer data without written permission and approved safeguards;
- live trading;
- representing provider data as licensed before contract verification;
- claiming 99% acceptance before independent Quant and Security reviews.

## 7. Next action

Select and approve the market-data, FX and exchange-calendar providers plus their permitted use. Until then, continue provider-neutral contract tests and keep Staging integration blocked.
