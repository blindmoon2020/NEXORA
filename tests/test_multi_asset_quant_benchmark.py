from __future__ import annotations

import math

import pytest

from nexora.portfolio.risk_budget import validate_covariance_matrix
from nexora.portfolio.multi_asset_risk import (
    ReturnObservation,
    assess_multi_asset_portfolio_risk,
)


def observations(values, start=1_700_000_000, step=86_400):
    return tuple(ReturnObservation(start + i * step, value) for i, value in enumerate(values))


def test_quant_benchmark_two_asset_sample_covariance_and_risk_contributions():
    """Known-answer benchmark independently recomputes sample covariance."""
    a = [0.10, 0.20, 0.00, -0.10]
    b = [0.05, 0.10, 0.05, 0.00]
    mean_a = sum(a) / len(a)
    mean_b = sum(b) / len(b)
    expected_aa = sum((x - mean_a) ** 2 for x in a) / (len(a) - 1)
    expected_bb = sum((x - mean_b) ** 2 for x in b) / (len(b) - 1)
    expected_ab = sum((x - mean_a) * (y - mean_b) for x, y in zip(a, b)) / (len(a) - 1)

    result = assess_multi_asset_portfolio_risk(
        {"A": observations(a), "B": observations(b)},
        {"A": "USD", "B": "USD"},
        {},
        {"A": 0.6, "B": 0.4},
        base_currency="USD",
        now_ts=1_700_259_200,
        min_observations=4,
    )

    covariance = result.risk.covariance
    assert covariance["A"]["A"] == pytest.approx(1 / 60, rel=1e-12)
    assert covariance["B"]["B"] == pytest.approx(1 / 600, rel=1e-12)
    assert covariance["A"]["B"] == pytest.approx(0.005, rel=1e-12)
    assert covariance["A"]["A"] == pytest.approx(expected_aa, rel=1e-12)
    assert covariance["B"]["B"] == pytest.approx(expected_bb, rel=1e-12)
    assert covariance["A"]["B"] == pytest.approx(expected_ab, rel=1e-12)

    expected_variance = (0.6**2 * expected_aa
                         + 2 * 0.6 * 0.4 * expected_ab
                         + 0.4**2 * expected_bb)
    assert result.risk.volatility == pytest.approx(math.sqrt(expected_variance), rel=1e-12)
    assert result.risk.volatility == pytest.approx(0.09309493362512627, rel=1e-12)
    assert result.risk.risk_contribution["A"] == pytest.approx(0.8307692307692308, rel=1e-12)
    assert result.risk.risk_contribution["B"] == pytest.approx(0.16923076923076927, rel=1e-12)
    assert sum(result.risk.risk_contribution.values()) == pytest.approx(1.0, abs=1e-12)


def test_quant_benchmark_fx_adjusted_return_matches_cross_currency_identity():
    local_return = 0.03
    fx_return = -0.02
    result = assess_multi_asset_portfolio_risk(
        {"EU_ASSET": observations([local_return, 0.01, -0.01])},
        {"EU_ASSET": "EUR"},
        {"EUR": observations([fx_return, 0.0, 0.01])},
        {"EU_ASSET": 1.0},
        base_currency="USD",
        now_ts=1_700_172_800,
        min_observations=3,
    )
    expected = (1 + local_return) * (1 + fx_return) - 1
    assert result.panel.returns["EU_ASSET"][0] == pytest.approx(0.0094, abs=1e-12)
    assert result.panel.returns["EU_ASSET"][0] == pytest.approx(expected, abs=1e-12)



def test_covariance_psd_validation_is_scale_invariant_for_tiny_values():
    validate_covariance_matrix({
        "A": {"A": 1e-12, "B": 1e-12},
        "B": {"A": 1e-12, "B": 1e-12},
    })


def test_covariance_psd_validation_rejects_tiny_scale_non_psd_matrix():
    with pytest.raises(ValueError, match="positive semidefinite"):
        validate_covariance_matrix({
            "A": {"A": 1e-12, "B": 5e-11},
            "B": {"A": 5e-11, "B": 1e-12},
        })


@pytest.mark.parametrize("epsilon", [1e-8, 1e-10, 1e-12])
def test_covariance_validator_accepts_near_singular_psd_matrix(epsilon):
    validate_covariance_matrix({
        "A": {"A": 1.0, "B": 1.0, "C": 1.0},
        "B": {"A": 1.0, "B": 1.0 + epsilon, "C": 1.0},
        "C": {"A": 1.0, "B": 1.0, "C": 1.0 + epsilon},
    })


@pytest.mark.parametrize("epsilon", [1e-6, 1e-8])
def test_covariance_validator_rejects_near_singular_indefinite_matrix(epsilon):
    with pytest.raises(ValueError, match="positive semidefinite"):
        validate_covariance_matrix({
            "A": {"A": 1.0, "B": 1.0, "C": 1.0},
            "B": {"A": 1.0, "B": 1.0 - epsilon, "C": 1.0},
            "C": {"A": 1.0, "B": 1.0, "C": 1.0 + epsilon},
        })


def test_correlation_stress_preserves_known_covariance_scale_and_is_psd():
    from nexora.portfolio.risk_budget import stress_correlations

    stressed = stress_correlations({
        "A": {"A": 0.04, "B": 0.01},
        "B": {"A": 0.01, "B": 0.09},
    }, crisis_correlation=0.8)
    # Original correlation is 0.01 / (0.2 * 0.3) = 1/6.
    expected_corr = 0.5 * (1.0 / 6.0) + 0.5 * 0.8
    assert stressed["A"]["A"] == pytest.approx(0.04)
    assert stressed["B"]["B"] == pytest.approx(0.09)
    assert stressed["A"]["B"] == pytest.approx(0.2 * 0.3 * expected_corr)
    validate_covariance_matrix(stressed)


def test_correlation_stress_rejects_invalid_crisis_correlation():
    from nexora.portfolio.risk_budget import stress_correlations

    covariance = {"A": {"A": 0.04, "B": 0.0}, "B": {"A": 0.0, "B": 0.09}}
    with pytest.raises(ValueError, match="crisis_correlation"):
        stress_correlations(covariance, crisis_correlation=float("nan"))
