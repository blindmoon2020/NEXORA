"""Transaction-bound signed tenant context for PostgreSQL RLS.

The signing key must be injected from a secret manager. It is never stored in
source control or logged. The database validates the signature and binds the context to the current
backend PID and transaction ID. Normal transactions use protected context rows;
read-only snapshots use a signed assertion GUC that is cryptographically
re-verified by the RLS helper on every lookup. The legacy tenant GUC is never
trusted as identity.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import hmac
import re
import time
from uuid import UUID, uuid4
from typing import Any


_KEY_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


@dataclass(frozen=True, slots=True)
class TenantContext:
    tenant_id: str
    subject_id: str
    scopes: tuple[str, ...]
    backend_pid: int
    transaction_id: str
    issued_at_ms: int
    nonce: str
    key_id: str
    signature_hex: str


def _normalized_tenant_id(value: str) -> str:
    if (
        not isinstance(value, str)
        or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}", value)
    ):
        raise ValueError("tenant_id must be a normalized identifier")
    return value


def _normalized_uuid(value: str, name: str) -> str:
    try:
        return str(UUID(value))
    except (TypeError, ValueError, AttributeError) as exc:
        raise ValueError(f"{name} must be a UUID") from exc


def _normalize_scopes(scopes: tuple[str, ...] | list[str] | frozenset[str]) -> tuple[str, ...]:
    if not isinstance(scopes, (tuple, list, frozenset)):
        raise ValueError("scopes must be a tuple, list or frozenset")
    normalized = tuple(sorted(set(scopes)))
    if any(
        not isinstance(scope, str) or not re.fullmatch(r"[a-z][a-z0-9:_-]{0,127}", scope)
        for scope in normalized
    ):
        raise ValueError("scopes contain an invalid permission scope")
    return normalized


def _material(
    tenant_id: str,
    subject_id: str,
    scopes: tuple[str, ...],
    backend_pid: int,
    transaction_id: str,
    issued_at_ms: int,
    nonce: str,
    key_id: str,
) -> bytes:
    if not isinstance(scopes, tuple) or any(
        not isinstance(scope, str) or not re.fullmatch(r"[a-z][a-z0-9:_-]{0,127}", scope)
        for scope in scopes
    ) or tuple(sorted(set(scopes))) != scopes:
        raise ValueError("scopes must be a sorted tuple of unique normalized scope strings")
    fields = (
        tenant_id, subject_id, ",".join(scopes), str(backend_pid), transaction_id,
        str(issued_at_ms), nonce, key_id,
    )
    if any("\n" in value or "\r" in value for value in fields):
        raise ValueError("tenant context fields must not contain line breaks")
    return "\n".join(fields).encode("utf-8")


def sign_tenant_context(
    signing_key: bytes,
    *,
    tenant_id: str,
    subject_id: str,
    backend_pid: int,
    transaction_id: str,
    issued_at_ms: int,
    nonce: str,
    key_id: str,
    scopes: tuple[str, ...] = (),
) -> str:
    """Return the HMAC-SHA256 signature for one backend transaction."""
    if not isinstance(signing_key, bytes) or len(signing_key) < 32:
        raise ValueError("tenant context signing key must contain at least 32 bytes")
    tenant = _normalized_tenant_id(tenant_id)
    if not isinstance(subject_id, str) or not 1 <= len(subject_id) <= 255 or subject_id != subject_id.strip():
        raise ValueError("subject_id must contain 1 to 255 normalized characters")
    if isinstance(backend_pid, bool) or not isinstance(backend_pid, int) or backend_pid <= 0:
        raise ValueError("backend_pid must be a positive integer")
    if not isinstance(transaction_id, str) or not transaction_id.isdigit():
        raise ValueError("transaction_id must be a decimal PostgreSQL xid8 value")
    if isinstance(issued_at_ms, bool) or not isinstance(issued_at_ms, int) or issued_at_ms < 0:
        raise ValueError("issued_at_ms must be a non-negative integer")
    nonce_value = _normalized_uuid(nonce, "nonce")
    if not isinstance(key_id, str) or not _KEY_ID.fullmatch(key_id):
        raise ValueError("key_id has an invalid format")
    return hmac.new(
        signing_key,
        _material(tenant, subject_id, _normalize_scopes(scopes), backend_pid, transaction_id, issued_at_ms, nonce_value, key_id),
        hashlib.sha256,
    ).hexdigest()


def establish_tenant_context(
    connection: Any,
    *,
    tenant_id: str,
    subject_id: str,
    signing_key: bytes,
    key_id: str,
    scopes: tuple[str, ...] = (),
    issued_at_ms: int | None = None,
    nonce: str | None = None,
) -> TenantContext:
    """Establish an authenticated context bound to the current DB transaction."""
    tenant = _normalized_tenant_id(tenant_id)
    if not isinstance(subject_id, str) or not 1 <= len(subject_id) <= 255 or subject_id != subject_id.strip():
        raise ValueError("subject_id must contain 1 to 255 normalized characters")
    if not isinstance(signing_key, bytes) or len(signing_key) < 32:
        raise ValueError("tenant context signing key must contain at least 32 bytes")
    if not isinstance(key_id, str) or not _KEY_ID.fullmatch(key_id):
        raise ValueError("key_id has an invalid format")
    timestamp = int(time.time() * 1000) if issued_at_ms is None else issued_at_ms
    if isinstance(timestamp, bool) or not isinstance(timestamp, int) or timestamp < 0:
        raise ValueError("issued_at_ms must be a non-negative integer")
    nonce_value = str(uuid4()) if nonce is None else _normalized_uuid(nonce, "nonce")
    normalized_scopes = _normalize_scopes(scopes)

    backend_pid, transaction_id = connection.execute(
        "SELECT pg_backend_pid(), pg_current_xact_id()::text"
    ).fetchone()
    signature = sign_tenant_context(
        signing_key,
        tenant_id=tenant,
        subject_id=subject_id,
        scopes=normalized_scopes,
        backend_pid=int(backend_pid),
        transaction_id=str(transaction_id),
        issued_at_ms=timestamp,
        nonce=nonce_value,
        key_id=key_id,
    )
    connection.execute(
        """SELECT nexora_private.establish_tenant_context(
               %s::text,%s,%s::text[],%s,%s::xid8,%s,%s::uuid,%s,%s
           )""",
        (tenant, subject_id, list(normalized_scopes), int(backend_pid),
         str(transaction_id), timestamp, nonce_value, key_id, signature),
    )
    # Compatibility hint only. RLS and database routines never trust this GUC.
    connection.execute("SELECT set_config('nexora.tenant_id', %s, true)", (tenant,))
    return TenantContext(
        tenant_id=tenant,
        subject_id=subject_id,
        scopes=normalized_scopes,
        backend_pid=int(backend_pid),
        transaction_id=str(transaction_id),
        issued_at_ms=timestamp,
        nonce=nonce_value,
        key_id=key_id,
        signature_hex=signature,
    )


def current_tenant_id(connection: Any) -> str | None:
    row = connection.execute("SELECT nexora_private.current_tenant_id()").fetchone()
    return None if row is None or row[0] is None else str(row[0])


def current_subject_id(connection: Any) -> str | None:
    row = connection.execute("SELECT nexora_private.current_subject_id()").fetchone()
    return None if row is None or row[0] is None else str(row[0])


def current_has_scope(connection: Any, scope: str) -> bool:
    if not isinstance(scope, str) or not re.fullmatch(r"[a-z][a-z0-9:_-]{0,127}", scope):
        raise ValueError("scope must be a normalized permission scope")
    row = connection.execute(
        "SELECT nexora_private.current_has_scope(%s)", (scope,)
    ).fetchone()
    return bool(row and row[0])
