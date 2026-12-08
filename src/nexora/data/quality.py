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
            raise ValueError("market data rejected: " + "; ".join(
                self.issues or ("insufficient observations",)
            ))


def inspect_candles(
    candles: Sequence[Candle],
    *,
    expected_interval_seconds: int | None = None,
    max_return_multiple: float = 50.0,
) -> DataQualityReport:
    """Inspect input in original order; never sort, deduplicate, or repair it."""
    if isinstance(candles, (str, bytes)) or not isinstance(candles, Sequence):
        raise TypeError("candles must be a sequence of validated Candle observations")
    if isinstance(max_return_multiple, bool) or not isinstance(max_return_multiple, (int, float)):
        raise ValueError("max_return_multiple must be a finite positive number")
    try:
        multiple = float(max_return_multiple)
    except (OverflowError, TypeError, ValueError) as exc:
        raise ValueError("max_return_multiple must be a finite positive number") from exc
    if not math.isfinite(multiple) or multiple <= 0:
        raise ValueError("max_return_multiple must be a finite positive number")
    if expected_interval_seconds is not None:
        if (isinstance(expected_interval_seconds, bool)
                or not isinstance(expected_interval_seconds, int)
                or expected_interval_seconds <= 0):
            raise ValueError("expected_interval_seconds must be a positive integer")
    if any(not isinstance(candle, Candle) for candle in candles):
        raise TypeError("candles must contain only validated Candle observations")

    seen_timestamps: set[int] = set()
    duplicates = 0
    for candle in candles:
        if candle.timestamp in seen_timestamps:
            duplicates += 1
        seen_timestamps.add(candle.timestamp)
    out_of_order = sum(
        1 for previous, current in zip(candles, candles[1:])
        if current.timestamp < previous.timestamp
    )
    zero_range = sum(1 for candle in candles if candle.high == candle.low)
    deltas = [
        current.timestamp - previous.timestamp
        for previous, current in zip(candles, candles[1:])
        if current.timestamp > previous.timestamp
    ]
    interval = int(median(deltas)) if deltas else 0

    missing = 0
    if expected_interval_seconds is not None:
        for previous, current in zip(candles, candles[1:]):
            if current.timestamp > previous.timestamp:
                missing += max(
                    0,
                    (current.timestamp - previous.timestamp) // expected_interval_seconds - 1,
                )

    returns: list[float] = []
    for previous, current in zip(candles, candles[1:]):
        if previous.close <= 0 or current.timestamp <= previous.timestamp:
            continue
        try:
            period_return = current.close / previous.close - 1.0
        except (OverflowError, ZeroDivisionError) as exc:
            raise ValueError("price ratio is not representable") from exc
        if not math.isfinite(period_return):
            raise ValueError("price ratio is not finite")
        returns.append(period_return)

    typical = median(abs(value) for value in returns) if returns else 0.0
    if typical == 0.0:
        extreme = sum(1 for value in returns if value != 0.0)
    else:
        extreme = sum(
            1 for value in returns
            if not math.isfinite(abs(value) / typical)
            or abs(value) / typical > multiple
        )

    issues: list[str] = []
    if len(candles) < 2:
        issues.append("fewer than two observations")
    if duplicates:
        issues.append(f"{duplicates} duplicate timestamps")
    if out_of_order:
        issues.append(f"{out_of_order} out-of-order transitions")
    if zero_range:
        issues.append(f"{zero_range} zero-range bars")
    if missing:
        issues.append(f"{missing} missing intervals")
    if extreme:
        issues.append(f"{extreme} extreme returns")
    return DataQualityReport(
        len(candles), duplicates, out_of_order, zero_range, missing,
        extreme, interval, tuple(issues),
    )
