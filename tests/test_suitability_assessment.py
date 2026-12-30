from dataclasses import replace
from datetime import datetime, timedelta, timezone
import hashlib

import pytest

from nexora.suitability.assessment import AssessmentStatus, _payload_digest, assess_suitability
from nexora.suitability.audit_chain import append_audit_event, verify_audit_chain
from nexora.suitability.contradictions import EvidenceAssertion
from nexora.suitability.repository import IdempotencyConflict, InvalidTenantScope, SyntheticSuitabilityRepository
from nexora.suitability.governance import (
    ConsentRecord, EvidenceRecord, EvidenceState, PolicyApproval, PolicyLifecycle, PolicyVersion,
)

NOW = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)
PURPOSE = "portfolio_profile_comparison"
DIGEST = hashlib.sha256(b"synthetic evidence").hexdigest()


def policy(**changes):
    values = dict(
        policy_id="policy-synthetic", version="1.0.0", jurisdiction="TEST",
        effective_from=NOW - timedelta(days=1), effective_until=NOW + timedelta(days=1),
        owner_id="policy-owner", allowed_purposes=(PURPOSE,),
        required_evidence_types=("synthetic-income",),
        document_sha256=hashlib.sha256(b"synthetic policy").hexdigest(),
        document_content="synthetic policy", lifecycle=PolicyLifecycle.APPROVED,
        approvals=(PolicyApproval("independent-reviewer", "reviewer", NOW - timedelta(hours=1)),),
    )
    values.update(changes)
    return PolicyVersion(**values)


def consent(**changes):
    values = dict(
        consent_id="consent-1", tenant_id="tenant-a", subject_id="subject-a",
        purpose=PURPOSE, data_categories=("synthetic-profile",), notice_version="notice-1",
        locale="en", policy_id="policy-synthetic", policy_version="1.0.0",
        granted_at=NOW - timedelta(hours=1), granted_by="synthetic-grantor",
    )
    values.update(changes)
    return ConsentRecord(**values)


def evidence(**changes):
    values = dict(
        evidence_id="evidence-1", tenant_id="tenant-a", subject_id="subject-a",
        evidence_type="synthetic-income", purpose=PURPOSE, source_id="fixture-source",
        acquisition_method="synthetic-fixture", collected_at=NOW - timedelta(minutes=5),
        observed_at=NOW - timedelta(minutes=2), document_sha256=DIGEST,
        verification_state=EvidenceState.VERIFIED, verifier_id="synthetic-verifier",
        jurisdiction="TEST", locale="en",
    )
    values.update(changes)
    return EvidenceRecord(**values)


def assess(**changes):
    values = dict(
        assessment_id="assessment-1", tenant_id="tenant-a", subject_id="subject-a",
        purpose=PURPOSE, policy_id="policy-synthetic", policy_version="1.0.0",
        jurisdiction="TEST", policies=(policy(),), consent=consent(),
        evidence=(evidence(),), assertions=(), as_of=NOW, audit_events=(),
        max_evidence_age=timedelta(days=7), case_id="review-1",
        case_created_by="synthetic-case-creator", actor_ref="synthetic-orchestrator",
    )
    values.update(changes)
    return assess_suitability(**values)


def test_valid_synthetic_snapshot_only_routes_to_human_review_and_audits():
    result = assess()
    assert result.status is AssessmentStatus.PENDING_HUMAN_REVIEW
    assert result.review_case is not None
    assert result.review_case.evidence_ids == ("evidence-1",)
    assert verify_audit_chain(result.audit_events) == (True, None)
    assert result.audit_events[0].event_type.endswith("pending_human_review")


def test_missing_evidence_freshness_policy_fails_closed():
    result = assess(
        max_evidence_age=None,
        evidence=(evidence(observed_at=NOW - timedelta(days=365)),),
    )
    assert result.status is AssessmentStatus.BLOCKED_EVIDENCE_INVALID
    assert result.reason_codes == ("evidence_freshness_policy_missing",)
    assert result.review_case is None
    assert result.is_investment_recommendation is False
    assert result.allocation_authorized is False
    assert result.execution_authorized is False


