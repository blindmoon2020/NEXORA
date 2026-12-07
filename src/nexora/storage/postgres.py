"""PostgreSQL tenant transaction boundary.

The pool is injected or created lazily; importing NEXORA never requires psycopg.
Each request authenticates through the configured AuthenticationBoundary and sets
its verified tenant id with transaction-local set_config before any query runs.
"""
from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator, Protocol

from nexora.security.identity import AuthenticationBoundary, AuthenticatedPrincipal


class ConnectionProtocol(Protocol):
    def transaction(self): ...
    def execute(self, query: str, params: tuple[object, ...] = ()): ...


class PoolProtocol(Protocol):
    def connection(self): ...
    def close(self) -> None: ...


class PostgresTenantDatabase:
    """Authenticate each tenant transaction and enforce PostgreSQL RLS context."""

    def __init__(self, *, pool: PoolProtocol, authentication: AuthenticationBoundary):
        if not callable(getattr(pool, "connection", None)):
            raise TypeError("pool must provide connection()")
        if not callable(getattr(pool, "close", None)):
            raise TypeError("pool must provide close()")
        if not isinstance(authentication, AuthenticationBoundary):
            raise TypeError("a configured AuthenticationBoundary is mandatory")
        self._pool = pool
        self._authentication = authentication

    @classmethod
    def from_dsn(
        cls,
        dsn: str,
        *,
        authentication: AuthenticationBoundary,
        min_size: int = 1,
        max_size: int = 10,
        timeout: float = 10.0,
    ) -> "PostgresTenantDatabase":
        if not isinstance(dsn, str) or not dsn.strip():
            raise ValueError("PostgreSQL DSN is required")
        if isinstance(min_size, bool) or not isinstance(min_size, int) or min_size < 1:
            raise ValueError("min_size must be a positive integer")
        if isinstance(max_size, bool) or not isinstance(max_size, int) or max_size < min_size:
            raise ValueError("max_size must be an integer >= min_size")
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or timeout <= 0:
            raise ValueError("timeout must be positive")
        try:
            from psycopg_pool import ConnectionPool
        except ImportError as exc:
            raise RuntimeError(
                "PostgreSQL support requires the optional 'postgres' dependency"
            ) from exc
        pool = ConnectionPool(
            conninfo=dsn, min_size=min_size, max_size=max_size,
            timeout=float(timeout), open=True,
        )
        return cls(pool=pool, authentication=authentication)

    @contextmanager
    def tenant_transaction(
        self,
        *,
        bearer_token: str,
        requested_tenant_id: str,
        now_ts: int,
    ) -> Iterator[tuple[ConnectionProtocol, AuthenticatedPrincipal]]:
        principal = self._authentication.authenticate(
            bearer_token,
            requested_tenant_id=requested_tenant_id,
            now_ts=now_ts,
        )
        with self._pool.connection() as connection:
            with connection.transaction():
                connection.execute(
                    "SELECT set_config('nexora.tenant_id', %s, true)",
                    (principal.tenant_id,),
                )
                yield connection, principal

    def close(self) -> None:
        self._pool.close()
