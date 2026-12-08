"""Pathological numeric regression tests for Phase 6 quantitative validation."""
import pytest

from nexora.research.validation import (
    ExecutionCostAssumptions,
    ResearchRegistration,
    summarize_returns,
)


def _registration(**overrides):
    values = dict(
        registration_id="reg-overflow",
        hypothesis="bounded numeric inputs",
        universe=("EURUSD",),
        timeframe="1h",
        sample_start=100,
        sample_end=200,
        parameter_grid=(("weight", (0.5, 1.0)),),
        primary_metric="net_return",
        acceptance_rule="finite metrics",
        created_at=50,
    )
    values.update(overrides)
    return ResearchRegistration(**values)


@pytest.mark.parametrize("value", [True, "1.0", float("nan"), float("inf"), 10**10000])
def test_registration_rejects_non_real_or_unrepresentable_parameter_values(value):
    with pytest.raises(ValueError):
        _registration(parameter_grid=(("weight", (value,)),))


def test_registration_rejects_non_normalized_instrument_identifiers():
    with pytest.raises(ValueError):
        _registration(universe=(" EURUSD ",))


def test_cost_model_rejects_intermediate_overflow_in_market_impact():
    assumptions = ExecutionCostAssumptions(
        spread_bps=1.0,
        slippage_bps=1.0,
        commission_bps=1.0,
        market_impact_bps_per_turnover=1.0,
    )
    with pytest.raises(ValueError, match="overflowed|finite"):
        assumptions.net_return(gross_return=0.01, turnover=1e308)


def test_cost_model_rejects_unrepresentable_cost_sum():
    assumptions = ExecutionCostAssumptions(
        spread_bps=1e308,
        slippage_bps=1e308,
        commission_bps=0.0,
    )
    with pytest.raises(ValueError, match="overflowed|finite"):
        assumptions.net_return(gross_return=0.01)


@pytest.mark.parametrize(
    "returns",
    [
        (1e308, 1e308),
        (1e308, -0.5),
        (1e308, 1e308, -0.5),
    ],
)
def test_return_metrics_fail_closed_when_aggregation_or_compounding_overflows(returns):
    with pytest.raises(ValueError):
        summarize_returns(returns)


def test_return_metrics_accept_large_but_representable_metrics():
    result = summarize_returns((1e150, -0.5))
    assert result.mean_period_return == pytest.approx(5e149)
    assert result.observations == 2
    assert result.volatility_population > 0


def test_return_metrics_still_preserve_infinite_profit_factor_when_no_losses():
    result = summarize_returns((0.1, 0.2))
    assert result.profit_factor == float("inf")
