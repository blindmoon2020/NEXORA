"""Verified SQLite backup and restore helpers for NEXORA local state stores."""
from __future__ import annotations

import sqlite3
from pathlib import Path


def backup_sqlite(source: str | Path, destination: str | Path) -> None:
    src, dst = Path(source), Path(destination)
    if not src.is_file():
        raise FileNotFoundError(src)
    if src.resolve() == dst.resolve():
        raise ValueError("backup destination must differ from source")
    dst.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(src) as source_db, sqlite3.connect(dst) as target_db:
        source_db.backup(target_db)
        result = target_db.execute("PRAGMA integrity_check").fetchone()[0]
        if result != "ok":
            raise RuntimeError(f"backup integrity check failed: {result}")


def verify_sqlite(path: str | Path) -> None:
    target = Path(path)
    if not target.is_file():
        raise FileNotFoundError(target)
    with sqlite3.connect(target) as db:
        result = db.execute("PRAGMA integrity_check").fetchone()[0]
    if result != "ok":
        raise RuntimeError(f"SQLite integrity check failed: {result}")
