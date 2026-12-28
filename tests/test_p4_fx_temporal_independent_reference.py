"""Independent Decimal reference for multi-asset, multi-FX Quant validation.

The reference equations are implemented locally and do not call production
covariance or FX conversion helpers. This remains an internal reproducibility
check, not an external reviewer approval.
"""
from __future__ import annotations

from decimal import Decimal, getcontext

import pytest

from nexora.portfolio.multi_asset_risk import ReturnObservation, assess_multi_asset_portfolio_risk

getcontext().prec = 40


def _obs(values):
    start, step = 1_700_000_000, 86_400
    return tuple(ReturnObservation(start + i * step, value) for i, value in enumerate(values))


def _cov(left, right):
    n = Decimal(len(left))
    ml = sum(left) / n
    mr = sum(right) / n
    return sum((x - ml) * (y - mr) for x, y in zip(left, right)) / (n - 1)


def test_three_asset_two_fx_production_result_matches_decimal_reference():
    us = tuple(map(Decimal, ("0.02", "-0.01", "0.03", "0.00")))
    eu_local = tuple(map(Decimal, ("0.01", "0.02", "-0.02", "0.01")))
    uk_local = tuple(map(Decimal, ("-0.01", "0.03", "0.01", "-0.02")))
    eur_fx = tuple(map(Decimal, ("0.005", "-0.01", "0.015", "0.00")))
    gbp_fx = tuple(map(Decimal, ("-0.005", "0.01", "0.00", "0.02")))
    eu = tuple((1 + r) * (1 + f) - 1 for r, f in zip(eu_local, eur_fx))
    uk = tuple((1 + r) * (1 + f) - 1 for r, f in zip(uk_local, gbp_fx))
    series = {"US_EQ": us, "EU_EQ": eu, "UK_BOND": uk}
    weights = {"US_EQ": Decimal("0.5"), "EU_EQ": Decimal("0.3"), "UK_BOND": Decimal("0.2")}
    cov = {a: {b: _cov(series[a], series[b]) for b in series} for a in series}
    variance = sum(weights[a] * weights[b] * cov[a][b] for a in series for b in series)
    volatility = variance.sqrt()
    rc = {
        a: weights[a] * sum(cov[a][b] * weights[b] for b in series) / variance
        for a in series
    }

    result = assess_multi_asset_portfolio_risk(
        {"US_EQ": _obs([0.02, -0.01, 0.03, 0.0]),
         "EU_EQ": _obs([0.01, 0.02, -0.02, 0.01]),
         "UK_BOND": _obs([-0.01, 0.03, 0.01, -0.02])},
        {"US_EQ": "USD", "EU_EQ": "EUR", "UK_BOND": "GBP"},
        {"EUR": _obs([0.005, -0.01, 0.015, 0.0]),
         "GBP": _obs([-0.005, 0.01, 0.0, 0.02])},
        {k: float(v) for k, v in weights.items()},
        base_currency="USD", now_ts=1_700_259_200, min_observations=4,
    )
    assert result.risk.volatility == pytest.approx(float(volatility), rel=1e-12, abs=1e-14)
    for asset in series:
        assert result.risk.risk_contribution[asset] == pytest.approx(float(rc[asset]), rel=1e-11, abs=1e-12)
    assert sum(result.risk.risk_contribution.values()) == pytest.approx(1.0, abs=1e-12)
    assert result.panel.returns["EU_EQ"][0] == pytest.approx(float(eu[0]), abs=1e-14)
    assert result.panel.returns["UK_BOND"][0] == pytest.approx(float(uk[0]), abs=1e-14)


def test_independent_fx_shock_compounding_is_not_additive():
    local = Decimal("-0.20")
    fx = Decimal("-0.05")
    combined = (1 + local) * (1 + fx) - 1
    assert combined == Decimal("-0.2400")
    assert combined != local + fx
