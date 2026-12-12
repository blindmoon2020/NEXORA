from datetime import datetime, timezone
from threading import Event

import pytest

from nexora.runtime.paper_execution import (
    PostgresOutboxWorker,
    WorkerBatchResult,
    WorkerUnavailable,
)


class RecordingEvent(Event):
    def __init__(self, stop_after_waits=None):
        super().__init__()
        self.delays = []
        self.stop_after_waits = stop_after_waits

    def wait(self, timeout=None):
        self.delays.append(timeout)
        if self.stop_after_waits is not None and len(self.delays) >= self.stop_after_waits:
            self.set()
        return self.is_set()


def make_worker():
    return PostgresOutboxWorker(
        connect=lambda: None,
        worker_id="supervision-test",
        consumer_name="supervision-test",
        handlers={"paper.fill": lambda connection, payload: None},
        retry_delay_seconds=1,
        max_retry_delay_seconds=4,
    )


def test_supervisor_restarts_transient_failures_with_capped_exponential_backoff():
    worker = make_worker()
    stop = RecordingEvent()
    calls = []

    def run_once(**kwargs):
        calls.append(kwargs)
        if len(calls) in (1, 2, 4):
            raise OSError("transient PostgreSQL connection failure")
        if len(calls) == 5:
            stop.set()
        return WorkerBatchResult(claimed=1, delivered=1, retried=0, dead_lettered=0)

    worker.run_once = run_once
    worker.serve_supervised(
        tenant_id="tenant-a",
        stop_event=stop,
        base_backoff_seconds=1,
        max_backoff_seconds=4,
        max_consecutive_failures=5,
    )

    assert len(calls) == 5
    assert stop.delays == [1.0, 2.0, 1.0]


def test_supervisor_stops_after_bounded_consecutive_infrastructure_failures():
    worker = make_worker()
    stop = RecordingEvent()
    calls = []

    def run_once(**kwargs):
        calls.append(kwargs)
        raise OSError("database unavailable")

    worker.run_once = run_once
    with pytest.raises(WorkerUnavailable, match="3 consecutive"):
        worker.serve_supervised(
            tenant_id="tenant-a",
            stop_event=stop,
            base_backoff_seconds=0.5,
            max_backoff_seconds=1,
            max_consecutive_failures=3,
        )

    assert len(calls) == 3
    assert stop.delays == [0.5, 1.0]


def test_supervisor_never_retries_worker_privilege_or_configuration_failures():
    worker = make_worker()
    stop = RecordingEvent()
    calls = []

    def run_once(**kwargs):
        calls.append(kwargs)
        raise PermissionError("worker role violates least privilege")

    worker.run_once = run_once
    with pytest.raises(PermissionError, match="least privilege"):
        worker.serve_supervised(tenant_id="tenant-a", stop_event=stop)

    assert len(calls) == 1
    assert stop.delays == []


def test_supervisor_validates_backoff_and_failure_budget():
    worker = make_worker()
    stop = RecordingEvent()
    with pytest.raises(ValueError, match="max_backoff_seconds"):
        worker.serve_supervised(
            tenant_id="tenant-a", stop_event=stop,
            base_backoff_seconds=2, max_backoff_seconds=1,
        )
    with pytest.raises(ValueError, match="max_consecutive_failures"):
        worker.serve_supervised(
            tenant_id="tenant-a", stop_event=stop,
            max_consecutive_failures=0,
        )
    with pytest.raises(ValueError, match="max_consecutive_failures"):
        worker.serve_supervised(
            tenant_id="tenant-a", stop_event=stop,
            max_consecutive_failures=1001,
        )


def test_retry_delay_is_exponential_and_capped():
    worker = make_worker()
    now = datetime(2026, 12, 12, tzinfo=timezone.utc)

    assert worker._retry_at(now, 1).timestamp() - now.timestamp() == 1
    assert worker._retry_at(now, 2).timestamp() - now.timestamp() == 2
    assert worker._retry_at(now, 3).timestamp() - now.timestamp() == 4
    assert worker._retry_at(now, 50).timestamp() - now.timestamp() == 4


