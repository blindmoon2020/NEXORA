"""Transactional SQLite paper ledger; deliberately has no broker connectivity."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from .orders import Fill, Order, OrderStatus, apply_fill


class SQLitePaperLedger:
    def __init__(self, path: str | Path):
        self.path = str(path)
        with self._connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS paper_orders (
                order_id TEXT PRIMARY KEY, payload TEXT NOT NULL)""")
            db.execute("""CREATE TABLE IF NOT EXISTS paper_fills (
                fill_id TEXT PRIMARY KEY, order_id TEXT NOT NULL, payload TEXT NOT NULL,
                FOREIGN KEY(order_id) REFERENCES paper_orders(order_id))""")

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=10, isolation_level="IMMEDIATE")
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA foreign_keys=ON")
        return db

    @staticmethod
    def _encode_order(order: Order) -> str:
        return json.dumps({**order.__dict__} if hasattr(order, "__dict__") else {
            "order_id": order.order_id, "symbol": order.symbol, "side": order.side,
            "quantity": order.quantity, "created_ts": order.created_ts,
            "status": order.status.value, "filled_quantity": order.filled_quantity,
            "last_event_ts": order.last_event_ts, "fill_ids": order.fill_ids}, allow_nan=False)

    def create_order(self, order: Order) -> None:
        import math
        if not order.order_id.strip() or not order.symbol.strip() or order.side not in ("buy", "sell"):
            raise ValueError("paper order identity and side are invalid")
        if not math.isfinite(order.quantity) or order.quantity <= 0 or order.created_ts < 0:
            raise ValueError("paper order quantity and timestamp are invalid")
        if order.status is not OrderStatus.PENDING or order.filled_quantity != 0 or order.fill_ids:
            raise ValueError("new paper orders must start pending and unfilled")
        with self._connect() as db:
            db.execute("INSERT INTO paper_orders VALUES(?,?)", (order.order_id, self._encode_order(order)))

    def get_order(self, order_id: str) -> Order | None:
        with self._connect() as db:
            row = db.execute("SELECT payload FROM paper_orders WHERE order_id=?", (order_id,)).fetchone()
        if row is None:
            return None
        data = json.loads(row[0])
        data["status"] = OrderStatus(data["status"])
        data["fill_ids"] = tuple(data["fill_ids"])
        return Order(**data)

    def apply_fill(self, fill: Fill) -> Order:
        with self._connect() as db:
            row = db.execute("SELECT payload FROM paper_orders WHERE order_id=?", (fill.order_id,)).fetchone()
            if row is None:
                raise ValueError("unknown paper order")
            data = json.loads(row[0])
            data["status"] = OrderStatus(data["status"])
            data["fill_ids"] = tuple(data["fill_ids"])
            current = Order(**data)
            payload = json.dumps({"order_id": fill.order_id, "symbol": fill.symbol,
                "side": fill.side, "quantity": fill.quantity, "price": fill.price,
                "timestamp": fill.timestamp}, allow_nan=False, sort_keys=True)
            existing = db.execute("SELECT payload FROM paper_fills WHERE fill_id=?", (fill.fill_id,)).fetchone()
            if existing is not None:
                if existing[0] != payload:
                    raise ValueError("conflicting duplicate fill identifier")
                return current
            updated = apply_fill(current, fill)
            if updated != current:
                db.execute("UPDATE paper_orders SET payload=? WHERE order_id=?",
                           (self._encode_order(updated), fill.order_id))
                db.execute("INSERT INTO paper_fills VALUES(?,?,?)", (fill.fill_id, fill.order_id, payload))
            return updated

    def fill_count(self, order_id: str) -> int:
        with self._connect() as db:
            return db.execute("SELECT COUNT(*) FROM paper_fills WHERE order_id=?", (order_id,)).fetchone()[0]
