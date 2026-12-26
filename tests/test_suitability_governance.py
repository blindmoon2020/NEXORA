from datetime import datetime, timedelta, timezone
import hashlib

import pytest

from nexora.suitability.governance import (
    ConsentRecord,
    EvidenceRecord,
    EvidenceState,
    EvidenceStatus,
    PolicyApproval,
    PolicyLifecycle,
    PolicySelectionError,
    PolicyVersion,
    consent_is_valid,
    evaluate_evidence,
    revoke_consent,
    select_policy,
)
from nexora.suitability.contradictions import (
    ContradictionStatus,
    EvidenceAssertion,
    detect_contradictions,
)


NOW = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)
DIGEST = hashlib.sha256(b"synthetic fixture only").hexdigest()


def approved_policy(**overrides):
    values = dict(
        policy_id="synthetic-policy",
        version="1.0.0",
        jurisdiction="TEST",
        effective_from=NOW - timedelta(days=1),
        effective_until=NOW + timedelta(days=30),
        owner_id="policy-owner",
        allowed_purposes=("portfolio_profile_comparison",),
        required_evidence_types=("synthetic-income",),
        document_sha256=hashlib.sha256(b"synthetic policy document").hexdigest(),
        document_content="synthetic policy document",
        lifecycle=PolicyLifecycle.APPROVED,
        approvals=(PolicyApproval("independent-reviewer", "reviewer", NOW - timedelta(hours=1)),),
    )
    values.update(overrides)
    return PolicyVersion(**values)


def consent(**overrides):
    values = dict(
        consent_id="consent-1",
        tenant_id="tenant-a",
        subject_id="subject-synthetic-a",
        purpose="portfolio_profile_comparison",
        data_categories=("synthetic-risk-facts",),
        notice_version="notice-1",
        locale="en",
        policy_id="synthetic-policy",
        policy_version="1.0.0",
        granted_at=NOW - timedelta(hours=1),
        granted_by="synthetic-actor",
    )
    values.update(overrides)
    return ConsentRecord(**values)


def evidence(**overrides):
    values = dict(
        evidence_id="evidence-1",
        tenant_id="tenant-a",
        subject_id="subject-synthetic-a",
        evidence_type="synthetic-income",
        purpose="portfolio_profile_comparison",
        source_id="synthetic-fixture-source",
        acquisition_method="test-fixture",
        collected_at=NOW - timedelta(minutes=10),
        observed_at=NOW - timedelta(minutes=5),
        document_sha256=DIGEST,
        verification_state=EvidenceState.VERIFIED,
        verifier_id="synthetic-verifier",
        jurisdiction="TEST",
        locale="en",
    )
    values.update(overrides)
    return EvidenceRecord(**values)


def test_policy_selection_requires_exact_approved_independently_reviewed_version():
    policy = approved_policy()
    assert select_policy(
        (policy,), policy_id=policy.policy_id, version=policy.version,
        jurisdiction="TEST", purpose="portfolio_profile_comparison", as_of=NOW,
    ) is policy


@pytest.mark.parametrize("changes,reason", [
    ({"lifecycle": PolicyLifecycle.DRAFT}, "policy_not_approved"),
    ({"approvals": ()}, "policy_not_approved"),
    ({"approvals": (PolicyApproval("policy-owner", "owner", NOW),)}, "policy_not_approved"),
    ({"effective_from": NOW + timedelta(seconds=1)}, "policy_not_approved"),
    ({"effective_until": NOW}, "policy_not_approved"),
    ({"allowed_purposes": ("other-purpose",)}, "policy_not_approved"),
])
def test_policy_selection_fails_closed(changes, reason):
    policy = approved_policy(**changes)
    with pytest.raises(PolicySelectionError, match=reason):
        select_policy(
            (policy,), policy_id=policy.policy_id, version=policy.version,
            jurisdiction="TEST", purpose="portfolio_profile_comparison", as_of=NOW,
        )


def test_policy_never_falls_back_to_another_version_or_jurisdiction():
    older = approved_policy(version="0.9.0")
    with pytest.raises(PolicySelectionError, match="exact_policy_version"):
        select_policy(
            (older,), policy_id=older.policy_id, version="1.0.0",
            jurisdiction="TEST", purpose="portfolio_profile_comparison", as_of=NOW,
        )
    with pytest.raises(PolicySelectionError, match="jurisdiction_mismatch"):
        select_policy(
            (older,), policy_id=older.policy_id, version="0.9.0",
            jurisdiction="OTHER", purpose="portfolio_profile_comparison", as_of=NOW,
        )


