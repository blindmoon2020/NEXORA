"""Synthetic-only fail-closed P3 assessment orchestration."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import Enum
import hashlib
import json

from .audit_chain import AuditEvent, append_audit_event, verify_audit_chain
from .contradictions import ContradictionStatus, EvidenceAssertion, detect_contradictions
from .governance import (
    ConsentRecord, EvidenceRecord, EvidenceStatus, PolicySelectionError,
    PolicyVersion, consent_is_valid, evaluate_evidence, select_policy,
)
from .review import ReviewCase


class AssessmentStatus(str, Enum):
    BLOCKED_POLICY_NOT_APPROVED = "blocked_policy_not_approved"
    BLOCKED_NO_VALID_CONSENT = "blocked_no_valid_consent"
    BLOCKED_EVIDENCE_INVALID = "blocked_evidence_invalid"
    CONFLICT_REQUIRES_REVIEW = "conflict_requires_review"
    PENDING_HUMAN_REVIEW = "pending_human_review"


@dataclass(frozen=True, slots=True)
class AssessmentResult:
    assessment_id: str
    tenant_id: str
    subject_id: str
    purpose: str
    status: AssessmentStatus
    policy_id: str
    policy_version: str
    evidence_ids: tuple[str, ...]
    reason_codes: tuple[str, ...]
    review_case: ReviewCase | None
    audit_events: tuple[AuditEvent, ...]
    is_investment_recommendation: bool = False
    allocation_authorized: bool = False
    execution_authorized: bool = False

    def __post_init__(self) -> None:
        for field in ("assessment_id", "tenant_id", "subject_id", "purpose", "policy_id", "policy_version"):
            value = getattr(self, field)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{field}_must_be_non_empty")
        if not isinstance(self.status, AssessmentStatus):
            raise ValueError("status_must_be_AssessmentStatus")
        if (
            not isinstance(self.evidence_ids, tuple)
            or any(not isinstance(item, str) or not item.strip() for item in self.evidence_ids)
            or len(set(self.evidence_ids)) != len(self.evidence_ids)
        ):
            raise ValueError("evidence_ids_must_be_unique_immutable_non_empty_strings")
        if not isinstance(self.reason_codes, tuple) or any(not isinstance(x, str) or not x.strip() for x in self.reason_codes):
            raise ValueError("reason_codes_must_be_immutable_non_empty_strings")
        if not isinstance(self.audit_events, tuple) or not self.audit_events or any(not isinstance(x, AuditEvent) for x in self.audit_events):
            raise ValueError("audit_events_must_be_non_empty_immutable_AuditEvent_tuple")
        chain_valid, chain_error = verify_audit_chain(self.audit_events)
        if not chain_valid:
            raise ValueError(f"assessment_audit_chain_invalid:{chain_error}")
        if any(event.tenant_id != self.tenant_id for event in self.audit_events):
            raise ValueError("assessment_audit_chain_tenant_mismatch")
        if any(event.aggregate_id != self.assessment_id for event in self.audit_events):
            raise ValueError("assessment_audit_chain_aggregate_mismatch")
        expected_event_type = f"suitability.assessment.{self.status.value}"
        if self.audit_events[0].event_type != expected_event_type:
            raise ValueError("assessment_audit_chain_status_event_mismatch")
        expected_payload_sha256 = _payload_digest(
            assessment_id=self.assessment_id,
            tenant_id=self.tenant_id,
            subject_id=self.subject_id,
            purpose=self.purpose,
            status=self.status,
            policy_id=self.policy_id,
            policy_version=self.policy_version,
            evidence_ids=self.evidence_ids,
            reasons=self.reason_codes,
        )
        if self.audit_events[0].payload_sha256 != expected_payload_sha256:
            raise ValueError("assessment_audit_chain_payload_digest_mismatch")
        if any(not event.event_type.startswith("suitability.review.") for event in self.audit_events[1:]):
            raise ValueError("assessment_audit_chain_followup_event_type_invalid")
        for field in ("is_investment_recommendation", "allocation_authorized", "execution_authorized"):
            if type(getattr(self, field)) is not bool or getattr(self, field):
                raise ValueError("assessment_cannot_grant_investment_or_execution_authority")
        review_required = self.status in (
            AssessmentStatus.PENDING_HUMAN_REVIEW, AssessmentStatus.CONFLICT_REQUIRES_REVIEW
        )
        if review_required != (self.review_case is not None):
            raise ValueError("review_case_presence_must_match_assessment_status")
        if self.review_case is not None:
            expected = (
                ("tenant_id", self.tenant_id),
                ("subject_id", self.subject_id),
                ("purpose", self.purpose),
                ("policy_id", self.policy_id),
                ("policy_version", self.policy_version),
                ("evidence_ids", self.evidence_ids),
            )
            if any(getattr(self.review_case, field) != value for field, value in expected):
                raise ValueError("assessment_review_case_scope_mismatch")


def _text(value: str, field: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field}_must_be_non_empty")


def _aware(value: datetime) -> None:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("as_of_must_be_timezone_aware")


def _payload_digest(
    *, assessment_id: str, tenant_id: str, subject_id: str, purpose: str,
    status: AssessmentStatus, policy_id: str, policy_version: str,
    evidence_ids: tuple[str, ...], reasons: tuple[str, ...],
) -> str:
    payload = {
        "assessment_id": assessment_id,
        "tenant_id": tenant_id,
        "subject_id": subject_id,
        "purpose": purpose,
        "status": status.value,
        "policy_id": policy_id,
        "policy_version": policy_version,
        "evidence_ids": list(evidence_ids),
        "reason_codes": list(reasons),
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def assess_suitability(
    *, assessment_id: str, tenant_id: str, subject_id: str, purpose: str,
    policy_id: str, policy_version: str, jurisdiction: str,
    policies: tuple[PolicyVersion, ...], consent: ConsentRecord | None,
    evidence: tuple[EvidenceRecord, ...], assertions: tuple[EvidenceAssertion, ...],
    as_of: datetime, case_id: str, case_created_by: str, actor_ref: str,
    audit_events: tuple[AuditEvent, ...] = (),
    max_evidence_age: timedelta | None = None,
) -> AssessmentResult:
    """Compose the P3 gates; a passing automated result only opens human review."""
    for field, value in (
        ("assessment_id", assessment_id), ("tenant_id", tenant_id), ("subject_id", subject_id),
        ("purpose", purpose), ("policy_id", policy_id), ("policy_version", policy_version),
        ("jurisdiction", jurisdiction), ("case_id", case_id),
        ("case_created_by", case_created_by), ("actor_ref", actor_ref),
    ):
        _text(value, field)
    _aware(as_of)
    if not isinstance(evidence, tuple) or any(not isinstance(x, EvidenceRecord) for x in evidence):
        raise TypeError("evidence_must_be_immutable_tuple_of_EvidenceRecord")
    if len({x.evidence_id for x in evidence}) != len(evidence):
        raise ValueError("duplicate_evidence_id")
    if not isinstance(assertions, tuple) or any(not isinstance(x, EvidenceAssertion) for x in assertions):
        raise TypeError("assertions_must_be_immutable_tuple_of_EvidenceAssertion")
    evidence_by_id = {x.evidence_id: x for x in evidence}
    if any(evidence_by_id.get(x.evidence.evidence_id) != x.evidence for x in assertions):
        raise ValueError("assertion_evidence_must_match_assessment_snapshot")
    evidence_ids = tuple(sorted(evidence_by_id))

    try:
        selected = select_policy(
            policies, policy_id=policy_id, version=policy_version, jurisdiction=jurisdiction,
            purpose=purpose, as_of=as_of,
        )
    except PolicySelectionError:
        return _build_result(
            assessment_id, tenant_id, subject_id, purpose,
            AssessmentStatus.BLOCKED_POLICY_NOT_APPROVED, policy_id, policy_version,
            evidence_ids, ("policy_exact_version_missing_unapproved_or_out_of_scope",),
            None, audit_events, as_of, actor_ref,
        )

    if consent is None or not consent_is_valid(
        consent, tenant_id=tenant_id, subject_id=subject_id, purpose=purpose,
        policy_id=selected.policy_id, policy_version=selected.version, as_of=as_of,
    ):
        return _build_result(
            assessment_id, tenant_id, subject_id, purpose,
            AssessmentStatus.BLOCKED_NO_VALID_CONSENT, selected.policy_id, selected.version,
            evidence_ids, ("missing_revoked_or_scope_mismatched_consent",),
            None, audit_events, as_of, actor_ref,
        )

    # Freshness is a mandatory P3 gate. A missing policy must never silently
    # disable stale-evidence checks; keep the outcome blocked until an explicit
    # policy-derived maximum age is supplied.
    if max_evidence_age is None:
        return _build_result(
            assessment_id, tenant_id, subject_id, purpose,
            AssessmentStatus.BLOCKED_EVIDENCE_INVALID, selected.policy_id, selected.version,
            evidence_ids, ("evidence_freshness_policy_missing",), None,
            audit_events, as_of, actor_ref,
        )
    if not isinstance(max_evidence_age, timedelta) or max_evidence_age < timedelta(0):
        raise ValueError("max_evidence_age must be a non-negative timedelta")

    missing = set(selected.required_evidence_types) - {x.evidence_type for x in evidence}
    evidence_reasons = ["required_evidence_type_missing"] if missing else []
    for item in evidence:
        status, reasons = evaluate_evidence(
            item, tenant_id=tenant_id, subject_id=subject_id, purpose=purpose,
            as_of=as_of, max_age=max_evidence_age, jurisdiction=jurisdiction,
        )
        if status is EvidenceStatus.BLOCKED:
            evidence_reasons.extend(f"{item.evidence_id}:{reason}" for reason in reasons)
    if evidence_reasons:
        return _build_result(
            assessment_id, tenant_id, subject_id, purpose,
            AssessmentStatus.BLOCKED_EVIDENCE_INVALID, selected.policy_id, selected.version,
            evidence_ids, tuple(sorted(set(evidence_reasons))), None, audit_events, as_of, actor_ref,
        )

    report = detect_contradictions(
        assertions, tenant_id=tenant_id, subject_id=subject_id, purpose=purpose,
        as_of=as_of, max_age=max_evidence_age, jurisdiction=jurisdiction,
    )
    if report.status is ContradictionStatus.BLOCKED_INVALID_EVIDENCE:
        return _build_result(
            assessment_id, tenant_id, subject_id, purpose,
            AssessmentStatus.BLOCKED_EVIDENCE_INVALID, selected.policy_id, selected.version,
            evidence_ids, ("assertion_contains_invalid_evidence",), None,
            audit_events, as_of, actor_ref,
        )

    case = ReviewCase(
        case_id=case_id, tenant_id=tenant_id, subject_id=subject_id, purpose=purpose,
        policy_id=selected.policy_id, policy_version=selected.version,
        evidence_ids=evidence_ids, created_by=case_created_by, created_at=as_of,
    )
    if report.status is ContradictionStatus.CONFLICT_REQUIRES_REVIEW:
        status = AssessmentStatus.CONFLICT_REQUIRES_REVIEW
        reasons = ("verified_evidence_conflict_requires_human_review",)
    else:
        status = AssessmentStatus.PENDING_HUMAN_REVIEW
        reasons = ("automated_gates_passed_human_review_required",)
    return _build_result(
        assessment_id, tenant_id, subject_id, purpose, status,
        selected.policy_id, selected.version, evidence_ids, reasons,
        case, audit_events, as_of, actor_ref,
    )


def _build_result(assessment_id: str, tenant_id: str, subject_id: str, purpose: str,
                  status: AssessmentStatus, policy_id: str, policy_version: str,
                  evidence_ids: tuple[str, ...], reasons: tuple[str, ...],
                  review_case: ReviewCase | None, audit_events: tuple[AuditEvent, ...],
                  as_of: datetime, actor_ref: str) -> AssessmentResult:
    chain = append_audit_event(
        audit_events, event_id=f"{assessment_id}:{len(audit_events) + 1}",
        tenant_id=tenant_id, aggregate_id=assessment_id,
        event_type=f"suitability.assessment.{status.value}", actor_ref=actor_ref,
        occurred_at=as_of,
        payload_sha256=_payload_digest(
            assessment_id=assessment_id,
            tenant_id=tenant_id,
            subject_id=subject_id,
            purpose=purpose,
            status=status,
            policy_id=policy_id,
            policy_version=policy_version,
            evidence_ids=evidence_ids,
            reasons=reasons,
        ),
    )
    return AssessmentResult(
        assessment_id=assessment_id, tenant_id=tenant_id, subject_id=subject_id,
        purpose=purpose, status=status, policy_id=policy_id, policy_version=policy_version,
        evidence_ids=evidence_ids, reason_codes=reasons, review_case=review_case,
        audit_events=chain,
    )