@pytest.mark.parametrize("invalid_age", [timedelta(seconds=-1), -1, "7 days", 7])
def test_invalid_evidence_freshness_policy_is_rejected(invalid_age):
    with pytest.raises(ValueError, match="max_evidence_age"):
        assess(max_evidence_age=invalid_age)


def test_assessment_repository_idempotency_tenant_scope_and_authority():
    repository = SyntheticSuitabilityRepository()
    result = assess()
    digest = hashlib.sha256(b"synthetic assessment command").hexdigest()
    stored = repository.create_assessment_idempotent(
        tenant_id="tenant-a",
        idempotency_key="assessment-create-001",
        request_sha256=digest,
        assessment=result,
    )
    replay = repository.create_assessment_idempotent(
        tenant_id="tenant-a",
        idempotency_key="assessment-create-001",
        request_sha256=digest,
        assessment=result,
    )
    assert stored == replay
    assert repository.get_assessment(
        tenant_id="tenant-a", assessment_id=result.assessment_id
    ) == result
    assert repository.get_assessment(
        tenant_id="other-tenant", assessment_id=result.assessment_id
    ) is None
    assert repository.get_audit_chain(
        tenant_id="tenant-a", aggregate_id=result.assessment_id
    ) == result.audit_events
    assert stored.is_investment_recommendation is False
    assert stored.allocation_authorized is False
    assert stored.execution_authorized is False

    with pytest.raises(IdempotencyConflict, match="different_request"):
        repository.create_assessment_idempotent(
            tenant_id="tenant-a",
            idempotency_key="assessment-create-001",
            request_sha256=hashlib.sha256(b"changed command").hexdigest(),
            assessment=result,
        )
    with pytest.raises(InvalidTenantScope):
        repository.create_assessment_idempotent(
            tenant_id="other-tenant",
            idempotency_key="assessment-create-002",
            request_sha256=digest,
            assessment=result,
        )


@pytest.mark.parametrize("changes", [
    {"policies": (policy(lifecycle=PolicyLifecycle.DRAFT),)},
    {"policies": ()},
    {"policy_version": "9.9.9"},
])
def test_unapproved_or_missing_exact_policy_fails_closed(changes):
    result = assess(**changes)
    assert result.status is AssessmentStatus.BLOCKED_POLICY_NOT_APPROVED
    assert result.review_case is None


@pytest.mark.parametrize("changes", [
    {"consent": None},
    {"consent": consent(revoked_at=NOW, revoked_by="synthetic-revoker")},
    {"consent": consent(tenant_id="other-tenant")},
    {"consent": consent(subject_id="other-subject")},
    {"consent": consent(purpose="other-purpose")},
    {"consent": consent(policy_version="2.0.0")},
])
def test_missing_revoked_or_mismatched_consent_fails_closed(changes):
    result = assess(**changes)
    assert result.status is AssessmentStatus.BLOCKED_NO_VALID_CONSENT
    assert result.review_case is None


@pytest.mark.parametrize("changes", [
    {"evidence": ()},
    {"evidence": (evidence(verification_state=EvidenceState.UNVERIFIED, verifier_id=None),)},
    {"evidence": (evidence(tenant_id="other-tenant"),)},
    {"evidence": (evidence(subject_id="other-subject"),)},
    {"evidence": (evidence(expires_at=NOW),)},
    {"evidence": (evidence(observed_at=NOW + timedelta(seconds=1)),)},
    {"evidence": (evidence(observed_at=NOW - timedelta(days=8)),)},
])
def test_missing_invalid_stale_or_mismatched_evidence_fails_closed(changes):
    result = assess(**changes)
    assert result.status is AssessmentStatus.BLOCKED_EVIDENCE_INVALID
    assert result.review_case is None