def test_policy_rejects_mutable_collections_duplicate_approvers_and_bad_digest():
    with pytest.raises(ValueError):
        approved_policy(allowed_purposes=["portfolio_profile_comparison"])
    with pytest.raises(ValueError):
        approved_policy(approvals=(
            PolicyApproval("reviewer", "risk", NOW),
            PolicyApproval("reviewer", "compliance", NOW),
        ))
    with pytest.raises(ValueError):
        approved_policy(document_sha256="not-a-digest")
    with pytest.raises(ValueError, match="policy_document_digest_mismatch"):
        approved_policy(document_sha256=DIGEST)


def test_policy_is_immutable():
    policy = approved_policy()
    with pytest.raises((AttributeError, TypeError)):
        policy.version = "2.0.0"


def test_consent_is_bound_to_exact_tenant_subject_purpose_and_policy():
    record = consent()
    assert consent_is_valid(
        record, tenant_id="tenant-a", subject_id="subject-synthetic-a",
        purpose="portfolio_profile_comparison", policy_id="synthetic-policy",
        policy_version="1.0.0", as_of=NOW,
    )
    for kwargs in (
        {"tenant_id": "tenant-b"},
        {"subject_id": "subject-b"},
        {"purpose": "other-purpose"},
        {"policy_id": "other-policy"},
        {"policy_version": "2.0.0"},
    ):
        values = dict(
            tenant_id="tenant-a", subject_id="subject-synthetic-a",
            purpose="portfolio_profile_comparison", policy_id="synthetic-policy",
            policy_version="1.0.0", as_of=NOW,
        )
        values.update(kwargs)
        assert not consent_is_valid(record, **values)


def test_revocation_is_immutable_and_blocks_future_processing():
    record = consent()
    revoked = revoke_consent(
        record, revoked_at=NOW, revoked_by="synthetic-privacy-reviewer",
    )
    assert record.revoked_at is None
    assert not consent_is_valid(
        revoked, tenant_id="tenant-a", subject_id="subject-synthetic-a",
        purpose="portfolio_profile_comparison", policy_id="synthetic-policy",
        policy_version="1.0.0", as_of=NOW,
    )
    assert consent_is_valid(
        revoked, tenant_id="tenant-a", subject_id="subject-synthetic-a",
        purpose="portfolio_profile_comparison", policy_id="synthetic-policy",
        policy_version="1.0.0", as_of=NOW - timedelta(seconds=1),
    )
    with pytest.raises(ValueError, match="already_revoked"):
        revoke_consent(revoked, revoked_at=NOW + timedelta(seconds=1), revoked_by="actor")


def test_consent_rejects_revocation_before_grant_and_naive_timestamps():
    with pytest.raises(ValueError):
        revoke_consent(consent(), revoked_at=NOW - timedelta(days=1), revoked_by="actor")
    with pytest.raises(ValueError):
        consent(granted_at=datetime(2026, 12, 26, 12, 0))


def test_verified_evidence_requires_exact_provenance_and_is_current():
    result = evaluate_evidence(
        evidence(), tenant_id="tenant-a", subject_id="subject-synthetic-a",
        purpose="portfolio_profile_comparison", as_of=NOW,
        max_age=timedelta(hours=1), jurisdiction="TEST",
    )
    assert result == (EvidenceStatus.VALID, ())


