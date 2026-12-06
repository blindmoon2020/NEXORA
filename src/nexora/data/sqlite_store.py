"""SQLite candle store preserving provider observations and source provenance."""
from __future__ import annotations

import sqlite3
from pathlib import Path
from .models import Candle


class SQLiteCandleStore:
    def __init__(self, path: str | Path):
        self.path = str(path)
        with self._connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS candles (
                instrument TEXT NOT NULL, timeframe TEXT NOT NULL, timestamp INTEGER NOT NULL,
                open REAL NOT NULL, high REAL NOT NULL, low REAL NOT NULL, close REAL NOT NULL,
                volume REAL NOT NULL, source TEXT NOT NULL, fetched_at INTEGER NOT NULL,
                PRIMARY KEY(instrument, timeframe, timestamp, source))""")

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA foreign_keys=ON")
        return db

    def append(self, instrument: str, timeframe: str, candles: tuple[Candle, ...],
               *, source: str, fetched_at: int) -> int:
        if not instrument.strip() or not timeframe.strip() or not source.strip() or fetched_at < 0:
            raise ValueError("instrument, timeframe, source and valid fetched_at are required")
        rows = [(instrument, timeframe, c.timestamp, c.open, c.high, c.low, c.close,
                 c.volume, source, fetched_at) for c in candles]
        with self._connect() as db:
            before = db.total_changes
            db.executemany("""INSERT OR IGNORE INTO candles VALUES(?,?,?,?,?,?,?,?,?,?)""", rows)
            return db.total_changes - before

    def read(self, instrument: str, timeframe: str, start_ts: int, end_ts: int,
             *, source: str | None = None) -> tuple[Candle, ...]:
        sql = """SELECT timestamp,open,high,low,close,volume FROM candles
                 WHERE instrument=? AND timeframe=? AND timestamp BETWEEN ? AND ?"""
        args: list[object] = [instrument, timeframe, start_ts, end_ts]
        if source is not None:
            sql += " AND source=?"
            args.append(source)
        sql += " ORDER BY timestamp,source"
        with self._connect() as db:
            rows = db.execute(sql, args).fetchall()
        # Multiple sources at the same timestamp are intentionally visible as duplicates.
        return tuple(Candle(*row) for row in rows)
