from contextlib import contextmanager
from datetime import datetime, timezone
from uuid import uuid4
import json

import pytest

from nexora.security.egress import EgressAuditRecord
from nexora.security.postgres_egress_audit import PostgresEgressAuditSink
from nexora.storage.postgres import PostgresTenantDatabase


class Principal:
    def __init__(self, tenant_id):
        self.tenant_id = tenant_id


class Connection:
    def __init__(self):
        self.calls = []

    def execute(self, query, params=()):
        self.calls.append((query, params))


class FakeDatabase(PostgresTenantDatabase):
    def __init__(self, tenant_id, *, fail=False):
        self.tenant_id = tenant_id
        self.fail = fail
        self.connection = Connection()
        self.transaction_args = None

    @contextmanager
    def tenant_transaction(self, *, bearer_token, requested_tenant_id, now_ts):
        self.transaction_args = (bearer_token, requested_tenant_id, now_ts)
        if self.fail:
            raise OSError("database unavailable")
        yield self.connection, Principal(self.tenant_id)


def record(tenant_id):
    return EgressAuditRecord(
        request_id="request-001",
        tenant_id=tenant_id,
        actor_id="analyst-1",
        provider_id="model-1",
        classification="public",
        destination="external_ai",
        allowed=True,
        reasons=("licensed_public_data",),
        occurred_at=1_700_000_000,
    )


def test_postgres_sink_persists_audit_inside_authenticated_tenant_transaction():
    tenant_id = str(uuid4())
    database = FakeDatabase(tenant_id)
    sink = PostgresEgressAuditSink(database, bearer_token="trusted-token", clock=lambda: 1_700_000_010)

    sink.append(record(tenant_id))

    assert database.transaction_args == ("trusted-token", tenant_id, 1_700_000_010)
    query, params = database.connection.calls[0]
    assert "INSERT INTO nexora.egress_audit_events" in query
    assert params[0] == uuid4() if False else params[0] == __import__("uuid").UUID(tenant_id)
    assert params[1:7] == (
        "request-001", "analyst-1", "model-1", "public", "external_ai", True,
    )
    assert json.loads(params[7]) == ["licensed_public_data"]
    assert params[8] == datetime.fromtimestamp(1_700_000_000, tz=timezone.utc)


def test_postgres_sink_rejects_tenant_mismatch_before_insert():
    tenant_id = str(uuid4())
    database = FakeDatabase(str(uuid4()))
    sink = PostgresEgressAuditSink(database, bearer_token="trusted-token", clock=lambda: 1_700_000_010)

    with pytest.raises(PermissionError, match="does not match"):
        sink.append(record(tenant_id))
    assert database.connection.calls == []


@pytest.mark.parametrize("bad_tenant", ["not-a-uuid", "", None])
def test_postgres_sink_rejects_invalid_tenant_id(bad_tenant):
    sink = PostgresEgressAuditSink(
        FakeDatabase(str(uuid4())), bearer_token="trusted-token", clock=lambda: 1_700_000_010
    )
    with pytest.raises(ValueError, match="tenant_id"):
        sink.append(record(bad_tenant))


def test_postgres_sink_fails_closed_when_database_is_unavailable():
    tenant_id = str(uuid4())
    sink = PostgresEgressAuditSink(
        FakeDatabase(tenant_id, fail=True),
        bearer_token="trusted-token",
        clock=lambda: 1_700_000_010,
    )
    with pytest.raises(OSError):
        sink.append(record(tenant_id))


def test_postgres_sink_requires_trusted_request_context_and_valid_clock():
    tenant_id = str(uuid4())
    with pytest.raises(ValueError):
        PostgresEgressAuditSink(FakeDatabase(tenant_id), bearer_token="", clock=lambda: 1)
    sink = PostgresEgressAuditSink(
        FakeDatabase(tenant_id), bearer_token="trusted-token", clock=lambda: True
    )
    with pytest.raises(ValueError, match="Unix timestamp"):
        sink.append(record(tenant_id))
