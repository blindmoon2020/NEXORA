from dataclasses import fields, replace
from datetime import datetime, timedelta, timezone
import hashlib
import itertools

import pytest

from nexora.suitability.audit_chain import (
    GENESIS_HASH,
    append_audit_event,
    verify_audit_chain,
)
from nexora.suitability.contradictions import (
    ContradictionStatus,
    EvidenceAssertion,
    detect_contradictions,
)
from nexora.suitability.governance import (
    ConsentRecord,
    EvidenceRecord,
    EvidenceState,
    PolicyApproval,
    PolicyLifecycle,
    PolicySelectionError,
    PolicyVersion,
    consent_is_valid,
    evaluate_evidence,
    revoke_consent,
    select_policy,
)
from nexora.suitability.review import (
    AppealEvent,
    ReviewCase,
    ReviewCaseState,
    ReviewDecisionKind,
    create_re_review_case,
    decide_review,
    submit_appeal,
)

NOW = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)
DIGEST = hashlib.sha256(b"synthetic evidence bytes").hexdigest()


def policy(**overrides):
    values = dict(
        policy_id="synthetic-policy", version="1.0.0", jurisdiction="TEST",
        effective_from=NOW - timedelta(days=1), effective_until=NOW + timedelta(days=30),
        owner_id="policy-owner", allowed_purposes=("portfolio_profile_comparison",),
        required_evidence_types=("synthetic-income",),
        document_sha256=hashlib.sha256(b"synthetic policy document").hexdigest(),
        document_content="synthetic policy document", lifecycle=PolicyLifecycle.APPROVED,
        approvals=(PolicyApproval("independent-reviewer", "reviewer", NOW - timedelta(hours=1)),),
    )
    values.update(overrides)
    return PolicyVersion(**values)


def consent(**overrides):
    values = dict(
        consent_id="consent-1", tenant_id="tenant-a", subject_id="subject-synthetic-a",
        purpose="portfolio_profile_comparison", data_categories=("synthetic-risk-facts",),
        notice_version="notice-1", locale="en", policy_id="synthetic-policy",
        policy_version="1.0.0", granted_at=NOW - timedelta(hours=1), granted_by="synthetic-actor",
    )
    values.update(overrides)
    return ConsentRecord(**values)


def evidence(**overrides):
    values = dict(
        evidence_id="evidence-1", tenant_id="tenant-a", subject_id="subject-synthetic-a",
        evidence_type="synthetic-income", purpose="portfolio_profile_comparison",
        source_id="synthetic-fixture-source", acquisition_method="test-fixture",
        collected_at=NOW - timedelta(minutes=10), observed_at=NOW - timedelta(minutes=5),
        document_sha256=DIGEST, verification_state=EvidenceState.VERIFIED,
        verifier_id="synthetic-verifier", jurisdiction="TEST", locale="en",
    )
    values.update(overrides)
    return EvidenceRecord(**values)


def review_case(**overrides):
    values = dict(
        case_id="review-1", tenant_id="tenant-a", subject_id="subject-synthetic-a",
        purpose="portfolio_profile_comparison", policy_id="synthetic-policy",
        policy_version="1.0.0", evidence_ids=("synthetic-evidence-1",),
        created_by="synthetic-case-creator", created_at=NOW - timedelta(hours=1),
        evidence_correction_actor_ids=("synthetic-corrector",),
    )
    values.update(overrides)
    return ReviewCase(**values)


def test_policy_selection_property_exact_version_only_never_falls_back():
    policies = tuple(policy(version=f"1.{minor}.0") for minor in range(8))
    for requested in range(8):
        selected = select_policy(
            policies, policy_id="synthetic-policy", version=f"1.{requested}.0",
            jurisdiction="TEST", purpose="portfolio_profile_comparison", as_of=NOW,
        )
        assert selected.version == f"1.{requested}.0"
    for missing in ("0.9.9", "2.0.0", "1.8.0", ""):
        with pytest.raises((PolicySelectionError, ValueError)):
            select_policy(
                policies, policy_id="synthetic-policy", version=missing,
                jurisdiction="TEST", purpose="portfolio_profile_comparison", as_of=NOW,
            )


