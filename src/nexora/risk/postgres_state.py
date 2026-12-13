"""Atomic tenant-scoped PostgreSQL RiskState snapshots with optimistic versions,
immutable snapshot history, canonical hash-chained audit and RLS enforcement.
"""
from __future__ import annotations

from dataclasses import asdict
import hashlib
import json
import re
from typing import Any

from .models import RiskState


_ZERO_HASH = "0" * 64
_SHA256 = re.compile(r"^[0-9a-f]{64}$")


class RiskStateVersionConflict(RuntimeError):
    """The caller's expected version is no longer current."""


class RiskStateIntegrityError(RuntimeError):
    """Stored risk-state or audit evidence failed integrity verification."""


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _account_key(account_id: str) -> str:
    if (not isinstance(account_id, str) or account_id != account_id.strip()
            or not 1 <= len(account_id) <= 200):
        raise ValueError("account_id must be a normalized non-empty string")
    return account_id


def _state_payload(state: RiskState) -> dict[str, Any]:
    if not isinstance(state, RiskState):
        raise TypeError("state must be a validated RiskState")
    if state.as_of_ts is None:
        raise ValueError("persisted risk state must include as_of_ts")
    return asdict(state)


def _json_value(value: Any) -> Any:
    return json.loads(value) if isinstance(value, str) else value


