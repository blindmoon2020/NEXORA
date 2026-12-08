from __future__ import annotations

import math

import pytest

from nexora.research.analytics_layers import (
    FundamentalObservation, atr, ema, macd, rsi, safe_ratio,
)


@pytest.mark.parametrize("values", [
    "123",
    b"123",
    bytearray(b"123"),
    {"a": 1.0},
    {1.0, 2.0},
    [True, 2.0],
    [1.0, "2.0"],
    [1.0, None],
    [1.0, float("nan")],
    [1.0, float("inf")],
    [10**10000],
])
def test_indicator_series_rejects_non_numeric_or_unrepresentable_values(values):
    with pytest.raises((TypeError, ValueError)):
        ema(values, period=2)


@pytest.mark.parametrize("period", [True, False, 0, -1, 1.5, "2", None])
def test_ema_rejects_non_positive_integer_periods(period):
    with pytest.raises(ValueError):
        ema([1.0, 2.0], period=period)


@pytest.mark.parametrize("period", [True, 0, -1, 1.5, "2", None])
def test_rsi_validates_period_before_calculating_required_length(period):
    with pytest.raises(ValueError):
        rsi([1.0, 2.0, 3.0], period=period)


@pytest.mark.parametrize("period", [True, 0, -1, 1.5, "2", None])
def test_atr_validates_period_before_reading_series(period):
    with pytest.raises(ValueError):
        atr([2.0, 3.0], [1.0, 2.0], [1.5, 2.5], period=period)


@pytest.mark.parametrize("periods", [
    (True, 3, 1),
    (1, False, 1),
    (1, 3, True),
    (0, 3, 1),
    (3, 2, 1),
    (1, 3, 0),
    (1.0, 3, 1),
    (1, "3", 1),
])
def test_macd_rejects_invalid_period_configuration(periods):
    fast, slow, signal = periods
    with pytest.raises(ValueError):
        macd([float(i) for i in range(1, 10)], fast_period=fast,
             slow_period=slow, signal_period=signal)


def test_indicators_accept_valid_numeric_sequences():
    values = [10.0, 11.0, 10.5, 12.0, 13.0]
    assert len(ema(values, period=3)) == len(values)
    assert len(rsi(values, period=2)) == len(values)
    assert all(math.isfinite(value) for value in atr(
        [11, 12, 11, 13, 14], [9, 10, 9.5, 11, 12], values, period=2
    ))
    line, signal, histogram = macd(values * 6, fast_period=2, slow_period=3, signal_period=2)
    assert len(line) == len(signal) == len(histogram) == len(values * 6)


@pytest.mark.parametrize("value", [True, "12.5", object(), 10**10000, float("nan"), float("inf")])
def test_fundamental_observation_rejects_invalid_values(value):
    with pytest.raises((TypeError, ValueError)):
        FundamentalObservation(
            entity_id="issuer-1", metric_id="revenue",
            period_end_ts=10, published_ts=11, observed_ts=12, revision_ts=13,
            value=value, source_id="filing-vendor", filing_id="filing-1",
        )


@pytest.mark.parametrize("pair", [
    (True, 1),
    (1, False),
    ("1", 2),
    (1, "2"),
    (float("nan"), 1),
    (1, float("inf")),
    (10**10000, 1),
])
def test_safe_ratio_rejects_invalid_numeric_inputs(pair):
    with pytest.raises((TypeError, ValueError)):
        safe_ratio(*pair)


def test_safe_ratio_preserves_missing_and_zero_denominator_states():
    assert safe_ratio(None, 1).status == "missing_input"
    assert safe_ratio(1, 0).status == "zero_denominator"
    assert safe_ratio(6, 3).value == pytest.approx(2.0)
