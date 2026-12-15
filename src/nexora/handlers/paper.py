"""Strict DB-local validators for the approved paper outbox v1 topics.

These handlers verify immutable source facts only. Accounting and order state
are committed by their producer transactions and must never be replayed here.
"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import re
from typing import Any
from uuid import UUID

from nexora.execution.postgres_outbox import PermanentEventError

_FILL_TOPIC = "paper.fill.recorded"
_ORDER_TOPICS = {
    "paper.order.accepted": "accepted",
    "paper.order.cancelled": "cancelled",
    "paper.order.rejected": "rejected",
}
_FILL_KEYS = {
    "schema_version", "event_type", "tenant_id", "fill_id", "order_id", "execution_price",
    "executed_quantity", "fee_amount", "fee_currency", "executed_at",
}
_ORDER_KEYS = {
    "schema_version", "event_type", "tenant_id", "lifecycle_event_id", "order_id",
    "actor_subject", "reason", "occurred_at",
}
_CURRENCY = re.compile(r"^[A-Z]{3}$")


def _object(payload: Any, keys: set[str], topic: str) -> dict[str, Any]:
    if not isinstance(payload, dict) or set(payload) != keys:
        raise PermanentEventError("paper event payload has an invalid key set")
    if payload.get("schema_version") != 1 or isinstance(payload.get("schema_version"), bool):
        raise PermanentEventError("paper event schema_version is unsupported")
    if payload.get("event_type") != topic:
        raise PermanentEventError("paper event type does not match its topic")
    try:
        tenant_id = str(UUID(payload["tenant_id"]))
    except (ValueError, TypeError, AttributeError, KeyError) as exc:
        raise PermanentEventError("paper event tenant_id is not a UUID") from exc
    if tenant_id != payload["tenant_id"]:
        raise PermanentEventError("paper event tenant_id is not canonical")
    return payload


def _uuid(value: Any, field: str) -> str:
    try:
        normalized = str(UUID(value))
    except (ValueError, TypeError, AttributeError) as exc:
        raise PermanentEventError(f"paper event {field} is not a UUID") from exc
    if normalized != value:
        raise PermanentEventError(f"paper event {field} is not canonical")
    return normalized


def _decimal(value: Any, field: str, *, positive: bool = False) -> Decimal:
    if isinstance(value, bool):
        raise PermanentEventError(f"paper event {field} is not a decimal")
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise PermanentEventError(f"paper event {field} is not a decimal") from exc
    if not result.is_finite() or (result <= 0 if positive else result < 0):
        raise PermanentEventError(f"paper event {field} is outside its permitted range")
    return result


def _timestamp(value: Any, field: str) -> datetime:
    if not isinstance(value, str):
        raise PermanentEventError(f"paper event {field} must be an ISO-8601 string")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise PermanentEventError(f"paper event {field} is not a timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise PermanentEventError(f"paper event {field} must include a timezone")
    return parsed.astimezone(timezone.utc)


def handle_fill_recorded(connection: Any, payload: dict[str, Any]) -> dict[str, Any]:
    topic = _FILL_TOPIC
    event = _object(payload, _FILL_KEYS, topic)
    tenant_id = event["tenant_id"]
    fill_id = _uuid(event["fill_id"], "fill_id")
    order_id = _uuid(event["order_id"], "order_id")
    price = _decimal(event["execution_price"], "execution_price", positive=True)
    quantity = _decimal(event["executed_quantity"], "executed_quantity", positive=True)
    fee = _decimal(event["fee_amount"], "fee_amount")
    currency = event["fee_currency"]
    if not isinstance(currency, str) or not _CURRENCY.fullmatch(currency):
        raise PermanentEventError("paper event fee_currency must be an uppercase ISO-style code")
    executed_at = _timestamp(event["executed_at"], "executed_at")

    row = connection.execute(
        """SELECT tenant_id::text,fill_id::text,order_id::text,
                  execution_price::text,executed_quantity::text,
                  fee_amount::text,fee_currency::text,executed_at
           FROM nexora.paper_fills
           WHERE tenant_id=%s AND fill_id=%s""",
        (tenant_id, fill_id),
    ).fetchone()
    if row is None:
        raise PermanentEventError("paper fill source row is missing under the authenticated tenant")
    actual = (row[0], row[1], row[2], Decimal(row[3]), Decimal(row[4]),
              Decimal(row[5]), row[6].strip(), row[7].astimezone(timezone.utc))
    expected = (tenant_id, fill_id, order_id, price, quantity, fee, currency, executed_at)
    if actual != expected:
        raise PermanentEventError("paper fill event does not match its immutable source row")
    return {"contract": "paper-event-v1", "validated": True,
            "topic": topic, "source_id": fill_id}


def _handle_order_lifecycle(connection: Any, payload: dict[str, Any],
                            topic: str, event_type: str) -> dict[str, Any]:
    event = _object(payload, _ORDER_KEYS, topic)
    tenant_id = event["tenant_id"]
    lifecycle_id = _uuid(event["lifecycle_event_id"], "lifecycle_event_id")
    order_id = _uuid(event["order_id"], "order_id")
    actor = event["actor_subject"]
    reason = event["reason"]
    if not isinstance(actor, str) or not actor.strip() or actor != actor.strip():
        raise PermanentEventError("paper order actor_subject is invalid")
    if not isinstance(reason, str) or not reason.strip() or reason != reason.strip():
        raise PermanentEventError("paper order reason is invalid")
    occurred_at = _timestamp(event["occurred_at"], "occurred_at")

    row = connection.execute(
        """SELECT tenant_id::text,lifecycle_event_id::text,order_id::text,
                  event_type,actor_subject,reason,occurred_at
           FROM nexora.paper_order_lifecycle_events
           WHERE tenant_id=%s AND lifecycle_event_id=%s""",
        (tenant_id, lifecycle_id),
    ).fetchone()
    if row is None:
        raise PermanentEventError("paper order lifecycle source row is missing under the authenticated tenant")
    actual = (row[0], row[1], row[2], row[3], row[4], row[5],
              row[6].astimezone(timezone.utc))
    expected = (tenant_id, lifecycle_id, order_id, event_type, actor, reason, occurred_at)
    if actual != expected:
        raise PermanentEventError("paper order event does not match its immutable source row")
    return {"contract": "paper-event-v1", "validated": True,
            "topic": topic, "source_id": lifecycle_id}


def handle_order_accepted(connection: Any, payload: dict[str, Any]) -> dict[str, Any]:
    return _handle_order_lifecycle(connection, payload, "paper.order.accepted", "accepted")


def handle_order_cancelled(connection: Any, payload: dict[str, Any]) -> dict[str, Any]:
    return _handle_order_lifecycle(connection, payload, "paper.order.cancelled", "cancelled")


def handle_order_rejected(connection: Any, payload: dict[str, Any]) -> dict[str, Any]:
    return _handle_order_lifecycle(connection, payload, "paper.order.rejected", "rejected")


def build_handlers() -> dict[str, Any]:
    """Return the exact database-emitted topic allow-list; no wildcard handlers."""
    return {
        _FILL_TOPIC: handle_fill_recorded,
        "paper.order.accepted": handle_order_accepted,
        "paper.order.cancelled": handle_order_cancelled,
        "paper.order.rejected": handle_order_rejected,
    }
