# Priority 4 — Engineering Acceptance Status (2026-12-09)

**Repository:** blindmoon2020/NEXORA  
**Latest merged repository commit after Priority 4 audit fixes:** `027b69d81622714056dcf8d8580da75561b0fae4`  
**Exact tested PR #96 head:** `09ce58046fa658ac5b14e5c48a05f208da0aec1b`  
**Status:** Core implementation and internal CI evidence advanced; 99% engineering acceptance is **not yet awarded**. PR #98 added calendar-aware valuation-grid alignment.

## 1. Verified implementation and merge evidence

| PR | Delivered scope | Exact tested-head CI result | Merge |
|---:|---|---:|---|
| #88 | Timestamp-aligned base-currency return panel, FX compounding, multi-asset risk, overlapping exposure | 773 passed / 53 skipped | Merged |
| #91 | Independent portfolio Risk Gate: freshness, minimum history, volatility, concentration, evidence integrity | 781 passed / 53 skipped | Merged |
| #92 | PSD-preserving correlation stress and joint asset/FX stress | 789 passed / 53 skipped | Merged |
| #93 | Two-asset known-answer covariance and FX benchmark | 791 passed / 53 skipped | Merged |
| #94 | Factor risk decomposition and fractional look-through exposure | 799 passed / 53 skipped | Merged |
| #95 | Factor exposure policy enforcement in independent Risk Gate; component-risk reconciliation | 803 passed / 53 skipped | Merged |
| #96 | Three-asset, two-FX benchmark and end-to-end multi-currency Risk Gate integration | 806 passed / 53 skipped | Merged |
| #98 | Market-calendar valuation-grid alignment and source timestamp provenance | 812 passed / 53 skipped | Merged |

At the exact tested head for PR #98, all five required GitHub workflows completed successfully:
- NEXORA CI;
- PostgreSQL Integration;
- Security Checks;
- Browser E2E / Chromium;
- OIDC / JWT Verification.

The PostgreSQL workflow uses a real disposable PostgreSQL service in CI. Browser E2E uses a real Chromium test run. These are executable infrastructure tests, not mocked claims. The quantitative benchmarks use deterministic synthetic inputs and are not real-market validation.

Skipped tests are disclosed and are not counted as passed.

## 2. Current capability status

| Capability | Engineering status | Remaining validation |
|---|---|---|
| UTC timestamp-aligned returns | Implemented | Exchange-calendar/session alignment and real source timestamps |
| Base-currency FX conversion | Implemented | Authorized live/staging FX source and independent data lineage |
| Covariance and component risk | Implemented foundation | Independent Quant reproduction, estimator calibration and regime robustness |
| Overlapping exposures | Implemented | Production classification governance and issuer/fund look-through source quality |
| Factor model | Implemented linear decomposition | Real factor datasets, model calibration and independent validation |
| Correlation stress | Implemented PSD-preserving equicorrelation blend | Cluster/regime-specific calibration and independent stress reference |
| Joint asset/FX stress | Implemented | Real scenario governance, liquidity and market-impact extensions |
| Independent portfolio Risk Gate | Implemented | Approved Risk Policy thresholds and controlled Staging integration |
| Internal known-answer benchmark | Implemented | Independent reviewer, broader benchmark set and external reference comparisons |

## 3. What remains before 99% engineering acceptance

### A. Independent Quant validation
1. A qualified independent reviewer must reproduce the covariance, factor, contribution and FX calculations without relying on the production implementation.
2. Expand known-answer datasets to larger portfolios, more factors, multiple FX crosses, near-singular and ill-conditioned covariance matrices.
3. Validate estimator choices, minimum history, sampling frequency, annualization and regime sensitivity.
4. Compare stress transformations and portfolio loss outputs against an independent reference implementation.
5. Record reviewer identity/role, methodology, findings, severity and closure evidence.

### B. Controlled real-data validation
1. Connect only authorized/licensed market and FX data in an isolated Staging environment.
2. Validate instrument metadata, price timestamps, FX quote semantics, corporate actions and source provenance.
3. Test missing, delayed, stale, future-dated, out-of-order and corrected observations.
4. Validate exchange calendars, holidays, different market closes and cross-market synchronization.
5. Verify the complete path from source data to portfolio risk report and audit evidence.

### C. Risk policy and suitability integration
1. Approve versioned policy limits through the designated Risk Policy owner.
2. Propagate investor mandate, loss capacity/tolerance, investment horizon, liquidity needs and restrictions into portfolio risk checks.
3. Test policy changes, effective dates, overrides, dual approval and audit.
4. Confirm the AI and optimizer cannot bypass the independent Risk Gate.

