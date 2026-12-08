"""Pre-registered research and embargoed walk-forward validation.

This module supplies methodology primitives only. It does not imply an edge,
and its simplified cost model must be calibrated for each instrument/venue.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import math
from numbers import Real
from typing import Sequence


def _finite_real(name: str, value: object) -> bool:
    if isinstance(value, bool) or not isinstance(value, Real):
        return False
    try:
        return math.isfinite(float(value))
    except (OverflowError, TypeError, ValueError):
        return False


def _required_text(name: str, value: object) -> None:
    if not isinstance(value, str) or not value.strip() or value != value.strip():
        raise ValueError(f"{name} must be a non-empty normalized string")


def _timestamp(name: str, value: object) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{name} must be a non-negative integer")


@dataclass(frozen=True, slots=True)
class ResearchRegistration:
    registration_id: str
    hypothesis: str
    universe: tuple[str, ...]
    timeframe: str
    sample_start: int
    sample_end: int
    parameter_grid: tuple[tuple[str, tuple[float, ...]], ...]
    primary_metric: str
    acceptance_rule: str
    created_at: int
    version: str = "1"

    def __post_init__(self) -> None:
        for name in ("registration_id", "hypothesis", "timeframe", "primary_metric",
                     "acceptance_rule", "version"):
            _required_text(name, getattr(self, name))
        _timestamp("sample_start", self.sample_start)
        _timestamp("sample_end", self.sample_end)
        _timestamp("created_at", self.created_at)
        if self.sample_end <= self.sample_start:
            raise ValueError("sample_end must be after sample_start")
        if self.created_at > self.sample_start:
            raise ValueError("research must be registered before the sample begins")
        if not isinstance(self.universe, (tuple, list)) or not self.universe:
            raise ValueError("universe must contain unique non-empty instruments")
        for instrument in self.universe:
            _required_text("universe instrument", instrument)
        if len(set(self.universe)) != len(self.universe):
            raise ValueError("universe must contain unique non-empty instruments")
        if not isinstance(self.parameter_grid, (tuple, list)):
            raise ValueError("parameter_grid must be a sequence of named numeric values")
        names: list[str] = []
        for entry in self.parameter_grid:
            if not isinstance(entry, (tuple, list)) or len(entry) != 2:
                raise ValueError("each parameter_grid entry must be a (name, values) pair")
            name, values = entry
            _required_text("parameter name", name)
            names.append(name)
            if not isinstance(values, (tuple, list)) or not values:
                raise ValueError("parameter grid values must be a non-empty sequence")
            if any(not _finite_real("parameter value", value) for value in values):
                raise ValueError("parameter grid values must be finite real numbers")
        if len(names) != len(set(names)):
            raise ValueError("parameter names must be unique")

    def canonical_payload(self) -> str:
        payload = {
            "registration_id": self.registration_id, "hypothesis": self.hypothesis,
            "universe": list(self.universe), "timeframe": self.timeframe,
            "sample_start": self.sample_start, "sample_end": self.sample_end,
            "parameter_grid": [[name, list(values)] for name, values in self.parameter_grid],
            "primary_metric": self.primary_metric, "acceptance_rule": self.acceptance_rule,
            "created_at": self.created_at, "version": self.version,
        }
        return json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)

    @property
    def registration_hash(self) -> str:
        return hashlib.sha256(self.canonical_payload().encode("utf-8")).hexdigest()

    def verify_hash(self, expected_hash: str) -> bool:
        return isinstance(expected_hash, str) and self.registration_hash == expected_hash


@dataclass(frozen=True, slots=True)
class WalkForwardSplit:
    train_start: int
    train_end: int
    test_start: int
    test_end: int
    embargo_observations: int


def build_walk_forward_splits(*, observation_count: int, initial_train_size: int,
                              test_size: int, embargo_size: int = 0) -> tuple[WalkForwardSplit, ...]:
    values = (observation_count, initial_train_size, test_size, embargo_size)
    if any(isinstance(v, bool) or not isinstance(v, int) for v in values):
        raise ValueError("split sizes must be integers")
    if observation_count <= 0 or initial_train_size <= 0 or test_size <= 0 or embargo_size < 0:
        raise ValueError("invalid walk-forward sizes")
    splits: list[WalkForwardSplit] = []
    train_end = initial_train_size
    while train_end + embargo_size < observation_count:
        test_start = train_end + embargo_size
        test_end = min(test_start + test_size, observation_count)
        if test_end <= test_start:
            break
        splits.append(WalkForwardSplit(0, train_end, test_start, test_end, embargo_size))
        train_end = test_end
    if not splits:
        raise ValueError("not enough observations for one embargoed out-of-sample split")
    return tuple(splits)


@dataclass(frozen=True, slots=True)
class ExecutionCostAssumptions:
    spread_bps: float
    slippage_bps: float
    commission_bps: float
    financing_bps_per_period: float = 0.0
    borrow_bps_per_period: float = 0.0
    market_impact_bps_per_turnover: float = 0.0
    currency_conversion_bps: float = 0.0

    def __post_init__(self) -> None:
        for name, value in (("spread_bps", self.spread_bps), ("slippage_bps", self.slippage_bps),
                            ("commission_bps", self.commission_bps),
                            ("financing_bps_per_period", self.financing_bps_per_period),
                            ("borrow_bps_per_period", self.borrow_bps_per_period),
                            ("market_impact_bps_per_turnover", self.market_impact_bps_per_turnover),
                            ("currency_conversion_bps", self.currency_conversion_bps)):
            if not _finite_real(name, value) or value < 0:
                raise ValueError(f"{name} must be a finite non-negative real number")

    def net_return(self, *, gross_return: float, turnover: float = 1.0,
                   holding_periods: float = 1.0) -> float:
        for name, value in (("gross_return", gross_return), ("turnover", turnover),
                            ("holding_periods", holding_periods)):
            if not _finite_real(name, value):
                raise ValueError(f"{name} must be a finite real number")
        if turnover < 0 or holding_periods < 0:
            raise ValueError("turnover and holding periods must be non-negative")
        try:
            round_trip_bps = math.fsum((self.spread_bps, self.slippage_bps,
                                        self.commission_bps, self.currency_conversion_bps))
            linear_cost = round_trip_bps * turnover
            market_impact_cost = self.market_impact_bps_per_turnover * turnover * turnover
            carry_cost = math.fsum((self.financing_bps_per_period,
                                    self.borrow_bps_per_period)) * holding_periods
            cost = math.fsum((linear_cost, market_impact_cost, carry_cost)) / 10_000
            result = float(gross_return) - cost
        except (OverflowError, ValueError) as exc:
            raise ValueError("execution-cost calculation overflowed") from exc
        if not all(math.isfinite(value) for value in
                   (round_trip_bps, linear_cost, market_impact_cost, carry_cost, cost, result)):
            raise ValueError("execution-cost calculation must remain finite")
        return result


@dataclass(frozen=True, slots=True)
class ReturnMetrics:
    observations: int
    total_return: float
    mean_period_return: float
    volatility_population: float
    max_drawdown: float
    win_rate: float
    profit_factor: float | None


def summarize_returns(returns: Sequence[float]) -> ReturnMetrics:
    if isinstance(returns, (str, bytes)) or not isinstance(returns, Sequence) or not returns:
        raise ValueError("at least one out-of-sample numeric return is required")
    if any(not _finite_real("return", value) or value <= -1 for value in returns):
        raise ValueError("returns must be finite real numbers greater than -100%")
    numeric_returns = tuple(float(value) for value in returns)
    count = len(numeric_returns)
    try:
        mean = math.fsum(value / count for value in numeric_returns)
        variance = math.fsum(((value - mean) ** 2) / count for value in numeric_returns)
        gains = math.fsum(value for value in numeric_returns if value > 0)
        losses = math.fsum(-value for value in numeric_returns if value < 0)
    except (OverflowError, ValueError) as exc:
        raise ValueError("return metrics exceed finite numeric range") from exc

    equity = peak = 1.0
    max_drawdown = 0.0
    for value in numeric_returns:
        equity *= 1.0 + value
        if not math.isfinite(equity):
            raise ValueError("compounded return exceeds finite numeric range")
        peak = max(peak, equity)
        drawdown = (peak - equity) / peak
        if not math.isfinite(drawdown):
            raise ValueError("drawdown calculation is not finite")
        max_drawdown = max(max_drawdown, drawdown)

    volatility = math.sqrt(variance)
    if not math.isfinite(volatility):
        raise ValueError("return volatility exceeds finite numeric range")
    profit_factor = gains / losses if losses else (math.inf if gains else None)
    if profit_factor is not None and not math.isfinite(profit_factor) and losses:
        raise ValueError("profit factor exceeds finite numeric range")
    total_return = equity - 1.0
    win_rate = sum(value > 0 for value in numeric_returns) / count
    if not all(math.isfinite(value) for value in (mean, variance, total_return, max_drawdown, win_rate)):
        raise ValueError("return metrics must remain finite")
    return ReturnMetrics(count, total_return, mean, volatility, max_drawdown, win_rate, profit_factor)
