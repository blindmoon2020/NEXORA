from __future__ import annotations

import pytest

from nexora.data.gateway import DataGateway
from nexora.data.models import Candle


class Provider:
    def __init__(self, rows):
        self.rows = rows
        self.calls = []

    def fetch_candles(self, instrument, timeframe, start_ts, end_ts):
        self.calls.append((instrument, timeframe, start_ts, end_ts))
        return self.rows


def bars():
    return (
        Candle(100, 100, 101, 99, 100, 10),
        Candle(160, 100, 101, 99, 100, 11),
        Candle(220, 100, 101, 99, 100, 12),
    )


def test_gateway_accepts_fresh_in_range_source_observations_without_reordering():
    provider = Provider(bars())
    result = DataGateway(provider, source="fixture-provider", max_age_seconds=120).fetch(
        "EURUSD", "1m", 100, 220, now_ts=230, expected_interval_seconds=60,
    )
    assert result.candles == bars()
    assert result.source == "fixture-provider"
    assert result.quality.acceptable
    assert provider.calls == [("EURUSD", "1m", 100, 220)]


@pytest.mark.parametrize(
    ("rows", "start", "end", "now", "message"),
    [
        ((), 100, 220, 230, "no observations"),
        ((Candle(99, 100, 101, 99, 100), Candle(160, 100, 101, 99, 100)), 100, 220, 230, "outside requested range"),
        ((Candle(100, 100, 101, 99, 100), Candle(300, 100, 101, 99, 100)), 100, 300, 500, "stale or future-dated"),
        ((Candle(100, 100, 101, 99, 100), Candle(160, 100, 101, 99, 100)), 100, 160, 99, "stale or future-dated"),
    ],
)
def test_gateway_fails_closed_for_empty_out_of_range_stale_or_future_data(rows, start, end, now, message):
    gateway = DataGateway(Provider(rows), source="fixture-provider", max_age_seconds=60)
    with pytest.raises(ValueError, match=message):
        gateway.fetch("EURUSD", "1m", start, end, now_ts=now, expected_interval_seconds=60)


def test_gateway_rejects_duplicate_and_out_of_order_provider_rows_without_repair():
    rows = (Candle(160, 100, 101, 99, 100), Candle(100, 100, 101, 99, 100),
            Candle(160, 100, 101, 99, 100))
    gateway = DataGateway(Provider(rows), source="fixture-provider", max_age_seconds=120)
    with pytest.raises(ValueError, match="duplicate|out-of-order"):
        gateway.fetch("EURUSD", "1m", 100, 160, now_ts=170, expected_interval_seconds=60)


def test_gateway_rejects_invalid_request_bounds_before_provider_call():
    provider = Provider(bars())
    gateway = DataGateway(provider, source="fixture-provider", max_age_seconds=120)
    with pytest.raises(ValueError, match="end_ts"):
        gateway.fetch("EURUSD", "1m", 200, 100, now_ts=230, expected_interval_seconds=60)
    assert provider.calls == []