def test_policy_metamorphic_draft_expired_and_wrong_purpose_never_become_selectable():
    baseline = policy()
    mutations = (
        replace(baseline, lifecycle=PolicyLifecycle.DRAFT),
        replace(baseline, effective_until=NOW),
        replace(baseline, allowed_purposes=("different-purpose",)),
    )
    for candidate in mutations:
        with pytest.raises(PolicySelectionError):
            select_policy(
                (candidate,), policy_id=candidate.policy_id, version=candidate.version,
                jurisdiction="TEST", purpose="portfolio_profile_comparison", as_of=NOW,
            )


def test_consent_binding_property_each_scope_mismatch_fails_closed():
    record = consent()
    dimensions = (
        ("tenant_id", "other-tenant"), ("subject_id", "other-subject"),
        ("purpose", "other-purpose"), ("policy_id", "other-policy"),
        ("policy_version", "99.0"),
    )
    base = dict(
        tenant_id="tenant-a", subject_id="subject-synthetic-a",
        purpose="portfolio_profile_comparison", policy_id="synthetic-policy",
        policy_version="1.0.0", as_of=NOW,
    )
    assert consent_is_valid(record, **base)
    for field, wrong_value in dimensions:
        candidate = dict(base)
        candidate[field] = wrong_value
        assert consent_is_valid(record, **candidate) is False


def test_consent_revocation_metamorphic_validity_never_returns_after_revocation():
    revoked = revoke_consent(consent(), revoked_at=NOW, revoked_by="synthetic-privacy-reviewer")
    for seconds in range(-60, 61):
        moment = NOW + timedelta(seconds=seconds)
        valid = consent_is_valid(
            revoked, tenant_id="tenant-a", subject_id="subject-synthetic-a",
            purpose="portfolio_profile_comparison", policy_id="synthetic-policy",
            policy_version="1.0.0", as_of=moment,
        )
        assert valid is (seconds < 0)


def test_evidence_invalidity_metamorphic_adding_staleness_never_improves_validity():
    fresh = evidence()
    baseline, _ = evaluate_evidence(
        fresh, tenant_id="tenant-a", subject_id="subject-synthetic-a",
        purpose="portfolio_profile_comparison", as_of=NOW,
        max_age=timedelta(days=7), jurisdiction="TEST",
    )
    assert baseline.value == "valid"
    for age_days in (8, 30, 365):
        stale = replace(fresh, observed_at=NOW - timedelta(days=age_days))
        status, _ = evaluate_evidence(
            stale, tenant_id="tenant-a", subject_id="subject-synthetic-a",
            purpose="portfolio_profile_comparison", as_of=NOW,
            max_age=timedelta(days=7), jurisdiction="TEST",
        )
        assert status.value == "blocked"


def test_evidence_scope_and_verification_mutations_are_non_compensable():
    valid = evidence()
    mutations = (
        replace(valid, tenant_id="other-tenant"),
        replace(valid, subject_id="other-subject"),
        replace(valid, purpose="other-purpose"),
        replace(valid, verification_state=EvidenceState.UNVERIFIED, verifier_id=None),
        replace(valid, verification_state=EvidenceState.REJECTED, verifier_id=None),
        replace(valid, jurisdiction="OTHER"),
    )
    for candidate in mutations:
        status, reasons = evaluate_evidence(
            candidate, tenant_id="tenant-a", subject_id="subject-synthetic-a",
            purpose="portfolio_profile_comparison", as_of=NOW,
            max_age=timedelta(days=7), jurisdiction="TEST",
        )
        assert status.value == "blocked"
        assert reasons


def test_contradiction_detection_is_permutation_invariant():
    assertions = (
        EvidenceAssertion(evidence(evidence_id="e1"), "risk_capacity", "moderate"),
        EvidenceAssertion(evidence(evidence_id="e2"), "risk_capacity", "high"),
        EvidenceAssertion(evidence(evidence_id="e3"), "liquidity_need", "low"),
    )
    reports = [
        detect_contradictions(
            order, tenant_id="tenant-a", subject_id="subject-synthetic-a",
            purpose="portfolio_profile_comparison", as_of=NOW,
            max_age=timedelta(days=7), jurisdiction="TEST",
        )
        for order in itertools.permutations(assertions)
    ]
    assert all(report == reports[0] for report in reports)
    assert reports[0].status is ContradictionStatus.CONFLICT_REQUIRES_REVIEW


