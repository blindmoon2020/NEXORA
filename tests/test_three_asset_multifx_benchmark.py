from __future__ import annotations

import pytest

from nexora.portfolio.multi_asset_risk import (
    ReturnObservation,
    assess_multi_asset_portfolio_risk,
)
from nexora.portfolio.lookthrough import aggregate_lookthrough_exposures
from nexora.portfolio.risk_gate import PortfolioRiskGate, PortfolioRiskPolicy


def observations(values, start=1_700_000_000, step=86_400):
    return tuple(ReturnObservation(start + i * step, value) for i, value in enumerate(values))


def test_three_asset_two_fx_currency_benchmark_known_answer():
    local = {
        "US_EQ": observations([0.02, -0.01, 0.03, 0.0]),
        "EU_EQ": observations([0.01, 0.02, -0.02, 0.01]),
        "UK_BOND": observations([-0.01, 0.03, 0.01, -0.02]),
    }
    fx = {
        "EUR": observations([0.005, -0.01, 0.015, 0.0]),
        "GBP": observations([-0.005, 0.01, 0.0, 0.02]),
    }
    result = assess_multi_asset_portfolio_risk(
        local,
        {"US_EQ": "USD", "EU_EQ": "EUR", "UK_BOND": "GBP"},
        fx,
        {"US_EQ": 0.5, "EU_EQ": 0.3, "UK_BOND": 0.2},
        base_currency="USD",
        now_ts=1_700_259_200,
        min_observations=4,
    )

    assert result.panel.returns["EU_EQ"] == pytest.approx(
        (0.01505, 0.0098, -0.0053, 0.01), abs=1e-12
    )
    assert result.panel.returns["UK_BOND"] == pytest.approx(
        (-0.01495, 0.0403, 0.01, -0.0004), abs=1e-12
    )
    covariance = result.risk.covariance
    assert covariance["US_EQ"]["US_EQ"] == pytest.approx(0.0003333333333333333, rel=1e-10)
    assert covariance["EU_EQ"]["EU_EQ"] == pytest.approx(0.00007744395833333414, rel=1e-10)
    assert covariance["UK_BOND"]["UK_BOND"] == pytest.approx(0.0005474589583333334, rel=1e-10)
    assert covariance["US_EQ"]["EU_EQ"] == pytest.approx(-0.00008383333333333407, rel=1e-10)
    assert result.risk.volatility == pytest.approx(0.005580467983661091, rel=1e-10)
    assert result.risk.risk_contribution["US_EQ"] == pytest.approx(1.4677569456044897, rel=1e-10)
    assert result.risk.risk_contribution["EU_EQ"] == pytest.approx(-0.27326951690258844, rel=1e-10)
    assert result.risk.risk_contribution["UK_BOND"] == pytest.approx(-0.1944874287019014, rel=1e-10)
    assert sum(result.risk.risk_contribution.values()) == pytest.approx(1.0, abs=1e-10)


def test_three_asset_multi_fx_lookthrough_passes_independent_portfolio_gate():
    local = {
        "US_EQ": observations([0.02, -0.01, 0.03, 0.0]),
        "EU_EQ": observations([0.01, 0.02, -0.02, 0.01]),
        "UK_BOND": observations([-0.01, 0.03, 0.01, -0.02]),
    }
    fx = {
        "EUR": observations([0.005, -0.01, 0.015, 0.0]),
        "GBP": observations([-0.005, 0.01, 0.0, 0.02]),
    }
    weights = {"US_EQ": 0.5, "EU_EQ": 0.3, "UK_BOND": 0.2}
    risk_result = assess_multi_asset_portfolio_risk(
        local, {"US_EQ": "USD", "EU_EQ": "EUR", "UK_BOND": "GBP"},
        fx, weights, base_currency="USD", now_ts=1_700_259_200, min_observations=4,
    )
    exposure = aggregate_lookthrough_exposures(
        weights,
        {
            "US_EQ": {"asset_class": {"equity": 1.0}, "currency": {"USD": 1.0}},
            "EU_EQ": {"asset_class": {"equity": 1.0}, "currency": {"EUR": 1.0}},
            "UK_BOND": {"asset_class": {"fixed_income": 1.0}, "currency": {"GBP": 1.0}},
        },
        required_dimensions=("asset_class", "currency"),
    )
    policy = PortfolioRiskPolicy(
        policy_id="multi-asset-benchmark",
        version="1.0",
        max_portfolio_volatility=0.01,
        max_data_age_seconds=86_400,
        minimum_observations=4,
        required_exposure_dimensions=("asset_class", "currency"),
        max_concentration_by_dimension={"asset_class": 0.8, "currency": 0.6},
    )
    decision = PortfolioRiskGate().evaluate(
        result=risk_result, exposures=exposure, policy=policy, now_ts=1_700_259_200,
    )
    assert decision.accepted
    assert decision.reasons == ()
