import math
import pytest

from nexora.portfolio import assess_portfolio_risk, stress_correlations
from nexora.portfolio.risk_budget import validate_covariance_matrix
from nexora.execution import Fill, Order, OrderStatus, apply_fill, reconcile


def test_portfolio_risk_reports_contributions_sum_to_one():
    returns = {"A": [0.01, -0.02, 0.03, 0.01], "B": [0.02, -0.01, 0.01, 0.02]}
    report = assess_portfolio_risk(returns, {"A": 0.6, "B": 0.4})
    assert report.volatility > 0
    assert sum(report.risk_contribution.values()) == pytest.approx(1.0)


@pytest.mark.parametrize("weights", [{"A": 0.5, "B": 0.4}, {"A": -0.1, "B": 1.1}])
def test_portfolio_rejects_invalid_weights(weights):
    with pytest.raises(ValueError):
        assess_portfolio_risk({"A": [1, 2, 3], "B": [2, 3, 4]}, weights)


def test_portfolio_rejects_non_finite_returns():
    with pytest.raises(ValueError):
        assess_portfolio_risk({"A": [1, math.nan, 3]}, {"A": 1.0})


def test_portfolio_rejects_mismatched_history():
    with pytest.raises(ValueError):
        assess_portfolio_risk({"A": [1, 2, 3], "B": [1, 2]}, {"A": 0.5, "B": 0.5})


def test_crisis_stress_preserves_variance_diagonal():
    cov = {"A": {"A": 0.04, "B": 0.01}, "B": {"A": 0.01, "B": 0.09}}
    stressed = stress_correlations(cov, 0.9)
    assert stressed["A"]["A"] == 0.04
    assert stressed["B"]["B"] == 0.09
    assert stressed["A"]["B"] > cov["A"]["B"]


@pytest.mark.parametrize("covariance", [
    {"A": {"A": 1.0, "B": 2.0}, "B": {"A": 2.0, "B": 1.0}},
    {"A": {"A": 1.0, "B": 0.2}, "B": {"A": 0.3, "B": 1.0}},
    {"A": {"A": -0.1}},
])
def test_covariance_validator_rejects_non_psd_or_asymmetric_matrices(covariance):
    with pytest.raises(ValueError):
        validate_covariance_matrix(covariance)


def test_crisis_stress_rejects_non_psd_scenario_output():
    # Equicorrelation -0.5 is PSD for 3 assets, but not for 4 assets.
    names = "ABCD"
    cov = {name: {other: (1.0 if name == other else 0.0) for other in names} for name in names}
    with pytest.raises(ValueError, match="positive semidefinite"):
        stress_correlations(cov, crisis_correlation=-1.0)


def test_fill_updates_order_and_duplicate_is_idempotent():
    order = Order("o1", "EURUSD", "buy", 10, 100)
    fill = Fill("f1", "o1", "EURUSD", "buy", 4, 1.1, 101)
    partially = apply_fill(order, fill)
    assert partially.status is OrderStatus.PARTIALLY_FILLED
    assert apply_fill(partially, fill) == partially


def test_fill_completes_order_and_overfill_is_rejected():
    order = Order("o1", "EURUSD", "buy", 10, 100)
    first = apply_fill(order, Fill("f1", "o1", "EURUSD", "buy", 4, 1.1, 101))
    final = apply_fill(first, Fill("f2", "o1", "EURUSD", "buy", 6, 1.2, 102))
    assert final.status is OrderStatus.FILLED
    with pytest.raises(ValueError):
        apply_fill(order, Fill("f3", "o1", "EURUSD", "buy", 11, 1.1, 103))


def test_fill_rejects_mismatch_and_non_monotonic_time():
    order = Order("o1", "EURUSD", "buy", 10, 100, last_event_ts=105)
    with pytest.raises(ValueError):
        apply_fill(order, Fill("f1", "o2", "EURUSD", "buy", 1, 1.1, 106))
    with pytest.raises(ValueError):
        apply_fill(order, Fill("f2", "o1", "EURUSD", "buy", 1, 1.1, 104))


def test_reconciliation_blocks_on_any_break_and_non_finite_rejected():
    clean = reconcile({"A": 1}, {"A": 1}, cash_expected=10, cash_actual=10)
    assert clean.clean
    broken = reconcile({"A": 1}, {"A": 0.9}, cash_expected=10, cash_actual=9)
    with pytest.raises(RuntimeError):
        broken.require_clean()
    with pytest.raises(ValueError):
        reconcile({"A": math.nan}, {"A": 1}, cash_expected=10, cash_actual=10)