class PostgresRiskStateStore:
    """Tenant-isolated versioned store; snapshot, audit and head commit atomically.

    The injected database must expose tenant_transaction(...) yielding
    (connection, principal), as PostgresTenantDatabase does.
    """

    def __init__(self, database: Any):
        if not callable(getattr(database, "tenant_transaction", None)):
            raise TypeError("database must provide tenant_transaction()")
        self._database = database

    def save(
        self,
        *,
        bearer_token: str,
        tenant_id: str,
        now_ts: int,
        account_id: str,
        state: RiskState,
        expected_version: int,
        event: str,
        source_digest_sha256: str | None = None,
    ) -> int:
        if isinstance(now_ts, bool) or not isinstance(now_ts, int) or now_ts < 0:
            raise ValueError("now_ts must be a non-negative integer")
        account_id = _account_key(account_id)
        if (isinstance(expected_version, bool) or not isinstance(expected_version, int)
                or expected_version < 0):
            raise ValueError("expected_version must be a non-negative integer")
        if (not isinstance(event, str) or event != event.strip()
                or not 1 <= len(event) <= 200):
            raise ValueError("event must be a normalized non-empty string")
        if source_digest_sha256 is not None and (
            not isinstance(source_digest_sha256, str)
            or not _SHA256.fullmatch(source_digest_sha256)
        ):
            raise ValueError("source_digest_sha256 must be a lowercase SHA-256 digest")
        payload = _state_payload(state)
        if state.as_of_ts > now_ts:
            raise ValueError("risk-state timestamp cannot be in the future")
        payload_json = _canonical(payload)
        state_hash = _digest(payload_json)

        with self._database.tenant_transaction(
            bearer_token=bearer_token,
            requested_tenant_id=tenant_id,
            now_ts=now_ts,
        ) as (connection, principal):
            if "risk_state:write" not in principal.scopes:
                raise PermissionError("risk_state:write scope is required")
            connection.execute(
                """INSERT INTO nexora.risk_state_heads
                   (tenant_id,account_key,current_version,as_of_ts,state_hash,audit_head_hash)
                   VALUES (%s,%s,0,NULL,%s,%s)
                   ON CONFLICT (tenant_id,account_key) DO NOTHING""",
                (principal.tenant_id, account_id, _ZERO_HASH, _ZERO_HASH),
            )
            head = connection.execute(
                """SELECT current_version,as_of_ts,audit_head_hash
                   FROM nexora.risk_state_heads
                   WHERE tenant_id=%s AND account_key=%s
                   FOR UPDATE""",
                (principal.tenant_id, account_id),
            ).fetchone()
            if head is None:
                raise RiskStateIntegrityError("risk-state head disappeared during locked update")
            current_version, previous_as_of, previous_audit_hash = head
            if current_version != expected_version:
                raise RiskStateVersionConflict(
                    f"risk-state version conflict: expected {expected_version}, found {current_version}"
                )
            if previous_as_of is not None and state.as_of_ts < previous_as_of:
                raise ValueError("risk-state timestamp must be monotonic")
            version = current_version + 1
            actor = principal.subject
            audit_material = {
                "tenant_id": str(principal.tenant_id),
                "account_key": account_id,
                "version": version,
                "actor_subject": actor,
                "event": event,
                "state_hash": state_hash,
                "source_digest_sha256": source_digest_sha256,
                "previous_event_hash": previous_audit_hash,
                "payload": payload,
            }
            event_hash = _digest(_canonical(audit_material))
            connection.execute(
                """INSERT INTO nexora.risk_snapshots
                   (tenant_id,account_key,version,state_hash,state)
                   VALUES (%s,%s,%s,%s,%s::jsonb)""",
                (principal.tenant_id, account_id, version, state_hash, payload_json),
            )
            connection.execute(
                """INSERT INTO nexora.risk_state_audit
                   (tenant_id,account_key,version,actor_subject,event,state_hash,
                    source_digest_sha256,previous_event_hash,event_hash,payload,payload_canonical)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s)""",
                (
                    principal.tenant_id, account_id, version, actor, event, state_hash,
                    source_digest_sha256, previous_audit_hash, event_hash, payload_json, payload_json,
                ),
            )
            updated = connection.execute(
                """UPDATE nexora.risk_state_heads
                   SET current_version=%s,as_of_ts=%s,state_hash=%s,audit_head_hash=%s
                   WHERE tenant_id=%s AND account_key=%s AND current_version=%s""",
                (
                    version, state.as_of_ts, state_hash, event_hash,
                    principal.tenant_id, account_id, current_version,
                ),
            )
            if updated.rowcount != 1:
                raise RiskStateVersionConflict("risk-state head changed during save")
            return version

    def load(
        self, *, bearer_token: str, tenant_id: str, now_ts: int, account_id: str
    ) -> tuple[RiskState, int] | None:
        account_id = _account_key(account_id)
        with self._database.tenant_transaction(
            bearer_token=bearer_token,
            requested_tenant_id=tenant_id,
            now_ts=now_ts,
        ) as (connection, principal):
            if "risk_state:read" not in principal.scopes:
                raise PermissionError("risk_state:read scope is required")
            row = connection.execute(
                """SELECT s.state,s.state_hash,s.version
                   FROM nexora.risk_state_heads h
                   JOIN nexora.risk_snapshots s
                     ON s.tenant_id=h.tenant_id AND s.account_key=h.account_key
                    AND s.version=h.current_version AND s.state_hash=h.state_hash
                   WHERE h.tenant_id=%s AND h.account_key=%s""",
                (principal.tenant_id, account_id),
            ).fetchone()
            if row is None:
                return None
            stored_hash, version = row[1], row[2]
            if not isinstance(stored_hash, str):
                raise RiskStateIntegrityError("stored risk snapshot hash has an invalid shape")
            try:
                payload = _json_value(row[0])
                if not isinstance(payload, dict):
                    raise TypeError("snapshot payload must be an object")
                computed_hash = _digest(_canonical(payload))
                state = RiskState(**payload)
            except (TypeError, ValueError, KeyError) as exc:
                raise RiskStateIntegrityError("stored risk snapshot cannot be validated") from exc
            if (computed_hash != stored_hash or state.as_of_ts is None
                    or state.as_of_ts > now_ts):
                raise RiskStateIntegrityError("stored risk snapshot hash or timestamp is invalid")
            return state, version

    def audit_count(
        self, *, bearer_token: str, tenant_id: str, now_ts: int, account_id: str
    ) -> int:
        account_id = _account_key(account_id)
        with self._database.tenant_transaction(
            bearer_token=bearer_token,
            requested_tenant_id=tenant_id,
            now_ts=now_ts,
        ) as (connection, principal):
            if "risk_state:read" not in principal.scopes:
                raise PermissionError("risk_state:read scope is required")
            return connection.execute(
                """SELECT count(*) FROM nexora.risk_state_audit
                   WHERE tenant_id=%s AND account_key=%s""",
                (principal.tenant_id, account_id),
            ).fetchone()[0]

    def verify_audit_chain(
        self, *, bearer_token: str, tenant_id: str, now_ts: int, account_id: str
    ) -> bool:
        account_id = _account_key(account_id)
        with self._database.tenant_transaction(
            bearer_token=bearer_token,
            requested_tenant_id=tenant_id,
            now_ts=now_ts,
        ) as (connection, principal):
            if "risk_state:read" not in principal.scopes:
                raise PermissionError("risk_state:read scope is required")
            rows = connection.execute(
                """SELECT a.version,a.actor_subject,a.event,a.state_hash,a.source_digest_sha256,
                          a.previous_event_hash,a.event_hash,a.payload,a.payload_canonical,s.state,s.state_hash
                   FROM nexora.risk_state_audit a
                   JOIN nexora.risk_snapshots s
                     ON s.tenant_id=a.tenant_id AND s.account_key=a.account_key
                    AND s.version=a.version
                   WHERE a.tenant_id=%s AND a.account_key=%s ORDER BY a.version""",
                (principal.tenant_id, account_id),
            ).fetchall()
            previous = _ZERO_HASH
            for expected_version, row in enumerate(rows, start=1):
                version, actor, event, state_hash, source_digest, previous_hash, event_hash, payload, payload_canonical, snapshot, snapshot_hash = row
                payload = _json_value(payload)
                canonical_payload = json.loads(payload_canonical)
                snapshot = _json_value(snapshot)
                as_of_ts = payload.get("as_of_ts") if isinstance(payload, dict) else None
                if (isinstance(as_of_ts, bool) or not isinstance(as_of_ts, int)
                        or as_of_ts < 0 or as_of_ts > now_ts):
                    return False
                if (version != expected_version or previous_hash != previous
                        or state_hash != snapshot_hash
                        or _digest(payload_canonical) != state_hash
                        or _canonical(canonical_payload) != _canonical(snapshot)
                        or _canonical(payload) != _canonical(canonical_payload)):
                    return False
                material = {
                    "tenant_id": str(principal.tenant_id),
                    "account_key": account_id,
                    "version": version,
                    "actor_subject": actor,
                    "event": event,
                    "state_hash": state_hash,
                    "source_digest_sha256": source_digest,
                    "previous_event_hash": previous_hash,
                    "payload": payload,
                }
                if _digest(_canonical(material)) != event_hash:
                    return False
                if _digest(_canonical(payload)) != state_hash:
                    return False
                previous = event_hash
            head = connection.execute(
                """SELECT current_version,audit_head_hash
                   FROM nexora.risk_state_heads
                   WHERE tenant_id=%s AND account_key=%s""",
                (principal.tenant_id, account_id),
            ).fetchone()
            return (head is None and not rows) or (
                head is not None and head[0] == len(rows) and head[1] == previous
            )
