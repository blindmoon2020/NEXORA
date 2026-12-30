from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import hashlib

import pytest

from nexora.suitability.audit_chain import append_audit_event, verify_audit_chain
from nexora.suitability.repository import (
    IdempotencyConflict,
    InvalidTenantScope,
    RepositoryContractError,
    StaleVersion,
    SyntheticSuitabilityRepository,
)
from nexora.suitability.review import (
    ReviewCase,
    ReviewCaseState,
    ReviewDecisionKind,
    decide_review,
)

NOW = datetime(2026, 12, 30, 8, 0, tzinfo=timezone.utc)
TENANT = "synthetic-tenant-a"
REQUEST_DIGEST = hashlib.sha256(b"synthetic request").hexdigest()
PAYLOAD_DIGEST = hashlib.sha256(b"synthetic review event").hexdigest()


def pending_case(**changes):
    values = dict(
        case_id="synthetic-review-001",
        tenant_id=TENANT,
        subject_id="synthetic-subject-001",
        purpose="synthetic-profile-review",
        policy_id="synthetic-policy",
        policy_version="1.0.0",
        evidence_ids=("synthetic-evidence-001",),
        created_by="synthetic-assessment-service",
        created_at=NOW,
    )
    values.update(changes)
    return ReviewCase(**values)


def audit_event(*, case_id, event_id, state=None, case=None, occurred_at=None, payload_sha256=PAYLOAD_DIGEST):
    if case is not None:
        state = case.state
        payload_sha256 = SyntheticSuitabilityRepository.review_case_payload_sha256(case)
        if case.decision_event is not None:
            actor_ref = case.decision_event.reviewer_id
            occurred_at = case.decision_event.occurred_at
        elif case.appeal_event is not None:
            actor_ref = case.appeal_event.appellant_id
            occurred_at = case.appeal_event.occurred_at
        else:
            raise ValueError("case_requires_decision_or_appeal_event")
    else:
        actor_ref = "synthetic-reviewer-001"
    return append_audit_event(
        (),
        event_id=event_id,
        tenant_id=TENANT,
        aggregate_id=case_id,
        event_type=f"suitability.review.{state.value}",
        actor_ref=actor_ref,
        occurred_at=occurred_at or NOW + timedelta(minutes=1),
        payload_sha256=payload_sha256,
    )[-1]


def decide(case, decision=ReviewDecisionKind.REJECT):
    return decide_review(
        case,
        reviewer_id="synthetic-reviewer-001",
        reviewer_role="synthetic_independent_reviewer",
        decision=decision,
        rationale="Synthetic test decision.",
        decided_at=NOW + timedelta(minutes=1),
    )


def test_review_create_is_idempotent_and_tenant_scoped():
    repository = SyntheticSuitabilityRepository()
    case = pending_case()

    first = repository.create_review_case_idempotent(
        tenant_id=TENANT,
        idempotency_key="create-001",
        request_sha256=REQUEST_DIGEST,
        case=case,
    )
    retry = repository.create_review_case_idempotent(
        tenant_id=TENANT,
        idempotency_key="create-001",
        request_sha256=REQUEST_DIGEST,
        case=case,
    )

    assert first == retry
    assert first.version == 1
    assert repository.get_review_case(tenant_id=TENANT, case_id=case.case_id) == first
    assert repository.get_review_case(tenant_id="other-tenant", case_id=case.case_id) is None


def test_idempotency_key_reuse_with_different_digest_is_rejected():
    repository = SyntheticSuitabilityRepository()
    case = pending_case()
    repository.create_review_case_idempotent(
        tenant_id=TENANT, idempotency_key="create-001",
        request_sha256=REQUEST_DIGEST, case=case,
    )
    with pytest.raises(IdempotencyConflict, match="different_request"):
        repository.create_review_case_idempotent(
            tenant_id=TENANT,
            idempotency_key="create-001",
            request_sha256=hashlib.sha256(b"different request").hexdigest(),
            case=case,
        )


def test_cross_tenant_write_and_review_identity_mutation_fail_closed():
    repository = SyntheticSuitabilityRepository()
    case = pending_case()
    with pytest.raises(InvalidTenantScope):
        repository.create_review_case_idempotent(
            tenant_id="other-tenant", idempotency_key="create-001",
            request_sha256=REQUEST_DIGEST, case=case,
        )

    repository.create_review_case_idempotent(
        tenant_id=TENANT, idempotency_key="create-001",
        request_sha256=REQUEST_DIGEST, case=case,
    )
    changed = replace(decide(case), subject_id="other-subject")
    event = audit_event(
        case_id=case.case_id, event_id="review-event-001",
        case=changed,
    )
    with pytest.raises(RepositoryContractError, match="identity_or_snapshot"):
        repository.compare_and_swap_review(
            tenant_id=TENANT, case_id=case.case_id, expected_version=1,
            next_case=changed, audit_event=event, expected_audit_sequence=0,
        )
    assert repository.get_review_case(tenant_id=TENANT, case_id=case.case_id).case == case
    assert repository.get_audit_chain(tenant_id=TENANT, aggregate_id=case.case_id) == ()


