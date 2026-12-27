"""Vendor-neutral, read-only PostgreSQL monitoring snapshot.

This is a local smoke collector, not a metrics backend or alerting service.
It emits bounded aggregate counters only and never exports tenant/user/query data.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

_QUERY = """
SELECT
    current_setting('server_version_num')::integer,
    pg_is_in_recovery(),
    (SELECT count(*) FROM pg_stat_activity
     WHERE datname = current_database()),
    (SELECT count(*) FROM pg_stat_activity
     WHERE datname = current_database() AND state = 'idle in transaction'),
    (SELECT xact_commit FROM pg_stat_database
     WHERE datname = current_database()),
    (SELECT xact_rollback FROM pg_stat_database
     WHERE datname = current_database()),
    (SELECT deadlocks FROM pg_stat_database
     WHERE datname = current_database())
"""


class MonitoringSnapshotError(RuntimeError):
    """Raised when a safe PostgreSQL monitoring snapshot cannot be verified."""


@dataclass(frozen=True, slots=True)
class PostgresMonitoringSnapshot:
    captured_at_utc: str
    postgres_major: int
    in_recovery: bool
    connections: int
    idle_in_transaction: int
    transactions_committed: int
    transactions_rolled_back: int
    deadlocks: int

    def as_dict(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "captured_at_utc": self.captured_at_utc,
            "postgres_major": self.postgres_major,
            "in_recovery": self.in_recovery,
            "connections": self.connections,
            "idle_in_transaction": self.idle_in_transaction,
            "transactions_committed": self.transactions_committed,
            "transactions_rolled_back": self.transactions_rolled_back,
            "deadlocks": self.deadlocks,
        }


def collect_postgres_snapshot(
    connection: Any, *, captured_at: datetime | None = None
) -> PostgresMonitoringSnapshot:
    """Collect aggregate, privacy-safe health counters from an existing connection."""
    timestamp = captured_at or datetime.now(timezone.utc)
    if not isinstance(timestamp, datetime) or timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise ValueError("captured_at must be timezone-aware")

    try:
        row = connection.execute(_QUERY).fetchone()
    except Exception as exc:
        raise MonitoringSnapshotError("PostgreSQL monitoring query failed") from exc
    if not isinstance(row, (tuple, list)) or len(row) != 7:
        raise MonitoringSnapshotError("PostgreSQL monitoring query returned an invalid shape")

    version_num, in_recovery, connections, idle, committed, rolled_back, deadlocks = row
    if isinstance(version_num, bool) or not isinstance(version_num, int):
        raise MonitoringSnapshotError("PostgreSQL version metadata is invalid")
    if version_num // 10000 != 16:
        raise MonitoringSnapshotError("monitoring smoke requires PostgreSQL 16")
    if type(in_recovery) is not bool:
        raise MonitoringSnapshotError("PostgreSQL recovery state is invalid")

    counters = (connections, idle, committed, rolled_back, deadlocks)
    if any(isinstance(value, bool) or not isinstance(value, int) or value < 0 for value in counters):
        raise MonitoringSnapshotError("PostgreSQL monitoring counters are invalid")
    if idle > connections:
        raise MonitoringSnapshotError("idle-in-transaction count exceeds total connections")

    return PostgresMonitoringSnapshot(
        captured_at_utc=timestamp.astimezone(timezone.utc).isoformat(),
        postgres_major=16,
        in_recovery=in_recovery,
        connections=connections,
        idle_in_transaction=idle,
        transactions_committed=committed,
        transactions_rolled_back=rolled_back,
        deadlocks=deadlocks,
    )