### D. Operational and security evidence
1. Controlled Staging load/soak and numerical performance tests.
2. Access control, tenant isolation and least-privilege review for the deployed identity.
3. Failure, restart, recovery and monitoring exercises for the complete data-to-risk workflow.
4. Independent Security and architecture review; close all critical/high findings.
5. Current runbooks, model cards, data lineage, limitations and residual-risk register.

## 4. 99% acceptance decision rule

Priority 4 can be reported at 99% engineering acceptance only when:
- all declared implementation scope is complete;
- all exact-head required tests pass and skipped tests are explicitly dispositioned;
- independent Quant review is complete with no unresolved critical/high findings;
- controlled Staging real-data tests pass for all supported instruments and currencies;
- Risk Policy and suitability constraints are approved and tested;
- security and operational evidence is reviewed;
- documentation and residual-risk register are current.

No calendar date is promised. The milestone is evidence-driven. It depends especially on access to licensed/authorized data, a qualified independent Quant reviewer, approved policy thresholds and a controlled Staging environment. A green CI alone is not sufficient.

## 5. Real-test boundary

**Already demonstrated:** executed repository unit/regression suites, PostgreSQL integration against a real disposable PostgreSQL service, Security Checks including SAST/dependency/secret/license/SBOM steps, Chromium E2E, and OIDC/JWT verification.

**Not yet demonstrated:** connection to an approved exchange-calendar provider, validation against a licensed real market-data feed, real custodian/broker positions, a production-like Staging deployment, live operational scale/recovery, or live trading.

Live trading remains disabled. Paper Trading remains the only permitted execution mode.

## 6. Next NEXORA engineering priorities

1. **Priority 5 — Concurrency and Crash Recovery:** idempotency, durable state transitions, race/crash injection, replay and measured RPO/RTO.
2. **Priority 6 — Paper Execution and Reconciliation:** approved order lifecycle, paper broker adapters, partial fills/rejects/cancels, fees/FX and cash/position reconciliation.
3. **Priority 7 — Kill Switch and Human Approval:** independent emergency stop, role-based approval, four-eyes controls, overrides and recovery drills.
4. **Priority 8 — Runtime, Security and Operational Resilience:** Staging, tenant isolation, least privilege, TLS/secrets, monitoring, incident response, backup/restore, failover and release controls.

These priorities are necessary but not the complete business product. The company objective also requires client/mandate onboarding, investor suitability, wealth lifecycle, custody/administrator integrations, accounting/IBOR, compliance workflows, institutional/client reporting, secure APIs and governance.

## 7. Competitive positioning

Competitor monitoring remains continuous. The source-backed baseline is in `docs/COMPETITIVE_INTELLIGENCE_BASELINE_2026-12-09.md`.

NEXORA must not claim superiority merely for having multi-asset analytics, stress tests or AI agents; those capabilities are already marketed by established platforms. The potential differentiation to prove is:
- independent Risk Gate with documented rejection authority;
- source-to-decision evidence lineage and reproducibility;
- suitability/mandate-linked portfolio risk;
- secure hybrid deployment and tenant/data boundaries;
- transparent multi-asset, factor and crisis-risk reporting;
- measurable quality benchmarks for specialist AI research.

Review competitors at least quarterly and after material product announcements. Every claimed advantage requires a test, customer pilot or independent evidence.


## 8. Additional audit and fixes — 2026-12-09

Latest merged repository commit after the audit fixes: `0f6b967260ae549c6483f1d23debf6219ef43c7e`.

| PR | Finding / change | Exact tested head | Test result | Required workflows |
|---:|---|---|---:|---|
| #102 | Calendar normalization did not enforce unique, strictly increasing source timestamps; added fail-closed validation and two regression tests | `6cbb5cbe86a4921663eeb8cce7bfddaf8b3ab701` | 814 passed / 53 skipped | All five successful |
| #103 | Covariance PSD validator used an absolute unit-scale tolerance that could accept a materially non-PSD matrix at very small covariance magnitudes; changed to scale-aware floating-point tolerance and added two regression tests | `6ef3280732c30557d123d781afbc8405c7b8fb33` | 814 passed / 53 skipped | All five successful |

The PR #102 initial run failed because the newly authored out-of-order test fixture was not actually out of order. The CI log identified the issue; the fixture was corrected, all required workflows passed on the corrected exact head, and the PR was merged. The initial failed run is retained as a development failure, not counted as a pass.

The #102 and #103 runs were tested on separate PR heads, each based on the then-current main. A post-merge combined-main CI run is still required to prove the merged combination. A green PR run is not an external independent Quant review.

## 9. New audit findings and residual limitations

