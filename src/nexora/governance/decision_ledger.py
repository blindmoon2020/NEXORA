"""Tamper-evident append-only decision ledger (single-writer SQLite)."""
from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from pathlib import Path


class SQLiteDecisionLedger:
    def __init__(self, path: str | Path):
        self.path = str(path)
        with self._connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS decisions (
                sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                decision_id TEXT NOT NULL UNIQUE,
                recorded_at INTEGER NOT NULL,
                payload TEXT NOT NULL,
                previous_hash TEXT NOT NULL,
                event_hash TEXT NOT NULL UNIQUE)""")

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA busy_timeout=15000")
        return db

    def append(self, decision_id: str, decision: dict, *, recorded_at: int | None = None) -> str:
        if not isinstance(decision_id, str) or not decision_id.strip():
            raise ValueError("decision_id is required")
        if not isinstance(decision, dict) or not decision:
            raise ValueError("decision payload must be a non-empty object")
        payload = json.dumps(decision, sort_keys=True, separators=(",", ":"), allow_nan=False)
        ts = int(time.time()) if recorded_at is None else recorded_at
        if isinstance(ts, bool) or not isinstance(ts, int) or ts < 0:
            raise ValueError("recorded_at must be a non-negative integer")
        db = self._connect()
        try:
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute("SELECT event_hash,payload FROM decisions WHERE decision_id=?",
                                  (decision_id,)).fetchone()
            if existing:
                if existing[1] != payload:
                    raise ValueError("decision_id already exists with different payload")
                db.execute("COMMIT")
                return existing[0]
            row = db.execute("SELECT event_hash FROM decisions ORDER BY sequence DESC LIMIT 1").fetchone()
            previous = row[0] if row else "GENESIS"
            event_hash = hashlib.sha256(
                f"{previous}\n{decision_id}\n{ts}\n{payload}".encode("utf-8")
            ).hexdigest()
            db.execute("INSERT INTO decisions(decision_id,recorded_at,payload,previous_hash,event_hash) VALUES(?,?,?,?,?)",
                       (decision_id, ts, payload, previous, event_hash))
            db.execute("COMMIT")
            return event_hash
        except Exception:
            if db.in_transaction:
                db.execute("ROLLBACK")
            raise
        finally:
            db.close()

    def verify(self) -> bool:
        with self._connect() as db:
            rows = db.execute("SELECT decision_id,recorded_at,payload,previous_hash,event_hash "
                              "FROM decisions ORDER BY sequence").fetchall()
        previous = "GENESIS"
        for decision_id, ts, payload, previous_hash, event_hash in rows:
            expected = hashlib.sha256(
                f"{previous}\n{decision_id}\n{ts}\n{payload}".encode("utf-8")
            ).hexdigest()
            if previous_hash != previous or event_hash != expected:
                return False
            previous = event_hash
        return True

    def count(self) -> int:
        with self._connect() as db:
            return db.execute("SELECT COUNT(*) FROM decisions").fetchone()[0]
