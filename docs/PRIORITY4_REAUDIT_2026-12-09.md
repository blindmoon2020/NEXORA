# Priority 4 — Independent Source Re-audit (2026-12-09)

**Scope:** Multi-Asset Portfolio Risk implementation, data alignment, stress, exposure aggregation and independent Risk Gate.  
**Evidence basis:** source files on `main` inspected on 2026-12-09; this is a code review, not an independent Quant sign-off.  
**Status:** implementation substantially present; 99% acceptance remains withheld.

## Verified strengths

- `portfolio/multi_asset_risk.py` requires strictly increasing unique timestamps per series, exact timestamp alignment across assets and FX returns, explicit currency mappings, stale/future rejection, and compounding of local-asset and FX simple returns into base currency.
- The same module aggregates overlapping classification dimensions and supports required dimensions and concentration limits.
- `portfolio/stress_engine.py` (merged in Priority 4 stress work) contains a PSD-constrained convex blend toward equicorrelation and joint local-asset/FX shock compounding. The older `portfolio/scenarios.py` is a simpler asset-only helper and must not be mistaken for the integrated FX stress engine.
- `portfolio/risk_gate.py` is separate from the optimizer, rejects stale/future/insufficient evidence, validates covariance and contribution reconciliation, checks exposure limits and factor limits, and always returns `execution_authorized=False`.
- Factor model and fractional look-through foundations are present; deterministic known-answer and multi-FX tests exist in the merged test suite.

## Findings and follow-up

### P4-A — Factor evidence integrity gap found and patched on this branch

The Risk Gate previously checked factor/specific contributions as finite and checked only their combined sum against one. It did not require the specific-contribution asset keys to match the portfolio, nor independently reconcile factor variance + specific variance to total variance and their respective contribution shares.

Changes on this branch:
- Require specific-risk contribution keys to match the portfolio asset set.
- Reject negative/non-finite component contributions.
- Reconcile factor variance plus specific variance to total variance with a scale-aware tolerance.
- Reconcile factor and specific contribution sums independently to their variance shares.
- Add negative regression tests for inconsistent total variance, inconsistent component shares and missing asset contributions.

Exact-head CI and regression results are pending; this patch is not yet accepted.

### P4-B — External/operational acceptance evidence remains open

1. No approved real-market/FX dataset with confirmed commercial, customer-display, storage and AI-processing rights has been connected. Free access alone is not entitlement.
2. Controlled Staging evidence for actual provider timestamps, instrument metadata, FX source lineage, exchange calendars and correction/revision events is not available in the repository evidence reviewed.
3. Independent Quant reproduction of covariance, factor decomposition, look-through, stress and FX results is not recorded.
4. Independent Security review of the complete data-to-risk path, deployed runtime identity and tenant boundary is not recorded.
5. Risk policy thresholds and suitability coupling require an authorized policy owner and review evidence.

## Numerical and model limitations to retain

- Covariance/factor outputs are linear, historical-estimator-based risk measures; they do not establish nonlinear derivative repricing, liquidity market impact, execution slippage or crisis calibration.
- Synthetic known-answer fixtures verify deterministic mathematics and code behavior, not real-market validity.
- The standalone `scenarios.py` does not apply FX shocks; integrated asset/FX stress must use `stress_engine.py`.
- The Risk Gate validates submitted evidence structure and policy limits; it is not an independent recomputation from raw prices/positions and does not replace a separately implemented, independently maintained Quant reference.
- Portfolio Risk Gate decisions do not authorize order execution. Human approval and downstream execution controls remain separate.

## Acceptance decision

Priority 4 remains **not accepted at 99%**. The code review and this branch's hardening patch are necessary but insufficient. Acceptance requires exact-head CI, independent Quant and Security reviews, approved Staging data with documented rights, policy/suitability approval and end-to-end reproducible evidence.

Paper Trading only. Live trading remains disabled.
