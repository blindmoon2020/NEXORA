"""Durable SQLite risk-state snapshots with append-only audit events."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from .models import RiskState


class SQLiteRiskStateStore:
    def __init__(self, path: str | Path):
        self.path = str(path)
        with self._connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS risk_state (
                account_id TEXT PRIMARY KEY, payload TEXT NOT NULL, version INTEGER NOT NULL)""")
            db.execute("""CREATE TABLE IF NOT EXISTS risk_audit (
                id INTEGER PRIMARY KEY AUTOINCREMENT, account_id TEXT NOT NULL,
                version INTEGER NOT NULL, event TEXT NOT NULL, payload TEXT NOT NULL)""")
            db.execute("""CREATE TRIGGER IF NOT EXISTS risk_audit_no_update
                BEFORE UPDATE ON risk_audit
                BEGIN SELECT RAISE(ABORT, 'risk audit is append-only'); END""")
            db.execute("""CREATE TRIGGER IF NOT EXISTS risk_audit_no_delete
                BEFORE DELETE ON risk_audit
                BEGIN SELECT RAISE(ABORT, 'risk audit is append-only'); END""")

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=10, isolation_level="IMMEDIATE")
        db.execute("PRAGMA journal_mode=WAL")
        return db

    @staticmethod
    def _payload(state: RiskState) -> str:
        return json.dumps({
            "day_start_equity": state.day_start_equity, "peak_equity": state.peak_equity,
            "realized_pnl_today": state.realized_pnl_today, "unrealized_pnl": state.unrealized_pnl,
            "daily_trades": state.daily_trades, "open_positions": state.open_positions,
            "kill_switch_reason": state.kill_switch_reason,
            "as_of_ts": state.as_of_ts,
        }, allow_nan=False, sort_keys=True)

    def save(self, account_id: str, state: RiskState, *, expected_version: int, event: str) -> int:
        if not isinstance(account_id, str) or not account_id.strip():
            raise ValueError("account_id is required")
        if not isinstance(event, str) or not event.strip() or event != event.strip():
            raise ValueError("event must be a non-empty normalized string")
        if account_id != account_id.strip():
            raise ValueError("account_id must be normalized")
        if isinstance(expected_version, bool) or not isinstance(expected_version, int) or expected_version < 0:
            raise ValueError("expected_version must be a non-negative integer")
        if not isinstance(state, RiskState):
            raise TypeError("state must be a validated RiskState")
        if state.as_of_ts is None:
            raise ValueError("persisted risk state must include as_of_ts")
        payload = self._payload(state)
        with self._connect() as db:
            row = db.execute("SELECT payload,version FROM risk_state WHERE account_id=?", (account_id,)).fetchone()
            current = row[1] if row else 0
            if row is not None:
                previous = RiskState(**json.loads(row[0]))
                if previous.as_of_ts is not None and state.as_of_ts < previous.as_of_ts:
                    raise ValueError("risk-state timestamp must be monotonic")
            if current != expected_version:
                raise RuntimeError(f"risk-state version conflict: expected {expected_version}, found {current}")
            version = current + 1
            db.execute("""INSERT INTO risk_state(account_id,payload,version) VALUES(?,?,?)
                ON CONFLICT(account_id) DO UPDATE SET payload=excluded.payload,version=excluded.version""",
                (account_id, payload, version))
            db.execute("INSERT INTO risk_audit(account_id,version,event,payload) VALUES(?,?,?,?)",
                       (account_id, version, event, payload))
            return version

    def load(self, account_id: str) -> tuple[RiskState, int] | None:
        with self._connect() as db:
            row = db.execute("SELECT payload,version FROM risk_state WHERE account_id=?", (account_id,)).fetchone()
        if row is None:
            return None
        data = json.loads(row[0])
        return RiskState(**data), row[1]

    def audit_count(self, account_id: str) -> int:
        with self._connect() as db:
            return db.execute("SELECT COUNT(*) FROM risk_audit WHERE account_id=?", (account_id,)).fetchone()[0]
