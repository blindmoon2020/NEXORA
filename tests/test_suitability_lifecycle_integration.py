from datetime import datetime, timedelta, timezone

import pytest

from nexora.suitability.assessment import AssessmentStatus, assess_suitability
from nexora.suitability.review import (
    ReviewCase,
    ReviewCaseState,
    ReviewDecisionKind,
    create_re_review_case,
    decide_review,
    submit_appeal,
)


NOW = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)


def pending_case() -> ReviewCase:
    return ReviewCase(
        case_id="synthetic-review-001",
        tenant_id="synthetic-tenant-a",
        subject_id="synthetic-subject-a",
        purpose="synthetic-profile-review",
        policy_id="synthetic-policy",
        policy_version="1.0.0",
        evidence_ids=("synthetic-evidence-a", "synthetic-evidence-b"),
        created_by="synthetic-assessment-orchestrator",
        created_at=NOW,
    )


def test_review_appeal_and_rereview_are_linked_immutable_transitions():
    original = pending_case()

    first_decision = decide_review(
        original,
        reviewer_id="synthetic-reviewer-a",
        reviewer_role="independent_reviewer",
        decision=ReviewDecisionKind.REJECT,
        rationale="Synthetic evidence requires further clarification.",
        decided_at=NOW + timedelta(minutes=1),
    )
    assert original.state is ReviewCaseState.PENDING
    assert original.decision_event is None
    assert first_decision.state is ReviewCaseState.REJECTED
    assert first_decision.decision_event.reviewer_id == "synthetic-reviewer-a"

    appealed = submit_appeal(
        first_decision,
        appeal_id="synthetic-appeal-001",
        appellant_id="synthetic-subject-a",
        rationale="Request independent reconsideration.",
        submitted_at=NOW + timedelta(minutes=2),
    )
    assert appealed.state is ReviewCaseState.APPEALED
    assert appealed.decision_event == first_decision.decision_event
    assert appealed.appeal_event.case_id == first_decision.case_id

    rereview = create_re_review_case(
        appealed,
        appealed.appeal_event,
        case_id="synthetic-review-002",
        created_by="synthetic-review-coordinator",
        created_at=NOW + timedelta(minutes=3),
    )
    assert rereview.case_id != first_decision.case_id
    assert rereview.prior_case_id == first_decision.case_id
    assert rereview.excluded_reviewer_ids == ("synthetic-reviewer-a",)
    assert rereview.evidence_ids == first_decision.evidence_ids
    assert rereview.state is ReviewCaseState.PENDING

    with pytest.raises(ValueError, match="reviewer_not_independent"):
        decide_review(
            rereview,
            reviewer_id="synthetic-reviewer-a",
            reviewer_role="independent_reviewer",
            decision=ReviewDecisionKind.APPROVE,
            rationale="Must not be accepted.",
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
    assert final_review.state is ReviewCaseState.REJECTED
    assert final_review.decision_event.reviewer_id == "synthetic-reviewer-b"
    assert appealed.decision_event == first_decision.decision_event


def test_reviewer_cannot_review_own_case_or_evidence_correction():
    case = pending_case()
    with pytest.raises(ValueError, match="reviewer_cannot_review_own_case"):
        decide_review(
            case,
            reviewer_id=case.created_by,
            reviewer_role="independent_reviewer",
            decision=ReviewDecisionKind.APPROVE,
            rationale="Synthetic self-approval attempt.",
            decided_at=NOW + timedelta(minutes=1),
        )

    corrected = ReviewCase(
        case_id="synthetic-review-correction",
        tenant_id=case.tenant_id,
        subject_id=case.subject_id,
        purpose=case.purpose,
        policy_id=case.policy_id,
        policy_version=case.policy_version,
        evidence_ids=case.evidence_ids,
        created_by=case.created_by,
        created_at=case.created_at,
        evidence_correction_actor_ids=("synthetic-corrector",),
    )
    with pytest.raises(ValueError, match="reviewer_cannot_review_own_evidence_correction"):
        decide_review(
            corrected,
            reviewer_id="synthetic-corrector",
            reviewer_role="independent_reviewer",
            decision=ReviewDecisionKind.APPROVE,
            rationale="Synthetic self-review of correction attempt.",
            decided_at=NOW + timedelta(minutes=1),
        )


def test_appeal_and_rereview_require_exact_prior_case_and_monotonic_time():
    approved = decide_review(
        pending_case(),
        reviewer_id="synthetic-reviewer-a",
        reviewer_role="independent_reviewer",
        decision=ReviewDecisionKind.APPROVE,
        rationale="Synthetic approval for stated test purpose only.",
        decided_at=NOW + timedelta(minutes=1),
    )
    appeal = submit_appeal(
        approved,
        appeal_id="synthetic-appeal-002",
        appellant_id="synthetic-subject-a",
        rationale="Synthetic appeal.",
        submitted_at=NOW + timedelta(minutes=2),
    )

    with pytest.raises(ValueError, match="matching_recorded_appeal"):
        create_re_review_case(
            appeal,
            replace_appeal(appeal.appeal_event),
            case_id="synthetic-review-003",
            created_by="synthetic-coordinator",
            created_at=NOW + timedelta(minutes=3),
        )

    with pytest.raises(ValueError, match="re-review case cannot precede"):
        create_re_review_case(
            appeal,
            appeal.appeal_event,
            case_id="synthetic-review-004",
            created_by="synthetic-coordinator",
            created_at=NOW + timedelta(minutes=1),
        )


def replace_appeal(appeal):
    from dataclasses import replace
    return replace(appeal, rationale="Different synthetic appeal record.")
