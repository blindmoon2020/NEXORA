import pytest

from nexora.portfolio.risk_allocation import equal_risk_weights


def test_equal_risk_weights_balance_risk_contributions_for_unequal_volatility():
    covariance = {
        "low_vol": {"low_vol": 0.01, "high_vol": 0.005},
        "high_vol": {"low_vol": 0.005, "high_vol": 0.09},
    }
    weights = equal_risk_weights(covariance)
    assert sum(weights.values()) == pytest.approx(1.0)
    assert weights["low_vol"] > weights["high_vol"]
    variance = sum(weights[a] * weights[b] * covariance[a][b]
                   for a in weights for b in weights)
    rc = {a: weights[a] * sum(covariance[a][b] * weights[b] for b in weights) / variance
          for a in weights}
    assert rc["low_vol"] == pytest.approx(rc["high_vol"], abs=1e-6)


def test_equal_risk_weights_excludes_zero_variance_sleeve():
    covariance = {
        "risky": {"risky": 0.04, "flat": 0.0},
        "flat": {"risky": 0.0, "flat": 0.0},
    }
    assert equal_risk_weights(covariance) == {"risky": 1.0}


def test_equal_risk_weights_rejects_bad_covariance_and_bad_controls():
    with pytest.raises(ValueError):
        equal_risk_weights({"a": {"a": 1.0, "b": 0.2}, "b": {"a": 0.1, "b": 1.0}})
    valid = {"a": {"a": 1.0, "b": 0.0}, "b": {"a": 0.0, "b": 2.0}}
    with pytest.raises(ValueError):
        equal_risk_weights(valid, max_iterations=0)


@pytest.mark.parametrize("covariance", [
    {"a": {"a": True}},
    {"a": {"a": "1.0"}},
])
def test_equal_risk_weights_rejects_boolean_and_string_covariance_values(covariance):
    with pytest.raises(ValueError):
        equal_risk_weights(covariance)


def test_equal_risk_weights_rejects_boolean_weights_and_returns():
    from nexora.portfolio.risk_budget import assess_portfolio_risk

    with pytest.raises(ValueError):
        assess_portfolio_risk({"a": [0.01, -0.01, 0.02]}, {"a": True})
    with pytest.raises(ValueError):
        assess_portfolio_risk({"a": [0.01, True, 0.02]}, {"a": 1.0})


def test_covariance_validator_rejects_non_mapping_rows_and_boolean_crisis_input():
    from nexora.portfolio.risk_budget import stress_correlations, validate_covariance_matrix

    with pytest.raises(ValueError):
        validate_covariance_matrix({"a": [1.0]})
    with pytest.raises(ValueError):
        stress_correlations({"a": {"a": 1.0}}, crisis_correlation=True)


@pytest.mark.parametrize("returns,weights", [
    (None, {"a": 1.0}),
    ({"a": [0.01, 0.02, 0.03]}, None),
    ({"a": None}, {"a": 1.0}),
])
def test_assess_portfolio_risk_rejects_invalid_container_contracts(returns, weights):
    from nexora.portfolio.risk_budget import assess_portfolio_risk

    with pytest.raises(ValueError):
        assess_portfolio_risk(returns, weights)


def test_assess_portfolio_risk_rejects_string_return_series():
    from nexora.portfolio.risk_budget import assess_portfolio_risk

    with pytest.raises(ValueError):
        assess_portfolio_risk({"a": "123"}, {"a": 1.0})
