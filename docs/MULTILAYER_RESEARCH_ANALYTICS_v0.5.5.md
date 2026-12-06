# Multi-Layer Research Analytics v0.5.5

This change adds deterministic technical indicators and point-in-time fundamental observations as NEXORA-native research primitives.

## Technical analytics

- Exponential moving average (EMA)
- Relative Strength Index (RSI) with Wilder smoothing
- Average True Range (ATR) with Wilder smoothing
- Moving Average Convergence Divergence (MACD), signal and histogram

## Fundamental analytics

- Filing/metric observations retain entity, metric, period end, publication, observation, revision, source and filing identifiers.
- As-of selection excludes filings or revisions that were not publicly available at the requested decision time.
- Missing values remain missing. Ratio calculation explicitly reports missing inputs and zero denominators.

## Limits

- Indicator outputs are descriptive features, not trading signals or validated forecasts.
- EMA/RSI/ATR/MACD implementations must be independently cross-checked against trusted reference fixtures before production use.
- Fundamental ratios need accounting-standard normalization, currency/unit normalization, restatement policy and point-in-time entity/universe mapping.
- This module does not fetch external data and does not establish licensing or vendor entitlement.

## Tests

The tests/test_research_analytics_layers.py suite covers deterministic indicators, edge cases, point-in-time revision selection, missing values and ratio status handling.
