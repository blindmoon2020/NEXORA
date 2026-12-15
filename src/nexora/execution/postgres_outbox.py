"""Tenant-scoped PostgreSQL transactional outbox with recoverable worker leases.

Call enqueue() with the same connection/transaction as the domain write. Delivery is
at-least-once; consumers MUST be idempotent. This module never dispatches to brokers.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
from typing import Any, Callable

from nexora.security.tenant_context import (
    establish_tenant_context, current_tenant_id, current_subject_id, current_has_scope,
)


class OutboxConflict(ValueError):
    """An event ID was reused with a different canonical payload."""


class PermanentEventError(ValueError):
    """A malformed or unverifiable domain event that must not be retried."""


class LeaseLost(RuntimeError):
    """The worker no longer owns a live lease for this event."""


def _utc(value: datetime) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timestamps must be timezone-aware")
    return value.astimezone(timezone.utc)


def _canonical(payload: Any) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _digest(payload_json: str) -> str:
    return hashlib.sha256(payload_json.encode("utf-8")).hexdigest()


def set_tenant(
    connection: Any, tenant_id: str, *, subject_id: str | None = None,
    signing_key: bytes | None = None, key_id: str | None = None,
    scopes: tuple[str, ...] = (),
) -> None:
    """Require one authenticated tenant context per transaction.

    The legacy tenant GUC is only a compatibility hint; all RLS policies and
    database routines use the protected signed context established below.
    """
    if not isinstance(tenant_id, str) or not tenant_id.strip() or tenant_id != tenant_id.strip():
        raise ValueError("tenant_id must be a normalized non-empty string")
    active_tenant = current_tenant_id(connection)
    if active_tenant is not None:
        if active_tenant != tenant_id:
            raise PermissionError("a PostgreSQL transaction cannot switch tenant context")
        if subject_id is not None and current_subject_id(connection) != subject_id:
            raise PermissionError("a PostgreSQL transaction cannot switch authenticated subject")
        for required_scope in scopes:
            if not current_has_scope(connection, required_scope):
                raise PermissionError("authenticated PostgreSQL context lacks the required scope")
        connection.execute("SELECT set_config('nexora.tenant_id', %s, true)", (tenant_id,))
        return

    if signing_key is None:
        key_file = os.environ.get("NEXORA_TENANT_CONTEXT_HMAC_KEY_FILE")
        key_hex = os.environ.get("NEXORA_TENANT_CONTEXT_HMAC_KEY_HEX", "")
        try:
            if key_file:
                key_hex = Path(key_file).read_text(encoding="ascii").strip()
            signing_key = bytes.fromhex(key_hex)
        except (OSError, UnicodeError, ValueError) as exc:
            raise RuntimeError("tenant context signing key is not configured correctly") from exc
    selected_key_id = key_id or os.environ.get("NEXORA_TENANT_CONTEXT_KEY_ID", "")
    selected_subject = subject_id or os.environ.get("NEXORA_TENANT_CONTEXT_SUBJECT_ID", "")
    selected_scopes = scopes or tuple(sorted(
        value for value in os.environ.get("NEXORA_TENANT_CONTEXT_SCOPES", "").split(",")
        if value
    ))
    if not selected_subject:
        raise RuntimeError("authenticated tenant context subject is required")
    establish_tenant_context(
        connection,
        tenant_id=tenant_id,
        subject_id=selected_subject,
        scopes=selected_scopes,
        signing_key=hashlib.sha256(signing_key + tenant_id.encode("utf-8")).digest(),
        key_id=selected_key_id,
    )


def enqueue(
    connection: Any, *, tenant_id: str, event_id: str, topic: str,
    payload: Any, occurred_at: datetime,
) -> bool:
    """Insert an outbox event in the caller's current transaction.

    Returns True for a new event and False for an exact idempotent replay.
    """
    if not all(isinstance(v, str) and v.strip() and v == v.strip()
               for v in (tenant_id, event_id, topic)):
        raise ValueError("tenant_id, event_id and topic must be normalized non-empty strings")
    occurred_at = _utc(occurred_at)
    body = _canonical(payload)
    digest = _digest(body)
    set_tenant(connection, tenant_id)
    row = connection.execute(
        """INSERT INTO nexora.transactional_outbox
           (tenant_id,event_id,topic,payload,payload_sha256,occurred_at,state)
           VALUES (%s,%s,%s,%s::jsonb,%s,%s,'pending')
           ON CONFLICT (tenant_id,event_id) DO NOTHING
           RETURNING event_id""",
        (tenant_id, event_id, topic, body, digest, occurred_at),
    ).fetchone()
    if row:
        return True
    existing = connection.execute(
        """SELECT topic,payload_sha256 FROM nexora.transactional_outbox
           WHERE tenant_id=%s AND event_id=%s""", (tenant_id, event_id)
    ).fetchone()
    if existing is None or existing[0] != topic or existing[1] != digest:
        raise OutboxConflict("event identity was replayed with different content")
    return False


@dataclass(frozen=True, slots=True)
class OutboxLease:
    tenant_id: str
    event_id: str
    topic: str
    payload: dict[str, Any]
    payload_sha256: str
    worker_id: str
    lease_token: str
    lease_until: datetime
    attempts: int


def claim(
    connection: Any, *, tenant_id: str, worker_id: str, now: datetime,
    lease_seconds: int = 30, limit: int = 10,
) -> list[OutboxLease]:
    if not isinstance(worker_id, str) or not worker_id.strip():
        raise ValueError("worker_id is required")
    if (isinstance(lease_seconds, bool) or not isinstance(lease_seconds, int)
            or not 1 <= lease_seconds <= 86_400):
        raise ValueError("lease_seconds must be between 1 and 86400")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 500:
        raise ValueError("limit must be between 1 and 500")
    now = _utc(now)
    until = now + timedelta(seconds=lease_seconds)
    set_tenant(connection, tenant_id, subject_id=worker_id, scopes=("outbox:worker",))
    rows = connection.execute(
        """WITH candidates AS (
             SELECT tenant_id,event_id
             FROM nexora.transactional_outbox
             WHERE tenant_id=%s
               AND (state='pending' OR (state='leased' AND lease_until <= %s))
               AND available_at <= %s
             ORDER BY occurred_at,event_id
             FOR UPDATE SKIP LOCKED
             LIMIT %s
           )
           UPDATE nexora.transactional_outbox AS o
           SET state='leased',worker_id=%s,lease_token=gen_random_uuid(),
               lease_until=%s,attempts=o.attempts+1,updated_at=%s
           FROM candidates c
           WHERE o.tenant_id=c.tenant_id AND o.event_id=c.event_id
           RETURNING o.tenant_id,o.event_id,o.topic,o.payload,o.payload_sha256,
                     o.worker_id,o.lease_token,o.lease_until,o.attempts""",
        (tenant_id, now, now, limit, worker_id, until, now),
    ).fetchall()
    return [
        OutboxLease(
            tenant_id=str(r[0]), event_id=r[1], topic=r[2],
            payload=r[3] if isinstance(r[3], dict) else json.loads(r[3]),
            payload_sha256=r[4], worker_id=r[5], lease_token=str(r[6]),
            lease_until=r[7], attempts=r[8],
        ) for r in rows
    ]


def _owned_update(connection: Any, lease: OutboxLease, now: datetime, sql: str, params: tuple) -> None:
    now = _utc(now)
    set_tenant(connection, lease.tenant_id, subject_id=lease.worker_id, scopes=("outbox:worker",))
    row = connection.execute(sql, params + (lease.tenant_id, lease.event_id,
                                             lease.worker_id, lease.lease_token, now)).fetchone()
    if row is None:
        raise LeaseLost("lease expired, was reclaimed, or belongs to another worker")
    # PostgreSQL AFTER UPDATE trigger validates the state transition and
    # appends the tenant audit entry under the dedicated security owner.


def renew(connection: Any, lease: OutboxLease, *, now: datetime, lease_seconds: int = 30) -> datetime:
    if isinstance(lease_seconds, bool) or not isinstance(lease_seconds, int) or lease_seconds < 1:
        raise ValueError("lease_seconds must be a positive integer")
    now = _utc(now)
    until = now + timedelta(seconds=lease_seconds)
    _owned_update(
        connection, lease, now,
        """UPDATE nexora.transactional_outbox
           SET lease_until=%s,updated_at=%s
           WHERE tenant_id=%s AND event_id=%s AND worker_id=%s AND lease_token=%s
             AND state='leased' AND lease_until>%s
           RETURNING 'renewed'""",
        (until, now),
    )
    return until


def acknowledge(connection: Any, lease: OutboxLease, *, now: datetime) -> None:
    _owned_update(
        connection, lease, now,
        """UPDATE nexora.transactional_outbox
           SET state='delivered',delivered_at=%s,updated_at=%s,
               worker_id=NULL,lease_token=NULL,lease_until=NULL
           WHERE tenant_id=%s AND event_id=%s AND worker_id=%s AND lease_token=%s
             AND state='leased' AND lease_until>%s
           RETURNING 'delivered'""",
        (_utc(now), _utc(now)),
    )


def reject(
    connection: Any, lease: OutboxLease, *, now: datetime,
    retry_at: datetime, max_attempts: int = 8,
    reason_code: str = "handler_failure",
) -> str:
    if (isinstance(max_attempts, bool) or not isinstance(max_attempts, int)
            or not 1 <= max_attempts <= 1000):
        raise ValueError("max_attempts must be between 1 and 1000")
    import re
    if not isinstance(reason_code, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", reason_code):
        raise ValueError("reason_code must be a normalized lowercase code")
    now, retry_at = _utc(now), _utc(retry_at)
    if retry_at < now:
        raise ValueError("retry_at cannot precede now")
    state = "dead" if lease.attempts >= max_attempts else "pending"
    # The state transition, database audit trigger and optional quarantine row
    # must commit or roll back as one unit, including for autocommit callers.
    with connection.transaction():
        _owned_update(
            connection, lease, now,
            """UPDATE nexora.transactional_outbox
               SET state=%s,available_at=%s,updated_at=%s,
                   worker_id=NULL,lease_token=NULL,lease_until=NULL
               WHERE tenant_id=%s AND event_id=%s AND worker_id=%s AND lease_token=%s
                 AND state='leased' AND lease_until>%s
               RETURNING state""",
            (state, retry_at, now),
        )
        if state == "dead":
            connection.execute(
                """INSERT INTO nexora.outbox_quarantine
                   (tenant_id,event_id,reason_code,attempts,payload_sha256)
                   VALUES (%s,%s,%s,%s,%s)""",
                (lease.tenant_id, lease.event_id, reason_code,
                 lease.attempts, lease.payload_sha256),
            )
    return state



def consume_once(
    connection: Any, lease: OutboxLease, *, consumer_name: str,
    now: datetime, handler: Callable[[Any, dict[str, Any]], Any],
) -> tuple[bool, Any]:
    """Apply one DB-local consumer side effect once, atomically with an inbox row.

    The handler MUST perform only writes on this same PostgreSQL connection. Do not
    call brokers, webhooks, or other external systems from the handler. If an external
    effect is ever required, it needs its own outbox and independently idempotent API.
    """
    if not isinstance(lease, OutboxLease):
        raise TypeError("lease must be an OutboxLease")
    if not isinstance(consumer_name, str) or consumer_name != consumer_name.strip() or not 1 <= len(consumer_name) <= 120:
        raise ValueError("consumer_name must contain 1 to 120 normalized characters")
    if not callable(handler):
        raise TypeError("handler must be callable")
    now = _utc(now)

    # A nested transaction is a savepoint when called inside a worker transaction.
    # Handler writes and the inbox record commit or roll back together.
    with connection.transaction():
        set_tenant(connection, lease.tenant_id, subject_id=lease.worker_id, scopes=("outbox:worker",))
        owned = connection.execute(
            """SELECT payload_sha256
               FROM nexora.transactional_outbox
               WHERE tenant_id=%s AND event_id=%s AND state='leased'
                 AND worker_id=%s AND lease_token=%s AND lease_until>%s
               FOR UPDATE""",
            (lease.tenant_id, lease.event_id, lease.worker_id, lease.lease_token, now),
        ).fetchone()
        if owned is None or owned[0] != lease.payload_sha256:
            raise LeaseLost("consumer cannot process an expired, reclaimed or mismatched lease")

        connection.execute(
            "SELECT pg_advisory_xact_lock(hashtext(%s))",
            (f"{lease.tenant_id}:{consumer_name}:{lease.event_id}",),
        )
        existing = connection.execute(
            """SELECT payload_sha256,result
               FROM nexora.outbox_inbox
               WHERE tenant_id=%s AND consumer_name=%s AND event_id=%s""",
            (lease.tenant_id, consumer_name, lease.event_id),
        ).fetchone()
        if existing is not None:
            if existing[0] != lease.payload_sha256:
                raise OutboxConflict("consumer event identity was replayed with different payload")
            return False, existing[1]

        result = handler(connection, lease.payload)
        result_json = json.dumps(result, sort_keys=True, separators=(",", ":"), allow_nan=False)
        connection.execute(
            """INSERT INTO nexora.outbox_inbox
               (tenant_id,consumer_name,event_id,payload_sha256,result)
               VALUES (%s,%s,%s,%s,%s::jsonb)""",
            (lease.tenant_id, consumer_name, lease.event_id, lease.payload_sha256, result_json),
        )
        return True, result
