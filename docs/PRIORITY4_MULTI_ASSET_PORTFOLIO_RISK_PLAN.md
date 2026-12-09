# Priority 4 — Multi-Asset Portfolio Risk Engineering Plan

**Repository:** blindmoon2020/NEXORA  
**Working branch:** priority4/multi-asset-portfolio-risk  
**Base commit:** f593c6248c1d8d41d58ead00ba0e4dca395c1a23  
**Status:** source audit started; implementation and acceptance tests pending  
**Execution policy:** paper-only; no live trading or broker side effects

## 1. Scope

Priority 4 extends the current per-asset/per-trade risk foundations into portfolio-wide multi-asset risk. The initial supported scope is verified linear instruments with explicit contract multipliers and base-currency valuation. Nonlinear derivatives and full repricing are out of scope until a separately validated model is approved.

Required risk dimensions:
- covariance, correlation and portfolio volatility;
- marginal and component risk contributions;
- shared exposure across overlapping dimensions (asset class, sector, issuer, country, currency, factor and liquidity bucket);
- concentration limits and correlated-cluster exposure;
- deterministic multi-asset and FX stress scenarios;
- fail-closed portfolio risk decision evidence.

## 2. Source audit — confirmed baseline

### Existing strengths
- `portfolio/risk_budget.py` validates finite, symmetric covariance matrices and applies a positive-semidefinite check; it computes volatility, marginal risk and component contributions from aligned numeric arrays.
- `portfolio/risk_allocation.py` provides long-only equal-risk-contribution allocation with convergence checks.
- `portfolio/scenarios.py` provides deterministic asset shocks, loss ceilings and a single-group concentration check.
- `portfolio/optimizer.py` provides constrained minimum-variance candidate generation with post-solver validation and no execution authorization.
- `data/instruments.py` requires verified instrument/venue metadata, contract and lot sizing, trading calendar and source provenance before investment readiness.
- `data/fx.py` provides timestamped FX quote validation and fail-closed stale/future/spread checks.
- `risk/gate.py` is a fail-closed pre-trade gate and has no execution side effects.

### Material gaps before Priority 4 acceptance
1. Risk inputs are index-aligned sequences, not timestamped observations; equal array length does not prove synchronized market observations.
2. Portfolio risk is not yet demonstrably joined to verified Instrument Master metadata, FX conversion, position quantities, contract multipliers and valuation timestamps in one canonical input contract.
3. Group concentration currently assigns exactly one group per asset; it cannot represent overlapping sector/country/currency/factor/liquidity dimensions or aggregate issuer look-through.
4. Crisis correlation blending is a simplified transform and rejects non-PSD output rather than using a documented, mathematically valid correlation stress construction.
5. The existing scenario engine uses linear weighted shocks; it does not yet evidence joint FX/asset, basis, volatility, liquidity or correlation-breakdown stress.
6. There is no confirmed independent portfolio-wide Risk Gate that consumes the complete multi-asset risk report and blocks downstream recommendations when inputs are stale, incomplete or inconsistent.
7. Minimum observation policy, missing-data policy, market-calendar alignment and point-in-time provenance need explicit controls and tests.
8. Calibration and independent Quant review remain separate from software unit-test success.

## 3. Proposed implementation sequence

### P4.1 — Canonical portfolio risk data contract
Define immutable typed inputs for positions, instrument metadata, prices/returns, currencies, FX quotes, valuation time, source provenance and policy version. Reject unknown, duplicate, stale, future-dated or inconsistent inputs.

### P4.2 — Timestamp-aligned return panel
Align observations by UTC timestamp and approved market-calendar policy. No silent forward-fill or implicit row alignment. Define minimum observations and explicit missing/stale-data rejection. Convert asset and FX returns into the portfolio base currency with tested cross-currency semantics.

### P4.3 — Multi-asset risk analytics
Calculate covariance/correlation, volatility, marginal and component risk, risk shares and documented factor exposures. Validate finite values, symmetry, PSD and numerical stability.

