import pytest

from nexora.research.overfitting import cscv_pbo, deflated_sharpe_ratio


def test_cscv_pbo_is_deterministic_and_reports_all_combinations():
    rows = (
        (0.01, -0.01, 0.02, -0.01, 0.03, -0.02, 0.01, 0.00,
         -0.01, 0.02, -0.01, 0.01, 0.02, -0.01, 0.00, 0.01),
        (-0.01, 0.02, -0.01, 0.02, -0.01, 0.03, -0.02, 0.01,
         0.02, -0.01, 0.01, -0.02, 0.01, 0.02, -0.01, 0.00),
        (0.00, 0.01, 0.00, 0.01, 0.00, 0.01, 0.00, 0.01,
         0.00, 0.01, 0.00, 0.01, 0.00, 0.01, 0.00, 0.01),
    )
    first = cscv_pbo(rows, n_splits=8)
    second = cscv_pbo(rows, n_splits=8)
    assert first == second
    assert first.combinations_evaluated == 70
    assert first.configurations == 3
    assert 0.0 <= first.probability_of_backtest_overfitting <= 1.0
    assert 0.0 <= first.median_oos_rank <= 1.0


def test_cscv_ties_do_not_get_misclassified_as_below_median_overfitting():
    rows = tuple(tuple([0.001, -0.001] * 8) for _ in range(3))
    report = cscv_pbo(rows)
    assert report.probability_of_backtest_overfitting == 0.0
    assert report.median_oos_rank == pytest.approx(0.5)


def test_cscv_rejects_bad_shapes_nonfinite_data_and_unbounded_work():
    with pytest.raises(ValueError):
        cscv_pbo(((0.1, 0.2), (0.1,)), n_splits=4)
    with pytest.raises(ValueError):
        cscv_pbo(((0.1, float("nan")) * 8, (0.2, 0.1) * 8), n_splits=4)
    with pytest.raises(ValueError):
        cscv_pbo(((0.1, 0.2) * 4, (0.2, 0.1) * 4), n_splits=3)
    with pytest.raises(ValueError):
        cscv_pbo(((0.1, 0.2) * 4, (0.2, 0.1) * 4), n_splits=8)
    with pytest.raises(ValueError):
        cscv_pbo(((0.1, 0.2) * 8, (0.2, 0.1) * 8), n_splits=8, max_combinations=10)


def test_deflated_sharpe_is_bounded_and_records_trial_count():
    returns = (0.01, -0.005, 0.02, -0.01, 0.015, -0.004, 0.012, 0.006)
    report = deflated_sharpe_ratio(returns, (0.001, 0.002, 0.003, 0.004))
    assert 0.0 <= report.deflated_sharpe_probability <= 1.0
    assert report.observations == len(returns)
    assert report.trials == 4


def test_deflated_sharpe_rejects_missing_or_nonfinite_trial_evidence():
    with pytest.raises(ValueError):
        deflated_sharpe_ratio((0.1, 0.2), (0.1, 0.2))
    with pytest.raises(ValueError):
        deflated_sharpe_ratio((0.1, 0.2, 0.3), (0.1,))
    with pytest.raises(ValueError):
        deflated_sharpe_ratio((0.1, float("inf"), 0.2), (0.1, 0.2))
