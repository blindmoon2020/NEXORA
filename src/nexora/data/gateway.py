"""Provider boundary with explicit freshness and quality enforcement."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, Sequence

from .models import Candle
from .temporal_integrity import TemporalObservation, validate_temporal_candle_records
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
    temporal_observations: tuple[TemporalObservation, ...] = ()


def _require_timestamp(name: str, value: int) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{name} must be a non-negative integer")


class DataGateway:
    """Fail-closed boundary for raw provider observations."""

    def __init__(self, provider: MarketDataProvider, *, source: str, max_age_seconds: int):
        if not callable(getattr(provider, "fetch_candles", None)):
            raise TypeError("provider must implement fetch_candles")
        if not isinstance(source, str) or not source.strip():
            raise ValueError("source is required")
        if isinstance(max_age_seconds, bool) or not isinstance(max_age_seconds, int) or max_age_seconds <= 0:
            raise ValueError("max_age_seconds must be a positive integer")
        self.provider, self.source, self.max_age_seconds = provider, source.strip(), max_age_seconds

    def fetch(self, instrument: str, timeframe: str, start_ts: int, end_ts: int, *,
              now_ts: int, expected_interval_seconds: int,
              series_id: str | None = None,
              require_temporal_provenance: bool = False) -> GatewayResult:
        if not isinstance(instrument, str) or not instrument.strip():
            raise ValueError("instrument is required")
        if not isinstance(timeframe, str) or not timeframe.strip():
            raise ValueError("timeframe is required")
        for name, value in (("start_ts", start_ts), ("end_ts", end_ts), ("now_ts", now_ts)):
            _require_timestamp(name, value)
        if end_ts < start_ts:
            raise ValueError("end_ts must not precede start_ts")
        if (isinstance(expected_interval_seconds, bool)
                or not isinstance(expected_interval_seconds, int)
                or expected_interval_seconds <= 0):
            raise ValueError("expected_interval_seconds must be a positive integer")

        if type(require_temporal_provenance) is not bool:
            raise TypeError("require_temporal_provenance must be a strict boolean")
        temporal_observations: tuple[TemporalObservation, ...] = ()
        if require_temporal_provenance:
            if not isinstance(series_id, str) or not series_id.strip():
                raise ValueError("series_id is required when temporal provenance is mandatory")
            temporal_fetch = getattr(self.provider, "fetch_temporal_candles", None)
            if not callable(temporal_fetch):
                raise TypeError("provider does not implement fetch_temporal_candles")
            records = tuple(temporal_fetch(
                instrument.strip(), timeframe.strip(), start_ts, end_ts,
                series_id=series_id,
            ))
            rows, temporal_observations = validate_temporal_candle_records(
                records, source_id=self.source, series_id=series_id,
                instrument_id=instrument.strip(), as_of_ts=now_ts,
            )
        else:
            rows = tuple(self.provider.fetch_candles(
                instrument.strip(), timeframe.strip(), start_ts, end_ts
            ))
        if not rows:
            raise ValueError("provider returned no observations")
        if any(not isinstance(candle, Candle) for candle in rows):
            raise TypeError("provider returned an unsupported observation type")
        if any(candle.timestamp < start_ts or candle.timestamp > end_ts for candle in rows):
            raise ValueError("provider returned observations outside requested range")
        if rows[-1].timestamp > now_ts or now_ts - rows[-1].timestamp > self.max_age_seconds:
            raise ValueError("market data is stale or future-dated")

        report = inspect_candles(rows, expected_interval_seconds=expected_interval_seconds)
        report.require_acceptable()
        return GatewayResult(
            instrument.strip(), timeframe.strip(), rows, report, now_ts, self.source,
            temporal_observations,
        )
