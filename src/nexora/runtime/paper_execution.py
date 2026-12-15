"""Explicit composition root and supervised PostgreSQL paper outbox worker.

This module is paper-only. It never creates a broker client, live execution
adapter, or external side effect. Outbox handlers must perform database-local
writes on the supplied connection; delivery remains at-least-once.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import math
from threading import Event
from typing import Any, Callable, Mapping

from nexora.data.gateway import DataGateway, MarketDataProvider
from nexora.execution.postgres_approval import PostgresApprovalStore
from nexora.execution.postgres_outbox import (
    OutboxLease,
    PermanentEventError,
    acknowledge,
    claim,
    consume_once,
    reject,
)
from nexora.execution.postgres_reconciliation import PostgresPaperReconciliation
from nexora.execution.postgres_store import PostgresPaperOrderStore
from nexora.execution.workflow import PostgresPaperExecutionWorkflow
from nexora.operations.postgres import PostgresOperationsStore
from nexora.risk import RiskGate
from nexora.security.approval import ApprovalSignatureVerifier
from nexora.security.identity import AuthenticationBoundary
from nexora.storage.postgres import PostgresTenantDatabase


@dataclass(frozen=True, slots=True)
class PaperExecutionRuntime:
    """One shared authenticated database boundary for all paper services."""

    database: PostgresTenantDatabase
    approvals: PostgresApprovalStore
    orders: PostgresPaperOrderStore
    operations: PostgresOperationsStore
    reconciliation: PostgresPaperReconciliation
    workflow: PostgresPaperExecutionWorkflow


def build_paper_execution_runtime(
    *,
    pool: Any,
    authentication: AuthenticationBoundary,
    risk_gate: RiskGate,
    approval_verifier: ApprovalSignatureVerifier,
    tenant_context_signing_key: bytes,
    tenant_context_key_id: str,
    statement_timeout_ms: int = 15_000,
    lock_timeout_ms: int = 3_000,
    idle_transaction_timeout_ms: int = 10_000,
) -> PaperExecutionRuntime:
    """Build the paper-only runtime; never applies migrations or grants privileges."""
    if not isinstance(authentication, AuthenticationBoundary):
        raise TypeError("trusted AuthenticationBoundary is required")
    if risk_gate is None or not callable(getattr(risk_gate, "evaluate", None)):
        raise TypeError("configured RiskGate is required")
    if approval_verifier is None or not callable(getattr(approval_verifier, "verify", None)):
        raise TypeError("trusted approval signature verifier is required")

    database = PostgresTenantDatabase(
        pool=pool,
        authentication=authentication,
        tenant_context_signing_key=tenant_context_signing_key,
        tenant_context_key_id=tenant_context_key_id,
        statement_timeout_ms=statement_timeout_ms,
        lock_timeout_ms=lock_timeout_ms,
        idle_transaction_timeout_ms=idle_transaction_timeout_ms,
    )
    approvals = PostgresApprovalStore(database, verifier=approval_verifier)
    orders = PostgresPaperOrderStore(database)
    operations = PostgresOperationsStore(database)
    reconciliation = PostgresPaperReconciliation(database)
    workflow = PostgresPaperExecutionWorkflow(
        risk_gate,
        order_store=orders,
        approval_store=approvals,
        approval_verifier=approval_verifier,
        kill_switch=operations,
    )
    return PaperExecutionRuntime(
        database=database,
        approvals=approvals,
        orders=orders,
        operations=operations,
        reconciliation=reconciliation,
        workflow=workflow,
    )


def build_data_gateway(
    provider: MarketDataProvider, *, source: str, max_age_seconds: int
) -> DataGateway:
    """Construct the fail-closed in-process market-data gateway."""
    return DataGateway(provider, source=source, max_age_seconds=max_age_seconds)


@dataclass(frozen=True, slots=True)
class WorkerBatchResult:
    claimed: int
    delivered: int
    retried: int
    dead_lettered: int
    failure_types: tuple[str, ...] = ()


class WorkerUnavailable(RuntimeError):
    """The worker exhausted its bounded transient-failure restart budget."""


class PostgresOutboxWorker:
    """Supervised per-tenant worker for DB-local outbox consumers.

    The connection factory must return a fresh connection configured with the
    deployment's least-privilege NOBYPASSRLS worker role. The worker does not
    discover tenants, apply migrations, grant roles, or contact external systems.
    """

    def __init__(
        self,
        *,
        connect: Callable[[], Any],
        worker_id: str,
        consumer_name: str,
        handlers: Mapping[str, Callable[[Any, dict[str, Any]], Any]],
        lease_seconds: int = 30,
        max_attempts: int = 8,
        retry_delay_seconds: int = 5,
        max_retry_delay_seconds: int = 300,
    ) -> None:
        if not callable(connect):
            raise TypeError("connection factory is required")
        if not isinstance(worker_id, str) or not worker_id.strip() or worker_id != worker_id.strip():
            raise ValueError("worker_id must be a normalized non-empty string")
        if not isinstance(consumer_name, str) or not consumer_name.strip() or consumer_name != consumer_name.strip():
            raise ValueError("consumer_name must be a normalized non-empty string")
        if len(worker_id) > 120 or len(consumer_name) > 120:
            raise ValueError("worker_id and consumer_name must not exceed 120 characters")
        if not isinstance(handlers, Mapping) or not handlers:
            raise ValueError("at least one DB-local topic handler is required")
        if any(not isinstance(k, str) or not k.strip() or k != k.strip()
               or len(k) > 200 or not callable(v) for k, v in handlers.items()):
            raise ValueError("every handler requires a normalized topic and callable")
        for name, value in (
            ("lease_seconds", lease_seconds),
            ("max_attempts", max_attempts),
            ("retry_delay_seconds", retry_delay_seconds),
        ):
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f"{name} must be a positive integer")
        if lease_seconds > 86_400:
            raise ValueError("lease_seconds must not exceed 86400")
        if max_attempts > 1000:
            raise ValueError("max_attempts must not exceed 1000")
        if retry_delay_seconds > 86_400:
            raise ValueError("retry_delay_seconds must not exceed 86400")
        self._connect = connect
        self.worker_id = worker_id
        self.consumer_name = consumer_name
        self.handlers = dict(handlers)
        self.lease_seconds = lease_seconds
        self.max_attempts = max_attempts
        if (isinstance(max_retry_delay_seconds, bool)
                or not isinstance(max_retry_delay_seconds, int)
                or max_retry_delay_seconds < retry_delay_seconds
                or max_retry_delay_seconds > 86_400):
            raise ValueError("max_retry_delay_seconds must be between retry_delay_seconds and 86400")
        self.retry_delay_seconds = retry_delay_seconds
        self.max_retry_delay_seconds = max_retry_delay_seconds

    def _retry_at(self, now: datetime, attempts: int) -> datetime:
        """Deterministic capped exponential backoff; attempts are 1-based."""
        exponent = min(max(attempts - 1, 0), 30)
        delay = min(self.retry_delay_seconds * (2 ** exponent),
                    self.max_retry_delay_seconds)
        return now + timedelta(seconds=delay)

    def _connection(self):
        connection = self._connect()
        if not callable(getattr(connection, "transaction", None)):
            raise TypeError("connection factory must return a transactional PostgreSQL connection")
        try:
            role = connection.execute(
                """SELECT r.rolsuper, r.rolbypassrls, r.rolinherit,
                          (SELECT count(*) FROM pg_auth_members m WHERE m.member=r.oid),
                          (SELECT count(*) FROM pg_class c
                           JOIN pg_namespace n ON n.oid=c.relnamespace
                           WHERE n.nspname='nexora'
                             AND EXISTS (
                               SELECT 1 FROM pg_attribute a
                               WHERE a.attrelid=c.oid AND a.attname='tenant_id'
                                 AND a.attnum>0 AND NOT a.attisdropped
                             )
                             AND pg_get_userbyid(c.relowner)=current_user)
                   FROM pg_roles r WHERE r.rolname=current_user"""
            ).fetchone()
            if role is None or role != (False, False, False, 0, 0):
                raise PermissionError(
                    "worker requires a non-superuser NOBYPASSRLS NOINHERIT role "
                    "with no role memberships and no tenant-table ownership"
                )
        except Exception:
            connection.close()
            raise
        # Commit any authentication/SET ROLE bootstrap transaction so the
        # following transaction() context is the real outer transaction.
        connection.commit()
        return connection

    def run_once(
        self, *, tenant_id: str, now: datetime, limit: int = 10
    ) -> WorkerBatchResult:
        if not isinstance(tenant_id, str) or not tenant_id.strip() or tenant_id != tenant_id.strip():
            raise ValueError("tenant_id must be normalized and non-empty")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 500:
            raise ValueError("limit must be between 1 and 500")
        if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("now must be timezone-aware")
        now = now.astimezone(timezone.utc)

        connection = self._connection()
        try:
            with connection.transaction():
                leases = claim(
                    connection,
                    tenant_id=tenant_id,
                    worker_id=self.worker_id,
                    now=now,
                    lease_seconds=self.lease_seconds,
                    limit=limit,
                )
        finally:
            connection.close()

        delivered = retried = dead = 0
        failure_types: list[str] = []
        for lease in leases:
            handler = self.handlers.get(lease.topic)
            connection = self._connection()
            try:
                if handler is None:
                    with connection.transaction():
                        state = reject(
                            connection,
                            lease,
                            now=now,
                            retry_at=self._retry_at(now, lease.attempts),
                            max_attempts=self.max_attempts,
                            reason_code="unsupported_topic",
                        )
                    if state == "dead":
                        dead += 1
                    else:
                        retried += 1
                    continue

                with connection.transaction():
                    consume_once(
                        connection,
                        lease,
                        consumer_name=self.consumer_name,
                        now=now,
                        handler=handler,
                    )
                    acknowledge(connection, lease, now=now)
                delivered += 1
            except Exception as exc:
                failure_types.append(type(exc).__name__)
                # The handler's writes and inbox row roll back together. The
                # lease is then released for bounded retry/dead-letter handling.
                try:
                    with connection.transaction():
                        permanent = isinstance(exc, PermanentEventError)
                        state = reject(
                            connection,
                            lease,
                            now=now,
                            retry_at=self._retry_at(now, lease.attempts),
                            max_attempts=lease.attempts if permanent else self.max_attempts,
                            reason_code="invalid_event" if permanent else "handler_failure",
                        )
                    if state == "dead":
                        dead += 1
                    else:
                        retried += 1
                except Exception as exc:
                    failure_types.append(type(exc).__name__)
                    # A lost/expired lease is intentionally not force-released.
                    retried += 1
            finally:
                connection.close()

        return WorkerBatchResult(
            claimed=len(leases),
            delivered=delivered,
            retried=retried,
            dead_lettered=dead,
            failure_types=tuple(failure_types),
        )

    def serve(
        self,
        *,
        tenant_id: str,
        stop_event: Event,
        poll_interval_seconds: float = 1.0,
        batch_limit: int = 10,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
        sleeper: Callable[[float], None] | None = None,
        base_backoff_seconds: float = 1.0,
        max_backoff_seconds: float = 30.0,
        max_consecutive_failures: int = 5,
        on_retry: Callable[[int, float, str], None] | None = None,
        on_recovered: Callable[[int], None] | None = None,
        on_batch_result: Callable[[WorkerBatchResult], None] | None = None,
        on_fatal_failure: Callable[[str], None] | None = None,
    ) -> None:
        """Run the supervised worker until stopped.

        A custom sleeper is retained as a deterministic test seam. Normal
        operation uses Event.wait so SIGTERM-triggered stops interrupt waits.
        """
        if not isinstance(stop_event, Event):
            raise TypeError("threading.Event stop_event is required")
        if sleeper is not None and not callable(sleeper):
            raise TypeError("sleeper must be callable")
        waiter = stop_event.wait if sleeper is None else (
            lambda delay: (sleeper(float(delay)), stop_event.is_set())[1]
        )
        self.serve_supervised(
            tenant_id=tenant_id,
            stop_event=stop_event,
            poll_interval_seconds=poll_interval_seconds,
            batch_limit=batch_limit,
            clock=clock,
            base_backoff_seconds=base_backoff_seconds,
            max_backoff_seconds=max_backoff_seconds,
            max_consecutive_failures=max_consecutive_failures,
            waiter=waiter,
            on_retry=on_retry,
            on_recovered=on_recovered,
            on_batch_result=on_batch_result,
            on_fatal_failure=on_fatal_failure,
        )

    def serve_supervised(
        self,
        *,
        tenant_id: str,
        stop_event: Event,
        poll_interval_seconds: float = 1.0,
        batch_limit: int = 10,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
        base_backoff_seconds: float = 1.0,
        max_backoff_seconds: float = 30.0,
        max_consecutive_failures: int = 5,
        waiter: Callable[[float], bool] | None = None,
        on_retry: Callable[[int, float, str], None] | None = None,
        on_recovered: Callable[[int], None] | None = None,
        on_batch_result: Callable[[WorkerBatchResult], None] | None = None,
        on_fatal_failure: Callable[[str], None] | None = None,
    ) -> None:
        """Restart after transient infrastructure failures with bounded backoff.

        Configuration and worker-role failures are fatal and are never retried.
        A successful poll resets the consecutive-failure counter. Waiting is
        interruptible so SIGTERM handlers can request a prompt graceful stop.
        """
        if not isinstance(stop_event, Event):
            raise TypeError("threading.Event stop_event is required")
        if not isinstance(tenant_id, str) or not tenant_id.strip() or tenant_id != tenant_id.strip():
            raise ValueError("tenant_id must be normalized and non-empty")
        if isinstance(batch_limit, bool) or not isinstance(batch_limit, int) or not 1 <= batch_limit <= 500:
            raise ValueError("batch_limit must be between 1 and 500")
        for name, value in (("poll_interval_seconds", poll_interval_seconds),
                            ("base_backoff_seconds", base_backoff_seconds),
                            ("max_backoff_seconds", max_backoff_seconds)):
            if (isinstance(value, bool) or not isinstance(value, (int, float))
                    or not math.isfinite(float(value)) or not 0 < value <= 86_400):
                raise ValueError(f"{name} must be finite and between 0 and 86400")
        if max_backoff_seconds < base_backoff_seconds:
            raise ValueError("max_backoff_seconds must be >= base_backoff_seconds")
        if (isinstance(max_consecutive_failures, bool)
                or not isinstance(max_consecutive_failures, int)
                or not 1 <= max_consecutive_failures <= 1000):
            raise ValueError("max_consecutive_failures must be between 1 and 1000")

        if waiter is not None and not callable(waiter):
            raise TypeError("waiter must be callable")
        for name, callback in (
            ("on_retry", on_retry), ("on_recovered", on_recovered),
            ("on_batch_result", on_batch_result), ("on_fatal_failure", on_fatal_failure),
        ):
            if callback is not None and not callable(callback):
                raise TypeError(f"{name} must be callable")
        wait_for = waiter or stop_event.wait

        failures = 0
        while not stop_event.is_set():
            try:
                result = self.run_once(
                    tenant_id=tenant_id, now=clock(), limit=batch_limit
                )
            except (TypeError, ValueError, PermissionError) as exc:
                # Invalid configuration, bad inputs and privilege failures
                # require operator intervention; retrying could hide a breach.
                if on_fatal_failure is not None:
                    on_fatal_failure(type(exc).__name__)
                raise
            except Exception as exc:
                failures += 1
                if failures >= max_consecutive_failures:
                    if on_fatal_failure is not None:
                        on_fatal_failure(type(exc).__name__)
                    raise WorkerUnavailable(
                        f"worker exhausted {failures} consecutive infrastructure failures"
                    ) from exc
                delay = min(base_backoff_seconds * (2 ** min(failures - 1, 30)),
                            max_backoff_seconds)
                if on_retry is not None:
                    on_retry(failures, float(delay), type(exc).__name__)
                if wait_for(float(delay)):
                    return
                continue

            if failures and on_recovered is not None:
                on_recovered(failures)
            failures = 0
            if on_batch_result is not None:
                on_batch_result(result)
            if result.claimed == 0 and wait_for(float(poll_interval_seconds)):
                return
