# Priority 4 — Quantitative Known-Answer Benchmark

**Purpose:** Provide a deterministic internal reference benchmark for covariance, portfolio volatility, risk contribution and base-currency FX return calculations.  
**Status:** Test fixture committed; independent external Quant validation remains pending.  
**No performance claim:** This benchmark verifies mathematical implementation against a small synthetic dataset only. It is not a backtest, live-market validation or evidence of investment performance.

## 1. Two-asset sample covariance benchmark

Four synchronous simple-return observations:

| Observation | Asset A | Asset B |
|---:|---:|---:|
| 1 | 10% | 5% |
| 2 | 20% | 10% |
| 3 | 0% | 5% |
| 4 | -10% | 0% |

Means are 5% for both assets. Sample covariance uses denominator (n-1=3).

Expected covariance matrix:

[
Sigma =
\begin{bmatrix}
0.0166666666666667 & 0.005 \\
0.005 & 0.00166666666666667
\end{bmatrix}
]

Portfolio weights: A = 60%, B = 40%.

Expected portfolio variance:

[
\sigma_p^2 = 0.00866666666666667
]

Expected portfolio volatility:

[
\sigma_p = 0.09309493362512627
]

Expected component risk shares:
- Asset A: 0.8307692307692308
- Asset B: 0.16923076923076927
- Sum: 1.0

The test independently recomputes sample means and covariance from the raw observations, then checks the engine output against both the independently calculated values and the fixed known-answer constants.

## 2. Cross-currency return identity

For a foreign asset:

- Local asset return = +3%
- FX return of one unit of the quote currency measured in portfolio base currency = -2%

Expected base-currency return:

[
(1 + 0.03)(1 - 0.02) - 1 = 0.0094
]

Expected result: +0.94%.

## 3. Test execution and limitations

The benchmark is executed through the repository's normal pytest CI and security workflow. The test data is synthetic and deliberately small. It does not validate:
- data vendor quality or market microstructure;
- statistical estimator suitability across regimes;
- annualization assumptions or sampling-frequency conversions;
- instrument-specific derivatives valuation;
- liquidity, transaction costs or market impact;
- production-scale performance.

## 4. Independent validation still required

Before Priority 4 can be reported at 99% engineering acceptance:
1. Independent Quant reviewer must reproduce the known-answer results.
2. Benchmark coverage must include more than two assets, near-singular matrices, missing data and multiple FX currencies.
3. Stress results must be compared with an independently implemented reference calculation.
4. Policy limits and thresholds must be approved and versioned by the Risk Policy owner.
5. The benchmark must be rerun on the exact final release candidate.

## 5. Three-asset, two-FX-currency benchmark

A second synthetic benchmark uses three assets (USD, EUR and GBP quote currencies), four synchronized observations, explicit EUR/USD and GBP/USD returns, and portfolio weights of 50%, 30% and 20%. It checks:
- exact compounded base-currency return series for both foreign assets;
- selected covariance entries and variances;
- portfolio volatility of approximately 0.005580467983661091;
- risk contributions including negative component contributions from hedging covariance, summing to one;
- integration of asset-class and currency look-through exposures into the independent portfolio Risk Gate.

This extends internal test coverage beyond a two-asset/single-currency fixture. It remains synthetic; independent Quant validation and controlled real-data verification are still open.
