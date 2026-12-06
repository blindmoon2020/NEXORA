# Portfolio Scenario Controls v0.5.4

This change adapts the source portfolio scenario/stress-testing concepts into a NEXORA-native deterministic control.

## Behavior

- Each scenario must contain an explicit finite shock for every portfolio asset; missing shocks are rejected rather than silently treated as zero.
- Portfolio stress return is the weighted sum of scenario asset shocks under the current long-only weights.
- The worst scenario loss is checked against both a platform policy ceiling and an optional customer suitability ceiling.
- A separate group-exposure validator can enforce sector, currency, asset-class or other group concentration limits.

## Limitations

- This is a linear shock model, not a full repricing engine. Options, convexity, nonlinear derivatives, liquidity gaps, FX conversion, correlations conditional on crisis, path dependency and transaction costs require richer models.
- Scenario definitions and shock magnitudes must be independently justified and versioned by asset class.
- Passing these scenarios is not proof of safety or low future loss.

## Tests

The tests/test_portfolio_scenarios.py suite covers loss limits, suitability ceilings, incomplete shocks, duplicate scenario IDs and group concentration.
