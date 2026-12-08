"""Regression tests for strict market-data numeric and quality boundaries."""
import pytest

from nexora.data.models import Candle
from nexora.data.quality import inspect_candles


def _candle(timestamp, price):
    return Candle(
        timestamp=timestamp,
        open=price,
        high=price * 1.01,
        low=price * 0.99,
        close=price,
        volume=100.0,
    )


@pytest.mark.parametrize("field", ["open", "high", "low", "close", "volume"])
def test_candle_rejects_integer_values_outside_float_range(field):
    values = dict(timestamp=1, open=10.0, high=11.0, low=9.0, close=10.0, volume=1.0)
    values[field] = 10**4000
    with pytest.raises(ValueError, match="finite number"):
        Candle(**values)


def test_candle_rejects_boolean_and_non_numeric_ohlcv():
    values = dict(timestamp=1, open=10.0, high=11.0, low=9.0, close=10.0, volume=1.0)
    values["close"] = True
    with pytest.raises(ValueError):
        Candle(**values)


def test_quality_inspection_rejects_non_sequence_and_non_candle_rows():
    with pytest.raises(TypeError):
        inspect_candles("not candles")
    with pytest.raises(TypeError):
        inspect_candles([object()])


def test_quality_inspection_counts_duplicate_timestamps_without_mutating_order():
    rows = (_candle(0, 100.0), _candle(60, 101.0), _candle(60, 102.0))
    report = inspect_candles(rows)
    assert report.duplicates == 1
    assert report.out_of_order == 0
    assert report.input_rows == 3


def test_quality_inspection_rejects_unrepresentable_price_ratio():
    rows = (_candle(0, 5e-324), _candle(60, 1e308))
    with pytest.raises(ValueError, match="price ratio"):
        inspect_candles(rows)


def test_quality_inspection_rejects_unrepresentable_threshold():
    rows = (_candle(0, 100.0), _candle(60, 101.0))
    with pytest.raises(ValueError, match="max_return_multiple"):
        inspect_candles(rows, max_return_multiple=10**4000)


def test_quality_inspection_flags_nonzero_move_when_median_return_is_zero():
    rows = (
        _candle(0, 100.0),
        _candle(60, 100.0),
        _candle(120, 100.0),
        _candle(180, 110.0),
    )
    report = inspect_candles(rows)
    assert report.extreme_returns == 1
    assert "1 extreme returns" in report.issues


def test_quality_inspection_counts_gaps_and_preserves_original_sequence():
    rows = (_candle(0, 100.0), _candle(60, 101.0), _candle(240, 102.0))
    report = inspect_candles(rows, expected_interval_seconds=60)
    assert report.missing_intervals == 2
    assert rows[1].timestamp == 60