def test_contradiction_routes_to_review_without_selecting_a_favorable_claim():
    first = evidence(evidence_id="evidence-a")
    second = evidence(evidence_id="evidence-b")
    assertions = (
        EvidenceAssertion(first, "risk_capacity", "moderate"),
        EvidenceAssertion(second, "risk_capacity", "high"),
    )
    result = assess(evidence=(first, second), assertions=assertions)
    assert result.status is AssessmentStatus.CONFLICT_REQUIRES_REVIEW
    assert result.review_case is not None
    assert result.review_case.evidence_ids == ("evidence-a", "evidence-b")


def test_assertions_must_reference_exact_evidence_snapshot():
    with pytest.raises(ValueError, match="assessment_snapshot"):
        assess(assertions=(EvidenceAssertion(evidence(evidence_id="outside-snapshot"), "claim", "x"),))


def test_assessment_result_requires_one_status_event_and_same_aggregate_chain():
    from nexora.suitability.audit_chain import append_audit_event

    result = assess()
    review_chain = append_audit_event(
        result.audit_events,
        event_id="assessment-1:review:1",
        tenant_id="tenant-a",
        aggregate_id="assessment-1",
        event_type="suitability.review.rejected",
        actor_ref="synthetic-reviewer",
        occurred_at=NOW + timedelta(minutes=1),
        payload_sha256=hashlib.sha256(b"synthetic review event").hexdigest(),
    )
    extended = replace(result, audit_events=review_chain)
    assert len(extended.audit_events) == 2
    assert verify_audit_chain(extended.audit_events) == (True, None)

    foreign_aggregate_chain = append_audit_event(
        (),
        event_id="other-assessment:1",
        tenant_id="tenant-a",
        aggregate_id="other-assessment",
        event_type="suitability.assessment.pending_human_review",
        actor_ref="synthetic-orchestrator",
        occurred_at=NOW,
        payload_sha256=hashlib.sha256(b"synthetic foreign aggregate").hexdigest(),
    )
    with pytest.raises(ValueError, match="assessment_audit_chain_aggregate_mismatch"):
        replace(result, audit_events=foreign_aggregate_chain)

    mismatched_status_chain = append_audit_event(
        (),
        event_id="assessment-1:wrong-status:1",
        tenant_id="tenant-a",
        aggregate_id="assessment-1",
        event_type="suitability.assessment.blocked_policy_not_approved",
        actor_ref="synthetic-orchestrator",
        occurred_at=NOW,
        payload_sha256=hashlib.sha256(b"synthetic wrong status").hexdigest(),
    )
    with pytest.raises(ValueError, match="assessment_audit_chain_status_event_mismatch"):
        replace(result, audit_events=mismatched_status_chain)

    invalid_followup_chain = append_audit_event(
        result.audit_events,
        event_id="assessment-1:wrong-followup:1",
        tenant_id="tenant-a",
        aggregate_id="assessment-1",
        event_type="suitability.assessment.blocked_policy_not_approved",
        actor_ref="synthetic-orchestrator",
        occurred_at=NOW + timedelta(minutes=1),
        payload_sha256=hashlib.sha256(b"synthetic wrong followup").hexdigest(),
    )
    with pytest.raises(ValueError, match="assessment_audit_chain_followup_event_type_invalid"):
        replace(result, audit_events=invalid_followup_chain)


def test_no_assessment_outcome_grants_recommendation_allocation_or_execution_authority():
    for result in (assess(), assess(consent=None), assess(evidence=())):
        assert result.is_investment_recommendation is False
        assert result.allocation_authorized is False
        assert result.execution_authorized is False


def test_duplicate_evidence_ids_are_rejected():
    with pytest.raises(ValueError, match="duplicate_evidence_id"):
        assess(evidence=(evidence(), evidence()))