@pytest.mark.parametrize("changes,reason", [
    ({"verification_state": EvidenceState.UNVERIFIED, "verifier_id": None}, "evidence_not_verified"),
    ({"verification_state": EvidenceState.REJECTED, "verifier_id": None}, "evidence_not_verified"),
    ({"tenant_id": "tenant-b"}, "evidence_tenant_mismatch"),
    ({"subject_id": "subject-b"}, "evidence_subject_mismatch"),
    ({"purpose": "other-purpose"}, "evidence_purpose_mismatch"),
    ({"collected_at": NOW + timedelta(seconds=1), "observed_at": NOW + timedelta(seconds=1)}, "evidence_future_dated"),
    ({"valid_from": NOW + timedelta(seconds=1)}, "evidence_not_yet_valid"),
    ({"expires_at": NOW}, "evidence_expired"),
    ({"observed_at": NOW - timedelta(days=2)}, "evidence_stale"),
    ({"jurisdiction": "OTHER"}, "evidence_jurisdiction_mismatch"),
])
def test_evidence_invalidity_is_non_compensable(changes, reason):
    result, reasons = evaluate_evidence(
        evidence(**changes), tenant_id="tenant-a", subject_id="subject-synthetic-a",
        purpose="portfolio_profile_comparison", as_of=NOW,
        max_age=timedelta(hours=1), jurisdiction="TEST",
    )
    assert result is EvidenceStatus.BLOCKED
    assert reason in reasons


def test_evidence_rejects_invalid_timestamp_digest_and_missing_verifier():
    with pytest.raises(ValueError):
        evidence(document_sha256="bad")
    with pytest.raises(ValueError):
        evidence(verification_state=EvidenceState.VERIFIED, verifier_id=None)
    with pytest.raises(ValueError):
        evidence(observed_at=datetime(2026, 12, 26, 12, 0))


def test_policy_approval_metadata_must_not_be_future_dated():
    policy = approved_policy(
        approvals=(PolicyApproval("independent-reviewer", "reviewer", NOW + timedelta(seconds=1)),)
    )
    with pytest.raises(PolicySelectionError, match="policy_not_approved"):
        select_policy(
            (policy,), policy_id=policy.policy_id, version=policy.version,
            jurisdiction="TEST", purpose="portfolio_profile_comparison", as_of=NOW,
        )


def test_consent_data_categories_are_required_unique_and_immutable():
    with pytest.raises(ValueError):
        consent(data_categories=())
    with pytest.raises(ValueError):
        consent(data_categories=("synthetic-risk-facts", "synthetic-risk-facts"))
    with pytest.raises(ValueError):
        consent(data_categories=["synthetic-risk-facts"])


def test_contradiction_detection_uses_exact_values_and_requires_review():
    first = EvidenceAssertion(evidence(), "risk_capacity", "moderate")
    second = EvidenceAssertion(
        evidence(evidence_id="evidence-2", source_id="synthetic-source-b"),
        "risk_capacity", "high",
    )
    report = detect_contradictions(
        (first, second), tenant_id="tenant-a", subject_id="subject-synthetic-a",
        purpose="portfolio_profile_comparison", as_of=NOW,
        max_age=timedelta(hours=1), jurisdiction="TEST",
    )
    assert report.status is ContradictionStatus.CONFLICT_REQUIRES_REVIEW
    assert len(report.conflicts) == 1
    assert report.conflicts[0].claim_key == "risk_capacity"
    assert report.conflicts[0].evidence_ids == ("evidence-1", "evidence-2")
    assert report.conflicts[0].distinct_value_count == 2


def test_identical_claims_do_not_create_a_contradiction():
    first = EvidenceAssertion(evidence(), "risk_capacity", "moderate")
    second = EvidenceAssertion(
        evidence(evidence_id="evidence-2", source_id="synthetic-source-b"),
        "risk_capacity", "moderate",
    )
    report = detect_contradictions(
        (first, second), tenant_id="tenant-a", subject_id="subject-synthetic-a",
        purpose="portfolio_profile_comparison", as_of=NOW,
    )
    assert report.status is ContradictionStatus.CLEAR
    assert report.conflicts == ()


def test_invalid_evidence_blocks_contradiction_resolution_and_is_reported():
    valid = EvidenceAssertion(evidence(), "risk_capacity", "moderate")
    invalid = EvidenceAssertion(
        evidence(evidence_id="evidence-2", tenant_id="tenant-b"),
        "risk_capacity", "high",
    )
    report = detect_contradictions(
        (valid, invalid), tenant_id="tenant-a", subject_id="subject-synthetic-a",
        purpose="portfolio_profile_comparison", as_of=NOW,
    )
    assert report.status is ContradictionStatus.BLOCKED_INVALID_EVIDENCE
    assert report.conflicts == ()
    assert report.blocked_evidence == (("evidence-2", ("evidence_tenant_mismatch",)),)


