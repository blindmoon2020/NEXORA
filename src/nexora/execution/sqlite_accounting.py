"""Standalone accounting-only SQLite utility; not the paper order execution ledger."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from .accounting import AccountingFill, AccountingState, Position, apply_accounting_fill


class SQLiteAccountingLedger:
    """Persist accounting-only events. Do not use this class to record order execution fills.

The authoritative order-linked paper execution path is SQLitePaperLedger.apply_fill_and_accounting.
"""

    def __init__(self, path: str | Path, *, initial_cash_base: float):
        self.path = str(path)
        self.initial_cash_base = float(initial_cash_base)
        state = AccountingState(cash_base=self.initial_cash_base)
        with self._connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS accounting_state (
                singleton INTEGER PRIMARY KEY CHECK(singleton=1), payload TEXT NOT NULL)""")
            db.execute("""CREATE TABLE IF NOT EXISTS accounting_fills (
                fill_id TEXT PRIMARY KEY, payload TEXT NOT NULL)""")
            db.execute("""CREATE TABLE IF NOT EXISTS accounting_audit (
                sequence INTEGER PRIMARY KEY AUTOINCREMENT, fill_id TEXT NOT NULL UNIQUE,
                event_hash TEXT NOT NULL, payload TEXT NOT NULL)""")
            db.execute("INSERT OR IGNORE INTO accounting_state VALUES(1,?)", (self._encode(state),))

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA busy_timeout=15000")
        return db

    @staticmethod
    def _encode(state: AccountingState) -> str:
        return json.dumps({
            "cash_base": state.cash_base,
            "realized_pnl_base": state.realized_pnl_base,
            "fees_paid_base": state.fees_paid_base,
            "positions": [{"symbol": p.symbol, "quantity": p.quantity,
                           "average_cost_base": p.average_cost_base} for p in state.positions],
            "applied_fills": [vars_fill(f) for f in state.applied_fills],
            "last_timestamp": state.last_timestamp,
        }, sort_keys=True, allow_nan=False)

    @staticmethod
    def _decode(payload: str) -> AccountingState:
        data = json.loads(payload)
        data["positions"] = tuple(Position(**p) for p in data["positions"])
        data["applied_fills"] = tuple(AccountingFill(**f) for f in data["applied_fills"])
        return AccountingState(**data)

    def state(self) -> AccountingState:
        with self._connect() as db:
            row = db.execute("SELECT payload FROM accounting_state WHERE singleton=1").fetchone()
        return self._decode(row[0])

    def apply_fill(self, fill: AccountingFill) -> AccountingState:
        payload = json.dumps(vars_fill(fill), sort_keys=True, allow_nan=False)
        db = self._connect()
        try:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute("SELECT payload FROM accounting_fills WHERE fill_id=?",
                                  (fill.fill_id,)).fetchone()
            if existing is not None:
                if existing[0] != payload:
                    raise ValueError("conflicting duplicate accounting fill identifier")
                row = db.execute("SELECT payload FROM accounting_state WHERE singleton=1").fetchone()
                db.execute("COMMIT")
                return self._decode(row[0])
            row = db.execute("SELECT payload FROM accounting_state WHERE singleton=1").fetchone()
            updated = apply_accounting_fill(self._decode(row[0]), fill)
            encoded = self._encode(updated)
            import hashlib
            digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
            db.execute("INSERT INTO accounting_fills VALUES(?,?)", (fill.fill_id, payload))
            db.execute("UPDATE accounting_state SET payload=? WHERE singleton=1", (encoded,))
            db.execute("INSERT INTO accounting_audit(fill_id,event_hash,payload) VALUES(?,?,?)",
                       (fill.fill_id, digest, payload))
            db.execute("COMMIT")
            return updated
        except Exception:
            if db.in_transaction:
                db.execute("ROLLBACK")
            raise
        finally:
            db.close()

    def fill_count(self) -> int:
        with self._connect() as db:
            return db.execute("SELECT COUNT(*) FROM accounting_fills").fetchone()[0]

    def audit_count(self) -> int:
        with self._connect() as db:
            return db.execute("SELECT COUNT(*) FROM accounting_audit").fetchone()[0]


def vars_fill(fill: AccountingFill) -> dict:
    return {name: getattr(fill, name) for name in (
        "fill_id", "symbol", "side", "quantity", "price", "fee", "currency",
        "contract_multiplier", "fx_to_base", "timestamp"
    )}
