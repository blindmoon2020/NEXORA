#!/usr/bin/env python3
"""Run a local, read-only PostgreSQL 16 monitoring smoke check.

Set NEXORA_MONITORING_DSN to a disposable local Staging DSN. The DSN is never
printed or included in the JSON evidence. This does not configure alerting.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "src"))


def main() -> int:
    dsn = os.environ.get("NEXORA_MONITORING_DSN", "")
    if not dsn.strip():
        print("NEXORA_MONITORING_DSN is required", file=sys.stderr)
        return 2
    try:
        import psycopg
        from nexora.operations.monitoring import collect_postgres_snapshot

        with psycopg.connect(dsn, connect_timeout=5) as connection:
            snapshot = collect_postgres_snapshot(connection)
        print(json.dumps(snapshot.as_dict(), sort_keys=True, indent=2))
        return 0
    except Exception:
        print("local PostgreSQL monitoring smoke failed; details suppressed", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
