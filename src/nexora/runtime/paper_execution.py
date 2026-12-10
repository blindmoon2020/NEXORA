"""Explicit composition root and supervised PostgreSQL paper outbox worker.

This module is paper-only. It never creates a broker client, live execution
adapter, or external side effect. Outbox handlers must perform database-local
writes on the supplied connection; delivery remains at-least-once.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from threading import Event
from time import sleep
from typing import Any, Callable, Mapping

from nexora.data.gateway import DataGateway, MarketDataProvider
from nexora.execution.postgres_approval import PostgresApprovalStore
from nexora.execution.postgres_outbox import (
    OutboxLease,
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
    ) -> None:
        if not callable(connect):
            raise TypeError("connection factory is required")
        if not isinstance(worker_id, str) or not worker_id.strip() or worker_id != worker_id.strip():
            raise ValueError("worker_id must be a normalized non-empty string")
        if not isinstance(consumer_name, str) or not consumer_name.strip() or consumer_name != consumer_name.strip():
            raise ValueError("consumer_name must be a normalized non-empty string")
        if not isinstance(handlers, Mapping) or not handlers:
            raise ValueError("at least one DB-local topic handler is required")
        if any(not isinstance(k, str) or not k.strip() or not callable(v) for k, v in handlers.items()):
            raise ValueError("every handler requires a topic and callable")
        for name, value in (
            ("lease_seconds", lease_seconds),
            ("max_attempts", max_attempts),
            ("retry_delay_seconds", retry_delay_seconds),
        ):
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f"{name} must be a positive integer")
        self._connect = connect
        self.worker_id = worker_id
        self.consumer_name = consumer_name
        self.handlers = dict(handlers)
        self.lease_seconds = lease_seconds
        self.max_attempts = max_attempts
        self.retry_delay_seconds = retry_delay_seconds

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
        if not isinstance(tenant_id, str) or not tenant_id.strip():
            raise ValueError("tenant_id is required")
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
                            retry_at=now + timedelta(seconds=self.retry_delay_seconds),
                            max_attempts=self.max_attempts,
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
                        state = reject(
                            connection,
                            lease,
                            now=now,
                            retry_at=now + timedelta(seconds=self.retry_delay_seconds),
                            max_attempts=self.max_attempts,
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
        sleeper: Callable[[float], None] = sleep,
    ) -> None:
        """Run until stopped; process termination leaves leases to expire/reclaim."""
        if not isinstance(stop_event, Event):
            raise TypeError("threading.Event stop_event is required")
        if (isinstance(poll_interval_seconds, bool)
                or not isinstance(poll_interval_seconds, (int, float))
                or poll_interval_seconds <= 0):
            raise ValueError("poll_interval_seconds must be positive")
        while not stop_event.is_set():
            result = self.run_once(
                tenant_id=tenant_id, now=clock(), limit=batch_limit
            )
            if result.claimed == 0:
                sleeper(float(poll_interval_seconds))
