"""Provider boundary with explicit freshness and quality enforcement."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, Sequence

from .models import Candle
from .quality import DataQualityReport, inspect_candles


class MarketDataProvider(Protocol):
    def fetch_candles(self, instrument: str, timeframe: str, start_ts: int, end_ts: int) -> Sequence[Candle]:
        """Return source observations in provider order; implementations must not silently repair."""


@dataclass(frozen=True, slots=True)
class GatewayResult:
    instrument: str
    timeframe: str
    candles: tuple[Candle, ...]
    quality: DataQualityReport
    fetched_at: int
    source: str


class DataGateway:
    def __init__(self, provider: MarketDataProvider, *, source: str, max_age_seconds: int):
        if not source.strip() or max_age_seconds <= 0:
            raise ValueError("source and positive max_age_seconds are required")
        self.provider, self.source, self.max_age_seconds = provider, source, max_age_seconds

    def fetch(self, instrument: str, timeframe: str, start_ts: int, end_ts: int, *,
              now_ts: int, expected_interval_seconds: int) -> GatewayResult:
        if not instrument.strip() or not timeframe.strip():
            raise ValueError("instrument and timeframe are required")
        if start_ts < 0 or end_ts < start_ts or now_ts < 0:
            raise ValueError("invalid time range")
        rows = tuple(self.provider.fetch_candles(instrument, timeframe, start_ts, end_ts))
        if not rows:
            raise ValueError("provider returned no observations")
        if any(c.timestamp < start_ts or c.timestamp > end_ts for c in rows):
            raise ValueError("provider returned observations outside requested range")
        if rows[-1].timestamp > now_ts or now_ts - rows[-1].timestamp > self.max_age_seconds:
            raise ValueError("market data is stale or future-dated")
        report = inspect_candles(rows, expected_interval_seconds=expected_interval_seconds)
        report.require_acceptable()
        return GatewayResult(instrument, timeframe, rows, report, now_ts, self.source)