def test_review_transition_commits_version_and_audit_and_replay_is_idempotent():
    repository = SyntheticSuitabilityRepository()
    case = pending_case()
    repository.create_review_case_idempotent(
        tenant_id=TENANT, idempotency_key="create-001",
        request_sha256=REQUEST_DIGEST, case=case,
    )
    rejected = decide(case)
    event = audit_event(
        case_id=case.case_id, event_id="review-event-001",
        case=rejected,
    )

    stored = repository.compare_and_swap_review(
        tenant_id=TENANT, case_id=case.case_id, expected_version=1,
        next_case=rejected, audit_event=event, expected_audit_sequence=0,
    )
    replay = repository.compare_and_swap_review(
        tenant_id=TENANT, case_id=case.case_id, expected_version=1,
        next_case=rejected, audit_event=event, expected_audit_sequence=0,
    )

    chain = repository.get_audit_chain(tenant_id=TENANT, aggregate_id=case.case_id)
    assert stored.version == 2
    assert stored.case.state is ReviewCaseState.REJECTED
    assert replay == stored
    assert len(chain) == 1
    assert verify_audit_chain(chain) == (True, None)


def test_concurrent_review_writes_use_compare_and_swap():
    repository = SyntheticSuitabilityRepository()
    case = pending_case()
    repository.create_review_case_idempotent(
        tenant_id=TENANT, idempotency_key="create-001",
        request_sha256=REQUEST_DIGEST, case=case,
    )
    candidates = [
        decide(case, ReviewDecisionKind.APPROVE),
        decide(case, ReviewDecisionKind.REJECT),
    ]
    events = [
        audit_event(case_id=case.case_id, event_id=f"review-event-{index}",
                    case=candidate)
        for index, candidate in enumerate(candidates, start=1)
    ]

    def attempt(item):
        candidate, event = item
        try:
            return repository.compare_and_swap_review(
                tenant_id=TENANT, case_id=case.case_id, expected_version=1,
                next_case=candidate, audit_event=event, expected_audit_sequence=0,
            )
        except StaleVersion:
            return "stale"

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(attempt, zip(candidates, events)))

    assert sum(result != "stale" for result in results) == 1
    assert sum(result == "stale" for result in results) == 1
    final = repository.get_review_case(tenant_id=TENANT, case_id=case.case_id)
    assert final.version == 2
    assert final.case.state in (ReviewCaseState.APPROVED, ReviewCaseState.REJECTED)
    assert len(repository.get_audit_chain(tenant_id=TENANT, aggregate_id=case.case_id)) == 1


def test_audit_append_once_checks_sequence_scope_and_event_replay():
    repository = SyntheticSuitabilityRepository()
    event = audit_event(
        case_id="synthetic-aggregate-001",
        event_id="audit-event-001",
        state=ReviewCaseState.REJECTED,
    )
    first = repository.append_audit_once(
        tenant_id=TENANT, aggregate_id="synthetic-aggregate-001",
        expected_sequence=0, event=event,
    )
    retry = repository.append_audit_once(
        tenant_id=TENANT, aggregate_id="synthetic-aggregate-001",
        expected_sequence=0, event=event,
    )
    assert retry == first
    assert verify_audit_chain(first) == (True, None)

    different = audit_event(
        case_id="synthetic-aggregate-001",
        event_id="audit-event-001",
        state=ReviewCaseState.REJECTED,
        payload_sha256=hashlib.sha256(b"altered event").hexdigest(),
    )
    with pytest.raises(IdempotencyConflict, match="event_id_already_used"):
        repository.append_audit_once(
            tenant_id=TENANT, aggregate_id="synthetic-aggregate-001",
            expected_sequence=1, event=different,
        )

    with pytest.raises(StaleVersion, match="sequence_mismatch"):
        repository.append_audit_once(
            tenant_id=TENANT, aggregate_id="synthetic-aggregate-001",
            expected_sequence=0,
            event=audit_event(
                case_id="synthetic-aggregate-001",
                event_id="audit-event-002",
                state=ReviewCaseState.REJECTED,
            ),
        )


def test_review_transition_requires_matching_audit_event_and_version():
    repository = SyntheticSuitabilityRepository()
    case = pending_case()
    repository.create_review_case_idempotent(
        tenant_id=TENANT, idempotency_key="create-001",
        request_sha256=REQUEST_DIGEST, case=case,
    )
    rejected = decide(case)
    wrong_event = replace(
        audit_event(case_id=case.case_id, event_id="review-event-001", case=rejected),
        event_type="suitability.review.approved",
    )
    with pytest.raises(RepositoryContractError, match="event_type_mismatch"):
        repository.compare_and_swap_review(
            tenant_id=TENANT, case_id=case.case_id, expected_version=1,
            next_case=rejected, audit_event=wrong_event, expected_audit_sequence=0,
        )

    correct_event = audit_event(
        case_id=case.case_id, event_id="review-event-002",
        case=rejected,
    )
    repository.compare_and_swap_review(
        tenant_id=TENANT, case_id=case.case_id, expected_version=1,
        next_case=rejected, audit_event=correct_event, expected_audit_sequence=0,
    )
    stale_event = audit_event(
        case_id=case.case_id, event_id="review-event-003",
        case=rejected,
    )
    with pytest.raises(StaleVersion, match="version_mismatch"):
        repository.compare_and_swap_review(
            tenant_id=TENANT, case_id=case.case_id, expected_version=1,
            next_case=rejected, audit_event=stale_event, expected_audit_sequence=1,
        )
