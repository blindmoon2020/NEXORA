"""Tenant-scoped PostgreSQL implementation of the external egress audit sink."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Callable
from uuid import UUID

from nexora.security.egress import EgressAuditRecord
from nexora.storage.postgres import PostgresTenantDatabase


class PostgresEgressAuditSink:
    """Persist immutable egress decisions before external transport.

    The sink is request-scoped: its bearer token and clock are supplied by the
    trusted API composition layer, never by untrusted request payload fields.
    """

    def __init__(
        self,
        database: PostgresTenantDatabase,
        *,
        bearer_token: str,
        clock: Callable[[], int],
    ) -> None:
        if not isinstance(database, PostgresTenantDatabase):
            raise TypeError("PostgresTenantDatabase is required")
        if not isinstance(bearer_token, str) or not bearer_token.strip():
            raise ValueError("trusted bearer token is required")
        if not callable(clock):
            raise TypeError("clock must be callable")
        self._database = database
        self._bearer_token = bearer_token
        self._clock = clock

    def append(self, record: EgressAuditRecord) -> None:
        if not isinstance(record, EgressAuditRecord):
            raise TypeError("record must be EgressAuditRecord")
        try:
            tenant_uuid = UUID(record.tenant_id)
        except (ValueError, TypeError, AttributeError) as exc:
            raise ValueError("egress audit tenant_id must be a UUID") from exc
        now_ts = self._clock()
        if isinstance(now_ts, bool) or not isinstance(now_ts, int) or now_ts < 0:
            raise ValueError("clock must return a non-negative Unix timestamp")
        occurred_at = datetime.fromtimestamp(record.occurred_at, tz=timezone.utc)
        with self._database.tenant_transaction(
            bearer_token=self._bearer_token,
            requested_tenant_id=str(tenant_uuid),
            now_ts=now_ts,
        ) as (connection, principal):
            if principal.tenant_id != str(tenant_uuid):
                raise PermissionError("egress audit tenant does not match authenticated tenant")
            connection.execute(
                """INSERT INTO nexora.egress_audit_events
                   (tenant_id,request_id,actor_id,provider_id,classification,
                    destination,allowed,reasons,occurred_at)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s)""",
                (
                    tenant_uuid, record.request_id, record.actor_id, record.provider_id,
                    record.classification, record.destination, record.allowed,
                    __import__("json").dumps(list(record.reasons), separators=(",", ":")),
                    occurred_at,
                ),
            )
