# Quantitative Engine — Independent Reference Validation

**Assessment date:** 2026-12-13  
**Scope:** deterministic covariance, base-currency return conversion, risk contribution, PSD validation, and FX stress calculations.

## Current reproducible coverage

- Two-asset sample covariance is independently recomputed from raw return vectors using the sample-covariance formula.
- Portfolio variance is independently recomputed as (w^TSigma w); volatility and normalized risk contributions are checked against known answers.
- FX conversion is checked against the identity ((1+r_{local})(1+r_{FX})-1).
- Three-asset, multi-FX portfolio calculations have fixed known-answer outputs.
- Covariance validation includes near-singular PSD and near-singular indefinite matrices.
- Correlation stress preserves diagonal variance and is checked for PSD validity.
- Simultaneous asset and FX shocks are checked against an independently calculated base-currency portfolio loss.

## Reproducibility boundary

The independent reference tests are separate calculations in the repository test suite; they are not an external Quant sign-off. They do not prove model validity for every market regime or asset class. A qualified reviewer must reproduce the benchmark from the published inputs in a separate environment and sign a versioned report before quantitative acceptance.

## Model limitations

The current covariance-based engine uses historical simple returns and linear covariance aggregation. It does not by itself model nonlinear option exposures, volatility smiles, market impact, liquidity horizons, funding/collateral stress, path dependence, jump risk, or all forms of stale/illiquid pricing. FX conversion requires explicitly aligned quote-currency returns. These limitations must remain visible in reports and must not be presented as a guarantee of loss bounds or investment performance.

## Acceptance gates

- [ ] External Quant reviewer independently reproduces all benchmark outputs.
- [ ] Near-singular and ill-conditioned matrix suite passes in an isolated environment.
- [ ] Multi-FX stress and temporal-boundary suite passes.
- [ ] Model limitations and unsupported asset classes are displayed to reviewers.
- [ ] Versioned input fixtures, outputs, code commit, and test evidence are archived.
- [ ] Risk Governance approves any policy thresholds before they affect client suitability or allocation.

**Status:** reproducible internal reference tests; external independent Quant sign-off remains open.
