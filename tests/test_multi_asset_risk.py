from __future__ import annotations

import pytest

from nexora.portfolio.multi_asset_risk import (
    ReturnObservation,
    aggregate_overlapping_exposures,
    assess_multi_asset_portfolio_risk,
    build_base_currency_return_panel,
)


def series(values, start=1_700_000_000, step=86_400):
    return tuple(ReturnObservation(start + i * step, value) for i, value in enumerate(values))


def test_base_currency_returns_compound_local_asset_and_fx_returns():
    local = {"US_EQ": series([0.10, -0.05, 0.02]), "DE_EQ": series([0.03, -0.02, 0.01])}
    fx = {"EUR": series([0.02, 0.01, -0.01])}
    panel = build_base_currency_return_panel(
        local, {"US_EQ": "USD", "DE_EQ": "EUR"}, fx,
        base_currency="USD", now_ts=1_700_172_800, min_observations=3,
    )
    assert panel.returns["US_EQ"] == pytest.approx((0.10, -0.05, 0.02))
    assert panel.returns["DE_EQ"] == pytest.approx((0.0506, -0.0102, -0.0001))
    assert panel.base_currency == "USD"


def test_base_currency_panel_rejects_misaligned_asset_timestamps():
    local = {
        "A": series([0.01, 0.02, 0.03]),
        "B": (ReturnObservation(1_700_000_000, 0.01),
             ReturnObservation(1_700_086_400, 0.02),
             ReturnObservation(1_700_259_200, 0.03)),
    }
    with pytest.raises(ValueError, match="not exactly aligned"):
        build_base_currency_return_panel(
            local, {"A": "USD", "B": "USD"}, {},
            base_currency="USD", now_ts=1_700_259_200, min_observations=3,
        )


def test_base_currency_panel_rejects_missing_fx_and_misaligned_fx():
    local = {"A": series([0.01, 0.02, 0.03])}
    with pytest.raises(ValueError, match="FX return series"):
        build_base_currency_return_panel(
            local, {"A": "EUR"}, {}, base_currency="USD",
            now_ts=1_700_172_800, min_observations=3,
        )
    with pytest.raises(ValueError, match="not exactly aligned"):
        build_base_currency_return_panel(
            local, {"A": "EUR"}, {"EUR": series([0.01, 0.02, 0.03], start=1_700_000_001)},
            base_currency="USD", now_ts=1_700_172_800, min_observations=3,
        )


def test_base_currency_panel_rejects_stale_and_future_data():
    local = {"A": series([0.01, 0.02, 0.03])}
    with pytest.raises(ValueError, match="stale"):
        build_base_currency_return_panel(
            local, {"A": "USD"}, {}, base_currency="USD",
            now_ts=1_700_500_000, max_age_seconds=60, min_observations=3,
        )
    with pytest.raises(ValueError, match="future-dated"):
        build_base_currency_return_panel(
            local, {"A": "USD"}, {}, base_currency="USD",
            now_ts=1_700_100_000, min_observations=3,
        )


def test_multi_asset_risk_uses_fx_adjusted_returns_and_returns_risk_report():
    local = {"A": series([0.01, 0.02, -0.01]), "B": series([0.02, -0.01, 0.01])}
    fx = {"EUR": series([0.01, 0.0, -0.01])}
    result = assess_multi_asset_portfolio_risk(
        local, {"A": "USD", "B": "EUR"}, fx, {"A": 0.5, "B": 0.5},
        base_currency="USD", now_ts=1_700_172_800, min_observations=3,
    )
    assert result.panel.returns["B"] == pytest.approx((0.0302, -0.01, -0.0001))
    assert result.risk.volatility >= 0
    assert set(result.risk.risk_contribution) == {"A", "B"}


def test_overlapping_exposure_dimensions_aggregate_same_asset_in_multiple_buckets():
    exposure = aggregate_overlapping_exposures(
        {"A": 0.6, "B": 0.4},
        {
            "A": {"asset_class": "equity", "sector": "technology", "currency": "USD"},
            "B": {"asset_class": "equity", "sector": "technology", "currency": "EUR"},
        },
        required_dimensions=("asset_class", "sector", "currency"),
    )
    assert exposure["asset_class"]["equity"] == pytest.approx(1.0)
    assert exposure["sector"]["technology"] == pytest.approx(1.0)
    assert exposure["currency"] == {"EUR": 0.4, "USD": 0.6}


def test_overlapping_exposure_concentration_breach_is_rejected():
    with pytest.raises(ValueError, match="concentration limit breached"):
        aggregate_overlapping_exposures(
            {"A": 0.7, "B": 0.3},
            {"A": {"sector": "technology"}, "B": {"sector": "technology"}},
            required_dimensions=("sector",),
            max_exposure_by_dimension={"sector": 0.8},
        )


def test_overlapping_exposure_rejects_missing_required_dimension_and_bad_weights():
    with pytest.raises(ValueError, match="missing a required"):
        aggregate_overlapping_exposures(
            {"A": 1.0}, {"A": {"sector": "technology"}},
            required_dimensions=("sector", "currency"),
        )
    with pytest.raises(ValueError, match="sum to one"):
        aggregate_overlapping_exposures(
            {"A": 0.5}, {"A": {"sector": "technology"}},
        )


@pytest.mark.parametrize("value", [True, float("nan"), float("inf"), -1.0])
def test_return_observation_rejects_invalid_returns(value):
    with pytest.raises(ValueError):
        ReturnObservation(1, value)


def test_return_observation_rejects_boolean_timestamp():
    with pytest.raises(ValueError):
        ReturnObservation(True, 0.01)


def test_base_currency_identity_conversion_requires_no_fx_provider():
    local = {"A": series([0.01, -0.02, 0.03])}
    panel = build_base_currency_return_panel(
        local, {"A": "USD"}, {}, base_currency="USD",
        now_ts=1_700_172_800, min_observations=3,
    )
    assert panel.returns["A"] == pytest.approx((0.01, -0.02, 0.03))


def test_base_currency_panel_rejects_duplicate_timestamps():
    duplicate = (
        ReturnObservation(1_700_000_000, 0.01),
        ReturnObservation(1_700_000_000, 0.02),
        ReturnObservation(1_700_172_800, 0.03),
    )
    with pytest.raises(ValueError, match="unique and strictly increasing"):
        build_base_currency_return_panel(
            {"A": duplicate}, {"A": "USD"}, {}, base_currency="USD",
            now_ts=1_700_172_800, min_observations=3,
        )


def test_base_currency_panel_rejects_unexpected_fx_currency():
    with pytest.raises(ValueError, match="FX return series"):
        build_base_currency_return_panel(
            {"A": series([0.01, 0.02, 0.03])}, {"A": "USD"},
            {"EUR": series([0.01, 0.02, 0.03])},
            base_currency="USD", now_ts=1_700_172_800, min_observations=3,
        )


def test_base_currency_panel_rejects_invalid_currency_codes():
    with pytest.raises(ValueError, match="quote currency"):
        build_base_currency_return_panel(
            {"A": series([0.01, 0.02, 0.03])}, {"A": "usd"}, {},
            base_currency="USD", now_ts=1_700_172_800, min_observations=3,
        )
