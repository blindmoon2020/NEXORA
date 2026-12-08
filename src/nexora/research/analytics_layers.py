"""Deterministic technical indicators and point-in-time fundamentals."""
from __future__ import annotations
from collections.abc import Sequence as RuntimeSequence
from dataclasses import dataclass
import math
from numbers import Real
from typing import Sequence


def _positive_period(name: str, period: object) -> int:
    if isinstance(period, bool) or not isinstance(period, int) or period <= 0:
        raise ValueError(f"{name} period must be a positive integer")
    return period


def _finite_series(values: Sequence[float], *, minimum: int, name: str) -> tuple[float, ...]:
    if (isinstance(values, (str, bytes, bytearray, dict, set, frozenset))
            or not isinstance(values, RuntimeSequence)):
        raise TypeError(f"{name} values must be a finite numeric sequence")
    if isinstance(minimum, bool) or not isinstance(minimum, int) or minimum < 1:
        raise ValueError("minimum must be a positive integer")
    converted: list[float] = []
    for value in values:
        if isinstance(value, bool) or not isinstance(value, Real):
            raise TypeError(f"{name} observations must be real numbers, not booleans")
        try:
            number = float(value)
        except (OverflowError, TypeError, ValueError) as exc:
            raise ValueError(f"{name} observations must be representable as finite floats") from exc
        if not math.isfinite(number):
            raise ValueError(f"{name} observations must be finite")
        converted.append(number)
    if len(converted) < minimum:
        raise ValueError(f"{name} requires at least {minimum} finite observations")
    return tuple(converted)


def ema(values: Sequence[float], *, period: int) -> tuple[float, ...]:
    period = _positive_period("EMA", period)
    data = _finite_series(values, minimum=1, name="EMA")
    alpha = 2.0 / (period + 1.0)
    output = [data[0]]
    for value in data[1:]:
        output.append(alpha * value + (1.0 - alpha) * output[-1])
    return tuple(output)


def rsi(closes: Sequence[float], *, period: int = 14) -> tuple[float, ...]:
    period = _positive_period("RSI", period)
    data = _finite_series(closes, minimum=period + 1, name="RSI")
    changes = [b - a for a, b in zip(data, data[1:])]
    gains = [max(change, 0.0) for change in changes]
    losses = [max(-change, 0.0) for change in changes]
    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period
    output = [50.0] * period
    def value(gain: float, loss: float) -> float:
        if loss == 0: return 100.0 if gain > 0 else 50.0
        rs = gain / loss
        return 100.0 - 100.0 / (1.0 + rs)
    output.append(value(avg_gain, avg_loss))
    for gain, loss in zip(gains[period:], losses[period:]):
        avg_gain = ((period - 1) * avg_gain + gain) / period
        avg_loss = ((period - 1) * avg_loss + loss) / period
        output.append(value(avg_gain, avg_loss))
    return tuple(output)


def atr(highs: Sequence[float], lows: Sequence[float], closes: Sequence[float], *,
        period: int = 14) -> tuple[float, ...]:
    period = _positive_period("ATR", period)
    high = _finite_series(highs, minimum=period, name="ATR highs")
    low = _finite_series(lows, minimum=period, name="ATR lows")
    close = _finite_series(closes, minimum=period, name="ATR closes")
    if len(high) != len(low) or len(low) != len(close):
        raise ValueError("OHLC lengths must match and period must be a positive integer")
    if any(h < l or l <= 0 for h, l in zip(high, low)) or any(c <= 0 for c in close):
        raise ValueError("invalid OHLC values")
    true_ranges = []
    for i, (h, l) in enumerate(zip(high, low)):
        previous_close = close[i - 1] if i else close[0]
        true_ranges.append(max(h - l, abs(h - previous_close), abs(l - previous_close)))
    current = sum(true_ranges[:period]) / period
    output = [current]
    for tr in true_ranges[period:]:
        current = ((period - 1) * current + tr) / period
        output.append(current)
    return tuple(output)