def test_public_serve_entrypoint_uses_supervision_and_interruptible_waits():
    worker = make_worker()
    stop = RecordingEvent()
    calls = []

    def run_once(**kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            raise OSError("database temporarily unavailable")
        stop.set()
        return WorkerBatchResult(claimed=1, delivered=1, retried=0, dead_lettered=0)

    worker.run_once = run_once
    worker.serve(
        tenant_id="tenant-a",
        stop_event=stop,
        base_backoff_seconds=0.25,
        max_backoff_seconds=1,
    )

    assert len(calls) == 2
    assert stop.delays == [0.25]


def test_graceful_stop_finishes_current_batch_and_starts_no_new_batch():
    from threading import Thread

    worker = make_worker()
    stop = Event()
    started = Event()
    finish_batch = Event()
    calls = []

    def run_once(**kwargs):
        calls.append(kwargs)
        started.set()
        assert finish_batch.wait(timeout=5)
        return WorkerBatchResult(claimed=1, delivered=1, retried=0, dead_lettered=0)

    worker.run_once = run_once
    thread = Thread(
        target=worker.serve,
        kwargs={"tenant_id": "tenant-a", "stop_event": stop},
        daemon=True,
    )
    thread.start()
    assert started.wait(timeout=5)
    stop.set()
    finish_batch.set()
    thread.join(timeout=5)

    assert not thread.is_alive()
    assert len(calls) == 1


def test_worker_rejects_unbounded_or_ambiguous_runtime_configuration():
    with pytest.raises(ValueError, match="max_attempts"):
        PostgresOutboxWorker(
            connect=lambda: None, worker_id="worker", consumer_name="consumer",
            handlers={"paper.fill": lambda connection, payload: None},
            max_attempts=1001,
        )
    with pytest.raises(ValueError, match="lease_seconds"):
        PostgresOutboxWorker(
            connect=lambda: None, worker_id="worker", consumer_name="consumer",
            handlers={"paper.fill": lambda connection, payload: None},
            lease_seconds=86_401,
        )
    with pytest.raises(ValueError, match="max_retry_delay_seconds"):
        PostgresOutboxWorker(
            connect=lambda: None, worker_id="worker", consumer_name="consumer",
            handlers={"paper.fill": lambda connection, payload: None},
            max_retry_delay_seconds=86_401,
        )
    with pytest.raises(ValueError, match="normalized topic"):
        PostgresOutboxWorker(
            connect=lambda: None, worker_id="worker", consumer_name="consumer",
            handlers={" paper.fill": lambda connection, payload: None},
        )


def test_worker_rejects_non_finite_supervision_timers_and_invalid_batch_before_connect():
    worker = make_worker()
    stop = Event()
    with pytest.raises(ValueError, match="finite and between"):
        worker.serve_supervised(
            tenant_id="tenant-a", stop_event=stop, base_backoff_seconds=float("nan")
        )
    with pytest.raises(ValueError, match="finite and between"):
        worker.serve_supervised(
            tenant_id="tenant-a", stop_event=stop, max_backoff_seconds=float("inf")
        )
    with pytest.raises(ValueError, match="limit"):
        worker.run_once(
            tenant_id="tenant-a", now=datetime(2026, 12, 12, tzinfo=timezone.utc),
            limit=0,
        )


def test_supervisor_emits_degraded_recovered_and_batch_callbacks():
    worker = make_worker()
    stop = RecordingEvent()
    calls = []
    retries = []
    recoveries = []
    batches = []

    def run_once(**kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            raise OSError("connection reset")
        stop.set()
        return WorkerBatchResult(claimed=2, delivered=1, retried=1, dead_lettered=0)

    worker.run_once = run_once
    worker.serve(
        tenant_id="tenant-a",
        stop_event=stop,
        base_backoff_seconds=0.25,
        max_backoff_seconds=1,
        on_retry=lambda count, delay, error: retries.append((count, delay, error)),
        on_recovered=lambda count: recoveries.append(count),
        on_batch_result=batches.append,
    )

    assert retries == [(1, 0.25, "OSError")]
    assert recoveries == [1]
    assert len(batches) == 1
    assert (batches[0].claimed, batches[0].delivered, batches[0].retried) == (2, 1, 1)


def test_supervisor_emits_fatal_callback_without_retrying_privilege_errors():
    worker = make_worker()
    stop = Event()
    fatal = []

    def run_once(**kwargs):
        raise PermissionError("worker role has invalid privileges")

    worker.run_once = run_once
    with pytest.raises(PermissionError):
        worker.serve(
            tenant_id="tenant-a", stop_event=stop,
            on_fatal_failure=fatal.append,
        )

    assert fatal == ["PermissionError"]
