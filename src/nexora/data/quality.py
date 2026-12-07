"""Non-mutating market-data quality inspection."""
from __future__ import annotations

from dataclasses import dataclass
import math
from statistics import median
from typing import Sequence

from .models import Candle


@dataclass(frozen=True, slots=True)
class DataQualityReport:
    input_rows: int
    duplicates: int
    out_of_order: int
    zero_range: int
    missing_intervals: int
    extreme_returns: int
    median_interval_seconds: int
    issues: tuple[str, ...]

    @property
    def acceptable(self) -> bool:
        return self.input_rows >= 2 and not self.issues

    def require_acceptable(self) -> None:
        if not self.acceptable:
            raise ValueError("market data rejected: " + "; ".join(self.issues or ("insufficient observations",)))


def inspect_candles(candles: Sequence[Candle], *, expected_interval_seconds: int | None = None,
                    max_return_multiple: float = 50.0) -> DataQualityReport:
    """Inspect input in original order; never sort, deduplicate, or repair it."""
    if (isinstance(max_return_multiple, bool)
            or not isinstance(max_return_multiple, (int, float))
            or not math.isfinite(float(max_return_multiple))
            or max_return_multiple <= 0):
        raise ValueError("max_return_multiple must be a finite positive number")
    if any(not isinstance(candle, Candle) for candle in candles):
        raise TypeError("candles must contain only validated Candle observations")
    duplicates = sum(1 for i, c in enumerate(candles) if any(p.timestamp == c.timestamp for p in candles[:i]))
    out_of_order = sum(1 for a, b in zip(candles, candles[1:]) if b.timestamp < a.timestamp)
    zero_range = sum(1 for c in candles if c.high == c.low)
    deltas = [b.timestamp - a.timestamp for a, b in zip(candles, candles[1:]) if b.timestamp > a.timestamp]
    interval = int(median(deltas)) if deltas else 0
    missing = 0
    if expected_interval_seconds is not None:
        if (isinstance(expected_interval_seconds, bool)
                or not isinstance(expected_interval_seconds, int)
                or expected_interval_seconds <= 0):
            raise ValueError("expected_interval_seconds must be a positive integer")
        for a, b in zip(candles, candles[1:]):
            if b.timestamp > a.timestamp:
                missing += max(0, (b.timestamp - a.timestamp) // expected_interval_seconds - 1)
    returns = [b.close / a.close - 1.0 for a, b in zip(candles, candles[1:]) if a.close > 0 and b.timestamp > a.timestamp]
    typical = median([abs(r) for r in returns]) if returns else 0.0
    extreme = sum(1 for r in returns if typical > 0 and abs(r) > max_return_multiple * typical)
    issues: list[str] = []
    if len(candles) < 2: issues.append("fewer than two observations")
    if duplicates: issues.append(f"{duplicates} duplicate timestamps")
    if out_of_order: issues.append(f"{out_of_order} out-of-order transitions")
    if zero_range: issues.append(f"{zero_range} zero-range bars")
    if missing: issues.append(f"{missing} missing intervals")
    if extreme: issues.append(f"{extreme} extreme returns")
    return DataQualityReport(len(candles), duplicates, out_of_order, zero_range, missing,
                              extreme, interval, tuple(issues))
