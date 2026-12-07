from __future__ import annotations

import math
import pytest

from nexora.research.validation import (
    ResearchRegistration, build_walk_forward_splits, ExecutionCostAssumptions, summarize_returns,
)


def registration(**overrides):
    values = dict(
        registration_id="reg-1", hypothesis="trend persists",
        universe=("EURUSD", "GBPUSD"), timeframe="1h",
        sample_start=100, sample_end=1000,
        parameter_grid=(("lookback", (10.0, 20.0)), ("threshold", (0.5, 1.0))),
        primary_metric="net_return",
        acceptance_rule="positive out-of-sample net return after costs",
        created_at=50,
    )
    values.update(overrides)
    return ResearchRegistration(**values)


def test_preregistration_hash_is_deterministic_and_sensitive_to_inputs():
    a = registration()
    assert a.registration_hash == registration().registration_hash
    assert a.verify_hash(a.registration_hash)
    assert not registration(universe=("EURUSD",)).verify_hash(a.registration_hash)


@pytest.mark.parametrize("overrides", [
    {"registration_id": None}, {"hypothesis": 1}, {"timeframe": ""},
    {"primary_metric": None}, {"acceptance_rule": " "}, {"version": False},
    {"sample_start": True}, {"sample_end": 100}, {"created_at": -1}, {"created_at": 101},
    {"universe": ("EURUSD", "EURUSD")}, {"universe": ("EURUSD", 7)},
    {"parameter_grid": (("p", (True,)),)},
    {"parameter_grid": (("p", ("1.0",)),)},
    {"parameter_grid": (("p", (float("nan"),)),)},
    {"parameter_grid": (("p", ()),)},
    {"parameter_grid": (("p", (1.0,)), ("p", (2.0,)))},
    {"parameter_grid": (("p",),)},
])
def test_registration_rejects_malformed_or_coercible_inputs(overrides):
    with pytest.raises(ValueError):
        registration(**overrides)


def test_walk_forward_splits_preserve_embargo_and_no_test_overlap():
    splits = build_walk_forward_splits(
        observation_count=100, initial_train_size=40, test_size=20, embargo_size=5
    )
    assert splits[0].train_end == 40
    assert splits[0].test_start == 45
    assert splits[0].test_end == 65
    for previous, current in zip(splits, splits[1:]):
        assert current.train_end >= previous.test_end
        assert current.test_start - current.train_end == 5
    assert all(s.test_start >= s.train_end + s.embargo_observations for s in splits)


def test_walk_forward_rejects_insufficient_history_and_boolean_sizes():
    with pytest.raises(ValueError):
        build_walk_forward_splits(observation_count=10, initial_train_size=9, test_size=2, embargo_size=1)
    with pytest.raises(ValueError):
        build_walk_forward_splits(observation_count=True, initial_train_size=4, test_size=2)


def test_cost_model_charges_spread_slippage_commission_and_financing():
    costs = ExecutionCostAssumptions(1.0, 2.0, 1.0, 0.5)
    assert costs.net_return(gross_return=.01, turnover=2, holding_periods=4) == pytest.approx(.009)


@pytest.mark.parametrize("values", [
    (True, 0, 0), (0, "1", 0), (0, 0, float("nan")), (-1, 0, 0),
])
def test_cost_assumptions_reject_boolean_string_nonfinite_and_negative(values):
    with pytest.raises(ValueError):
        ExecutionCostAssumptions(*values)


@pytest.mark.parametrize("kwargs", [
    {"gross_return": True}, {"gross_return": "0.1"}, {"gross_return": float("inf")},
    {"turnover": False}, {"turnover": "1"}, {"holding_periods": float("nan")},
    {"turnover": -1}, {"holding_periods": -1},
])
def test_cost_model_rejects_coercible_or_invalid_return_inputs(kwargs):
    inputs = {"gross_return": 0.01, "turnover": 1.0, "holding_periods": 1.0}
    inputs.update(kwargs)
    with pytest.raises(ValueError):
        ExecutionCostAssumptions(1, 1, 1).net_return(**inputs)


def test_return_metrics_report_drawdown_and_profit_factor_without_claiming_edge():
    result = summarize_returns((.10, -.20, .05))
    assert result.observations == 3
    assert result.max_drawdown > 0.19
    assert result.profit_factor == pytest.approx(.75)
    with pytest.raises(ValueError):
        summarize_returns((float("nan"),))


@pytest.mark.parametrize("values", [
    (True,), ("0.1",), (None,), (float("inf"),), (-1.0,), (float("nan"),),
    (), "0.1", [0.1, "0.2"],
])
def test_return_metrics_reject_invalid_or_coercible_sequences(values):
    with pytest.raises(ValueError):
        summarize_returns(values)


def test_return_metrics_preserve_no_loss_profit_factor_semantics():
    result = summarize_returns((0.1, 0.2))
    assert math.isinf(result.profit_factor)


def test_cost_model_includes_borrow_market_impact_and_currency_conversion():
    costs = ExecutionCostAssumptions(
        spread_bps=1, slippage_bps=2, commission_bps=1,
        financing_bps_per_period=.5, borrow_bps_per_period=.25,
        market_impact_bps_per_turnover=2, currency_conversion_bps=1,
    )
    expected_cost = (5 * 2 + 2 * 2 * 2 + (.5 + .25) * 4) / 10_000
    assert costs.net_return(gross_return=.02, turnover=2, holding_periods=4) == pytest.approx(.02 - expected_cost)


def test_cost_model_rejects_negative_new_cost_components():
    with pytest.raises(ValueError):
        ExecutionCostAssumptions(1, 1, 1, borrow_bps_per_period=-1)
    with pytest.raises(ValueError):
        ExecutionCostAssumptions(1, 1, 1, market_impact_bps_per_turnover=float("nan"))
