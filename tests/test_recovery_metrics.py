import pytest

from nexora.testing.recovery_metrics import _is_expected_negative_path, _percentile


def test_percentile_interpolates_and_handles_empty_samples():
    assert _percentile([], 95) is None
    assert _percentile([10.0], 99) == 10.0
    assert _percentile([1.0, 2.0, 3.0, 4.0], 50) == 2.5
    assert _percentile([1.0, 2.0, 3.0, 4.0], 95) == 3.85


@pytest.mark.parametrize(
    ("exception_type", "nodeid", "expected"),
    [
        (
            "OutboxConflict",
            "tests/test_postgres_outbox.py::test_enqueue_is_atomic_and_idempotent_with_conflict_detection",
            True,
        ),
        (
            "RuntimeError",
            "tests/test_postgres_outbox.py::test_supervised_outbox_worker_rolls_back_handler_failure_and_releases_for_retry",
            True,
        ),
        (
            "RuntimeError",
            "tests/test_postgres_outbox.py::test_worker_exponential_backoff_and_dead_letter_on_real_postgres",
            True,
        ),
        (
            "PermissionError",
            "tests/test_postgres_outbox.py::test_outbox_worker_state_changes_require_worker_scope_and_subject_binding",
            True,
        ),
        (
            "PermissionError",
            "tests/test_postgres_outbox.py::test_worker_claim_rejects_identity_mismatch_with_existing_signed_context",
            True,
        ),
        (
            "PermanentEventError",
            "tests/test_postgres_outbox.py::test_paper_fill_handler_missing_source_is_quarantined_immediately_in_postgres",
            True,
        ),
        (
            "PermanentEventError",
            "tests/test_postgres_outbox.py::test_all_four_paper_topics_reject_forged_cross_tenant_source_references[tenant-A]",
            True,
        ),
        (
            "LeaseLost",
            "tests/test_postgres_outbox.py::test_expired_lease_takeover_is_fenced_under_simultaneous_worker_competition[32]",
            True,
        ),
        (
            "PoolTimeout",
            "tests/test_postgres_outbox.py::test_connection_pool_exhaustion_times_out_and_recovers_without_leaking_checkout",
            True,
        ),
        (
            "RuntimeError",
            "tests/test_postgres_outbox.py::test_worker_pool_tenant_context_soak_under_repeated_checkout",
            False,
        ),
        (
            "PermanentEventError",
            "tests/test_postgres_outbox.py::test_worker_pool_capacity_matrix_claims_and_applies_each_event_once[32]",
            False,
        ),
        (
            "LeaseLost",
            "tests/test_postgres_outbox.py::test_worker_pool_capacity_matrix_claims_and_applies_each_event_once[32]",
            False,
        ),
        (
            "RuntimeError",
            "tests/test_postgres_outbox.py::test_unrelated_worker_operation",
            False,
        ),
    ],
)
def test_expected_negative_paths_require_exact_exception_and_test_case(
    exception_type, nodeid, expected
):
    assert _is_expected_negative_path(exception_type, nodeid) is expected


def test_recovery_summary_includes_all_executed_test_nodeids(monkeypatch):
    from nexora.testing import recovery_metrics

    monkeypatch.setattr(
        recovery_metrics,
        "_STATE",
        {
            "started_monotonic_ns": __import__("time").monotonic_ns(),
            "started_at_utc": "2026-12-31T00:00:00+00:00",
            "operation_calls": 0,
            "operational_errors": 0,
            "expected_negative_path_outcomes": 0,
            "test_failures": 0,
            "successful_acknowledgements": 0,
            "benchmark_successful_events": 0,
            "retry_count": 0,
            "lease_takeovers": 0,
            "replay_count": 0,
            "enqueue_duplicate_suppression": 0,
            "inbox_duplicate_suppression": 0,
            "operation_latency_ms": [],
            "event_latency_ms": [],
            "pool_wait_ms": [],
            "pool_wait_timeouts": 0,
            "claim_started_ns": {},
            "benchmark_test_durations_seconds": [],
            "worker_counts": set(),
            "test_outcomes": {
                "tests/test_postgres_outbox.py::test_worker_claim_rejects_identity_mismatch_with_existing_signed_context": "passed",
                "tests/test_postgres_outbox.py::test_outbox_audit_preserves_worker_subject_separately_from_database_principal": "passed",
                "tests/test_postgres_outbox.py::test_worker_and_operations_roles_cannot_truncate_audit_or_disable_triggers[db-nexora_runtime]": "passed",
            },
            "error_class_counts": {},
            "error_test_counts": {},
            "error_samples": [],
        },
    )
    summary = recovery_metrics._summary()
    names = summary["test_summary"]["test_names"]
    assert len(names) == 3
    assert any("test_worker_claim_rejects_identity_mismatch_with_existing_signed_context" in name for name in names)
    assert any("test_outbox_audit_preserves_worker_subject_separately_from_database_principal" in name for name in names)
    assert any("test_worker_and_operations_roles_cannot_truncate_audit_or_disable_triggers" in name for name in names)

    # Restore the live instrumentation state before pytest's call report hook.
    # Otherwise this test's synthetic _STATE absorbs its own report and the
    # real recovery artifact undercounts the executed test inventory.
    monkeypatch.undo()