def test_adding_invalid_evidence_cannot_clear_an_existing_contradiction():
    assertions = (
        EvidenceAssertion(evidence(evidence_id="e1"), "risk_capacity", "moderate"),
        EvidenceAssertion(evidence(evidence_id="e2"), "risk_capacity", "high"),
    )
    baseline = detect_contradictions(
        assertions, tenant_id="tenant-a", subject_id="subject-synthetic-a",
        purpose="portfolio_profile_comparison", as_of=NOW,
        max_age=timedelta(days=7), jurisdiction="TEST",
    )
    invalid = EvidenceAssertion(evidence(evidence_id="e3", tenant_id="wrong-tenant"), "risk_capacity", "moderate")
    changed = detect_contradictions(
        assertions + (invalid,), tenant_id="tenant-a", subject_id="subject-synthetic-a",
        purpose="portfolio_profile_comparison", as_of=NOW,
        max_age=timedelta(days=7), jurisdiction="TEST",
    )
    assert baseline.status is ContradictionStatus.CONFLICT_REQUIRES_REVIEW
    assert changed.status is ContradictionStatus.BLOCKED_INVALID_EVIDENCE
    assert changed.conflicts == baseline.conflicts


@pytest.mark.parametrize("decision_kind", [ReviewDecisionKind.APPROVE, ReviewDecisionKind.REJECT])
def test_review_approval_and_rejection_never_grant_investment_or_execution_authority(decision_kind):
    pending = review_case()
    decided = decide_review(
        pending, reviewer_id="synthetic-reviewer", reviewer_role="reviewer",
        decision=decision_kind, rationale="synthetic rationale", decided_at=NOW,
    )
    assert decided.state in (ReviewCaseState.APPROVED, ReviewCaseState.REJECTED)
    decision_fields = {item.name for item in fields(decided.decision_event)}
    assert not ({"allocation_authorized", "execution_authorized", "investment_recommendation"} & decision_fields)
    assert not hasattr(decided, "allocation_authorized")
    assert not hasattr(decided, "execution_authorized")


def test_appeal_re_review_property_preserves_original_and_excludes_prior_reviewer():
    first = decide_review(
        review_case(), reviewer_id="synthetic-reviewer-1", reviewer_role="reviewer",
        decision=ReviewDecisionKind.REJECT, rationale="initial synthetic decision", decided_at=NOW,
    )
    appealed = submit_appeal(
        first, appeal_id="appeal-1", appellant_id="synthetic-appellant",
        rationale="synthetic appeal", submitted_at=NOW + timedelta(minutes=1),
    )
    second = create_re_review_case(
        appealed, appealed.appeal_event, case_id="review-2",
        created_by="synthetic-appeal-coordinator", created_at=NOW + timedelta(minutes=2),
    )
    assert appealed.decision_event == first.decision_event
    assert second.prior_case_id == first.case_id
    with pytest.raises(ValueError, match="not_independent"):
        decide_review(
            second, reviewer_id="synthetic-reviewer-1", reviewer_role="reviewer",
            decision=ReviewDecisionKind.APPROVE, rationale="must be excluded",
            decided_at=NOW + timedelta(minutes=3),
        )
    fresh = decide_review(
        second, reviewer_id="synthetic-reviewer-2", reviewer_role="reviewer",
        decision=ReviewDecisionKind.APPROVE, rationale="independent synthetic re-review",
        decided_at=NOW + timedelta(minutes=3),
    )
    assert fresh.state is ReviewCaseState.APPROVED
    decision_fields = {item.name for item in fields(fresh.decision_event)}
    assert not ({"allocation_authorized", "execution_authorized", "investment_recommendation"} & decision_fields)


