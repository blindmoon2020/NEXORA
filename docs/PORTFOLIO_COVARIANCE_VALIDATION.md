# NEXORA Portfolio Covariance Validation

## Change
Portfolio covariance inputs are now checked for:
- Matching square asset dimensions.
- Finite values and non-negative variances.
- Symmetry within a scale-aware tolerance.
- Positive-semidefinite (PSD) structure using a dependency-free Schur-complement check.

Crisis-correlation stress outputs are validated again. If the requested pairwise correlation blend creates an invalid covariance matrix, the scenario is rejected rather than silently projected or repaired.

## Safety rationale
A symmetric matrix with finite entries is not necessarily a valid covariance matrix. Using an invalid matrix can produce meaningless portfolio volatility and risk contributions. Fail-closed validation prevents those outputs from being treated as decision-grade.

## Limitations
- PSD validation does not establish statistical stability, sufficient sample size, stationarity, or predictive validity.
- No eigenvalue conditioning, shrinkage estimation, robust covariance estimator, or factor model is implemented.
- Crisis correlation is a scenario assumption, not a forecast.
