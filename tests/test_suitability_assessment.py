from dataclasses import replace
from datetime import datetime, timedelta, timezone
import hashlib

import pytest

from nexora.suitability.assessment import AssessmentStatus, assess_suitability
from nexora.suitability.audit_chain import verify_audit_chain
from nexora.suitability.contradictions import EvidenceAssertion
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


def test_audit_chain_is_extended_and_invalid_chain_cannot_be_extended():
    first = assess()
    second = assess(assessment_id="assessment-2", audit_events=first.audit_events, case_id="review-2")
    assert len(second.audit_events) == 2
    assert verify_audit_chain(second.audit_events) == (True, None)
    altered = (replace(first.audit_events[0], event_type="tampered"),)
    with pytest.raises(ValueError, match="invalid_audit_chain"):
        assess(assessment_id="assessment-3", audit_events=altered, case_id="review-3")


def test_no_assessment_outcome_grants_recommendation_allocation_or_execution_authority():
    for result in (assess(), assess(consent=None), assess(evidence=())):
        assert result.is_investment_recommendation is False
        assert result.allocation_authorized is False
        assert result.execution_authorized is False


def test_duplicate_evidence_ids_are_rejected():
    with pytest.raises(ValueError, match="duplicate_evidence_id"):
        assess(evidence=(evidence(), evidence()))
