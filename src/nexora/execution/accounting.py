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
    applied_fills: tuple[AccountingFill, ...] = ()
    last_timestamp: int = 0

    def __post_init__(self) -> None:
        amounts = (self.cash_base, self.realized_pnl_base, self.fees_paid_base)
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in amounts):
            raise ValueError("accounting state amounts must be numeric and not boolean")
        if not all(math.isfinite(float(v)) for v in amounts):
            raise ValueError("accounting state amounts must be finite")
        if self.fees_paid_base < 0 or self.last_timestamp < 0:
            raise ValueError("fees and timestamp must be non-negative")
        if len({p.symbol for p in self.positions}) != len(self.positions):
            raise ValueError("accounting state contains duplicate position symbols")
        for p in self.positions:
            if (
                not isinstance(p.symbol, str) or not p.symbol.strip()
                or isinstance(p.quantity, bool) or not isinstance(p.quantity, (int, float))
                or isinstance(p.average_cost_base, bool) or not isinstance(p.average_cost_base, (int, float))
                or not math.isfinite(p.quantity) or not math.isfinite(p.average_cost_base)
            ):
                raise ValueError("position values must be finite numeric values and symbol non-empty")
            if p.quantity == 0 or p.average_cost_base <= 0:
                raise ValueError("stored positions must have non-zero quantity and positive cost")


def _finite_positive(name: str, value: float) -> None:
    if (
        isinstance(value, bool) or not isinstance(value, (int, float))
        or not math.isfinite(float(value)) or value <= 0
    ):
        raise ValueError(f"{name} must be a finite positive number (boolean values are invalid)")


def validate_accounting_fill(fill: AccountingFill) -> None:
    if not all(isinstance(v, str) and v.strip() for v in
               (fill.fill_id, fill.symbol, fill.currency)):
        raise ValueError("fill_id, symbol and currency are required")
    if fill.side not in ("buy", "sell"):
        raise ValueError("side must be buy or sell")
    _finite_positive("quantity", fill.quantity)
    _finite_positive("price", fill.price)
    _finite_positive("contract_multiplier", fill.contract_multiplier)
    _finite_positive("fx_to_base", fill.fx_to_base)
    if (
        isinstance(fill.fee, bool) or not isinstance(fill.fee, (int, float))
        or not math.isfinite(float(fill.fee)) or fill.fee < 0
    ):
        raise ValueError("fee must be a finite non-negative number (boolean values are invalid)")
    if isinstance(fill.timestamp, bool) or not isinstance(fill.timestamp, int) or fill.timestamp < 0:
        raise ValueError("timestamp must be a non-negative integer")


def apply_accounting_fill(state: AccountingState, fill: AccountingFill) -> AccountingState:
    """Apply one fill exactly once; conflicting reuse of a fill ID is rejected."""
    validate_accounting_fill(fill)
    for previous in state.applied_fills:
        if previous.fill_id == fill.fill_id:
            if previous != fill:
                raise ValueError("conflicting duplicate accounting fill identifier")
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
    if not all(math.isfinite(v) for v in (cash, realized_total, fees_total, new_qty, average_cost)):
        raise ValueError("accounting result overflowed")
    return AccountingState(
        cash_base=cash,
        realized_pnl_base=realized_total,
        fees_paid_base=fees_total,
        positions=tuple(sorted(positions.values(), key=lambda p: p.symbol)),
        applied_fills=state.applied_fills + (fill,),
        last_timestamp=fill.timestamp,
    )


def apply_accounting_fills(state: AccountingState, fills: Iterable[AccountingFill]) -> AccountingState:
    """Apply fills in supplied order; out-of-order data is rejected, never sorted silently."""
    current = state
    for fill in fills:
        current = apply_accounting_fill(current, fill)
    return current
