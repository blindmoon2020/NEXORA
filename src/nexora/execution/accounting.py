"""Deterministic, broker-free paper cash and position accounting.

All amounts are converted into the account base currency at fill time.
Positions use weighted-average cost. Fees reduce cash and are tracked separately.
This module is a research/paper-accounting primitive, not a tax-lot or broker ledger.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Iterable


@dataclass(frozen=True, slots=True)
class AccountingFill:
    fill_id: str
    symbol: str
    side: str
    quantity: float
    price: float
    fee: float
    currency: str
    contract_multiplier: float
    fx_to_base: float
    timestamp: int


@dataclass(frozen=True, slots=True)
class Position:
    symbol: str
    quantity: float
    average_cost_base: float


@dataclass(frozen=True, slots=True)
class AccountingState:
    cash_base: float
    realized_pnl_base: float = 0.0
    fees_paid_base: float = 0.0
    positions: tuple[Position, ...] = ()
    applied_fill_ids: tuple[str, ...] = ()
    last_timestamp: int = 0


def _finite_positive(name: str, value: float) -> None:
    if not math.isfinite(float(value)) or value <= 0:
        raise ValueError(f"{name} must be finite and positive")


def _validate_fill(fill: AccountingFill) -> None:
    if not all(isinstance(v, str) and v.strip() for v in
               (fill.fill_id, fill.symbol, fill.currency)):
        raise ValueError("fill_id, symbol and currency are required")
    if fill.side not in ("buy", "sell"):
        raise ValueError("side must be buy or sell")
    _finite_positive("quantity", fill.quantity)
    _finite_positive("price", fill.price)
    _finite_positive("contract_multiplier", fill.contract_multiplier)
    _finite_positive("fx_to_base", fill.fx_to_base)
    if not math.isfinite(float(fill.fee)) or fill.fee < 0:
        raise ValueError("fee must be finite and non-negative")
    if isinstance(fill.timestamp, bool) or not isinstance(fill.timestamp, int) or fill.timestamp < 0:
        raise ValueError("timestamp must be a non-negative integer")


def apply_accounting_fill(state: AccountingState, fill: AccountingFill) -> AccountingState:
    """Apply one fill exactly once and return a new immutable accounting snapshot."""
    _validate_fill(fill)
    if fill.fill_id in state.applied_fill_ids:
        return state
    if fill.timestamp < state.last_timestamp:
        raise ValueError("fill timestamps must be monotonic")

    positions = {p.symbol: p for p in state.positions}
    old = positions.get(fill.symbol, Position(fill.symbol, 0.0, 0.0))
    signed_fill = fill.quantity if fill.side == "buy" else -fill.quantity
    unit_cost = fill.price * fill.contract_multiplier * fill.fx_to_base
    fee_base = fill.fee * fill.fx_to_base
    cash_delta = -signed_fill * unit_cost - fee_base

    old_qty = old.quantity
    new_qty = old_qty + signed_fill
    realized = 0.0
    if abs(old_qty) <= 1e-12:
        average_cost = unit_cost
    elif old_qty * signed_fill > 0:
        average_cost = (
            abs(old_qty) * old.average_cost_base + abs(signed_fill) * unit_cost
        ) / (abs(old_qty) + abs(signed_fill))
    else:
        closed_qty = min(abs(old_qty), abs(signed_fill))
        realized = closed_qty * (unit_cost - old.average_cost_base) * (1.0 if old_qty > 0 else -1.0)
        if abs(new_qty) <= 1e-12:
            new_qty, average_cost = 0.0, 0.0
        elif old_qty * new_qty < 0:
            average_cost = unit_cost
        else:
            average_cost = old.average_cost_base

    if abs(new_qty) <= 1e-12:
        positions.pop(fill.symbol, None)
    else:
        positions[fill.symbol] = Position(fill.symbol, new_qty, average_cost)

    cash = state.cash_base + cash_delta
    realized_total = state.realized_pnl_base + realized
    fees_total = state.fees_paid_base + fee_base
    if not all(math.isfinite(v) for v in (cash, realized_total, fees_total)):
        raise ValueError("accounting result overflowed")
    return AccountingState(
        cash_base=cash,
        realized_pnl_base=realized_total,
        fees_paid_base=fees_total,
        positions=tuple(sorted(positions.values(), key=lambda p: p.symbol)),
        applied_fill_ids=state.applied_fill_ids + (fill.fill_id,),
        last_timestamp=fill.timestamp,
    )


def apply_accounting_fills(state: AccountingState, fills: Iterable[AccountingFill]) -> AccountingState:
    """Apply fills in supplied order; out-of-order data is rejected, never sorted silently."""
    current = state
    for fill in fills:
        current = apply_accounting_fill(current, fill)
    return current
