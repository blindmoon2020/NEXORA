from __future__ import annotations

import pytest

from nexora.portfolio.risk_budget import validate_covariance_matrix
from nexora.portfolio.stress_engine import (
    MultiAssetStressScenario,
    assess_multi_asset_stress,
    stress_covariance_toward_equicorrelation,
)


def test_equicorrelation_stress_preserves_variances_and_sets_target_correlation():
    covariance = {
        "A": {"A": 0.01, "B": 0.004},
        "B": {"A": 0.004, "B": 0.04},
    }
    stressed = stress_covariance_toward_equicorrelation(
        covariance, target_correlation=0.8, blend=1.0,
    )
    assert stressed["A"]["A"] == pytest.approx(0.01)
    assert stressed["B"]["B"] == pytest.approx(0.04)
    assert stressed["A"]["B"] == pytest.approx(0.016)
    validate_covariance_matrix(stressed)


def test_equicorrelation_stress_blend_zero_preserves_original_matrix():
    covariance = {
        "A": {"A": 0.01, "B": 0.004},
        "B": {"A": 0.004, "B": 0.04},
    }
    stressed = stress_covariance_toward_equicorrelation(
        covariance, target_correlation=0.8, blend=0.0,
    )
    assert stressed == covariance


def test_equicorrelation_stress_rejects_non_psd_target_and_invalid_blend():
    covariance = {
        "A": {"A": 0.01, "B": 0.0, "C": 0.0},
        "B": {"A": 0.0, "B": 0.01, "C": 0.0},
        "C": {"A": 0.0, "B": 0.0, "C": 0.01},
    }
    with pytest.raises(ValueError, match="non-PSD"):
        stress_covariance_toward_equicorrelation(covariance, target_correlation=-0.6)
    with pytest.raises(ValueError, match="blend"):
        stress_covariance_toward_equicorrelation(covariance, blend=1.1)


def test_equicorrelation_stress_handles_zero_volatility_asset():
    covariance = {
        "CASH": {"CASH": 0.0, "A": 0.0},
        "A": {"CASH": 0.0, "A": 0.04},
    }
    stressed = stress_covariance_toward_equicorrelation(covariance, target_correlation=0.9)
    assert stressed["CASH"]["CASH"] == 0.0
    assert stressed["CASH"]["A"] == 0.0
    assert stressed["A"]["A"] == pytest.approx(0.04)
    validate_covariance_matrix(stressed)


def test_joint_asset_and_fx_stress_uses_compounded_base_currency_returns():
    scenario = MultiAssetStressScenario(
        "global-risk-off", "Equities sell off and EUR weakens",
        {"US_EQ": -0.10, "EU_EQ": -0.10},
        {"EUR": -0.05},
    )
    result = assess_multi_asset_stress(
        {"US_EQ": 0.5, "EU_EQ": 0.5},
        {"US_EQ": "USD", "EU_EQ": "EUR"},
        (scenario,), base_currency="USD",
        max_stress_loss_pct=10.0, customer_loss_ceiling_pct=11.0,
    )
    assert result.results[0].asset_base_currency_returns["EU_EQ"] == pytest.approx(-0.145)
    assert result.results[0].portfolio_return == pytest.approx(-0.1225)
    assert result.maximum_stress_loss_pct == pytest.approx(12.25)
    assert not result.accepted
    assert result.reasons == (
        "portfolio_stress_loss_exceeds_policy_limit",
        "portfolio_stress_loss_exceeds_customer_suitability_ceiling",
    )


def test_joint_stress_rejects_missing_or_unexpected_fx_shocks():
    scenario = MultiAssetStressScenario("s", "incomplete FX", {"A": -0.1}, {})
    with pytest.raises(ValueError, match="FX shocks"):
        assess_multi_asset_stress(
            {"A": 1.0}, {"A": "EUR"}, (scenario,), base_currency="USD",
            max_stress_loss_pct=20,
        )
    extra = MultiAssetStressScenario("extra", "extra FX", {"A": -0.1}, {"EUR": -0.02})
    with pytest.raises(ValueError, match="FX shocks"):
        assess_multi_asset_stress(
            {"A": 1.0}, {"A": "USD"}, (extra,), base_currency="USD",
            max_stress_loss_pct=20,
        )


def test_joint_stress_requires_explicit_asset_shocks_and_unique_ids():
    scenario = MultiAssetStressScenario("s", "missing asset", {"A": -0.1}, {})
    with pytest.raises(ValueError, match="every asset"):
        assess_multi_asset_stress(
            {"A": 0.5, "B": 0.5}, {"A": "USD", "B": "USD"},
            (scenario,), base_currency="USD", max_stress_loss_pct=20,
        )
    duplicate = MultiAssetStressScenario("s", "duplicate", {"A": -0.1}, {})
    with pytest.raises(ValueError, match="unique"):
        assess_multi_asset_stress(
            {"A": 1.0}, {"A": "USD"}, (scenario, duplicate),
            base_currency="USD", max_stress_loss_pct=20,
        )


def test_joint_stress_rejects_invalid_policy_and_weights():
    scenario = MultiAssetStressScenario("s", "valid", {"A": -0.1}, {})
    with pytest.raises(ValueError, match="sum to one"):
        assess_multi_asset_stress(
            {"A": 0.5}, {"A": "USD"}, (scenario,),
            base_currency="USD", max_stress_loss_pct=20,
        )
    with pytest.raises(ValueError, match="max_stress_loss_pct"):
        assess_multi_asset_stress(
            {"A": 1.0}, {"A": "USD"}, (scenario,),
            base_currency="USD", max_stress_loss_pct=True,
        )