### P4.4 — Overlapping exposure and concentration
Aggregate position market values across multiple dimensions. Enforce policy-defined issuer, sector, country, asset-class, currency, factor and liquidity limits; missing classifications fail closed where the policy requires them.

### P4.5 — Stress engine
Add reproducible cross-asset, FX, correlated-cluster, correlation-breakdown and liquidity/volatility scenarios. Clearly label linear approximations and reject unsupported instruments rather than implying full repricing.

### P4.6 — Independent portfolio Risk Gate
Add a decision layer separate from AI and optimizer. It must reject incomplete/stale inputs, policy breaches, invalid covariance, unapproved instruments and missing human authorization. It must not place orders.

### P4.7 — Evidence, tests and benchmark
Add deterministic unit, property, regression and integration tests; synthetic known-answer datasets; timestamp/FX fixtures; adversarial invalid-input tests; stress and concentration breach tests; and a reproducible benchmark. Synthetic data is not evidence of live-market validation.

## 4. Required acceptance evidence

- Known-answer covariance/correlation and portfolio-risk calculations independently checked.
- UTC timestamp alignment, missing observations, stale/future data and market-calendar edge cases tested.
- Base-currency conversion tested for direct, inverse and cross FX paths, including spread and stale quote rejection.
- Overlapping exposure dimensions and look-through aggregation tested.
- Concentration and correlated-cluster policy breaches reliably reject.
- Stress scenarios cover joint asset/FX shocks and correlation breakdown; approximations are disclosed.
- Invalid/non-PSD/near-singular covariance and numerical edge cases fail safely.
- Risk Gate rejects missing or invalid data and cannot authorize execution.
- Full regression, security checks and PostgreSQL/CI workflows pass on the exact PR head.
- Independent Quant and Security reviews record findings and closure evidence.

## 5. Acceptance rule

No percentage is awarded for planned work. Priority 4 remains in progress until implementation, exact-head tests, reproducible evidence, documentation and independent review are complete. A passing CI is necessary but does not establish production readiness, investment suitability or live-trading authorization.

### P4.4 — Correlation and joint FX stress engine (implementation started)
A mathematically constrained equicorrelation stress transform and a joint local-asset/FX scenario evaluator have been added on a dedicated branch. Exact-head tests and independent Quant review are pending.

### P4.5 — Independent portfolio policy gate (implementation started)
A separate policy evaluator is being added to validate portfolio risk evidence, observation freshness, minimum history, portfolio volatility, required exposure dimensions and concentration limits. It returns an auditable decision object and never authorizes execution. Exact-head tests and independent Quant review are required.

### P4.6 — Quantitative benchmark (internal baseline added)
A deterministic two-asset known-answer benchmark and FX conversion identity test have been added. Independent external Quant reproduction, broader multi-asset/near-singular benchmark coverage and exact final-head verification remain open.

### P4.3 extension — Factor risk and fractional look-through (implementation started)
A factor covariance decomposition (systematic vs specific variance) and fractional look-through aggregation for pooled assets have been added on a dedicated branch. Exact-head tests and independent Quant review are pending.

### P4.5 extension — Factor and look-through integration with Risk Gate (implementation started)
The independent portfolio gate is being extended to enforce policy limits on systematic factor exposures and accept fractional look-through exposure evidence. Exact-head tests and independent Quant review are pending.

### P4.6 extension — Multi-asset/multi-FX integration benchmark (implementation started)
A three-asset, two-foreign-currency deterministic benchmark and end-to-end look-through-to-Risk-Gate test have been added. Exact-head CI and independent Quant review remain pending.

### P4.2 extension — Market calendar and source-time alignment (implementation started)
A canonical UTC valuation-grid contract now preserves source timestamps and rejects stale, missing, duplicate or misaligned observations. Official exchange calendars are not embedded; the expected grid must come from an approved, versioned provider. Exact-head tests and real-data validation are pending.

## 6. Current status

Source audit: started and baseline documented.  
Implementation: not yet completed.  
Acceptance tests: pending.  
Independent review: pending.  
Live trading: prohibited; Paper Trading only.
