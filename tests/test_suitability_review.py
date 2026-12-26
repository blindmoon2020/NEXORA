from datetime import datetime, timedelta, timezone

import pytest

from nexora.suitability.review import (
    ReviewOutcome,
    ReviewState,
    decide_review,
    open_rereview,
    open_review_case,
    submit_appeal,
)

NOW = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)


def case(**overrides):
    values = dict(
        case_id="case-1", tenant_id="tenant-a", subject_id="synthetic-subject",
        purpose="profile_comparison", policy_id="policy-x", policy_version="1.0.0",
        evidence_ids=("evidence-a", "evidence-b"), opened_by="case-creator",
        opened_at=NOW, evidence_correction_actors=("evidence-editor",),
    )
    values.update(overrides)
    return open_review_case(**values)


def reviewed_case(outcome=ReviewOutcome.REJECT):
    updated, decision = decide_review(
        case(), event_id="event-1", decision_id="decision-1",
        reviewer_id="independent-reviewer", outcome=outcome,
        rationale="synthetic review rationale", decided_at=NOW + timedelta(minutes=1),
    )
    return updated, decision


def test_review_requires_reviewer_independent_from_creator_and_evidence_editor():
    for actor in ("case-creator", "evidence-editor"):
        with pytest.raises(ValueError, match="separation_of_duties"):
            decide_review(
                case(), event_id="event-x", decision_id="decision-x",
                reviewer_id=actor, outcome=ReviewOutcome.APPROVE_FOR_STATED_PURPOSE,
                rationale="synthetic", decided_at=NOW + timedelta(minutes=1),
            )


def test_review_records_exact_subject_policy_and_evidence_snapshot():
    updated, decision = reviewed_case(ReviewOutcome.APPROVE_FOR_STATED_PURPOSE)
    assert updated.state is ReviewState.APPROVED
    assert decision.tenant_id == "tenant-a"
    assert decision.subject_id == "synthetic-subject"
    assert decision.policy_version == "1.0.0"
    assert decision.evidence_ids == ("evidence-a", "evidence-b")


def test_review_never_grants_recommendation_allocation_or_execution_authority():
    _, decision = reviewed_case(ReviewOutcome.APPROVE_FOR_STATED_PURPOSE)
    assert decision.is_investment_recommendation is False
    assert decision.allocation_authorized is False
    assert decision.execution_authorized is False


def test_original_case_and_decision_are_immutable_snapshots():
    original = case()
    updated, decision = decide_review(
        original, event_id="event-1", decision_id="decision-1",
        reviewer_id="independent-reviewer", outcome=ReviewOutcome.REJECT,
        rationale="synthetic", decided_at=NOW + timedelta(minutes=1),
    )
    assert original.state is ReviewState.PENDING
    assert original.events == ()
    assert updated.events[0].prior_state is ReviewState.PENDING
    assert updated.events[0].new_state is ReviewState.REJECTED
    with pytest.raises((AttributeError, TypeError)):
        decision.rationale = "rewritten"


def test_duplicate_decision_transition_is_rejected():
    updated, _ = reviewed_case()
    with pytest.raises(ValueError, match="not_pending"):
        decide_review(
            updated, event_id="event-2", decision_id="decision-2",
            reviewer_id="another-reviewer", outcome=ReviewOutcome.APPROVE_FOR_STATED_PURPOSE,
            rationale="second decision", decided_at=NOW + timedelta(minutes=2),
        )


def test_appeal_is_a_separate_event_and_does_not_rewrite_original_decision():
    original, decision = reviewed_case()
    appealed = submit_appeal(
        original, event_id="appeal-event", appeal_id="appeal-1",
        appellant_id="synthetic-appellant", reason="synthetic appeal reason",
        submitted_at=NOW + timedelta(minutes=2),
    )
    assert original.state is ReviewState.REJECTED
    assert original.decision_id == decision.decision_id
    assert appealed.state is ReviewState.APPEALED
    assert appealed.decision_id == decision.decision_id
    assert appealed.events[-1].action == "appeal_submitted"


