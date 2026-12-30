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


def audit_event(*, case_id, event_id, state=None, case=None, occurred_at=None, payload_sha256=PAYLOAD_DIGEST, previous_events=()):
    if case is not None:
        state = case.state
        payload_sha256 = SyntheticSuitabilityRepository.review_case_payload_sha256(case)
        if case.state is ReviewCaseState.APPEALED and case.appeal_event is not None:
            actor_ref = case.appeal_event.appellant_id
            occurred_at = case.appeal_event.occurred_at
        elif case.decision_event is not None:
            actor_ref = case.decision_event.reviewer_id
            occurred_at = case.decision_event.occurred_at
        else:
            raise ValueError("case_requires_decision_or_appeal_event")
    else:
        actor_ref = "synthetic-reviewer-001"
    return append_audit_event(
        previous_events,
        event_id=event_id,
        tenant_id=TENANT,
        aggregate_id=case_id,
        event_type=f"suitability.review.{state.value}",
        actor_ref=actor_ref,
        occurred_at=occurred_at or NOW + timedelta(minutes=1),
        payload_sha256=payload_sha256,
    )[-1]


def review_audit_event(repository, case, event_id):
    return audit_event(
        case_id=case.case_id,
        event_id=event_id,
        case=case,
        previous_events=repository.get_audit_chain(
            tenant_id=case.tenant_id, aggregate_id=case.case_id
        ),
    )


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
    creation_chain = repository.get_audit_chain(tenant_id=TENANT, aggregate_id=case.case_id)
    assert len(creation_chain) == 1
    assert creation_chain[0].event_type == "suitability.review.pending"
    assert verify_audit_chain(creation_chain) == (True, None)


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
    event = review_audit_event(repository, changed, "review-event-001")
    with pytest.raises(RepositoryContractError, match="identity_or_snapshot"):
        repository.compare_and_swap_review(
            tenant_id=TENANT, case_id=case.case_id, expected_version=1,
            next_case=changed, audit_event=event, expected_audit_sequence=1,
        )
    assert repository.get_review_case(tenant_id=TENANT, case_id=case.case_id).case == case
    unchanged_chain = repository.get_audit_chain(tenant_id=TENANT, aggregate_id=case.case_id)
    assert len(unchanged_chain) == 1
    assert unchanged_chain[0].event_type == "suitability.review.pending"


def test_review_transition_commits_version_and_audit_and_replay_is_idempotent():
    repository = SyntheticSuitabilityRepository()
    case = pending_case()
    repository.create_review_case_idempotent(
        tenant_id=TENANT, idempotency_key="create-001",
        request_sha256=REQUEST_DIGEST, case=case,
    )
    rejected = decide(case)
    event = review_audit_event(repository, rejected, "review-event-001")

    stored = repository.compare_and_swap_review(
        tenant_id=TENANT, case_id=case.case_id, expected_version=1,
        next_case=rejected, audit_event=event, expected_audit_sequence=1,
    )
    replay = repository.compare_and_swap_review(
        tenant_id=TENANT, case_id=case.case_id, expected_version=1,
        next_case=rejected, audit_event=event, expected_audit_sequence=1,
    )

    chain = repository.get_audit_chain(tenant_id=TENANT, aggregate_id=case.case_id)
    assert stored.version == 2
    assert stored.case.state is ReviewCaseState.REJECTED
    assert replay == stored
    assert len(chain) == 2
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
        review_audit_event(repository, candidate, f"review-event-{index}")
        for index, candidate in enumerate(candidates, start=1)
    ]

    def attempt(item):
        candidate, event = item
        try:
            return repository.compare_and_swap_review(
                tenant_id=TENANT, case_id=case.case_id, expected_version=1,
                next_case=candidate, audit_event=event, expected_audit_sequence=1,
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
    assert len(repository.get_audit_chain(tenant_id=TENANT, aggregate_id=case.case_id)) == 2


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
        review_audit_event(repository, rejected, "review-event-001"),
        event_type="suitability.review.approved",
    )
    with pytest.raises(RepositoryContractError, match="event_type_mismatch"):
        repository.compare_and_swap_review(
            tenant_id=TENANT, case_id=case.case_id, expected_version=1,
            next_case=rejected, audit_event=wrong_event, expected_audit_sequence=1,
        )

    correct_event = review_audit_event(repository, rejected, "review-event-002")
    repository.compare_and_swap_review(
        tenant_id=TENANT, case_id=case.case_id, expected_version=1,
        next_case=rejected, audit_event=correct_event, expected_audit_sequence=1,
    )
    stale_event = review_audit_event(repository, rejected, "review-event-003")
    with pytest.raises(StaleVersion, match="version_mismatch"):
        repository.compare_and_swap_review(
            tenant_id=TENANT, case_id=case.case_id, expected_version=1,
            next_case=rejected, audit_event=stale_event, expected_audit_sequence=2,
        )

