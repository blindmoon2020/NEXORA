from __future__ import annotations

import math

import pytest

from nexora.research.analytics_layers import atr, ema, macd, rsi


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
