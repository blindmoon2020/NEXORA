"""Fail-closed pre-trade Risk Gate; deliberately has no execution side effects."""
from __future__ import annotations

import math

from .models import RiskDecision, RiskLimits, RiskState


class RiskGate:
    def __init__(self, limits: RiskLimits):
        if not isinstance(limits, RiskLimits):
            raise TypeError("limits must be a validated RiskLimits instance")
        self.limits = limits

    @staticmethod
    def _reject(reason: str) -> RiskDecision:
        return RiskDecision(False, 0.0, 0.0, reason)

    def evaluate(self, *, symbol: str, side: str, entry: float, stop: float, equity: float,
                 state: RiskState, volatility_scalar: float = 1.0,
                 now_ts: int | None = None,
                 max_state_age_seconds: int = 30,
                 unit_value_multiplier: float = 1.0,
                 quote_to_account_fx: float = 1.0) -> RiskDecision:
        if not isinstance(symbol, str) or not symbol.strip():
            return self._reject("invalid symbol")
        if side not in ("long", "short"):
            return self._reject("side must be long or short")
        if not isinstance(state, RiskState):
            return self._reject("risk state must be a validated RiskState snapshot")
        numeric = (entry, stop, equity, volatility_scalar, unit_value_multiplier, quote_to_account_fx)
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in numeric):
            return self._reject("numeric inputs must be numbers, not booleans or coercible strings")
        if not all(math.isfinite(float(v)) for v in numeric):
            return self._reject("non-finite numeric input")
        if entry <= 0 or stop <= 0 or equity <= 0:
            return self._reject("entry, stop and equity must be positive")
        if not 0 < volatility_scalar <= 1:
            return self._reject("volatility_scalar must be in (0, 1]; risk may only be reduced")
        if unit_value_multiplier <= 0 or quote_to_account_fx <= 0:
            return self._reject("unit_value_multiplier and quote_to_account_fx must be positive")
        if state.day_start_equity is None or state.peak_equity is None:
            return self._reject("missing risk baseline; fail closed")
        if now_ts is not None:
            if isinstance(now_ts, bool) or not isinstance(now_ts, int) or now_ts < 0:
                return self._reject("now_ts must be a non-negative integer")
            if (isinstance(max_state_age_seconds, bool)
                    or not isinstance(max_state_age_seconds, int)
                    or max_state_age_seconds < 1):
                return self._reject("max_state_age_seconds must be a positive integer")
            if state.as_of_ts is None:
                return self._reject("risk state timestamp missing; fail closed")
            if state.as_of_ts > now_ts:
                return self._reject("risk state timestamp is future-dated")
            if now_ts - state.as_of_ts > max_state_age_seconds:
                return self._reject("risk state is stale; fail closed")
        if state.kill_switch_reason:
            return self._reject(f"kill switch active: {state.kill_switch_reason}")
        if (side == "long" and stop >= entry) or (side == "short" and stop <= entry):
            return self._reject("stop is on the wrong side of entry")
        daily_pnl = state.realized_pnl_today + state.unrealized_pnl
        daily_loss_pct = max(0.0, -daily_pnl / state.day_start_equity * 100.0)
        if daily_loss_pct >= self.limits.daily_loss_cap_pct:
            return self._reject(f"daily loss cap reached: {daily_loss_pct:.4f}%")
        drawdown_pct = max(0.0, (state.peak_equity - equity) / state.peak_equity * 100.0)
        if drawdown_pct >= self.limits.max_total_drawdown_pct:
            return self._reject(f"total drawdown cap reached: {drawdown_pct:.4f}%")
        if state.daily_trades >= self.limits.max_daily_trades:
            return self._reject("daily trade limit reached")
        if state.open_positions >= self.limits.max_open_positions:
            return self._reject("open position limit reached")
        distance = abs(entry - stop)
        if distance <= 0:
            return self._reject("zero stop distance")
        risk_amount = equity * self.limits.risk_per_trade_pct / 100.0 * volatility_scalar
        account_risk_per_unit = distance * unit_value_multiplier * quote_to_account_fx
        if not math.isfinite(account_risk_per_unit) or account_risk_per_unit <= 0:
            return self._reject("invalid account-currency risk per unit")
        units = risk_amount / account_risk_per_unit
        if not math.isfinite(units) or units <= 0:
            return self._reject("invalid calculated position size")
        gross_exposure = units * entry * unit_value_multiplier * quote_to_account_fx
        if not math.isfinite(gross_exposure):
            return self._reject("calculated gross exposure overflowed")
        if gross_exposure > equity * self.limits.max_leverage:
            return self._reject("maximum leverage exceeded")
        return RiskDecision(True, units, risk_amount, "approved by independent pre-trade risk checks")
