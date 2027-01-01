"""Pytest instrumentation for real PostgreSQL outbox recovery evidence."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import threading
import time
from typing import Any

import pytest

_LOCK = threading.RLock()
_CURRENT_TEST = threading.local()
_STATE: dict[str, Any] = {}
_ACTIVE_BENCHMARKS = 0
_ACTIVE_TEST_NODEID = ""

# Expected exceptions are whitelisted by both concrete exception type and the
# exact test case that asserts the negative path. Unknown exceptions remain
# operational errors even when they happen in a test whose name sounds like
# recovery or fault injection.
_EXPECTED_NEGATIVE_PATHS: dict[str, frozenset[str]] = {
    "LeaseLost": frozenset({
        "test_expired_worker_lease_is_reclaimed_after_restart_and_old_worker_cannot_ack",
        "test_stale_worker_is_fenced_from_renew_ack_reject_and_consume",
        "test_expired_lease_takeover_is_fenced_under_simultaneous_worker_competition",
    }),
    "PoolTimeout": frozenset({
        "test_connection_pool_exhaustion_times_out_and_recovers_cleanly",
        "test_connection_pool_exhaustion_times_out_and_recovers_without_leaking_checkout",
    }),
    "OutboxConflict": frozenset({
        "test_enqueue_is_atomic_and_idempotent_with_conflict_detection",
    }),
    "RuntimeError": frozenset({
        "test_supervised_outbox_worker_rolls_back_handler_failure_and_releases_for_retry",
        "test_worker_exponential_backoff_and_dead_letter_on_real_postgres",
    }),
    "PermissionError": frozenset({
        "test_outbox_worker_state_changes_require_worker_scope_and_subject_binding",
        "test_worker_claim_rejects_identity_mismatch_with_existing_signed_context",
    }),
    "PermanentEventError": frozenset({
        "test_paper_fill_handler_missing_source_is_quarantined_immediately_in_postgres",
        "test_all_four_paper_topics_reject_forged_cross_tenant_source_references",
    }),
}


def _is_expected_negative_path(exception_type: str, test_nodeid: str) -> bool:
    case_name = test_nodeid.rsplit("::", 1)[-1].split("[", 1)[0]
    return case_name in _EXPECTED_NEGATIVE_PATHS.get(exception_type, frozenset())


def _reset() -> None:
    global _STATE
    _STATE = {
        "started_monotonic_ns": time.monotonic_ns(),
        "started_at_utc": datetime.now(timezone.utc).isoformat(),
        "operation_calls": 0, "operational_errors": 0,
        "expected_negative_path_outcomes": 0, "test_failures": 0,
        "successful_acknowledgements": 0, "benchmark_successful_events": 0,
        "retry_count": 0, "lease_takeovers": 0, "replay_count": 0,
        "enqueue_duplicate_suppression": 0, "inbox_duplicate_suppression": 0,
        "operation_latency_ms": [], "event_latency_ms": [], "pool_wait_ms": [],
        "pool_wait_timeouts": 0, "claim_started_ns": {},
        "benchmark_test_durations_seconds": [], "worker_counts": set(),
        "test_outcomes": {},
        "error_class_counts": {}, "error_test_counts": {}, "error_samples": [],
    }


def _test_name() -> str:
    return _ACTIVE_TEST_NODEID or getattr(_CURRENT_TEST, "nodeid", "") or ""


def _is_benchmark(name: str | None = None) -> bool:
    value = name if name is not None else _test_name()
    if (
        "test_worker_pool_capacity_matrix_claims_and_applies_each_event_once" in value
        or "test_worker_pool_sustained_soak_with_concurrent_producer_and_four_tenants" in value
    ):
        return True
    with _LOCK:
        return _ACTIVE_BENCHMARKS > 0


def _lease_key(lease: Any) -> tuple[str, str, str]:
    return (
        str(getattr(lease, "tenant_id", "")),
        str(getattr(lease, "event_id", "")),
        str(getattr(lease, "lease_token", "")),
    )


def _record_operation(started_ns: int, error: BaseException | None = None) -> None:
    elapsed = (time.monotonic_ns() - started_ns) / 1_000_000
    with _LOCK:
        _STATE["operation_calls"] += 1
        _STATE["operation_latency_ms"].append(elapsed)
        if error is not None:
            error_name = type(error).__name__
            test_name = _test_name()
            _STATE["error_class_counts"][error_name] = _STATE["error_class_counts"].get(error_name, 0) + 1
            test_key = test_name.rsplit("::", 1)[-1] if test_name else "<worker-context-unavailable>"
            _STATE["error_test_counts"][test_key] = _STATE["error_test_counts"].get(test_key, 0) + 1
            if len(_STATE["error_samples"]) < 50:
                _STATE["error_samples"].append({
                    "exception_type": error_name,
                    "test": test_key,
                    "thread": threading.current_thread().name,
                })
            if _is_expected_negative_path(error_name, test_name):
                _STATE["expected_negative_path_outcomes"] += 1
            else:
                _STATE["operational_errors"] += 1


def _wrap_outbox_function(module: Any, name: str) -> None:
    original = getattr(module, name)

    def measured(*args: Any, **kwargs: Any) -> Any:
        started = time.monotonic_ns()
        error: BaseException | None = None
        try:
            result = original(*args, **kwargs)
        except BaseException as exc:
            error = exc
            raise
        finally:
            _record_operation(started, error)

        test_name = _test_name()
        if name == "enqueue" and result is False:
            with _LOCK:
                _STATE["enqueue_duplicate_suppression"] += 1
        elif name == "claim":
            with _LOCK:
                for lease in result or ():
                    if _is_benchmark(test_name):
                        _STATE["claim_started_ns"][_lease_key(lease)] = (
                            time.monotonic_ns(), "active-benchmark"
                        )
                    if int(getattr(lease, "attempts", 0)) > 1:
                        _STATE["lease_takeovers"] += 1
        elif name == "consume_once":
            applied = bool(result[0]) if isinstance(result, tuple) and result else True
            if not applied:
                with _LOCK:
                    _STATE["replay_count"] += 1
                    _STATE["inbox_duplicate_suppression"] += 1
        elif name == "reject" and result == "pending":
            with _LOCK:
                _STATE["retry_count"] += 1
        elif name == "acknowledge":
            lease = args[1] if len(args) > 1 else kwargs.get("lease")
            if lease is not None:
                key = _lease_key(lease)
                with _LOCK:
                    _STATE["successful_acknowledgements"] += 1
                    claimed = _STATE["claim_started_ns"].pop(key, None)
                    if claimed is not None:
                        started_ns, claim_test = claimed
                        if _is_benchmark(test_name) and claim_test == "active-benchmark":
                            _STATE["event_latency_ms"].append(
                                (time.monotonic_ns() - started_ns) / 1_000_000
                            )
                            _STATE["benchmark_successful_events"] += 1
        return result

    setattr(module, name, measured)


def pytest_configure(config: Any) -> None:
    _reset()
    try:
        from nexora.execution import postgres_outbox
        for function_name in ("enqueue", "claim", "consume_once", "acknowledge", "reject"):
            _wrap_outbox_function(postgres_outbox, function_name)
    except ImportError:
        pass

    try:
        from psycopg_pool import ConnectionPool
        original_getconn = ConnectionPool.getconn

        def measured_getconn(pool: Any, *args: Any, **kwargs: Any) -> Any:
            started = time.monotonic_ns()
            error: BaseException | None = None
            try:
                return original_getconn(pool, *args, **kwargs)
            except BaseException as exc:
                error = exc
                if type(exc).__name__ == "PoolTimeout":
                    with _LOCK:
                        _STATE["pool_wait_timeouts"] += 1
                raise
            finally:
                elapsed = (time.monotonic_ns() - started) / 1_000_000
                with _LOCK:
                    _STATE["pool_wait_ms"].append(elapsed)
                _record_operation(started, error)

        ConnectionPool.getconn = measured_getconn
    except ImportError:
        pass


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_call(item: Any):
    global _ACTIVE_BENCHMARKS, _ACTIVE_TEST_NODEID
    _CURRENT_TEST.nodeid = item.nodeid
    _ACTIVE_TEST_NODEID = item.nodeid
    is_benchmark = _is_benchmark(item.nodeid)
    if is_benchmark:
        with _LOCK:
            _ACTIVE_BENCHMARKS += 1
    started = time.monotonic_ns()
    try:
        yield
    finally:
        elapsed = (time.monotonic_ns() - started) / 1_000_000_000
        with _LOCK:
            if _is_benchmark(item.nodeid):
                _STATE["benchmark_test_durations_seconds"].append(elapsed)
            if "test_worker_pool_capacity_matrix_claims_and_applies_each_event_once" in item.nodeid:
                try:
                    value = int(item.nodeid.rsplit("[", 1)[1].rstrip("]"))
                    _STATE["worker_counts"].add(value)
                except (ValueError, IndexError):
                    pass
            if "test_worker_pool_sustained_soak_with_concurrent_producer_and_four_tenants" in item.nodeid:
                _STATE["worker_counts"].add(8)
        _CURRENT_TEST.nodeid = ""
        _ACTIVE_TEST_NODEID = ""
        if is_benchmark:
            with _LOCK:
                _ACTIVE_BENCHMARKS -= 1


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item: Any, call: Any):
    outcome = yield
    report = outcome.get_result()
    if report.when == "call":
        with _LOCK:
            _STATE["test_outcomes"][item.nodeid] = report.outcome
            if report.failed:
                _STATE["test_failures"] += 1


def _percentile(values: list[float], percentile: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    position = (len(ordered) - 1) * percentile / 100
    lower, upper = math.floor(position), math.ceil(position)
    if lower == upper:
        return round(ordered[lower], 6)
    weight = position - lower
    return round(ordered[lower] * (1 - weight) + ordered[upper] * weight, 6)


def _summary() -> dict[str, Any]:
    duration = (time.monotonic_ns() - _STATE["started_monotonic_ns"]) / 1_000_000_000
    benchmark_duration = sum(_STATE["benchmark_test_durations_seconds"])
    benchmark_events = _STATE["benchmark_successful_events"]
    operation_latencies = _STATE["operation_latency_ms"]
    event_latencies = _STATE["event_latency_ms"]
    pool_waits = _STATE["pool_wait_ms"]
    unexpected_ops = _STATE["operational_errors"]
    expected_negative_paths = _STATE["expected_negative_path_outcomes"]
    test_failures = _STATE["test_failures"]
    total_ops = _STATE["operation_calls"]
    return {
        "schema_version": 3,
        "measurement": {
            "started_at_utc": _STATE["started_at_utc"],
            "duration_seconds": round(duration, 6),
            "benchmark_window_seconds": round(benchmark_duration, 6),
            "benchmark_window_definition": (
                "sum of full PostgreSQL capacity-matrix and concurrent producer/consumer "
                "soak test durations, including setup and assertions"
            ),
            "worker_counts_observed": sorted(_STATE["worker_counts"]),
        },
        "throughput": {
            "successful_events": benchmark_events,
            "events_per_second": round(benchmark_events / benchmark_duration, 6)
            if benchmark_duration > 0 else None,
        },
        "latency_ms": {
            "event_claim_to_ack": {
                "samples": len(event_latencies),
                "p50": _percentile(event_latencies, 50),
                "p95": _percentile(event_latencies, 95),
                "p99": _percentile(event_latencies, 99),
            },
            "instrumented_operation": {
                "samples": len(operation_latencies),
                "p50": _percentile(operation_latencies, 50),
                "p95": _percentile(operation_latencies, 95),
                "p99": _percentile(operation_latencies, 99),
            },
        },
        "errors": {
            "operation_count": total_ops,
            "diagnostics": {
                "by_exception_type": dict(sorted(_STATE["error_class_counts"].items())),
                "by_test": dict(sorted(_STATE["error_test_counts"].items())),
                "samples": list(_STATE["error_samples"]),
            },
            "unexpected_operational_errors": unexpected_ops,
            "operational_error_rate": round(unexpected_ops / total_ops, 8)
            if total_ops else None,
            "expected_negative_path_outcomes": expected_negative_paths,
            "test_failures": test_failures,
            "test_failure_rate": round(
                test_failures / max(1, len(_STATE["test_outcomes"])), 8
            ),
        },
        "connection_pool": {
            "wait_samples": len(pool_waits),
            "wait_ms": {
                "p50": _percentile(pool_waits, 50),
                "p95": _percentile(pool_waits, 95),
                "p99": _percentile(pool_waits, 99),
                "max": round(max(pool_waits), 6) if pool_waits else None,
            },
            "pool_wait_timeouts": _STATE["pool_wait_timeouts"],
        },
        "recovery_counters": {
            "retry_count": _STATE["retry_count"],
            "lease_takeovers": _STATE["lease_takeovers"],
            "replay_count": _STATE["replay_count"],
            "duplicate_suppression": {
                "outbox_enqueue_idempotency": _STATE["enqueue_duplicate_suppression"],
                "inbox_consumer_suppression": _STATE["inbox_duplicate_suppression"],
            },
            "successful_acknowledgements_all_tests": _STATE["successful_acknowledgements"],
        },
        "test_summary": {
            "tests_observed": len(_STATE["test_outcomes"]),
            "passed": sum(value == "passed" for value in _STATE["test_outcomes"].values()),
            "failed": test_failures,
            "test_names": sorted(_STATE["test_outcomes"]),
        },
    }


def pytest_sessionfinish(session: Any, exitstatus: int) -> None:
    path_value = os.getenv("NEXORA_RECOVERY_METRICS_PATH")
    if not path_value:
        return
    path = Path(path_value)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = _summary()
    data["measurement"]["pytest_exit_status"] = int(exitstatus)
    encoded = (json.dumps(data, sort_keys=True, indent=2) + "\n").encode("utf-8")
    path.write_bytes(encoded)
    digest = hashlib.sha256(encoded).hexdigest()
    path.with_suffix(path.suffix + ".sha256").write_text(
        f"{digest}  {path.name}\n", encoding="utf-8"
    )
    unexpected_ops = data["errors"]["unexpected_operational_errors"]
    total_ops = data["errors"]["operation_count"]
    expected_negative_paths = data["errors"]["expected_negative_path_outcomes"]
    test_failures = data["errors"]["test_failures"]
    event = data["latency_ms"]["event_claim_to_ack"]
    pool = data["connection_pool"]["wait_ms"]
    summary = (
        "# PostgreSQL 16 Worker Recovery Metrics\n\n"
        f"- Successful benchmark events: {data['throughput']['successful_events']}\n"
        f"- Throughput: {data['throughput']['events_per_second']} events/sec\n"
        f"- Event latency P50/P95/P99: {event['p50']} / {event['p95']} / {event['p99']} ms\n"
        f"- Pool wait P50/P95/P99: {pool['p50']} / {pool['p95']} / {pool['p99']} ms\n"
        f"- Unexpected operational errors: {unexpected_ops} / {total_ops} operations\n"
        f"- Expected negative-path outcomes: {expected_negative_paths}\n"
        f"- Test failures: {test_failures}\n"
        f"- Retry / Lease Takeover / Replay: {data['recovery_counters']['retry_count']} / "
        f"{data['recovery_counters']['lease_takeovers']} / {data['recovery_counters']['replay_count']}\n"
        f"- Duplicate suppression (Outbox / Inbox): "
        f"{data['recovery_counters']['duplicate_suppression']['outbox_enqueue_idempotency']} / "
        f"{data['recovery_counters']['duplicate_suppression']['inbox_consumer_suppression']}\n"
        f"- Artifact SHA-256: \`{digest}\`\n"
        f"- Pytest exit status: {exitstatus}\n\n"
        "> Synthetic CI evidence only. This report does not establish production RPO/RTO, "
        "production throughput, production availability or immutable off-site backup.\n"
    )
    path.with_suffix(".md").write_text(summary, encoding="utf-8")