def test_full_assessment_review_appeal_rereview_lifecycle_is_hash_audited():
    from nexora.suitability.audit_chain import append_audit_event
    from nexora.suitability.review import (
        ReviewCaseState, ReviewDecisionKind, create_re_review_case,
        decide_review, submit_appeal,
    )

    assessed = assess()
    assert assessed.status is AssessmentStatus.PENDING_HUMAN_REVIEW
    assert assessed.review_case is not None
    assert assessed.review_case.state is ReviewCaseState.PENDING

    rejected = decide_review(
        assessed.review_case,
        reviewer_id="synthetic-reviewer-a",
        reviewer_role="independent_reviewer",
        decision=ReviewDecisionKind.REJECT,
        rationale="Synthetic evidence requires clarification.",
        decided_at=NOW + timedelta(minutes=1),
    )
    chain = append_audit_event(
        assessed.audit_events,
        event_id="assessment-1:review:1",
        tenant_id="tenant-a",
        aggregate_id="assessment-1",
        event_type="suitability.review.rejected",
        actor_ref="synthetic-reviewer-a",
        occurred_at=NOW + timedelta(minutes=1),
        payload_sha256=hashlib.sha256(b"synthetic-review-rejected").hexdigest(),
    )

    appealed = submit_appeal(
        rejected,
        appeal_id="synthetic-appeal-1",
        appellant_id="subject-a",
        rationale="Synthetic appeal requests reconsideration.",
        submitted_at=NOW + timedelta(minutes=2),
    )
    assert appealed.state is ReviewCaseState.APPEALED
    assert appealed.decision_event == rejected.decision_event
    chain = append_audit_event(
        chain,
        event_id="assessment-1:appeal:1",
        tenant_id="tenant-a",
        aggregate_id="assessment-1",
        event_type="suitability.review.appealed",
        actor_ref="subject-a",
        occurred_at=NOW + timedelta(minutes=2),
        payload_sha256=hashlib.sha256(b"synthetic-appeal-submitted").hexdigest(),
    )

    rereview = create_re_review_case(
        appealed,
        appealed.appeal_event,
        case_id="review-2",
        created_by="synthetic-review-coordinator",
        created_at=NOW + timedelta(minutes=3),
    )
    assert rereview.prior_case_id == assessed.review_case.case_id
    assert rereview.excluded_reviewer_ids == ("synthetic-reviewer-a",)
    chain = append_audit_event(
        chain,
        event_id="assessment-1:rereview:1",
        tenant_id="tenant-a",
        aggregate_id="assessment-1",
        event_type="suitability.review.rereview_opened",
        actor_ref="synthetic-review-coordinator",
        occurred_at=NOW + timedelta(minutes=3),
        payload_sha256=hashlib.sha256(b"synthetic-rereview-opened").hexdigest(),
    )

    with pytest.raises(ValueError, match="reviewer_not_independent"):
        decide_review(
            rereview,
            reviewer_id="synthetic-reviewer-a",
            reviewer_role="independent_reviewer",
            decision=ReviewDecisionKind.APPROVE,
            rationale="Excluded reviewer must not decide again.",
            decided_at=NOW + timedelta(minutes=4),
        )

    final_review = decide_review(
        rereview,
        reviewer_id="synthetic-reviewer-b",
        reviewer_role="independent_reviewer",
        decision=ReviewDecisionKind.REJECT,
        rationale="Synthetic re-review remains unresolved.",
        decided_at=NOW + timedelta(minutes=4),
    )
    chain = append_audit_event(
        chain,
        event_id="assessment-1:rereview-decision:1",
        tenant_id="tenant-a",
        aggregate_id="assessment-1",
        event_type="suitability.review.rereview_rejected",
        actor_ref="synthetic-reviewer-b",
        occurred_at=NOW + timedelta(minutes=4),
        payload_sha256=hashlib.sha256(b"synthetic-rereview-rejected").hexdigest(),
    )

    assert final_review.state is ReviewCaseState.REJECTED
    assert rejected.decision_event == appealed.decision_event
    assert assessed.review_case.state is ReviewCaseState.PENDING
    assert assessed.is_investment_recommendation is False
    assert assessed.allocation_authorized is False
    assert assessed.execution_authorized is False
    assert verify_audit_chain(chain) == (True, None)
    assert [event.event_type for event in chain] == [
        "suitability.assessment.pending_human_review",
        "suitability.review.rejected",
        "suitability.review.appealed",
        "suitability.review.rereview_opened",
        "suitability.review.rereview_rejected",
    ]


