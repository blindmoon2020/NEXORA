"""PostgreSQL tenant transaction boundary with bounded runtime controls.

The pool is injected or created lazily; importing NEXORA never requires psycopg.
Each request authenticates through the configured AuthenticationBoundary and sets
its verified tenant id plus transaction-local resource limits before any query.
"""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import math
from typing import Iterator, Protocol

from nexora.security.identity import AuthenticationBoundary, AuthenticatedPrincipal
from nexora.security.tenant_context import establish_tenant_context


class ConnectionProtocol(Protocol):
    def transaction(self): ...
    def execute(self, query: str, params: tuple[object, ...] = ()): ...


class PoolProtocol(Protocol):
    def connection(self): ...
    def close(self) -> None: ...


def _positive_limit(name: str, value: int, *, maximum: int = 300_000) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= maximum:
        raise ValueError(f"{name} must be an integer between 1 and {maximum}")
    return value


class PostgresTenantDatabase:
    """Authenticate each tenant transaction and enforce PostgreSQL RLS context."""

    def __init__(
        self,
        *,
        pool: PoolProtocol,
        authentication: AuthenticationBoundary,
        tenant_context_signing_key: bytes,
        tenant_context_key_id: str,
        statement_timeout_ms: int = 15_000,
        lock_timeout_ms: int = 3_000,
        idle_transaction_timeout_ms: int = 10_000,
    ):
        if not callable(getattr(pool, "connection", None)):
            raise TypeError("pool must provide connection()")
        if not callable(getattr(pool, "close", None)):
            raise TypeError("pool must provide close()")
        if not isinstance(authentication, AuthenticationBoundary):
            raise TypeError("a configured AuthenticationBoundary is mandatory")
        if not authentication.revocation_enforced:
            raise TypeError("PostgreSQL tenant storage requires a token revocation store")
        if not isinstance(tenant_context_signing_key, bytes) or len(tenant_context_signing_key) < 32:
            raise ValueError("tenant_context_signing_key must contain at least 32 bytes")
        if not isinstance(tenant_context_key_id, str) or not tenant_context_key_id.strip():
            raise ValueError("tenant_context_key_id is required")
        self._pool = pool
        self._authentication = authentication
        self._tenant_context_signing_key = tenant_context_signing_key
        self._tenant_context_key_id = tenant_context_key_id
        self._statement_timeout_ms = _positive_limit("statement_timeout_ms", statement_timeout_ms)
        self._lock_timeout_ms = _positive_limit("lock_timeout_ms", lock_timeout_ms)
        self._idle_transaction_timeout_ms = _positive_limit(
            "idle_transaction_timeout_ms", idle_transaction_timeout_ms
        )

    @classmethod
    def from_dsn(
        cls,
        dsn: str,
        *,
        authentication: AuthenticationBoundary,
        tenant_context_signing_key: bytes,
        tenant_context_key_id: str,
        min_size: int = 1,
        max_size: int = 10,
        timeout: float = 10.0,
        application_name: str = "nexora-api",
        max_waiting: int = 100,
        require_tls: bool = True,
        statement_timeout_ms: int = 15_000,
        lock_timeout_ms: int = 3_000,
        idle_transaction_timeout_ms: int = 10_000,
    ) -> "PostgresTenantDatabase":
        if not isinstance(dsn, str) or not dsn.strip():
            raise ValueError("PostgreSQL DSN is required")
        if isinstance(min_size, bool) or not isinstance(min_size, int) or min_size < 1:
            raise ValueError("min_size must be a positive integer")
        if isinstance(max_size, bool) or not isinstance(max_size, int) or not min_size <= max_size <= 100:
            raise ValueError("max_size must be an integer between min_size and 100")
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not math.isfinite(float(timeout)) or timeout <= 0:
            raise ValueError("timeout must be finite and positive")
        if not isinstance(application_name, str) or not application_name.strip() or len(application_name) > 63:
            raise ValueError("application_name must contain 1 to 63 characters")
        if isinstance(max_waiting, bool) or not isinstance(max_waiting, int) or not 1 <= max_waiting <= 1000:
            raise ValueError("max_waiting must be an integer between 1 and 1000")
        if type(require_tls) is not bool:
            raise TypeError("require_tls must be a strict boolean")
        # Validate all constructor invariants before opening a pool. Otherwise a
        # rejected authentication boundary or signing key can leak live sockets.
        if not isinstance(authentication, AuthenticationBoundary):
            raise TypeError("a configured AuthenticationBoundary is mandatory")
        if not authentication.revocation_enforced:
            raise TypeError("PostgreSQL tenant storage requires a token revocation store")
        if not isinstance(tenant_context_signing_key, bytes) or len(tenant_context_signing_key) < 32:
            raise ValueError("tenant_context_signing_key must contain at least 32 bytes")
        if not isinstance(tenant_context_key_id, str) or not tenant_context_key_id.strip():
            raise ValueError("tenant_context_key_id is required")
        _positive_limit("statement_timeout_ms", statement_timeout_ms)
        _positive_limit("lock_timeout_ms", lock_timeout_ms)
        _positive_limit("idle_transaction_timeout_ms", idle_transaction_timeout_ms)
        try:
            from psycopg.conninfo import conninfo_to_dict
            from psycopg_pool import ConnectionPool
        except ImportError as exc:
            raise RuntimeError(
                "PostgreSQL support requires the optional 'postgres' dependency"
            ) from exc
        connection_options = conninfo_to_dict(dsn)
        sslmode = connection_options.get("sslmode", "prefer")
        if require_tls and sslmode != "verify-full":
            raise ValueError("production PostgreSQL connections require sslmode=verify-full")
        pool = ConnectionPool(
            conninfo=dsn,
            kwargs={"application_name": application_name},
            min_size=min_size,
            max_size=max_size,
            timeout=float(timeout),
            max_waiting=max_waiting,
            open=True,
        )
        try:
            return cls(
                pool=pool,
                authentication=authentication,
                tenant_context_signing_key=tenant_context_signing_key,
                tenant_context_key_id=tenant_context_key_id,
                statement_timeout_ms=statement_timeout_ms,
                lock_timeout_ms=lock_timeout_ms,
                idle_transaction_timeout_ms=idle_transaction_timeout_ms,
            )
        except Exception:
            pool.close()
            raise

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
                establish_tenant_context(
                    connection,
                    tenant_id=principal.tenant_id,
                    subject_id=principal.subject,
                    scopes=tuple(sorted(principal.scopes)),
                    # Derive distinct context-signing material for this authenticated tenant.
                    signing_key=hashlib.sha256(self._tenant_context_signing_key + principal.tenant_id.encode("utf-8")).digest(),
                    key_id=self._tenant_context_key_id,
                )
                connection.execute(
                    "SELECT set_config('statement_timeout', %s, true)",
                    (f"{self._statement_timeout_ms}ms",),
                )
                connection.execute(
                    "SELECT set_config('lock_timeout', %s, true)",
                    (f"{self._lock_timeout_ms}ms",),
                )
                connection.execute(
                    "SELECT set_config('idle_in_transaction_session_timeout', %s, true)",
                    (f"{self._idle_transaction_timeout_ms}ms",),
                )
                yield connection, principal

    def close(self) -> None:
        self._pool.close()
