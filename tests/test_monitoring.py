from __future__ import annotations

from datetime import datetime, timezone

import pytest

from nexora.operations.monitoring import (
    MonitoringSnapshotError,
    collect_postgres_snapshot,
)


class FakeCursor:
    def __init__(self, row):
        self.row = row

    def fetchone(self):
        return self.row


class FakeConnection:
    def __init__(self, row):
        self.row = row
        self.query = None

    def execute(self, query):
        self.query = query
        return FakeCursor(self.row)


def test_postgres_monitoring_snapshot_contains_only_bounded_aggregate_fields():
    connection = FakeConnection((160016, False, 8, 1, 120, 3, 0))
    captured_at = datetime(2026, 12, 27, 4, 0, tzinfo=timezone.utc)

    snapshot = collect_postgres_snapshot(connection, captured_at=captured_at)
    data = snapshot.as_dict()

    assert data == {
        "schema_version": 1,
        "captured_at_utc": "2026-12-27T04:00:00+00:00",
        "postgres_major": 16,
        "in_recovery": False,
        "connections": 8,
        "idle_in_transaction": 1,
        "transactions_committed": 120,
        "transactions_rolled_back": 3,
        "deadlocks": 0,
    }
    assert "pg_stat_activity" in connection.query
    assert "query" not in connection.query.lower()
    assert "tenant_id" not in data
    assert "user_id" not in data
    assert "dsn" not in data


@pytest.mark.parametrize(
    "row",
    [
        (150000, False, 1, 0, 0, 0, 0),
        (160016, 0, 1, 0, 0, 0, 0),
        (160016, False, -1, 0, 0, 0, 0),
        (160016, False, 1, 2, 0, 0, 0),
        (160016, False, 1, 0, None, 0, 0),
        None,
    ],
)
def test_postgres_monitoring_snapshot_rejects_invalid_or_unsupported_state(row):
    with pytest.raises(MonitoringSnapshotError):
        collect_postgres_snapshot(FakeConnection(row))


def test_postgres_monitoring_snapshot_rejects_naive_timestamp():
    with pytest.raises(ValueError, match="timezone-aware"):
        collect_postgres_snapshot(
            FakeConnection((160016, False, 1, 0, 0, 0, 0)),
            captured_at=datetime(2026, 12, 27),
        )


def test_postgres_monitoring_snapshot_hides_query_failures():
    class BrokenConnection:
        def execute(self, _query):
            raise OSError("connection details must not be exposed")

    with pytest.raises(MonitoringSnapshotError, match="query failed") as error:
        collect_postgres_snapshot(BrokenConnection())
    assert "connection details" not in str(error.value)
