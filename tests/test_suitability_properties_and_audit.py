from dataclasses import replace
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
    EvidenceState,
    PolicyLifecycle,
    PolicySelectionError,
    consent_is_valid,
    evaluate_evidence,
    revoke_consent,
    select_policy,
)
from nexora.suitability.review import (
    ReviewOutcome,
    ReviewState,
    decide_review,
    open_rereview,
    open_review_case,
    submit_appeal,
)
from test_suitability_governance import NOW, approved_policy, consent, evidence


def digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def test_policy_selection_property_exact_version_only_never_falls_back():
    policies = tuple(approved_policy(version=f"1.{minor}.0") for minor in range(8))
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


def test_policy_metamorphic_draft_or_expired_or_wrong_purpose_never_becomes_selectable():
    baseline = approved_policy()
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
        ("tenant_id", "other-tenant"),
        ("subject_id", "other-subject"),
        ("purpose", "other-purpose"),
        ("policy_id", "other-policy"),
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
    record = consent()
    revoked = revoke_consent(record, revoked_at=NOW, revoked_by="synthetic-privacy-reviewer")
    for seconds in range(-60, 61):
        moment = NOW + timedelta(seconds=seconds)
        before = consent_is_valid(
            revoked, tenant_id="tenant-a", subject_id="subject-synthetic-a",
            purpose="portfolio_profile_comparison", policy_id="synthetic-policy",
            policy_version="1.0.0", as_of=moment,
        )
        assert before is (seconds < 0)


