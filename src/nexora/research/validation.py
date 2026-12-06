"""Pre-registered research and embargoed walk-forward validation.

This module supplies methodology primitives only. It does not imply an edge,
and its simplified cost model must be calibrated for each instrument/venue.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import math
from typing import Sequence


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
        if not all(x.strip() for x in (self.registration_id, self.hypothesis, self.timeframe,
                                       self.primary_metric, self.acceptance_rule, self.version)):
            raise ValueError("registration identity, hypothesis and evaluation rules are required")
        if not self.universe or len(set(self.universe)) != len(self.universe) or any(not x.strip() for x in self.universe):
            raise ValueError("universe must contain unique non-empty instruments")
        if self.sample_start < 0 or self.sample_end <= self.sample_start or self.created_at < 0:
            raise ValueError("invalid registration timestamps")
        names = [name for name, _ in self.parameter_grid]
        if len(names) != len(set(names)) or any(not name.strip() for name in names):
            raise ValueError("parameter names must be unique and non-empty")
        for _, values in self.parameter_grid:
            if not values or any(not math.isfinite(float(v)) for v in values):
                raise ValueError("parameter grid values must be finite and non-empty")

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
        train_end += test_size
    if not splits:
        raise ValueError("not enough observations for one embargoed out-of-sample split")
    return tuple(splits)


@dataclass(frozen=True, slots=True)
class ExecutionCostAssumptions:
    spread_bps: float
    slippage_bps: float
    commission_bps: float
    financing_bps_per_period: float = 0.0

    def __post_init__(self) -> None:
        for name, value in (("spread_bps", self.spread_bps), ("slippage_bps", self.slippage_bps),
                            ("commission_bps", self.commission_bps),
                            ("financing_bps_per_period", self.financing_bps_per_period)):
            if isinstance(value, bool) or not math.isfinite(float(value)) or value < 0:
                raise ValueError(f"{name} must be finite and non-negative")

    def net_return(self, *, gross_return: float, turnover: float = 1.0,
                   holding_periods: float = 1.0) -> float:
        if not math.isfinite(gross_return) or not math.isfinite(turnover) or not math.isfinite(holding_periods):
            raise ValueError("return and cost multipliers must be finite")
        if turnover < 0 or holding_periods < 0:
            raise ValueError("turnover and holding periods must be non-negative")
        round_trip_bps = self.spread_bps + self.slippage_bps + self.commission_bps
        cost = (round_trip_bps * turnover + self.financing_bps_per_period * holding_periods) / 10_000
        return gross_return - cost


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
    if not returns:
        raise ValueError("at least one out-of-sample return is required")
    if any(isinstance(x, bool) or not math.isfinite(float(x)) or x <= -1 for x in returns):
        raise ValueError("returns must be finite and greater than -100%")
    equity = peak = 1.0
    max_drawdown = 0.0
    gains = losses = 0.0
    for value in returns:
        equity *= 1.0 + value
        peak = max(peak, equity)
        max_drawdown = max(max_drawdown, (peak - equity) / peak)
        if value > 0: gains += value
        elif value < 0: losses += abs(value)
    mean = sum(returns) / len(returns)
    variance = sum((x - mean) ** 2 for x in returns) / len(returns)
    return ReturnMetrics(len(returns), equity - 1.0, mean, math.sqrt(variance),
                         max_drawdown, sum(x > 0 for x in returns) / len(returns),
                         gains / losses if losses else (math.inf if gains else None))
