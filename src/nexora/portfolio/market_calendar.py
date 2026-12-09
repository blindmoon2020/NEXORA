"""Calendar-aware synchronization of multi-market return observations.

The caller must supply a trusted, versioned valuation grid from an approved
market-calendar service. This module never invents exchange sessions, holidays,
forward-fills missing values or silently shifts timestamps.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Mapping, Sequence

from .multi_asset_risk import ReturnObservation


@dataclass(frozen=True, slots=True)
class CalendarReturnObservation:
    valuation_timestamp: int
    source_timestamp: int
    value: float
    calendar_id: str

    def __post_init__(self) -> None:
        for name, value in (
            ("valuation_timestamp", self.valuation_timestamp),
            ("source_timestamp", self.source_timestamp),
        ):
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{name} must be a non-negative integer")
        if self.source_timestamp > self.valuation_timestamp:
            raise ValueError("source timestamp cannot be later than valuation timestamp")
        if (isinstance(self.value, bool) or not isinstance(self.value, (int, float))
                or not math.isfinite(float(self.value)) or self.value <= -1.0):
            raise ValueError("simple return must be finite and greater than -100%")
        if not isinstance(self.calendar_id, str) or not self.calendar_id.strip():
            raise ValueError("calendar_id must be a non-empty identifier")


@dataclass(frozen=True, slots=True)
class CalendarAlignedReturns:
    valuation_timestamps: tuple[int, ...]
    returns: Mapping[str, tuple[ReturnObservation, ...]]
    source_timestamps: Mapping[str, tuple[int, ...]]
    calendar_ids: Mapping[str, str]


def normalize_calendar_aligned_returns(
    series_by_id: Mapping[str, Sequence[CalendarReturnObservation]],
    *,
    expected_valuation_timestamps: Sequence[int],
    now_ts: int,
    max_source_age_seconds: int,
    max_valuation_age_seconds: int,
    min_observations: int = 3,
) -> CalendarAlignedReturns:
    """Normalize asset and FX series onto an explicitly supplied valuation grid.

    Different exchanges may have different source close timestamps. Each
    observation is mapped only to the common valuation timestamp explicitly
    supplied by the approved calendar/data process; source time remains recorded.
    """
    if not isinstance(series_by_id, Mapping) or not series_by_id:
        raise ValueError("series_by_id must be a non-empty mapping")
    if (not isinstance(expected_valuation_timestamps, Sequence)
            or isinstance(expected_valuation_timestamps, (str, bytes))
            or not expected_valuation_timestamps):
        raise ValueError("expected valuation timestamps are required")
    if isinstance(now_ts, bool) or not isinstance(now_ts, int) or now_ts < 0:
        raise ValueError("now_ts must be a non-negative integer")
    for name, value in (
        ("max_source_age_seconds", max_source_age_seconds),
        ("max_valuation_age_seconds", max_valuation_age_seconds),
        ("min_observations", min_observations),
    ):
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValueError(f"{name} must be a positive integer")
    if min_observations < 3:
        raise ValueError("min_observations must be at least three")

    expected = tuple(expected_valuation_timestamps)
    if any(isinstance(ts, bool) or not isinstance(ts, int) or ts < 0 for ts in expected):
        raise ValueError("expected valuation timestamps must be non-negative integers")
    if expected != tuple(sorted(set(expected))):
        raise ValueError("expected valuation timestamps must be unique and strictly increasing")
    if len(expected) < min_observations:
        raise ValueError("expected valuation grid has insufficient observations")
    if expected[-1] > now_ts:
        raise ValueError("expected valuation grid contains future timestamps")
    if now_ts - expected[-1] > max_valuation_age_seconds:
        raise ValueError("latest valuation timestamp is stale")

    normalized: dict[str, tuple[ReturnObservation, ...]] = {}
    source_timestamps: dict[str, tuple[int, ...]] = {}
    calendar_ids: dict[str, str] = {}
    for series_id, raw_series in series_by_id.items():
        if not isinstance(series_id, str) or not series_id.strip():
            raise ValueError("series identifiers must be non-empty strings")
        if (not isinstance(raw_series, Sequence)
                or isinstance(raw_series, (str, bytes)) or not raw_series):
            raise ValueError(f"series {series_id} must be a non-empty sequence")
        observations = tuple(raw_series)
        if any(not isinstance(item, CalendarReturnObservation) for item in observations):
            raise TypeError(f"series {series_id} contains an invalid observation type")
        valuation_timestamps = tuple(item.valuation_timestamp for item in observations)
        if valuation_timestamps != expected:
            raise ValueError(f"series {series_id} does not match the expected valuation grid")
        ids = {item.calendar_id for item in observations}
        if len(ids) != 1:
            raise ValueError(f"series {series_id} changes calendar_id within the valuation grid")
        source_times = tuple(item.source_timestamp for item in observations)
        if source_times != tuple(sorted(set(source_times))):
            raise ValueError(
                f"series {series_id} source timestamps must be unique and strictly increasing"
            )
        for item in observations:
            if item.source_timestamp > now_ts:
                raise ValueError(f"series {series_id} contains future source data")
            if item.valuation_timestamp - item.source_timestamp > max_source_age_seconds:
                raise ValueError(f"series {series_id} contains stale source data")
        normalized[series_id] = tuple(
            ReturnObservation(item.valuation_timestamp, item.value)
            for item in observations
        )
        source_timestamps[series_id] = tuple(item.source_timestamp for item in observations)
        calendar_ids[series_id] = next(iter(ids))

    return CalendarAlignedReturns(
        expected, normalized, source_timestamps, calendar_ids,
    )
