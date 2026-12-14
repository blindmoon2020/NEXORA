# Portfolio and Multi-Asset Risk Module Review — 2026-12-14

**Scope:** 8 source modules and 6 focused test files inspected on the current main code line.
**Review type:** static file-by-file review with existing test-source inspection; no independent external Quant adjudication was performed in this review.
**Decision:** focused review complete; quantitative and operational acceptance remains open.

## File-by-file results

| File | Result | Evidence / boundary |
|---|---|---|
| `src/nexora/portfolio/factor_model.py` | PASS — bounded linear factor decomposition | Explicit asset/factor sets, normalized weights, covariance validation, finite outputs and systematic/specific variance contributions. Requires independently sourced factor loadings and consistent horizon/currency. |
| `src/nexora/portfolio/lookthrough.py` | PASS — missing data fails closed | Requires exact portfolio asset set, complete required dimensions and unit-sum shares; supports dimension concentration limits. Data provenance and effective dates are upstream obligations. |
| `src/nexora/portfolio/market_calendar.py` | PASS — explicit grid only | Does not invent sessions or forward-fill; preserves source timestamps and calendar IDs; rejects stale/future/misaligned observations. Calendar authenticity/version approval is not proven by this module. |
| `src/nexora/portfolio/multi_asset_risk.py` | PASS — aligned base-currency return construction | Explicit FX series, strict timestamp alignment, freshness and no silent missing-data repair. FX shock convention and source rights must be supplied by approved upstream services. |
| `src/nexora/portfolio/risk_budget.py` | PASS with numerical watch item | Computes sample covariance and risk contributions; validates finite/symmetric/PSD covariance. The Schur-complement PSD test uses a scale-derived tolerance without pivoting; adversarial near-singular matrices across extreme scales need independent numerical cross-check before acceptance. |
| `src/nexora/portfolio/risk_allocation.py` | PASS — constrained risk allocation | Uses validated covariance and bounded iteration controls; tests cover unequal volatility, zero-variance sleeves and invalid covariance. Not a substitute for policy constraints or independent optimizer validation. |
| `src/nexora/portfolio/scenarios.py` | PASS — explicit shock coverage | Requires explicit shocks for all portfolio assets and applies policy/customer loss ceilings. No liquidity, nonlinear repricing, market impact or path dependence is represented in this simple linear scenario primitive. |
| `src/nexora/portfolio/stress_engine.py` | PASS — joint asset/FX stress | Uses compounded local and FX shocks; validates PSD stress covariance and explicit foreign-currency shocks. Scenario severity and calibration remain governance inputs, not empirically validated claims. |
| `tests/test_factor_and_lookthrough_risk.py` | PASS — deterministic known-answer and rejection tests | Covers factor variance decomposition, correlated factors, non-PSD covariance, look-through aggregation, missing dimensions and concentration limits. |
| `tests/test_market_calendar_alignment.py` | PASS — temporal boundary tests | Covers explicit valuation grid, cross-market source lag, stale/future observations, duplicate timestamps, source monotonicity and calendar-version drift. |
| `tests/test_multi_asset_risk.py` | PASS — FX/time alignment tests | Covers compounding, missing/misaligned FX, stale/future/duplicate observations, invalid returns and overlapping exposures. |
| `tests/test_risk_allocation.py` | PASS — risk-budget boundaries | Covers risk contribution balance, zero-variance sleeve, invalid covariance, boolean/string inputs and container boundaries. |
| `tests/test_portfolio_scenarios.py` | PASS — suitability-linked stress tests | Covers policy and customer loss ceilings, missing shocks, duplicate IDs and invalid weights/limits. |
| `tests/test_stress_engine.py` | PASS — correlation and joint FX stress | Covers variance preservation, target correlation, PSD target rejection, zero-volatility asset and compounded FX shocks. |

## Findings and follow-up gates

1. **PORT-RISK-001 — Medium, numerical robustness:** independently compare the covariance PSD validator against a trusted high-precision/eigenvalue reference for near-singular, ill-conditioned, differently scaled and zero-variance matrices. Reject genuinely indefinite matrices and quantify false-rejection tolerance. Do not loosen tolerance without evidence.
2. **PORT-RISK-002 — High, independent validation:** current repository tests are deterministic internal known-answer tests. Independent Quant review and separately implemented reference calculations are still required before Priority 4 acceptance.
3. **PORT-RISK-003 — High, risk scope:** nonlinear derivatives, convexity, options Greeks, market impact, liquidity horizons, funding, collateral, gap risk and path-dependent products are not fully represented by these linear primitives. Unsupported instruments must remain out of scope or be routed to human review.
4. **PORT-RISK-004 — High, source governance:** market-calendar IDs, factor loadings, look-through classifications and FX inputs require authoritative provenance, timestamps, versioning, rights and stale-data controls. The analytical modules do not themselves certify provider licenses or source truth.
5. **PORT-RISK-005 — High, suitability governance:** stress loss ceilings must come from an approved, versioned Risk/Suitability policy. These functions accept caller-provided thresholds; caller values are not proof of policy approval.

## Test and acceptance boundary

- The inspected tests contain deterministic expected values and negative cases, but their existence does not establish independent external review.
- No licensed/approved live market-data feed or production Staging dataset is evidenced here.
- No claim of 99% Quant accuracy, investment suitability certification or return performance is made.
- Priority 4 remains NOT ACCEPTED pending independent Quant reproduction, authorized data rights, Staging evidence and signed policy thresholds.
- Stage 6 remains open; Stage 7 remains blocked; paper-only mode remains mandatory.
