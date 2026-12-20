"""Fail-closed process entry point for a tenant-scoped PostgreSQL outbox worker."""

from __future__ import annotations

import importlib
import json
import logging
import math
import os
import re
import signal
import shlex
from collections.abc import Mapping
from pathlib import Path
from threading import Event
from typing import Any, Callable
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

from nexora.runtime.paper_execution import PostgresOutboxWorker, WorkerUnavailable

_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _required(environ: Mapping[str, str], name: str) -> str:
    value = environ.get(name)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} is required")
    return value.strip()


def _positive_int(environ: Mapping[str, str], name: str, default: int,
                  *, maximum: int) -> int:
    raw = environ.get(name)
    if raw is None:
        return default
    try:
        value = int(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be an integer") from exc
    if not 1 <= value <= maximum:
        raise ValueError(f"{name} must be between 1 and {maximum}")
    return value


def _positive_float(environ: Mapping[str, str], name: str, default: float,
                    *, maximum: float = 86_400.0) -> float:
    raw = environ.get(name)
    if raw is None:
        return default
    try:
        value = float(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a number") from exc
    if not math.isfinite(value) or not 0 < value <= maximum:
        raise ValueError(f"{name} must be finite and between 0 and {maximum}")
    return value


def load_handler_factory(spec: str) -> Callable[[], Mapping[str, Callable[..., Any]]]:
    """Load an application-owned handler factory only from the nexora package."""
    if not isinstance(spec, str) or spec.count(":") != 1:
        raise ValueError("NEXORA_WORKER_HANDLER_FACTORY must use package.module:factory")
    module_name, attribute = spec.split(":", 1)
    if (not module_name.startswith("nexora.")
            or not all(_IDENTIFIER.fullmatch(part) for part in module_name.split("."))
            or not _IDENTIFIER.fullmatch(attribute)):
        raise ValueError("handler factory must be a valid nexora.* module reference")
    module = importlib.import_module(module_name)
    factory = getattr(module, attribute, None)
    if not callable(factory):
        raise ValueError("configured handler factory is not callable")
    return factory


def _validate_secure_dsn(dsn: str) -> None:
    """Require verified server identity and an explicit trusted CA for worker DB links."""
    if not isinstance(dsn, str) or not dsn.strip():
        raise ValueError("worker PostgreSQL DSN is required")
    parameters: dict[str, str] = {}
    if dsn.startswith(("postgresql://", "postgres://")):
        parsed = urlsplit(dsn)
        if parsed.scheme not in {"postgresql", "postgres"} or not parsed.hostname:
            raise ValueError("worker PostgreSQL URI must include a database host")
        parameters["host"] = parsed.hostname
        query = parse_qs(parsed.query, keep_blank_values=True, strict_parsing=False)
        for key in ("sslmode", "sslrootcert"):
            values = query.get(key, [])
            if len(values) > 1:
                raise ValueError(f"worker PostgreSQL DSN must contain only one {key}")
            if values:
                parameters[key] = values[0]
    else:
        try:
            tokens = shlex.split(dsn, posix=True)
        except ValueError as exc:
            raise ValueError("worker PostgreSQL keyword DSN is malformed") from exc
        for token in tokens:
            if "=" not in token:
                raise ValueError("worker PostgreSQL keyword DSN is malformed")
            key, value = token.split("=", 1)
            if key in parameters:
                raise ValueError(f"worker PostgreSQL DSN repeats {key}")
            parameters[key] = value
        if not parameters.get("host"):
            raise ValueError("worker PostgreSQL DSN must include a database host")
    if parameters.get("sslmode") != "verify-full":
        raise ValueError("worker PostgreSQL DSN must set sslmode=verify-full")
    if not parameters.get("sslrootcert"):
        raise ValueError("worker PostgreSQL DSN must provide an explicit sslrootcert")

def _postgres_connection_factory(dsn: str, role_name: str) -> Callable[[], Any]:
    _validate_secure_dsn(dsn)

    def connect():
        try:
            import psycopg
            from psycopg import sql
        except ImportError as exc:
            raise RuntimeError("psycopg is required to start the NEXORA worker") from exc
        connection = psycopg.connect(
            dsn, connect_timeout=10, application_name="nexora-outbox-worker"
        )
        try:
            connection.execute(
                sql.SQL("SET ROLE {}").format(sql.Identifier(role_name))
            )
            connection.commit()
            return connection
        except Exception:
            connection.close()
            raise
    return connect


def _validate_tenant_context_environment(environ: Mapping[str, str], worker_id: str) -> None:
    """Fail before polling when the worker cannot establish its least-privilege tenant identity."""
    key_file = environ.get("NEXORA_TENANT_CONTEXT_HMAC_KEY_FILE")
    key_hex = environ.get("NEXORA_TENANT_CONTEXT_HMAC_KEY_HEX")
    if bool(key_file) == bool(key_hex):
        raise ValueError(
            "configure exactly one of NEXORA_TENANT_CONTEXT_HMAC_KEY_FILE or "
            "NEXORA_TENANT_CONTEXT_HMAC_KEY_HEX"
        )
    try:
        raw_key = Path(key_file).read_text(encoding="ascii").strip() if key_file else str(key_hex).strip()
        key = bytes.fromhex(raw_key)
    except (OSError, UnicodeError, ValueError) as exc:
        raise ValueError("tenant context signing key is unavailable or malformed") from exc
    if len(key) < 32:
        raise ValueError("tenant context signing key must contain at least 32 bytes")

    key_id = _required(environ, "NEXORA_TENANT_CONTEXT_KEY_ID")
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,64}", key_id):
        raise ValueError("NEXORA_TENANT_CONTEXT_KEY_ID has an invalid format")
    subject_id = _required(environ, "NEXORA_TENANT_CONTEXT_SUBJECT_ID")
    if subject_id != worker_id:
        raise ValueError("NEXORA_TENANT_CONTEXT_SUBJECT_ID must match NEXORA_WORKER_ID")
    scopes = tuple(sorted({
        scope for scope in environ.get("NEXORA_TENANT_CONTEXT_SCOPES", "").split(",")
        if scope
    }))
    if scopes != ("outbox:worker",):
        raise ValueError("NEXORA_TENANT_CONTEXT_SCOPES must contain only outbox:worker")


def build_worker_from_environment(
    environ: Mapping[str, str] | None = None,
    *,
    connect_factory: Callable[[], Any] | None = None,
    handlers: Mapping[str, Callable[[Any, dict[str, Any]], Any]] | None = None,
) -> tuple[PostgresOutboxWorker, str, dict[str, Any]]:
    """Build a worker without discovering tenants or supplying default handlers."""
    env = os.environ if environ is None else environ
    dsn_value = env.get("NEXORA_WORKER_DSN")
    dsn_file = env.get("NEXORA_WORKER_DSN_FILE")
    if bool(dsn_value) == bool(dsn_file):
        raise ValueError("configure exactly one of NEXORA_WORKER_DSN or NEXORA_WORKER_DSN_FILE")
    dsn = (Path(dsn_file).read_text(encoding="utf-8").strip()
           if dsn_file else str(dsn_value).strip())
    if not dsn:
        raise ValueError("worker PostgreSQL DSN must not be empty")
    _validate_secure_dsn(dsn)
    tenant_raw = _required(env, "NEXORA_WORKER_TENANT_ID")
    try:
        tenant_id = str(UUID(tenant_raw))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ValueError("NEXORA_WORKER_TENANT_ID must be a UUID") from exc

    worker_id = _required(env, "NEXORA_WORKER_ID")
    consumer_name = _required(env, "NEXORA_WORKER_CONSUMER_NAME")
    _validate_tenant_context_environment(env, worker_id)
    role_name = env.get("NEXORA_WORKER_DB_ROLE", "nexora_runtime")
    if role_name != "nexora_runtime":
        raise ValueError("NEXORA_WORKER_DB_ROLE must be nexora_runtime")
    if handlers is None:
        factory = load_handler_factory(_required(env, "NEXORA_WORKER_HANDLER_FACTORY"))
        handlers = factory()
    if not isinstance(handlers, Mapping) or not handlers:
        raise ValueError("handler factory must return a non-empty topic mapping")

    settings = {
        "poll_interval_seconds": _positive_float(env, "NEXORA_WORKER_POLL_INTERVAL_SECONDS", 1.0),
        "batch_limit": _positive_int(env, "NEXORA_WORKER_BATCH_LIMIT", 10, maximum=500),
        "base_backoff_seconds": _positive_float(env, "NEXORA_WORKER_BASE_BACKOFF_SECONDS", 1.0),
        "max_backoff_seconds": _positive_float(env, "NEXORA_WORKER_MAX_BACKOFF_SECONDS", 30.0),
        "max_consecutive_failures": _positive_int(
            env, "NEXORA_WORKER_MAX_CONSECUTIVE_FAILURES", 5, maximum=1000
        ),
    }
    if settings["max_backoff_seconds"] < settings["base_backoff_seconds"]:
        raise ValueError("NEXORA_WORKER_MAX_BACKOFF_SECONDS must be >= base backoff")

    worker = PostgresOutboxWorker(
        connect=connect_factory or _postgres_connection_factory(dsn, role_name),
        worker_id=worker_id,
        consumer_name=consumer_name,
        handlers=handlers,
        lease_seconds=_positive_int(env, "NEXORA_WORKER_LEASE_SECONDS", 30, maximum=86_400),
        max_attempts=_positive_int(env, "NEXORA_WORKER_MAX_ATTEMPTS", 8, maximum=1000),
        retry_delay_seconds=_positive_int(env, "NEXORA_WORKER_RETRY_DELAY_SECONDS", 5, maximum=86_400),
        max_retry_delay_seconds=_positive_int(
            env, "NEXORA_WORKER_MAX_RETRY_DELAY_SECONDS", 300, maximum=86_400
        ),
    )
    if worker.max_retry_delay_seconds < worker.retry_delay_seconds:
        raise ValueError("NEXORA_WORKER_MAX_RETRY_DELAY_SECONDS must be >= retry delay")
    return worker, tenant_id, settings


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logger = logging.getLogger("nexora.worker")

    def emit(event: str, **fields: Any) -> None:
        logger.info(json.dumps({"event": event, **fields}, sort_keys=True, default=str))

    try:
        worker, tenant_id, settings = build_worker_from_environment()
    except Exception as exc:
        emit("worker_configuration_failed", error_type=type(exc).__name__)
        return 2

    stop_event = Event()
    signal.signal(signal.SIGTERM, lambda _signum, _frame: stop_event.set())
    signal.signal(signal.SIGINT, lambda _signum, _frame: stop_event.set())
    emit("worker_started", worker_id=worker.worker_id, tenant_id=tenant_id,
         consumer_name=worker.consumer_name)

    try:
        worker.serve(
            tenant_id=tenant_id,
            stop_event=stop_event,
            **settings,
            on_retry=lambda count, delay, error: emit(
                "worker_degraded", consecutive_failures=count,
                retry_in_seconds=delay, error_type=error,
            ),
            on_recovered=lambda count: emit(
                "worker_recovered", prior_consecutive_failures=count,
            ),
            on_batch_result=lambda result: emit(
                "worker_batch", claimed=result.claimed, delivered=result.delivered,
                retried=result.retried, dead_lettered=result.dead_lettered,
                failure_types=result.failure_types,
            ),
            on_fatal_failure=lambda error: emit(
                "worker_fatal_failure", error_type=error,
            ),
        )
    except WorkerUnavailable:
        emit("worker_restart_budget_exhausted", worker_id=worker.worker_id)
        return 1
    except Exception as exc:
        emit("worker_stopped_with_error", error_type=type(exc).__name__)
        return 1

    emit("worker_stopped", worker_id=worker.worker_id, tenant_id=tenant_id)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
