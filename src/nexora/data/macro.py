"""Point-in-time macro data and deterministic provider retry policy."""
from __future__ import annotations
from dataclasses import dataclass
import math
from typing import Iterable


@dataclass(frozen=True, slots=True)
class MacroObservation:
    series_id: str
    observation_period: str
    value: float | None
    event_ts: int
    published_ts: int
    vintage_ts: int
    source_id: str
    revision_id: str

    def __post_init__(self):
        if not all(isinstance(v, str) and v.strip() for v in (
            self.series_id, self.observation_period, self.source_id, self.revision_id
        )):
            raise ValueError("series, period, source and revision identifiers are required")
        if any(isinstance(v, bool) or not isinstance(v, int) or v < 0
               for v in (self.event_ts, self.published_ts, self.vintage_ts)):
            raise ValueError("macro timestamps must be non-negative integers")
        if not self.event_ts <= self.published_ts <= self.vintage_ts:
            raise ValueError("macro event, publication and vintage timestamps are inconsistent")
        if self.value is not None and (isinstance(self.value, bool) or not math.isfinite(float(self.value))):
            raise ValueError("macro value must be finite or explicitly missing")


@dataclass(frozen=True, slots=True)
class MacroSnapshot:
    series_id: str
    as_of_ts: int
    observations: tuple[MacroObservation, ...]
    missing_periods: tuple[str, ...]


def macro_snapshot_as_of(observations: Iterable[MacroObservation], *,
                         series_id: str, as_of_ts: int) -> MacroSnapshot:
    if not series_id.strip() or isinstance(as_of_ts, bool) or not isinstance(as_of_ts, int) or as_of_ts < 0:
        raise ValueError("series_id and non-negative as_of_ts are required")
    candidates = tuple(item for item in observations
                       if item.series_id == series_id and item.published_ts <= as_of_ts
                       and item.vintage_ts <= as_of_ts)
    latest: dict[str, MacroObservation] = {}
    revision_ids: set[str] = set()
    for item in candidates:
        if item.revision_id in revision_ids:
            raise ValueError("duplicate macro revision id")
        revision_ids.add(item.revision_id)
        current = latest.get(item.observation_period)
        if current is None or (item.vintage_ts, item.published_ts, item.revision_id) > (
            current.vintage_ts, current.published_ts, current.revision_id
        ):
            latest[item.observation_period] = item
    selected = tuple(latest[key] for key in sorted(latest))
    missing = tuple(item.observation_period for item in selected if item.value is None)
    return MacroSnapshot(series_id, as_of_ts, selected, missing)


@dataclass(frozen=True, slots=True)
class ProviderRetryPolicy:
    max_attempts: int = 3
    base_delay_seconds: float = 0.5
    max_delay_seconds: float = 8.0

    def __post_init__(self):
        if isinstance(self.max_attempts, bool) or self.max_attempts < 1:
            raise ValueError("max_attempts must be positive")
        if not math.isfinite(self.base_delay_seconds) or not math.isfinite(self.max_delay_seconds):
            raise ValueError("retry delays must be finite")
        if self.base_delay_seconds < 0 or self.max_delay_seconds < self.base_delay_seconds:
            raise ValueError("invalid retry delay bounds")

    def delay_before_attempt(self, attempt_number: int, *, retry_after_seconds: float | None = None) -> float | None:
        """Return delay before a 1-based retry attempt; None means no retry."""
        if isinstance(attempt_number, bool) or not isinstance(attempt_number, int) or attempt_number < 1:
            raise ValueError("attempt_number must be a positive integer")
        if attempt_number >= self.max_attempts:
            return None
        exponential = min(self.max_delay_seconds, self.base_delay_seconds * (2 ** (attempt_number - 1)))
        if retry_after_seconds is not None:
            if not math.isfinite(retry_after_seconds) or retry_after_seconds < 0:
                raise ValueError("Retry-After must be finite and non-negative")
            exponential = max(exponential, retry_after_seconds)
        return min(self.max_delay_seconds, exponential)
