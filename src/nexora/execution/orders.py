"""Immutable paper-order state machine with fill idempotency."""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import math


class OrderStatus(str, Enum):
    PENDING = "pending"
    ACCEPTED = "accepted"
    PARTIALLY_FILLED = "partially_filled"
    FILLED = "filled"
    CANCELLED = "cancelled"
    REJECTED = "rejected"


@dataclass(frozen=True, slots=True)
class Fill:
    fill_id: str
    order_id: str
    symbol: str
    side: str
    quantity: float
    price: float
    timestamp: int


@dataclass(frozen=True, slots=True)
class Order:
    order_id: str
    symbol: str
    side: str
    quantity: float
    created_ts: int
    status: OrderStatus = OrderStatus.PENDING
    filled_quantity: float = 0.0
    last_event_ts: int = 0
    fill_ids: tuple[str, ...] = ()


def apply_fill(order: Order, fill: Fill) -> Order:
    if order.status in (OrderStatus.FILLED, OrderStatus.CANCELLED, OrderStatus.REJECTED):
        raise ValueError("terminal order cannot accept fills")
    if not all((order.order_id, order.symbol, fill.fill_id, fill.order_id, fill.symbol)):
        raise ValueError("order and fill identifiers must be non-empty")
    if fill.fill_id in order.fill_ids:
        return order
    if fill.order_id != order.order_id or fill.symbol != order.symbol or fill.side != order.side:
        raise ValueError("fill does not match order identity")
    if fill.side not in ("buy", "sell"):
        raise ValueError("side must be buy or sell")
    if not all(math.isfinite(float(v)) for v in (order.quantity, order.filled_quantity,
                                                   fill.quantity, fill.price)):
        raise ValueError("quantities and price must be finite")
    if order.quantity <= 0 or fill.quantity <= 0 or fill.price <= 0 or order.filled_quantity < 0:
        raise ValueError("quantities and price must be positive")
    if fill.timestamp <= order.created_ts or fill.timestamp < order.last_event_ts:
        raise ValueError("fill timestamp must be after order creation and monotonic")
    total = order.filled_quantity + fill.quantity
    if total > order.quantity + 1e-12:
        raise ValueError("fill would overfill order")
    status = OrderStatus.FILLED if math.isclose(total, order.quantity, rel_tol=1e-12, abs_tol=1e-12) else OrderStatus.PARTIALLY_FILLED
    return Order(order.order_id, order.symbol, order.side, order.quantity, order.created_ts,
                 status, total, fill.timestamp, order.fill_ids + (fill.fill_id,))
