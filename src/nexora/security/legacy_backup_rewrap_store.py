"""PostgreSQL-backed idempotency, lease and immutable receipt store for legacy rewrap.

The adapter uses only signed tenant transactions and narrow SECURITY DEFINER
functions from migration 0038. It never writes directly to the ledger tables.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import json
import re
from typing import Any, Mapping
from uuid import UUID, uuid4

from nexora.storage.postgres import PostgresTenantDatabase

_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_SCOPE = "backup:rewrap"


@dataclass(frozen=True, slots=True)
class RewrapReservation:
    operation_id: UUID
    state: str
    lease_token: UUID | None
    lease_expires_at: datetime | None
    receipt: Mapping[str, Any] | None


class PostgresBackupRewrapReceiptStore:
    """Persist rewrap reservations and receipts under the authenticated tenant RLS context."""

    def __init__(self, database: PostgresTenantDatabase) -> None:
        if not isinstance(database, PostgresTenantDatabase):
            raise TypeError("PostgresTenantDatabase is required")
        self._database = database

    @staticmethod
    def _authorize(principal: Any, tenant_id: str) -> None:
        if principal.tenant_id != tenant_id:
            raise PermissionError("authenticated tenant does not match requested tenant")
        if _SCOPE not in principal.scopes:
            raise PermissionError("backup:rewrap scope is required")

    def begin(
        self,
        *,
        tenant_id: str,
        bearer_token: str,
        now_ts: int,
        idempotency_key: str,
        backup_id: str,
        source_locator: str,
        source_version: str,
        source_sha256: str,
        source_bytes: int,
        lease_seconds: int = 300,
        lease_token: UUID | None = None,
    ) -> RewrapReservation:
        for name, value in (
            ("tenant_id", tenant_id), ("bearer_token", bearer_token),
            ("idempotency_key", idempotency_key), ("backup_id", backup_id),
            ("source_locator", source_locator), ("source_version", source_version),
        ):
            if not isinstance(value, str) or not value.strip() or value != value.strip():
                raise ValueError(f"{name} must be a normalized non-empty string")
        if isinstance(now_ts, bool) or not isinstance(now_ts, int) or now_ts < 0:
            raise ValueError("now_ts must be a non-negative Unix timestamp")
        if not _SHA256.fullmatch(source_sha256):
            raise ValueError("source_sha256 must be a lowercase SHA-256 digest")
        if isinstance(source_bytes, bool) or not isinstance(source_bytes, int) or source_bytes < 1:
            raise ValueError("source_bytes must be a positive integer")
        if isinstance(lease_seconds, bool) or not isinstance(lease_seconds, int) or not 30 <= lease_seconds <= 900:
            raise ValueError("lease_seconds must be between 30 and 900")
        token = lease_token or uuid4()
        if not isinstance(token, UUID):
            raise TypeError("lease_token must be a UUID")

        with self._database.tenant_transaction(
            bearer_token=bearer_token, requested_tenant_id=tenant_id, now_ts=now_ts
        ) as (connection, principal):
            self._authorize(principal, tenant_id)
            row = connection.execute(
                """SELECT operation_id,state,lease_token,lease_expires_at,receipt
                     FROM nexora.begin_backup_rewrap(%s,%s,%s,%s,%s,%s,%s,%s)""",
                (idempotency_key, backup_id, source_locator, source_version,
                 source_sha256, source_bytes, token, lease_seconds),
            ).fetchone()
        if row is None:
            raise RuntimeError("PostgreSQL rewrap reservation function returned no row")
        return RewrapReservation(
            operation_id=UUID(str(row[0])),
            state=str(row[1]),
            lease_token=None if row[2] is None else UUID(str(row[2])),
            lease_expires_at=row[3],
            receipt=row[4],
        )

    def complete(
        self,
        *,
        tenant_id: str,
        bearer_token: str,
        now_ts: int,
        operation_id: UUID,
        lease_token: UUID,
        receipt: Mapping[str, Any],
    ) -> None:
        if not isinstance(operation_id, UUID) or not isinstance(lease_token, UUID):
            raise TypeError("operation_id and lease_token must be UUID values")
        if not isinstance(receipt, Mapping):
            raise TypeError("receipt must be a mapping")
        encoded = json.dumps(dict(receipt), sort_keys=True, separators=(",", ":"), allow_nan=False)
        with self._database.tenant_transaction(
            bearer_token=bearer_token, requested_tenant_id=tenant_id, now_ts=now_ts
        ) as (connection, principal):
            self._authorize(principal, tenant_id)
            row = connection.execute(
                "SELECT nexora.complete_backup_rewrap(%s,%s,%s::jsonb)",
                (operation_id, lease_token, encoded),
            ).fetchone()
            if row is None or row[0] is not True:
                raise RuntimeError("PostgreSQL rewrap completion was not confirmed")

    def quarantine(
        self,
        *,
        tenant_id: str,
        bearer_token: str,
        now_ts: int,
        operation_id: UUID,
        lease_token: UUID,
        reason_code: str,
    ) -> None:
        if not isinstance(operation_id, UUID) or not isinstance(lease_token, UUID):
            raise TypeError("operation_id and lease_token must be UUID values")
        if not isinstance(reason_code, str) or not re.fullmatch(r"[a-z][a-z0-9_]{2,63}", reason_code):
            raise ValueError("reason_code must be a normalized non-secret code")
        with self._database.tenant_transaction(
            bearer_token=bearer_token, requested_tenant_id=tenant_id, now_ts=now_ts
        ) as (connection, principal):
            self._authorize(principal, tenant_id)
            row = connection.execute(
                "SELECT nexora.quarantine_backup_rewrap(%s,%s,%s)",
                (operation_id, lease_token, reason_code),
            ).fetchone()
            if row is None or row[0] is not True:
                raise RuntimeError("PostgreSQL rewrap quarantine was not confirmed")
