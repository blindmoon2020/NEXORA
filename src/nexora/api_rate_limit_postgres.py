"""PostgreSQL-backed atomic tenant quotas for multi-worker API deployments."""
from __future__ import annotations

from datetime import timedelta
import math
from typing import Protocol

from nexora.api_security import (
    RateLimitBackendUnavailable, RateLimitDecision, RateLimitPolicy,
    validate_tenant_id,
)


class _Connection(Protocol):
    def transaction(self): ...
    def execute(self, query: str, params: tuple[object, ...] = ()): ...


class _Pool(Protocol):
    def connection(self): ...


class PostgresAtomicWindowStore:
    """Shared database-clock fixed-window counter; UPSERT serializes tenant updates.

    The caller must provide a least-privilege pool role with access to the
    nexora.tenant_rate_limits table. RLS binds each transaction to the authenticated
    tenant using nexora.tenant_id. Database time avoids cross-worker clock skew.
    """

    is_shared = True

    def __init__(self, *, pool: _Pool) -> None:
        if not callable(getattr(pool, "connection", None)):
            raise TypeError("pool must provide connection()")
        self._pool = pool

    def consume(self, tenant_id: str, now: float, policy: RateLimitPolicy) -> RateLimitDecision:
        tenant = validate_tenant_id(tenant_id)
        if isinstance(now, bool) or not isinstance(now, (int, float)) or not math.isfinite(now):
            raise ValueError("now must be finite")
        try:
            with self._pool.connection() as connection:
                with connection.transaction():
                    connection.execute(
                        "SELECT set_config('nexora.tenant_id', %s, true)", (tenant,)
                    )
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
                    connection.execute(
                        "SELECT set_config('nexora.tenant_id', %s, true)", (tenant,)
                    )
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