def test_empty_evidence_is_unassessed_not_clear():
    report = detect_contradictions(
        (), tenant_id="tenant-a", subject_id="subject-synthetic-a",
        purpose="portfolio_profile_comparison", as_of=NOW,
    )
    assert report.status is ContradictionStatus.UNASSESSED_NO_EVIDENCE


def test_duplicate_evidence_reference_with_conflicting_claims_is_not_silently_deduplicated():
    record = evidence()
    report = detect_contradictions(
        (
            EvidenceAssertion(record, "risk_capacity", "moderate"),
            EvidenceAssertion(record, "risk_capacity", "high"),
        ),
        tenant_id="tenant-a", subject_id="subject-synthetic-a",
        purpose="portfolio_profile_comparison", as_of=NOW,
    )
    assert report.status is ContradictionStatus.CONFLICT_REQUIRES_REVIEW
    assert report.conflicts[0].evidence_ids == ("evidence-1",)
    assert report.conflicts[0].distinct_value_count == 2


def test_contradiction_input_must_be_an_immutable_tuple_of_assertions():
    with pytest.raises(TypeError):
        detect_contradictions(
            [EvidenceAssertion(evidence(), "risk_capacity", "moderate")],
            tenant_id="tenant-a", subject_id="subject-synthetic-a",
            purpose="portfolio_profile_comparison", as_of=NOW,
        )


from nexora.suitability.review import (
    ReviewCase,
    ReviewCaseState,
    ReviewDecisionKind,
    create_re_review_case,
    decide_review,
    submit_appeal,
)


def review_case(**overrides):
    values = dict(
        case_id="review-1",
        tenant_id="tenant-a",
        subject_id="subject-synthetic-a",
        purpose="portfolio_profile_comparison",
        policy_id="synthetic-policy",
        policy_version="1.0.0",
        evidence_ids=("evidence-1",),
        created_by="synthetic-case-creator",
        created_at=NOW - timedelta(hours=1),
        evidence_correction_actor_ids=("synthetic-corrector",),
    )
    values.update(overrides)
    return ReviewCase(**values)


def test_human_review_requires_independent_reviewer_and_preserves_original_snapshot():
    pending = review_case()
    approved = decide_review(
        pending, reviewer_id="synthetic-reviewer", reviewer_role="reviewer",
        decision=ReviewDecisionKind.APPROVE, rationale="synthetic review complete",
        decided_at=NOW,
    )
    assert pending.state is ReviewCaseState.PENDING
    assert pending.decision_event is None
    assert approved.state is ReviewCaseState.APPROVED
    assert approved.decision_event.reviewer_id == "synthetic-reviewer"


def test_reviewer_cannot_review_own_case_or_own_evidence_correction():
    with pytest.raises(ValueError, match="own_case"):
        decide_review(
            review_case(), reviewer_id="synthetic-case-creator", reviewer_role="reviewer",
            decision=ReviewDecisionKind.REJECT, rationale="synthetic", decided_at=NOW,
        )
    with pytest.raises(ValueError, match="own_evidence_correction"):
        decide_review(
            review_case(), reviewer_id="synthetic-corrector", reviewer_role="reviewer",
            decision=ReviewDecisionKind.REJECT, rationale="synthetic", decided_at=NOW,
        )


def test_review_decision_is_terminal_and_cannot_be_overwritten():
    approved = decide_review(
        review_case(), reviewer_id="synthetic-reviewer", reviewer_role="reviewer",
        decision=ReviewDecisionKind.APPROVE, rationale="synthetic", decided_at=NOW,
    )
    with pytest.raises(ValueError, match="not_pending"):
        decide_review(
            approved, reviewer_id="another-reviewer", reviewer_role="reviewer",
            decision=ReviewDecisionKind.REJECT, rationale="overwrite", decided_at=NOW,
        )


def test_appeal_is_a_separate_event_and_does_not_overwrite_original_decision():
    approved = decide_review(
        review_case(), reviewer_id="synthetic-reviewer", reviewer_role="reviewer",
        decision=ReviewDecisionKind.APPROVE, rationale="initial synthetic decision",
        decided_at=NOW,
    )
    appealed = submit_appeal(
        approved, appeal_id="appeal-1", appellant_id="synthetic-appellant",
        rationale="request independent re-review", submitted_at=NOW + timedelta(minutes=1),
    )
    assert approved.state is ReviewCaseState.APPROVED
    assert approved.appeal_event is None
    assert appealed.state is ReviewCaseState.APPEALED
    assert appealed.decision_event == approved.decision_event
    assert appealed.appeal_event.case_id == approved.case_id