def test_evidence_invalidity_metamorphic_adding_staleness_never_improves_validity():
    fresh = evidence()
    baseline, reasons = evaluate_evidence(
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


def test_contradiction_metamorphic_adding_invalid_evidence_cannot_clear_conflict():
    assertions = (
        EvidenceAssertion(evidence(evidence_id="e1"), "risk_capacity", "moderate"),
        EvidenceAssertion(evidence(evidence_id="e2"), "risk_capacity", "high"),
    )
    baseline = detect_contradictions(
        assertions, tenant_id="tenant-a", subject_id="subject-synthetic-a",
        purpose="portfolio_profile_comparison", as_of=NOW,
        max_age=timedelta(days=7), jurisdiction="TEST",
    )
    invalid = EvidenceAssertion(
        evidence(evidence_id="e3", tenant_id="wrong-tenant"),
        "risk_capacity", "moderate",
    )
    changed = detect_contradictions(
        assertions + (invalid,), tenant_id="tenant-a", subject_id="subject-synthetic-a",
        purpose="portfolio_profile_comparison", as_of=NOW,
        max_age=timedelta(days=7), jurisdiction="TEST",
    )
    assert baseline.status is ContradictionStatus.CONFLICT_REQUIRES_REVIEW
    assert changed.status is ContradictionStatus.BLOCKED_INVALID_EVIDENCE
    assert changed.conflicts == baseline.conflicts


@pytest.mark.parametrize("outcome", [ReviewOutcome.APPROVE_FOR_STATED_PURPOSE, ReviewOutcome.REJECT])
def test_review_outcome_metamorphic_never_grants_investment_or_execution_authority(outcome):
    case = open_review_case(
        case_id="case-1", tenant_id="tenant-a", subject_id="synthetic-subject",
        purpose="profile_comparison", policy_id="policy-x", policy_version="1.0.0",
        evidence_ids=("synthetic-evidence",), opened_by="creator", opened_at=NOW,
    )
    reviewed, decision = decide_review(
        case, event_id="event-1", decision_id="decision-1",
        reviewer_id="independent-reviewer", outcome=outcome,
        rationale="synthetic rationale", decided_at=NOW + timedelta(minutes=1),
    )
    assert reviewed.state in (ReviewState.APPROVED, ReviewState.REJECTED)
    assert decision.is_investment_recommendation is False
    assert decision.allocation_authorized is False
    assert decision.execution_authorized is False


def test_appeal_and_rereview_metamorphic_preserve_non_authority_and_original_decision():
    case = open_review_case(
        case_id="case-1", tenant_id="tenant-a", subject_id="synthetic-subject",
        purpose="profile_comparison", policy_id="policy-x", policy_version="1.0.0",
        evidence_ids=("synthetic-evidence",), opened_by="creator", opened_at=NOW,
    )
    decided, first = decide_review(
        case, event_id="event-1", decision_id="decision-1",
        reviewer_id="reviewer-1", outcome=ReviewOutcome.APPROVE_FOR_STATED_PURPOSE,
        rationale="synthetic rationale", decided_at=NOW + timedelta(minutes=1),
    )
    appealed = submit_appeal(
        decided, event_id="event-2", appeal_id="appeal-1", appellant_id="appellant",
        reason="synthetic appeal", submitted_at=NOW + timedelta(minutes=2),
    )
    rereview = open_rereview(
        appealed, new_case_id="case-2", event_id="event-3",
        opened_by="appeal-coordinator", opened_at=NOW + timedelta(minutes=3),
    )
    assert appealed.decision_id == first.decision_id
    assert rereview.prior_decision_id == first.decision_id
    _, second = decide_review(
        rereview, event_id="event-4", decision_id="decision-2",
        reviewer_id="reviewer-2", outcome=ReviewOutcome.REJECT,
        rationale="independent synthetic re-review", decided_at=NOW + timedelta(minutes=4),
    )
    assert second.is_investment_recommendation is False
    assert second.allocation_authorized is False
    assert second.execution_authorized is False


def append(events=(), *, event_id="event-1", tenant_id="tenant-a", minute=0, payload="synthetic-payload"):
    return append_audit_event(
        events, event_id=event_id, tenant_id=tenant_id, aggregate_id="case-1",
        event_type="suitability.reviewed", actor_ref="actor-ref-opaque",
        occurred_at=NOW + timedelta(minutes=minute), payload_sha256=digest(payload),
    )


def test_audit_chain_append_is_immutable_sequential_and_verifiable():
    empty = ()
    first = append(empty)
    second = append(first, event_id="event-2", minute=1)
    assert empty == ()
    assert len(first) == 1
    assert first[0].sequence == 1
    assert first[0].previous_hash == GENESIS_HASH
    assert second[1].sequence == 2
    assert second[1].previous_hash == first[0].event_hash
    assert verify_audit_chain(second) == (True, None)


def test_audit_chain_detects_payload_and_link_tampering():
    chain = append(append(), event_id="event-2", minute=1)
    changed_payload = replace(chain[0], payload_sha256=digest("tampered"))
    assert verify_audit_chain((changed_payload, chain[1])) == (False, "audit_event_hash_mismatch")
    changed_link = replace(chain[1], previous_hash=GENESIS_HASH)
    assert verify_audit_chain((chain[0], changed_link))[0] is False


def test_audit_chain_rejects_duplicate_ids_cross_tenant_and_non_monotonic_time():
    first = append()
    with pytest.raises(ValueError, match="duplicate_audit_event_id"):
        append(first, event_id="event-1", minute=1)
    with pytest.raises(ValueError, match="tenant_mismatch"):
        append(first, event_id="event-2", tenant_id="tenant-b", minute=1)
    with pytest.raises(ValueError, match="monotonic"):
        append(first, event_id="event-2", minute=-1)


def test_audit_chain_verification_detects_reordering_and_sequence_gaps():
    chain = append(append(), event_id="event-2", minute=1)
    assert verify_audit_chain(tuple(reversed(chain)))[0] is False
    gap = replace(chain[1], sequence=3)
    assert verify_audit_chain((chain[0], gap)) == (False, "audit_sequence_mismatch")


def test_audit_chain_requires_aware_timestamps_and_sha256_payload_digest():
    with pytest.raises(ValueError, match="timezone_aware"):
        append_audit_event(
            (), event_id="bad", tenant_id="tenant-a", aggregate_id="case-1",
            event_type="event", actor_ref="actor",
            occurred_at=datetime(2026, 12, 26, 12, 0), payload_sha256=digest("x"),
        )
    with pytest.raises(ValueError, match="sha256"):
        append_audit_event(
            (), event_id="bad", tenant_id="tenant-a", aggregate_id="case-1",
            event_type="event", actor_ref="actor", occurred_at=NOW, payload_sha256="bad",
        )
