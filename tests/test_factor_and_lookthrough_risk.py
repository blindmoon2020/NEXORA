from __future__ import annotations

import pytest

from nexora.portfolio.factor_model import assess_factor_risk
from nexora.portfolio.lookthrough import aggregate_lookthrough_exposures


def test_factor_risk_known_answer_decomposes_systematic_and_specific_variance():
    report = assess_factor_risk(
        {"A": 0.6, "B": 0.4},
        {"A": {"market": 1.2}, "B": {"market": 0.8}},
        {"market": {"market": 0.04}},
        {"A": 0.01, "B": 0.0225},
    )
    assert report.factor_exposure["market"] == pytest.approx(1.04)
    assert report.factor_variance == pytest.approx(0.043264)
    assert report.specific_variance == pytest.approx(0.0072)
    assert report.total_variance == pytest.approx(0.050464)
    assert report.total_volatility ** 2 == pytest.approx(report.total_variance)
    assert report.factor_risk_contribution["market"] == pytest.approx(0.8573240329740013)
    assert sum(report.specific_risk_contribution.values()) == pytest.approx(0.14267596702599875)
    assert (sum(report.factor_risk_contribution.values())
            + sum(report.specific_risk_contribution.values())) == pytest.approx(1.0)


def test_factor_risk_supports_multiple_correlated_factors():
    report = assess_factor_risk(
        {"A": 1.0},
        {"A": {"equity": 1.0, "rates": 0.5}},
        {
            "equity": {"equity": 0.04, "rates": 0.005},
            "rates": {"equity": 0.005, "rates": 0.01},
        },
        {"A": 0.0},
    )
    assert report.factor_exposure == {"equity": 1.0, "rates": 0.5}
    assert report.factor_variance == pytest.approx(0.0475)
    assert report.specific_variance == 0.0
    assert sum(report.factor_risk_contribution.values()) == pytest.approx(1.0)


def test_factor_risk_rejects_mismatched_factors_and_invalid_specific_variance():
    with pytest.raises(ValueError, match="same explicit factor set"):
        assess_factor_risk(
            {"A": 0.5, "B": 0.5},
            {"A": {"market": 1.0}, "B": {"rates": 1.0}},
            {"market": {"market": 0.04}},
            {"A": 0.01, "B": 0.01},
        )
    with pytest.raises(ValueError, match="non-negative"):
        assess_factor_risk(
            {"A": 1.0}, {"A": {"market": 1.0}},
            {"market": {"market": 0.04}}, {"A": -0.01},
        )


def test_factor_risk_rejects_invalid_weights_and_non_psd_factor_covariance():
    with pytest.raises(ValueError, match="sum to one"):
        assess_factor_risk(
            {"A": 0.5}, {"A": {"market": 1.0}},
            {"market": {"market": 0.04}}, {"A": 0.01},
        )
    with pytest.raises(ValueError, match="positive semidefinite"):
        assess_factor_risk(
            {"A": 1.0}, {"A": {"equity": 1.0, "rates": 1.0}},
            {
                "equity": {"equity": 0.01, "rates": 0.05},
                "rates": {"equity": 0.05, "rates": 0.01},
            },
            {"A": 0.01},
        )


def lookthrough_data():
    return {
        "ETF": {
            "sector": {"technology": 0.6, "healthcare": 0.4},
            "country": {"US": 0.7, "UK": 0.3},
            "currency": {"USD": 0.5, "EUR": 0.5},
        },
        "DIRECT": {
            "sector": {"technology": 1.0},
            "country": {"US": 1.0},
            "currency": {"USD": 1.0},
        },
    }


def test_lookthrough_aggregation_handles_funds_and_direct_positions():
    result = aggregate_lookthrough_exposures(
        {"ETF": 0.5, "DIRECT": 0.5},
        lookthrough_data(),
        required_dimensions=("sector", "country", "currency"),
        max_exposure_by_dimension={"sector": 0.8, "country": 0.9, "currency": 0.8},
    )
    assert result["sector"] == {"healthcare": pytest.approx(0.2), "technology": pytest.approx(0.8)}
    assert result["country"] == {"UK": pytest.approx(0.15), "US": pytest.approx(0.85)}
    assert result["currency"] == {"EUR": pytest.approx(0.25), "USD": pytest.approx(0.75)}


def test_lookthrough_concentration_limit_rejects_lookthrough_sector_breach():
    with pytest.raises(ValueError, match="concentration limit breached"):
        aggregate_lookthrough_exposures(
            {"ETF": 0.5, "DIRECT": 0.5}, lookthrough_data(),
            required_dimensions=("sector",),
            max_exposure_by_dimension={"sector": 0.75},
        )


def test_lookthrough_rejects_missing_dimension_and_non_unit_shares():
    missing = lookthrough_data()
    del missing["ETF"]["country"]
    with pytest.raises(ValueError, match="missing required"):
        aggregate_lookthrough_exposures(
            {"ETF": 0.5, "DIRECT": 0.5}, missing,
            required_dimensions=("country",),
        )

    invalid = lookthrough_data()
    invalid["ETF"]["sector"] = {"technology": 0.6, "healthcare": 0.3}
    with pytest.raises(ValueError, match="sum to one"):
        aggregate_lookthrough_exposures(
            {"ETF": 0.5, "DIRECT": 0.5}, invalid,
            required_dimensions=("sector",),
        )


def test_lookthrough_rejects_invalid_weight_and_boolean_share():
    invalid = lookthrough_data()
    invalid["ETF"]["sector"] = {"technology": True}
    with pytest.raises(ValueError, match="shares must be finite"):
        aggregate_lookthrough_exposures(
            {"ETF": 0.5, "DIRECT": 0.5}, invalid,
        )
    with pytest.raises(ValueError, match="sum to one"):
        aggregate_lookthrough_exposures(
            {"ETF": 0.4, "DIRECT": 0.4}, lookthrough_data(),
        )
