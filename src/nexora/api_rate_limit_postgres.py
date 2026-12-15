"""PostgreSQL-backed atomic tenant quotas for multi-worker API deployments."""
from __future__ import annotations

from datetime import timedelta
import hashlib
import math
from typing import Protocol

from nexora.api_security import (
    RateLimitBackendUnavailable, RateLimitDecision, RateLimitPolicy,
    validate_tenant_id,
)
from nexora.security.tenant_context import establish_tenant_context


class _Connection(Protocol):
    def transaction(self): ...
    def execute(self, query: str, params: tuple[object, ...] = ()): ...


class _Pool(Protocol):
    def connection(self): ...


class PostgresAtomicWindowStore:
    """Shared database-clock fixed-window counter; UPSERT serializes tenant updates.

    The caller must provide a least-privilege pool role with access to the
    nexora.tenant_rate_limits table and inject a tenant-context signing key from
    a secret manager. RLS binds each transaction to a signed tenant context.
    Database time avoids cross-worker clock skew.
    """

    is_shared = True

    def __init__(
        self, *, pool: _Pool, tenant_context_signing_key: bytes,
        tenant_context_key_id: str,
        service_subject_id: str = "nexora-api-rate-limiter",
    ) -> None:
        if not callable(getattr(pool, "connection", None)):
            raise TypeError("pool must provide connection()")
        if not isinstance(tenant_context_signing_key, bytes) or len(tenant_context_signing_key) < 32:
            raise ValueError("tenant context signing key must contain at least 32 bytes")
        if not isinstance(tenant_context_key_id, str) or not tenant_context_key_id.strip():
            raise ValueError("tenant context key ID is required")
        if not isinstance(service_subject_id, str) or not service_subject_id.strip():
            raise ValueError("rate-limit service subject is required")
        self._pool = pool
        self._tenant_context_signing_key = tenant_context_signing_key
        self._tenant_context_key_id = tenant_context_key_id
        self._service_subject_id = service_subject_id

    def _bind_tenant(self, connection: _Connection, tenant_id: str) -> None:
        establish_tenant_context(
            connection,
            tenant_id=tenant_id,
            subject_id=self._service_subject_id,
            scopes=("api:rate-limit",),
            signing_key=hashlib.sha256(self._tenant_context_signing_key + tenant_id.encode("utf-8")).digest(),
            key_id=self._tenant_context_key_id,
        )

    def consume(self, tenant_id: str, now: float, policy: RateLimitPolicy) -> RateLimitDecision:
        tenant = validate_tenant_id(tenant_id)
        if isinstance(now, bool) or not isinstance(now, (int, float)) or not math.isfinite(now):
            raise ValueError("now must be finite")
        try:
            with self._pool.connection() as connection:
                with connection.transaction():
                    self._bind_tenant(connection, tenant)
                    db_now = connection.execute("SELECT clock_timestamp()").fetchone()[0]
                    row = connection.execute(
                        """
                        INSERT INTO nexora.tenant_rate_limits AS existing
                            (tenant_id, window_started_at, request_count, last_seen_at)
                        VALUES (%s, %s, 1, %s)
                        ON CONFLICT (tenant_id) DO UPDATE SET
                            window_started_at = CASE
                                WHEN existing.window_started_at <=
                                     EXCLUDED.window_started_at - (%s * INTERVAL '1 second')
                                THEN EXCLUDED.window_started_at
                                ELSE existing.window_started_at
                            END,
                            request_count = CASE
                                WHEN existing.window_started_at <=
                                     EXCLUDED.window_started_at - (%s * INTERVAL '1 second')
                                THEN 1
                                ELSE existing.request_count + 1
                            END,
                            last_seen_at = EXCLUDED.last_seen_at
                        WHERE existing.window_started_at <=
                                  EXCLUDED.window_started_at - (%s * INTERVAL '1 second')
                           OR existing.request_count < %s
                        RETURNING window_started_at, request_count
                        """,
                        (
                            tenant, db_now, db_now,
                            policy.window_seconds, policy.window_seconds,
                            policy.window_seconds, policy.requests,
                        ),
                    ).fetchone()
                    if row is None:
                        row = connection.execute(
                            """
                            SELECT window_started_at, request_count
                            FROM nexora.tenant_rate_limits
                            WHERE tenant_id = %s
                            """,
                            (tenant,),
                        ).fetchone()
                        if row is None:
                            raise RateLimitBackendUnavailable("quota row disappeared during update")
                        window_started_at, count = row
                        # A denied request is still activity. Refresh last_seen_at while
                        # holding the conflicting row lock so tenant-scoped cleanup cannot
                        # delete a live, continuously throttled tenant's counter.
                        touched = connection.execute(
                            """UPDATE nexora.tenant_rate_limits
                               SET last_seen_at = clock_timestamp()
                               WHERE tenant_id = %s""",
                            (tenant,),
                        ).rowcount
                        if touched != 1:
                            raise RateLimitBackendUnavailable("quota row disappeared during denied request")
                        retry = max(
                            1,
                            math.ceil((window_started_at + timedelta(seconds=policy.window_seconds) - db_now).total_seconds()),
                        )
                        return RateLimitDecision(False, policy.requests, 0, retry, retry)

                    window_started_at, count = row
                    reset = max(
                        0,
                        math.ceil((window_started_at + timedelta(seconds=policy.window_seconds) - db_now).total_seconds()),
                    )
                    return RateLimitDecision(True, policy.requests, max(0, policy.requests - count), 0, reset)
        except (ValueError, RateLimitBackendUnavailable):
            raise
        except Exception as exc:
            raise RateLimitBackendUnavailable("shared quota database unavailable") from exc

    def prune_expired(self, tenant_id: str, *, retention_seconds: int = 86_400) -> int:
        """Prune one tenant's stale counter under the same RLS tenant boundary."""
        tenant = validate_tenant_id(tenant_id)
        if isinstance(retention_seconds, bool) or not isinstance(retention_seconds, int) or retention_seconds < 1:
            raise ValueError("retention_seconds must be a positive integer")
        try:
            with self._pool.connection() as connection:
                with connection.transaction():
                    self._bind_tenant(connection, tenant)
                    cursor = connection.execute(
                        """
                        DELETE FROM nexora.tenant_rate_limits
                        WHERE tenant_id = %s
                          AND last_seen_at < clock_timestamp() - (%s * INTERVAL '1 second')
                        """,
                        (tenant, retention_seconds),
                    )
                    return max(0, int(cursor.rowcount))
        except (ValueError, RateLimitBackendUnavailable):
            raise
        except Exception as exc:
            raise RateLimitBackendUnavailable("quota maintenance failed") from exc