def test_appeal_preserves_original_decision_and_creates_separate_rereview_case():
    from nexora.suitability.review import create_re_review_case, submit_appeal

    repository = SyntheticSuitabilityRepository()
    original = pending_case()
    repository.create_review_case_idempotent(
        tenant_id=TENANT, idempotency_key="create-original",
        request_sha256=REQUEST_DIGEST, case=original,
    )
    rejected = decide(original)
    decision_event = review_audit_event(repository, rejected, "decision-event-001")
    rejected_stored = repository.compare_and_swap_review(
        tenant_id=TENANT, case_id=original.case_id, expected_version=1,
        next_case=rejected, audit_event=decision_event, expected_audit_sequence=1,
    )

    appealed = submit_appeal(
        rejected_stored.case,
        appeal_id="synthetic-appeal-001",
        appellant_id="synthetic-subject-001",
        rationale="Synthetic appeal.",
        submitted_at=NOW + timedelta(minutes=2),
    )
    appeal_event = audit_event(
        case_id=original.case_id, event_id="appeal-event-001",
        case=appealed,
        previous_events=repository.get_audit_chain(
            tenant_id=TENANT, aggregate_id=original.case_id
        ),
    )
    appealed_stored = repository.compare_and_swap_review(
        tenant_id=TENANT, case_id=original.case_id, expected_version=2,
        next_case=appealed, audit_event=appeal_event, expected_audit_sequence=2,
    )

    rereview = create_re_review_case(
        appealed_stored.case,
        appealed_stored.case.appeal_event,
        case_id="synthetic-review-002",
        created_by="synthetic-review-coordinator",
        created_at=NOW + timedelta(minutes=3),
    )
    rereview_stored = repository.create_review_case_idempotent(
        tenant_id=TENANT, idempotency_key="create-rereview",
        request_sha256=hashlib.sha256(b"synthetic rereview").hexdigest(),
        case=rereview,
    )

    assert rejected_stored.case.state is ReviewCaseState.REJECTED
    assert appealed_stored.case.state is ReviewCaseState.APPEALED
    assert appealed_stored.case.decision_event == rejected_stored.case.decision_event
    assert rereview_stored.version == 1
    assert rereview_stored.case.state is ReviewCaseState.PENDING
    assert rereview_stored.case.prior_case_id == original.case_id
    assert rereview_stored.case.excluded_reviewer_ids == ("synthetic-reviewer-001",)
    assert len(repository.get_audit_chain(tenant_id=TENANT, aggregate_id=original.case_id)) == 3


def test_replayed_transition_cannot_change_snapshot_behind_same_event_id():
    repository = SyntheticSuitabilityRepository()
    case = pending_case()
    repository.create_review_case_idempotent(
        tenant_id=TENANT, idempotency_key="create-001",
        request_sha256=REQUEST_DIGEST, case=case,
    )
    rejected = decide(case)
    event = review_audit_event(repository, rejected, "review-event-001")
    repository.compare_and_swap_review(
        tenant_id=TENANT, case_id=case.case_id, expected_version=1,
        next_case=rejected, audit_event=event, expected_audit_sequence=1,
    )
    altered_decision = replace(
        rejected.decision_event, rationale="Altered synthetic rationale."
    )
    altered_case = replace(rejected, decision_event=altered_decision)
    with pytest.raises(RepositoryContractError, match="audit_payload_does_not_bind"):
        repository.compare_and_swap_review(
            tenant_id=TENANT, case_id=case.case_id, expected_version=1,
            next_case=altered_case, audit_event=event, expected_audit_sequence=1,
        )

