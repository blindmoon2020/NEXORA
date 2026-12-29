"""Production WSGI composition root for the read-only NEXORA API.

The runtime is deliberately single-process by default: its rate limiter is
process-local. Deploy one Gunicorn worker until a shared atomic rate-limit
backend is configured. PostgreSQL must use sslmode=verify-full.
"""
from __future__ import annotations

import base64
import os
import time
from typing import Mapping

from nexora.api.app import NexoraAPI
from nexora.data.postgres_store import PostgresMarketObservationStore
from nexora.portfolio.postgres_store import PostgresPortfolioStore
from nexora.security.postgres_identity import build_postgres_authentication_boundary
from nexora.storage.postgres import PostgresTenantDatabase


def _required(env: Mapping[str, str], name: str) -> str:
    value = env.get(name)
    if not isinstance(value, str) or not value.strip() or value != value.strip():
        raise ValueError(f"{name} must be a normalized non-empty environment value")
    return value


def _positive_int(env: Mapping[str, str], name: str, default: int, maximum: int) -> int:
    raw = env.get(name, str(default))
    if not isinstance(raw, str) or not raw.isascii() or not raw.isdigit():
        raise ValueError(f"{name} must be a positive integer")
    value = int(raw)
    if not 1 <= value <= maximum:
        raise ValueError(f"{name} must be between 1 and {maximum}")
    return value


def _signing_key(env: Mapping[str, str]) -> bytes:
    raw = _required(env, "NEXORA_TENANT_CONTEXT_SIGNING_KEY_B64")
    try:
        key = base64.b64decode(raw, validate=True)
    except (ValueError, TypeError) as exc:
        raise ValueError("tenant context signing key must be strict Base64") from exc
    if len(key) < 32:
        raise ValueError("tenant context signing key must contain at least 32 bytes")
    return key


def _allowed_hosts(env: Mapping[str, str]) -> tuple[str, ...]:
    raw = env.get("NEXORA_OIDC_JWKS_ALLOWED_HOSTS", "")
    if not isinstance(raw, str):
        raise ValueError("NEXORA_OIDC_JWKS_ALLOWED_HOSTS must be a comma-separated string")
    hosts = tuple(part.strip().lower() for part in raw.split(",") if part.strip())
    if len(set(hosts)) != len(hosts):
        raise ValueError("JWKS allowed hosts must be unique")
    return hosts


class ManagedNexoraAPI:
    """Close the API's data and identity pools together during worker shutdown."""

    def __init__(self, app: NexoraAPI, database: PostgresTenantDatabase, identity_pool: object):
        self._app = app
        self._database = database
        self._identity_pool = identity_pool
        self._closed = False

    def __call__(self, environ, start_response):
        return self._app(environ, start_response)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self._database.close()
        finally:
            close = getattr(self._identity_pool, "close", None)
            if callable(close):
                close()


def create_app_from_environment(env: Mapping[str, str] | None = None) -> ManagedNexoraAPI:
    """Build the real OIDC + PostgreSQL API; never falls back to demo or fake auth."""
    env = os.environ if env is None else env
    dsn = _required(env, "NEXORA_DATABASE_URL")
    issuer = _required(env, "NEXORA_OIDC_ISSUER")
    audience = _required(env, "NEXORA_OIDC_AUDIENCE")
    jwks_url = _required(env, "NEXORA_OIDC_JWKS_URL")
    key_id = _required(env, "NEXORA_TENANT_CONTEXT_KEY_ID")
    signing_key = _signing_key(env)
    pool_min = _positive_int(env, "NEXORA_API_POOL_MIN_SIZE", 1, 10)
    pool_max = _positive_int(env, "NEXORA_API_POOL_MAX_SIZE", 4, 20)
    rate_limit = _positive_int(env, "NEXORA_API_RATE_LIMIT_REQUESTS", 120, 10000)
    if pool_min > pool_max:
        raise ValueError("API pool minimum cannot exceed its maximum")

    try:
        from psycopg.conninfo import conninfo_to_dict
        from psycopg_pool import ConnectionPool
    except ImportError as exc:
        raise RuntimeError("API runtime requires the 'postgres' optional dependency") from exc

    connection_options = conninfo_to_dict(dsn)
    if connection_options.get("sslmode", "prefer") != "verify-full":
        raise ValueError("NEXORA_DATABASE_URL must require sslmode=verify-full")

    identity_pool = ConnectionPool(
        conninfo=dsn,
        kwargs={"application_name": "nexora-api-identity"},
        min_size=1,
        max_size=2,
        timeout=10,
        max_waiting=50,
        open=True,
    )
    database = None
    try:
        authentication = build_postgres_authentication_boundary(
            pool=identity_pool,
            issuer=issuer,
            audience=audience,
            jwks_url=jwks_url,
            jwks_allowed_hosts=_allowed_hosts(env),
            tenant_context_signing_key=signing_key,
            tenant_context_key_id=key_id,
            clock_skew_seconds=60,
            maximum_token_age_seconds=3600,
            jwks_timeout_seconds=5,
            jwks_cache_lifespan_seconds=300,
        )
        database = PostgresTenantDatabase.from_dsn(
            dsn,
            authentication=authentication,
            tenant_context_signing_key=signing_key,
            tenant_context_key_id=key_id,
            min_size=pool_min,
            max_size=pool_max,
            timeout=10,
            max_waiting=100,
            application_name="nexora-api-data",
            require_tls=True,
        )
        app = NexoraAPI(
            authentication,
            clock=lambda: int(time.time()),
            portfolio_store=PostgresPortfolioStore(database),
            market_observation_store=PostgresMarketObservationStore(database),
            rate_limit_requests=rate_limit,
            rate_limit_window_seconds=60,
            require_shared_rate_limit_store=False,
        )
        return ManagedNexoraAPI(app, database, identity_pool)
    except Exception:
        if database is not None:
            database.close()
        identity_pool.close()
        raise


def create_app() -> ManagedNexoraAPI:
    """Gunicorn application-factory entry point."""
    return create_app_from_environment()