def test_only_completed_review_can_be_appealed_and_only_once():
    with pytest.raises(ValueError, match="completed_decisions"):
        submit_appeal(
            case(), event_id="appeal-event", appeal_id="appeal-1",
            appellant_id="appellant", reason="reason", submitted_at=NOW + timedelta(minutes=1),
        )
    appealed = submit_appeal(
        reviewed_case()[0], event_id="appeal-event", appeal_id="appeal-1",
        appellant_id="appellant", reason="reason", submitted_at=NOW + timedelta(minutes=2),
    )
    with pytest.raises(ValueError, match="completed_decisions"):
        submit_appeal(
            appealed, event_id="appeal-event-2", appeal_id="appeal-2",
            appellant_id="appellant", reason="again", submitted_at=NOW + timedelta(minutes=3),
        )


def test_rereview_is_new_case_linked_to_original_decision():
    original, decision = reviewed_case()
    appealed = submit_appeal(
        original, event_id="appeal-event", appeal_id="appeal-1",
        appellant_id="synthetic-appellant", reason="reason",
        submitted_at=NOW + timedelta(minutes=2),
    )
    rereview = open_rereview(
        appealed, new_case_id="case-2", event_id="rereview-event",
        opened_by="appeal-coordinator", opened_at=NOW + timedelta(minutes=3),
    )
    assert rereview.case_id == "case-2"
    assert rereview.state is ReviewState.RE_REVIEW_PENDING
    assert rereview.prior_decision_id == decision.decision_id
    assert rereview.prior_reviewer_id == "independent-reviewer"


def test_rereview_rejects_original_reviewer_and_appellant():
    original, _ = reviewed_case()
    appealed = submit_appeal(
        original, event_id="appeal-event", appeal_id="appeal-1",
        appellant_id="synthetic-appellant", reason="reason",
        submitted_at=NOW + timedelta(minutes=2),
    )
    rereview = open_rereview(
        appealed, new_case_id="case-2", event_id="rereview-event",
        opened_by="appeal-coordinator", opened_at=NOW + timedelta(minutes=3),
    )
    for reviewer in ("independent-reviewer", "synthetic-appellant", "appeal-coordinator"):
        with pytest.raises(ValueError, match="separation_of_duties"):
            decide_review(
                rereview, event_id=f"event-{reviewer}", decision_id=f"decision-{reviewer}",
                reviewer_id=reviewer, outcome=ReviewOutcome.REJECT,
                rationale="synthetic", decided_at=NOW + timedelta(minutes=4),
            )


def test_reviewer_can_complete_rereview_only_with_new_independent_actor():
    original, _ = reviewed_case()
    appealed = submit_appeal(
        original, event_id="appeal-event", appeal_id="appeal-1",
        appellant_id="synthetic-appellant", reason="reason",
        submitted_at=NOW + timedelta(minutes=2),
    )
    rereview = open_rereview(
        appealed, new_case_id="case-2", event_id="rereview-event",
        opened_by="appeal-coordinator", opened_at=NOW + timedelta(minutes=3),
    )
    final_case, final_decision = decide_review(
        rereview, event_id="final-event", decision_id="decision-2",
        reviewer_id="fresh-reviewer", outcome=ReviewOutcome.REJECT,
        rationale="independent synthetic re-review", decided_at=NOW + timedelta(minutes=4),
    )
    assert final_case.state is ReviewState.REJECTED
    assert final_decision.decision_id != rereview.prior_decision_id


def test_event_time_and_duplicate_event_id_are_validated():
    with pytest.raises(ValueError, match="timezone_aware"):
        open_review_case(
            case_id="bad", tenant_id="t", subject_id="s", purpose="p",
            policy_id="x", policy_version="1", evidence_ids=("e",),
            opened_by="creator", opened_at=datetime(2026, 12, 26, 12, 0),
        )
    updated, _ = reviewed_case()
    with pytest.raises(ValueError, match="duplicate_event_id"):
        submit_appeal(
            updated, event_id="event-1", appeal_id="appeal-1",
            appellant_id="appellant", reason="reason", submitted_at=NOW + timedelta(minutes=2),
        )
