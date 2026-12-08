"""Validated risk configuration, state snapshot, and decision types."""
from __future__ import annotations

from dataclasses import dataclass
import math


def _finite_positive(name: str, value: float) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)) or value <= 0:
        raise ValueError(f"{name} must be finite and positive")


def _finite_number(name: str, value: float) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        raise ValueError(f"{name} must be a finite number")


@dataclass(frozen=True, slots=True)
class RiskLimits:
    risk_per_trade_pct: float = 0.5
    daily_loss_cap_pct: float = 2.0
    max_total_drawdown_pct: float = 12.0
    max_leverage: float = 3.0
    max_daily_trades: int = 6
    max_open_positions: int = 10

    def __post_init__(self) -> None:
        for name in ("risk_per_trade_pct", "daily_loss_cap_pct", "max_total_drawdown_pct", "max_leverage"):
            _finite_positive(name, getattr(self, name))
        if self.risk_per_trade_pct > 5 or self.daily_loss_cap_pct > 20 or self.max_total_drawdown_pct > 50:
            raise ValueError("risk percentage exceeds configured safety ceiling")
        for name in ("max_daily_trades", "max_open_positions"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f"{name} must be a positive integer")


@dataclass(frozen=True, slots=True)
class RiskState:
    """Caller-supplied state snapshot; production persistence must be durable and atomic."""
    day_start_equity: float | None
    peak_equity: float | None
    realized_pnl_today: float = 0.0
    unrealized_pnl: float = 0.0
    daily_trades: int = 0
    open_positions: int = 0
    kill_switch_reason: str | None = None
    as_of_ts: int | None = None

    def __post_init__(self) -> None:
        for name in ("day_start_equity", "peak_equity"):
            value = getattr(self, name)
            if value is not None:
                _finite_number(name, value)
                if value <= 0:
                    raise ValueError(f"{name} must be positive when supplied")
        for name in ("realized_pnl_today", "unrealized_pnl"):
            _finite_number(name, getattr(self, name))
        for name in ("daily_trades", "open_positions"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{name} must be a non-negative integer")
        if self.kill_switch_reason is not None and (
            not isinstance(self.kill_switch_reason, str) or not self.kill_switch_reason.strip()
        ):
            raise ValueError("kill_switch_reason must be a non-empty string when supplied")
        if self.as_of_ts is not None and (
            isinstance(self.as_of_ts, bool) or not isinstance(self.as_of_ts, int)
            or self.as_of_ts < 0
        ):
            raise ValueError("as_of_ts must be a non-negative integer or None")


@dataclass(frozen=True, slots=True)
class RiskDecision:
    approved: bool
    units: float
    risk_amount: float
    reason: str
