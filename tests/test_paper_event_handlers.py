from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

import pytest

from nexora.execution.postgres_outbox import PermanentEventError
from nexora.handlers.paper import (
    build_handlers, handle_fill_recorded, handle_order_accepted,
)


class RecordingConnection:
    def __init__(self, row):
        self.row = row
        self.calls = []

    def execute(self, query, params):
        self.calls.append((query, params))
        return self

    def fetchone(self):
        return self.row


def test_handler_registry_is_exact_database_topic_allow_list():
    assert set(build_handlers()) == {
        "paper.fill.recorded",
        "paper.order.accepted",
        "paper.order.cancelled",
        "paper.order.rejected",
    }


def test_fill_handler_verifies_immutable_source_and_returns_receipt():
    tenant_id, fill_id, order_id = str(uuid4()), str(uuid4()), str(uuid4())
    executed_at = datetime(2026, 12, 15, 10, 0, tzinfo=timezone.utc)
    payload = {
        "schema_version": 1, "event_type": "paper.fill.recorded", "tenant_id": tenant_id,
        "fill_id": fill_id, "order_id": order_id, "execution_price": "10.25",
        "executed_quantity": "2", "fee_amount": "0.5", "fee_currency": "EUR",
        "executed_at": executed_at.isoformat(),
    }
    conn = RecordingConnection((tenant_id, fill_id, order_id, "10.2500000000",
                                "2.000000000000", "0.5000000000", "EUR", executed_at))
    result = handle_fill_recorded(conn, payload)
    assert result == {"contract": "paper-event-v1", "validated": True,
                      "topic": "paper.fill.recorded", "source_id": fill_id}
    assert conn.calls[0][1] == (tenant_id, fill_id)


@pytest.mark.parametrize("mutate", [
    lambda p: p.update(extra="not-allowed"),
    lambda p: p.update(schema_version=2),
    lambda p: p.update(schema_version=True),
    lambda p: p.update(event_type="paper.order.accepted"),
    lambda p: p.update(tenant_id="not-a-uuid"),
    lambda p: p.update(execution_price="NaN"),
    lambda p: p.update(executed_quantity="0"),
    lambda p: p.update(fee_currency="eur"),
    lambda p: p.update(executed_at="2026-12-15T10:00:00"),
])
def test_fill_handler_rejects_malformed_or_unsupported_payload(mutate):
    tenant_id, fill_id, order_id = str(uuid4()), str(uuid4()), str(uuid4())
    payload = {
        "schema_version": 1, "event_type": "paper.fill.recorded", "tenant_id": tenant_id,
        "fill_id": fill_id, "order_id": order_id, "execution_price": "10.25",
        "executed_quantity": "2", "fee_amount": "0.5", "fee_currency": "EUR",
        "executed_at": "2026-12-15T10:00:00+00:00",
    }
    mutate(payload)
    with pytest.raises(PermanentEventError):
        handle_fill_recorded(RecordingConnection(None), payload)


def test_fill_handler_rejects_missing_authoritative_source_row():
    tenant_id, fill_id, order_id = str(uuid4()), str(uuid4()), str(uuid4())
    payload = {
        "event_type": "paper.fill.recorded", "tenant_id": tenant_id,
        "fill_id": fill_id, "order_id": order_id, "execution_price": "10.25",
        "executed_quantity": "2", "fee_amount": "0.5", "fee_currency": "EUR",
        "executed_at": "2026-12-15T10:00:00+00:00",
    }
    with pytest.raises(PermanentEventError):
        handle_fill_recorded(RecordingConnection(None), payload)


def test_order_lifecycle_handler_rejects_wrong_topic_or_missing_source():
    tenant_id, lifecycle_id, order_id = str(uuid4()), str(uuid4()), str(uuid4())
    payload = {
        "schema_version": 1, "event_type": "paper.order.accepted", "tenant_id": tenant_id,
        "lifecycle_event_id": lifecycle_id, "order_id": order_id,
        "actor_subject": "reviewer-1", "reason": "approved",
        "occurred_at": "2026-12-15T10:00:00+00:00",
    }
    with pytest.raises(PermanentEventError):
        handle_order_accepted(RecordingConnection(None), payload)
    payload["event_type"] = "paper.order.cancelled"
    with pytest.raises(PermanentEventError):
        handle_order_accepted(RecordingConnection(None), payload)


@pytest.mark.parametrize(("topic", "event_type"), [
    ("paper.order.accepted", "accepted"),
    ("paper.order.cancelled", "cancelled"),
    ("paper.order.rejected", "rejected"),
])
def test_order_lifecycle_handlers_verify_each_immutable_source_event(topic, event_type):
    from nexora.handlers.paper import (
        handle_order_accepted, handle_order_cancelled, handle_order_rejected,
    )
    handlers = {
        "paper.order.accepted": handle_order_accepted,
        "paper.order.cancelled": handle_order_cancelled,
        "paper.order.rejected": handle_order_rejected,
    }
    tenant_id, lifecycle_id, order_id = str(uuid4()), str(uuid4()), str(uuid4())
    occurred_at = datetime(2026, 12, 15, 10, 0, tzinfo=timezone.utc)
    payload = {
        "schema_version": 1, "event_type": topic, "tenant_id": tenant_id,
        "lifecycle_event_id": lifecycle_id, "order_id": order_id,
        "actor_subject": "reviewer-1", "reason": "recorded",
        "occurred_at": occurred_at.isoformat(),
    }
    conn = RecordingConnection((
        tenant_id, lifecycle_id, order_id, event_type, "reviewer-1",
        "recorded", occurred_at,
    ))
    result = handlers[topic](conn, payload)
    assert result == {
        "contract": "paper-event-v1", "validated": True,
        "topic": topic, "source_id": lifecycle_id,
    }
    assert conn.calls[0][1] == (tenant_id, lifecycle_id)