def test_assessment_result_rejects_review_case_scope_mismatch():
    result = assess()
    assert result.review_case is not None
    mismatches = (
        replace(result.review_case, tenant_id="other-tenant"),
        replace(result.review_case, subject_id="other-subject"),
        replace(result.review_case, purpose="other-purpose"),
        replace(result.review_case, policy_id="other-policy"),
        replace(result.review_case, policy_version="9.9.9"),
        replace(result.review_case, evidence_ids=("other-evidence",)),
    )
    for case in mismatches:
        with pytest.raises(ValueError, match="assessment_review_case_scope_mismatch"):
            replace(result, review_case=case)


def test_assessment_result_rejects_invalid_or_missing_audit_chain():
    result = assess()
    tampered = replace(result.audit_events[0], event_type="tampered")
    with pytest.raises(ValueError, match="assessment_audit_chain_invalid"):
        replace(result, audit_events=(tampered,))
    with pytest.raises(ValueError, match="audit_events_must_be_non_empty"):
        replace(result, audit_events=())


def test_assessment_result_binds_initial_audit_payload_digest_to_canonical_snapshot():
    result = assess()
    expected = _payload_digest(
        assessment_id=result.assessment_id,
        tenant_id=result.tenant_id,
        subject_id=result.subject_id,
        purpose=result.purpose,
        status=result.status,
        policy_id=result.policy_id,
        policy_version=result.policy_version,
        evidence_ids=result.evidence_ids,
        reasons=result.reason_codes,
    )
    assert result.audit_events[0].payload_sha256 == expected

    mismatched_chain = append_audit_event(
        (),
        event_id="assessment-1:wrong-payload:1",
        tenant_id=result.tenant_id,
        aggregate_id=result.assessment_id,
        event_type=f"suitability.assessment.{result.status.value}",
        actor_ref="synthetic-orchestrator",
        occurred_at=NOW,
        payload_sha256=hashlib.sha256(b"valid-chain-but-wrong-assessment-payload").hexdigest(),
    )
    assert verify_audit_chain(mismatched_chain) == (True, None)
    with pytest.raises(ValueError, match="assessment_audit_chain_payload_digest_mismatch"):
        replace(result, audit_events=mismatched_chain)



@pytest.mark.parametrize(
    ("field", "replacement"),
    [("subject_id", "synthetic-other-subject"), ("purpose", "synthetic-other-purpose")],
)
def test_blocked_assessment_audit_digest_binds_subject_and_purpose(field, replacement):
    result = assess(max_evidence_age=None)
    assert result.review_case is None
    with pytest.raises(ValueError, match="assessment_audit_chain_payload_digest_mismatch"):
        replace(result, **{field: replacement})

def test_assessment_result_rejects_audit_chain_from_another_tenant():
    from nexora.suitability.audit_chain import append_audit_event

    result = assess()
    foreign_chain = append_audit_event(
        (),
        event_id="foreign-event-1",
        tenant_id="other-tenant",
        aggregate_id="foreign-assessment",
        event_type="suitability.assessment.pending_human_review",
        actor_ref="synthetic-actor",
        occurred_at=NOW,
        payload_sha256=hashlib.sha256(b"synthetic foreign payload").hexdigest(),
    )
    with pytest.raises(ValueError, match="assessment_audit_chain_tenant_mismatch"):
        replace(result, audit_events=foreign_chain)