def append_event(events=(), *, event_id="event-1", tenant_id="tenant-a", minute=0, payload="synthetic-payload"):
    return append_audit_event(
        events, event_id=event_id, tenant_id=tenant_id, aggregate_id="case-1",
        event_type="suitability.reviewed", actor_ref="actor-ref-opaque",
        occurred_at=NOW + timedelta(minutes=minute),
        payload_sha256=hashlib.sha256(payload.encode("utf-8")).hexdigest(),
    )


def test_audit_chain_append_is_immutable_sequential_and_verifiable():
    empty = ()
    first = append_event(empty)
    second = append_event(first, event_id="event-2", minute=1)
    assert empty == ()
    assert len(first) == 1
    assert first[0].sequence == 1
    assert first[0].previous_hash == GENESIS_HASH
    assert second[1].sequence == 2
    assert second[1].previous_hash == first[0].event_hash
    assert verify_audit_chain(second) == (True, None)


def test_audit_chain_hash_is_deterministic_for_identical_event_input():
    left = append_event()
    right = append_event()
    assert left[0].event_hash == right[0].event_hash


def test_audit_chain_detects_payload_and_link_tampering():
    chain = append_event(append_event(), event_id="event-2", minute=1)
    changed_payload = replace(chain[0], payload_sha256=hashlib.sha256(b"tampered").hexdigest())
    assert verify_audit_chain((changed_payload, chain[1])) == (False, "audit_event_hash_mismatch")
    changed_link = replace(chain[1], previous_hash=GENESIS_HASH)
    assert verify_audit_chain((chain[0], changed_link)) == (False, "audit_previous_hash_mismatch")


def test_audit_chain_refuses_to_extend_a_tampered_prior_chain():
    chain = append_event()
    tampered = (replace(chain[0], payload_sha256=hashlib.sha256(b"tampered").hexdigest()),)
    with pytest.raises(ValueError, match="cannot_append_to_invalid_audit_chain"):
        append_event(tampered, event_id="event-2", minute=1)


def test_audit_chain_rejects_duplicate_ids_cross_tenant_and_non_monotonic_time():
    first = append_event()
    with pytest.raises(ValueError, match="duplicate_audit_event_id"):
        append_event(first, event_id="event-1", minute=1)
    with pytest.raises(ValueError, match="tenant_mismatch"):
        append_event(first, event_id="event-2", tenant_id="tenant-b", minute=1)
    with pytest.raises(ValueError, match="monotonic"):
        append_event(first, event_id="event-2", minute=-1)


def test_audit_chain_verification_detects_reordering_and_sequence_gaps():
    chain = append_event(append_event(), event_id="event-2", minute=1)
    assert verify_audit_chain(tuple(reversed(chain)))[0] is False
    gap = replace(chain[1], sequence=3)
    assert verify_audit_chain((chain[0], gap)) == (False, "audit_sequence_mismatch")


def test_audit_chain_requires_aware_timestamps_and_sha256_payload_digest():
    with pytest.raises(ValueError, match="timezone_aware"):
        append_audit_event(
            (), event_id="bad", tenant_id="tenant-a", aggregate_id="case-1",
            event_type="event", actor_ref="actor", occurred_at=datetime(2026, 12, 26, 12, 0),
            payload_sha256=hashlib.sha256(b"x").hexdigest(),
        )
    with pytest.raises(ValueError, match="sha256"):
        append_audit_event(
            (), event_id="bad", tenant_id="tenant-a", aggregate_id="case-1",
            event_type="event", actor_ref="actor", occurred_at=NOW, payload_sha256="bad",
        )


def test_audit_chain_rejects_cross_aggregate_append():
    first = append_event()
    with pytest.raises(ValueError, match="audit_chain_aggregate_mismatch"):
        append_audit_event(
            first,
            event_id="event-other-aggregate",
            tenant_id="tenant-a",
            aggregate_id="another-case",
            event_type="suitability.reviewed",
            actor_ref="actor-ref-opaque",
            occurred_at=NOW + timedelta(minutes=1),
            payload_sha256=hashlib.sha256(b"cross aggregate").hexdigest(),
        )
