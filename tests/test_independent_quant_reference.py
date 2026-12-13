"""Independent reference calculations for numerically sensitive risk paths.

These tests intentionally compute reference values separately from the production
functions. They are reproducible internal checks, not an external Quant sign-off.
"""
from decimal import Decimal

import pytest

from nexora.portfolio.risk_budget import validate_covariance_matrix
from nexora.portfolio.stress_engine import (
    MultiAssetStressScenario,
    assess_multi_asset_stress,
)


def _principal_minor_reference(matrix):
    """Exact 3x3 PSD check using Decimal principal minors, independent of engine."""
    names = tuple(matrix)
    assert len(names) == 3
    a, b, c = names
    x = {name: {other: Decimal(str(matrix[name][other])) for other in names}
         for name in names}
    diagonal = [x[a][a], x[b][b], x[c][c]]
    minors_2 = (
        x[a][a] * x[b][b] - x[a][b] * x[b][a],
        x[a][a] * x[c][c] - x[a][c] * x[c][a],
        x[b][b] * x[c][c] - x[b][c] * x[c][b],
    )
    determinant = (
        x[a][a] * (x[b][b] * x[c][c] - x[b][c] * x[c][b])
        - x[a][b] * (x[b][a] * x[c][c] - x[b][c] * x[c][a])
        + x[a][c] * (x[b][a] * x[c][b] - x[b][b] * x[c][a])
    )
    return all(value >= 0 for value in (*diagonal, *minors_2, determinant))


@pytest.mark.parametrize("epsilon", [1e-6, 1e-8, 1e-10])
def test_independent_decimal_reference_accepts_ill_conditioned_psd_covariance(epsilon):
    matrix = {
        "A": {"A": 1.0, "B": 1.0, "C": 1.0},
        "B": {"A": 1.0, "B": 1.0 + epsilon, "C": 1.0},
        "C": {"A": 1.0, "B": 1.0, "C": 1.0 + epsilon},
    }
    assert _principal_minor_reference(matrix) is True
    validate_covariance_matrix(matrix)


@pytest.mark.parametrize("epsilon", [1e-8, 1e-10])
def test_independent_decimal_reference_rejects_near_singular_indefinite_covariance(epsilon):
    matrix = {
        "A": {"A": 1.0, "B": 1.0 + epsilon, "C": 1.0},
        "B": {"A": 1.0 + epsilon, "B": 1.0, "C": 1.0},
        "C": {"A": 1.0, "B": 1.0, "C": 1.0 + epsilon},
    }
    assert _principal_minor_reference(matrix) is False
    with pytest.raises(ValueError, match="positive semidefinite"):
        validate_covariance_matrix(matrix)


def test_independent_fx_stress_reference_reproduces_portfolio_loss_and_gates():
    weights = {"USD_ASSET": 0.4, "EUR_ASSET": 0.6}
    scenario = MultiAssetStressScenario(
        scenario_id="joint-equity-and-eur-shock",
        description="Independent local-asset and FX shock reference",
        asset_shocks={"USD_ASSET": -0.10, "EUR_ASSET": -0.20},
        fx_shocks={"EUR": -0.05},
    )
    result = assess_multi_asset_stress(
        weights,
        {"USD_ASSET": "USD", "EUR_ASSET": "EUR"},
        (scenario,),
        base_currency="USD",
        max_stress_loss_pct=15.0,
        customer_loss_ceiling_pct=12.0,
    )
    # Independent reference: EUR asset loses 20% locally and EUR loses 5%
    # against USD: (1 - .20) * (1 - .05) - 1 = -24%.
    eur_base_return = (1 - 0.20) * (1 - 0.05) - 1
    usd_base_return = -0.10
    portfolio_return = 0.4 * usd_base_return + 0.6 * eur_base_return
    expected_loss_pct = -portfolio_return * 100
    assert eur_base_return == pytest.approx(-0.24, abs=1e-14)
    assert portfolio_return == pytest.approx(-0.184, abs=1e-14)
    assert result.results[0].asset_base_currency_returns["EUR_ASSET"] == pytest.approx(
        eur_base_return, abs=1e-14
    )
    assert result.results[0].portfolio_return == pytest.approx(portfolio_return, abs=1e-14)
    assert result.maximum_stress_loss_pct == pytest.approx(expected_loss_pct, abs=1e-14)
    assert result.results[0].breached_policy is True
    assert result.results[0].breached_suitability is True
    assert result.accepted is False
