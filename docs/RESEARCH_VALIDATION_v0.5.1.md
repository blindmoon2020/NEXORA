# Research Validation v0.5.1

This release adapts two high-value research disciplines from the AURORA_PROJECT source: pre-registered hypotheses and embargoed walk-forward testing. It is implemented with NEXORA-native contracts.

## Included

- Canonical JSON serialization and SHA-256 hash for a research registration: hypothesis, universe, timeframe, sample window, parameter grid, primary metric and acceptance rule.
- Deterministic expanding-window walk-forward splits with an explicit embargo between training and out-of-sample observations.
- Explicit spread, slippage, commission and financing assumptions; cost-adjusted returns are calculated rather than ignored.
- Descriptive return metrics including total return, period mean, population volatility, maximum drawdown, win rate and profit factor.

## Controls

- The registration hash detects changes to the registered premise and evaluation rules; it is not a digital signature or trusted timestamp.
- The split generator is a generic index-based primitive. Asset calendars, missing data, point-in-time fundamentals, corporate actions and overlapping labels require upstream controls.
- Cost assumptions are inputs, not verified market costs. They must be sourced and calibrated by instrument, venue, account tier and order size.
- Metrics are descriptive; a positive historical result is not proof of a persistent edge. Multiple testing, selection bias and independent replication still apply.
- No strategy, asset allocation or order is produced by this module.

## Tests

The regression suite tests/test_research_validation.py covers hash reproducibility/tampering, invalid registrations, embargo boundaries, insufficient samples, cost accounting and drawdown/profit-factor metrics. GitHub Actions remains the validation authority.