- Calendar source timestamps now must be unique and strictly increasing within each series. This does not certify the upstream calendar provider or its holiday/session accuracy.
- Covariance PSD tolerance is now relative to the magnitude of the matrix with a floating-point ULP floor. Broader ill-conditioned/near-singular multi-dimensional numerical testing and independent Quant review remain required.
- The internal two-asset and three-asset/two-FX known-answer tests independently calculate selected expected values from small deterministic fixtures. They are internal engineering tests, not independent external Quant sign-off.
- A controlled real-data Staging plan has been added at `docs/PRIORITY4_STAGING_DATA_VALIDATION_PLAN.md`. It is a readiness plan only; no provider license, API credentials, provider connection or deployed Staging environment has been verified.
- Existing FX conversion supports allowlisted direct pairs. Inverse and synthetic cross-rate construction are not silently inferred and require separate approved engineering scope.

## 10. Current next actions

1. Verify the combined merged-main CI result for commit `0f6b967260ae549c6483f1d23debf6219ef43c7e`.
2. Expand Quant tests for ill-conditioned covariance matrices, stress transformations and FX orientation/rounding; obtain independent reviewer evidence.
3. Complete provider/license/security gates and run the Staging scenarios in the new plan when approved data entitlements and environment are available.
4. Only after Priority 4 acceptance gates are closed, begin Priority 5 concurrency and crash recovery.


## 11. Latest numerical, stress and FX edge-case work

- PR #105 merged as `c6b1f5dbe0b540bd8a0ea8c76033fd6536d171ea`. Its exact PR head had all five required workflows successful; NEXORA CI reported 816 passed / 53 skipped. This CI included the combined code changes from PRs #102 and #103.
- PR #106 merged as `027b69d81622714056dcf8d8580da75561b0fae4`. Its exact PR head `ded25c5decccf1b8171e9c8322426e97ec664665` reported 829 passed / 53 skipped; all five required workflows (NEXORA CI, PostgreSQL Integration, Security Checks, Browser E2E, OIDC/JWT) completed successfully.
- New tests cover near-singular PSD matrices at multiple epsilon scales, near-singular indefinite rejection, correlation-stress known answers, invalid crisis-correlation inputs, direct FX pair orientation, provider identity, stale/future quote rejection, spread rejection, ask-side risk conversion, provenance, overflow and identity conversion.
- These tests are deterministic synthetic regression tests. They do not constitute independent external Quant validation or licensed real-data Staging.

## 12. Staging and independent-review blockers

The repository contains a controlled Staging validation plan, but no verified provider adapter deployment, licensed vendor entitlement, Staging environment, protected Staging secrets, or real-data run evidence has been established in this work session. The existing FX contract is direct-pair only; inverse/synthetic cross-rate routing must not be assumed.

To execute Staging, the Data Owner must identify the approved market-data/FX provider and confirm the relevant product/license and supported instruments/currencies. Credentials must be entered by an authorized operator into GitHub Environment secrets or the approved secret manager, never pasted into chat or committed. A deployed read-only Staging identity and provider endpoint allowlist are required.

Independent Quant and Security sign-off remain external review gates. No reviewer identity or approval is fabricated in this report.

## 13. Current decision

Priority 4 remains **not accepted at 99%**. The numerical and FX regression suite has expanded and all five CI workflows passed on PR #106. Remaining gates are licensed real-data Staging, independent Quant reproduction/review, approved Risk Policy/suitability integration, independent Security/Operations review, and explicit closure evidence. Priority 5 must not begin until the defined Priority 4 acceptance gates are closed.


## 9. Additional Risk Gate integrity hardening — PR #110

- PR: https://github.com/blindmoon2020/NEXORA/pull/110
- Exact tested head: `ca5b5076dde021a2a12ddddeb8f3d4ee699a8c9b`
- Merge commit: `48a53bcc6d171dac4d41a90f8fb09b73d6064f66`
- NEXORA CI: **830 passed, 53 skipped**.
- All five required workflows succeeded on the exact PR head: NEXORA CI, PostgreSQL Integration, Security Checks, Browser E2E and OIDC/JWT.

The change closes a code-level evidence-integrity gap in factor-risk validation: specific-risk contribution keys must match portfolio assets; factor variance plus specific variance must reconcile to total variance with a scale-aware tolerance; and factor/specific contribution shares must independently reconcile to their variance shares. Negative regression tests cover inconsistent total variance, inconsistent component shares and missing asset contributions.

This is an engineering hardening result, not an independent Quant validation. Priority 4 remains **not accepted at 99%** until approved real-data Staging, independent Quant/Security reviews, policy/suitability approval and end-to-end operational evidence are complete.