def test_pending_review_cannot_be_appealed():
    with pytest.raises(ValueError, match="final_review_decision"):
        submit_appeal(
            review_case(), appeal_id="appeal-1", appellant_id="synthetic-appellant",
            rationale="synthetic", submitted_at=NOW,
        )


def test_re_review_is_a_new_case_and_excludes_previous_reviewer():
    first = decide_review(
        review_case(), reviewer_id="synthetic-reviewer", reviewer_role="reviewer",
        decision=ReviewDecisionKind.REJECT, rationale="initial synthetic decision",
        decided_at=NOW,
    )
    appealed = submit_appeal(
        first, appeal_id="appeal-1", appellant_id="synthetic-appellant",
        rationale="request re-review", submitted_at=NOW + timedelta(minutes=1),
    )
    second = create_re_review_case(
        appealed, appealed.appeal_event, case_id="review-2",
        created_by="synthetic-appellant", created_at=NOW + timedelta(minutes=2),
    )
    assert second.case_id != first.case_id
    assert second.prior_case_id == first.case_id
    assert second.state is ReviewCaseState.PENDING
    assert second.evidence_ids == first.evidence_ids
    with pytest.raises(ValueError, match="not_independent"):
        decide_review(
            second, reviewer_id="synthetic-reviewer", reviewer_role="reviewer",
            decision=ReviewDecisionKind.APPROVE, rationale="same reviewer", decided_at=NOW,
        )
    approved_again = decide_review(
        second, reviewer_id="synthetic-reviewer-2", reviewer_role="reviewer",
        decision=ReviewDecisionKind.APPROVE, rationale="independent synthetic re-review",
        decided_at=NOW + timedelta(minutes=3),
    )
    assert approved_again.state is ReviewCaseState.APPROVED


def test_re_review_requires_matching_appeal_and_new_case_id():
    first = decide_review(
        review_case(), reviewer_id="synthetic-reviewer", reviewer_role="reviewer",
        decision=ReviewDecisionKind.REJECT, rationale="initial", decided_at=NOW,
    )
    appealed = submit_appeal(
        first, appeal_id="appeal-1", appellant_id="synthetic-appellant",
        rationale="appeal", submitted_at=NOW + timedelta(minutes=1),
    )
    with pytest.raises(ValueError, match="matching_recorded_appeal"):
        create_re_review_case(
            appealed, type(appealed.appeal_event)(
                appeal_id="other", case_id="review-1", appellant_id="synthetic-appellant",
                rationale="not matching", occurred_at=NOW + timedelta(minutes=1),
            ),
            case_id="review-2", created_by="synthetic-appellant",
            created_at=NOW + timedelta(minutes=2),
        )
    with pytest.raises(ValueError, match="new case_id"):
        create_re_review_case(
            appealed, appealed.appeal_event, case_id="review-1",
            created_by="synthetic-appellant", created_at=NOW + timedelta(minutes=2),
        )


def test_review_and_re_review_timestamps_cannot_precede_their_parent_events():
    with pytest.raises(ValueError, match="decision cannot precede"):
        decide_review(
            review_case(), reviewer_id="synthetic-reviewer", reviewer_role="reviewer",
            decision=ReviewDecisionKind.APPROVE, rationale="synthetic",
            decided_at=NOW - timedelta(hours=2),
        )
    first = decide_review(
        review_case(), reviewer_id="synthetic-reviewer", reviewer_role="reviewer",
        decision=ReviewDecisionKind.REJECT, rationale="initial", decided_at=NOW,
    )
    appealed = submit_appeal(
        first, appeal_id="appeal-1", appellant_id="synthetic-appellant",
        rationale="appeal", submitted_at=NOW + timedelta(minutes=1),
    )
    with pytest.raises(ValueError, match="cannot precede its appeal"):
        create_re_review_case(
            appealed, appealed.appeal_event, case_id="review-2",
            created_by="synthetic-appellant", created_at=NOW,
        )