def macd(closes: Sequence[float], *, fast_period: int = 12,
         slow_period: int = 26, signal_period: int = 9) -> tuple[tuple[float, ...], tuple[float, ...], tuple[float, ...]]:
    fast_period = _positive_period("MACD fast", fast_period)
    slow_period = _positive_period("MACD slow", slow_period)
    signal_period = _positive_period("MACD signal", signal_period)
    if not fast_period < slow_period:
        raise ValueError("MACD periods must satisfy fast < slow")
    data = _finite_series(closes, minimum=slow_period, name="MACD")
    fast = ema(data, period=fast_period)
    slow = ema(data, period=slow_period)
    line = tuple(a - b for a, b in zip(fast, slow))
    signal = ema(line, period=signal_period)
    histogram = tuple(a - b for a, b in zip(line, signal))
    return line, signal, histogram


@dataclass(frozen=True, slots=True)
class FundamentalObservation:
    entity_id: str
    metric_id: str
    period_end_ts: int
    published_ts: int
    observed_ts: int
    revision_ts: int
    value: float | None
    source_id: str
    filing_id: str

    def __post_init__(self):
        if not all(isinstance(v, str) and v.strip() for v in (
            self.entity_id, self.metric_id, self.source_id, self.filing_id
        )):
            raise ValueError("entity, metric, source and filing identifiers are required")
        stamps = (self.period_end_ts, self.published_ts, self.observed_ts, self.revision_ts)
        if any(isinstance(v, bool) or not isinstance(v, int) or v < 0 for v in stamps):
            raise ValueError("fundamental timestamps must be non-negative integers")
        if not self.period_end_ts <= self.published_ts <= self.observed_ts <= self.revision_ts:
            raise ValueError("fundamental timestamps are inconsistent")
        if self.value is not None:
            if isinstance(self.value, bool) or not isinstance(self.value, Real):
                raise TypeError("fundamental value must be a real number or missing")
            try:
                finite_value = float(self.value)
            except (OverflowError, TypeError, ValueError) as exc:
                raise ValueError("fundamental value must be representable as a finite float") from exc
            if not math.isfinite(finite_value):
                raise ValueError("fundamental value must be finite or missing")


def fundamentals_as_of(observations: Sequence[FundamentalObservation], *,
                       entity_id: str, as_of_ts: int) -> tuple[FundamentalObservation, ...]:
    if not entity_id.strip() or isinstance(as_of_ts, bool) or not isinstance(as_of_ts, int) or as_of_ts < 0:
        raise ValueError("entity and valid as-of timestamp required")
    latest: dict[tuple[str, int], FundamentalObservation] = {}
    seen: set[tuple[str, int, str]] = set()
    for item in observations:
        if item.entity_id != entity_id or item.published_ts > as_of_ts or item.revision_ts > as_of_ts:
            continue
        revision_key = (item.metric_id, item.period_end_ts, item.filing_id)
        if revision_key in seen:
            raise ValueError("duplicate filing revision for metric and period")
        seen.add(revision_key)
        key = (item.metric_id, item.period_end_ts)
        old = latest.get(key)
        if old is None or (item.revision_ts, item.published_ts, item.filing_id) > (
            old.revision_ts, old.published_ts, old.filing_id
        ):
            latest[key] = item
    return tuple(latest[key] for key in sorted(latest))


@dataclass(frozen=True, slots=True)
class RatioResult:
    value: float | None
    status: str


def safe_ratio(numerator: float | None, denominator: float | None) -> RatioResult:
    if numerator is None or denominator is None:
        return RatioResult(None, "missing_input")
    if (isinstance(numerator, bool) or isinstance(denominator, bool)
            or not isinstance(numerator, Real) or not isinstance(denominator, Real)):
        raise TypeError("ratio inputs must be real numbers")
    try:
        numerator_value, denominator_value = float(numerator), float(denominator)
    except (OverflowError, TypeError, ValueError) as exc:
        raise ValueError("ratio inputs must be representable as finite floats") from exc
    if not math.isfinite(numerator_value) or not math.isfinite(denominator_value):
        raise ValueError("ratio inputs must be finite")
    if denominator_value == 0:
        return RatioResult(None, "zero_denominator")
    result = numerator_value / denominator_value
    if not math.isfinite(result):
        raise ValueError("ratio result must be finite")
    return RatioResult(result, "calculated")
