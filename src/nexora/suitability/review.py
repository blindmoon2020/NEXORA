"""Synthetic-only human review and appeal state transitions.

Reviewer roles and identities are metadata supplied by the caller. This module
does not authenticate actors or establish their real-world authorization.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from enum import Enum


def _text(value: str, field: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string")


def _aware(value: datetime, field: str) -> None:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be a timezone-aware datetime")


def _unique_text_tuple(value: tuple[str, ...], field: str) -> None:
    if not isinstance(value, tuple):
        raise ValueError(f"{field} must be an immutable tuple")
    if any(not isinstance(item, str) or not item.strip() for item in value):
        raise ValueError(f"{field} must contain non-empty strings")
    if len(set(value)) != len(value):
        raise ValueError(f"{field} must contain unique values")


class ReviewDecisionKind(str, Enum):
    APPROVE = "approve"
    REJECT = "reject"


class ReviewCaseState(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    APPEALED = "appealed"


@dataclass(frozen=True, slots=True)
class ReviewDecisionEvent:
    reviewer_id: str
    reviewer_role: str
    decision: ReviewDecisionKind
    rationale: str
    occurred_at: datetime

    def __post_init__(self) -> None:
        _text(self.reviewer_id, "reviewer_id")
        _text(self.reviewer_role, "reviewer_role")
        _text(self.rationale, "rationale")
        if not isinstance(self.decision, ReviewDecisionKind):
            raise ValueError("decision must be a ReviewDecisionKind")
        _aware(self.occurred_at, "occurred_at")


@dataclass(frozen=True, slots=True)
class AppealEvent:
    appeal_id: str
    case_id: str
    appellant_id: str
    rationale: str
    occurred_at: datetime

    def __post_init__(self) -> None:
        for field in ("appeal_id", "case_id", "appellant_id", "rationale"):
            _text(getattr(self, field), field)
        _aware(self.occurred_at, "occurred_at")


@dataclass(frozen=True, slots=True)
class ReviewCase:
    case_id: str
    tenant_id: str
    subject_id: str
    purpose: str
    policy_id: str
    policy_version: str
    evidence_ids: tuple[str, ...]
    created_by: str
    created_at: datetime
    prior_case_id: str | None = None
    excluded_reviewer_ids: tuple[str, ...] = ()
    evidence_correction_actor_ids: tuple[str, ...] = ()
    state: ReviewCaseState = ReviewCaseState.PENDING
    decision_event: ReviewDecisionEvent | None = None
    appeal_event: AppealEvent | None = None

    def __post_init__(self) -> None:
        for field in (
            "case_id", "tenant_id", "subject_id", "purpose",
            "policy_id", "policy_version", "created_by",
        ):
            _text(getattr(self, field), field)
        _aware(self.created_at, "created_at")
        if self.prior_case_id is not None:
            _text(self.prior_case_id, "prior_case_id")
            if self.prior_case_id == self.case_id:
                raise ValueError("prior_case_id cannot equal case_id")
        for field in ("evidence_ids", "excluded_reviewer_ids", "evidence_correction_actor_ids"):
            _unique_text_tuple(getattr(self, field), field)
        if not isinstance(self.state, ReviewCaseState):
            raise ValueError("state must be a ReviewCaseState")
        if self.decision_event is not None and not isinstance(self.decision_event, ReviewDecisionEvent):
            raise ValueError("decision_event must be a ReviewDecisionEvent or None")
        if self.appeal_event is not None and not isinstance(self.appeal_event, AppealEvent):
            raise ValueError("appeal_event must be an AppealEvent or None")
        if self.state is ReviewCaseState.PENDING:
            if self.decision_event is not None or self.appeal_event is not None:
                raise ValueError("pending case cannot contain a decision or appeal event")
        elif self.state is ReviewCaseState.APPROVED:
            if self.decision_event is None or self.decision_event.decision is not ReviewDecisionKind.APPROVE or self.appeal_event is not None:
                raise ValueError("approved case requires one approval event and no appeal")
            if self.decision_event.occurred_at < self.created_at:
                raise ValueError("review decision cannot precede case creation")
        elif self.state is ReviewCaseState.REJECTED:
            if self.decision_event is None or self.decision_event.decision is not ReviewDecisionKind.REJECT or self.appeal_event is not None:
                raise ValueError("rejected case requires one rejection event and no appeal")
            if self.decision_event.occurred_at < self.created_at:
                raise ValueError("review decision cannot precede case creation")
        elif self.state is ReviewCaseState.APPEALED:
            if self.decision_event is None or self.appeal_event is None:
                raise ValueError("appealed case must preserve its original decision and appeal event")
            if self.appeal_event.case_id != self.case_id:
                raise ValueError("appeal event must reference this case")
            if self.decision_event.occurred_at < self.created_at:
                raise ValueError("review decision cannot precede case creation")
            if self.appeal_event.occurred_at < self.decision_event.occurred_at:
                raise ValueError("appeal cannot precede the review decision")


def decide_review(
    case: ReviewCase,
    *,
    reviewer_id: str,
    reviewer_role: str,
    decision: ReviewDecisionKind,
    rationale: str,
    decided_at: datetime,
) -> ReviewCase:
    """Return a new case snapshot with an immutable decision event."""
    if not isinstance(case, ReviewCase):
        raise TypeError("case must be a ReviewCase")
    if case.state is not ReviewCaseState.PENDING:
        raise ValueError("review_case_not_pending")
    _text(reviewer_id, "reviewer_id")
    if reviewer_id == case.created_by:
        raise ValueError("reviewer_cannot_review_own_case")
    if reviewer_id in case.evidence_correction_actor_ids:
        raise ValueError("reviewer_cannot_review_own_evidence_correction")
    if reviewer_id in case.excluded_reviewer_ids:
        raise ValueError("reviewer_not_independent_of_prior_decision")
    event = ReviewDecisionEvent(
        reviewer_id=reviewer_id,
        reviewer_role=reviewer_role,
        decision=decision,
        rationale=rationale,
        occurred_at=decided_at,
    )
    state = (
        ReviewCaseState.APPROVED
        if decision is ReviewDecisionKind.APPROVE
        else ReviewCaseState.REJECTED
    )
    return replace(case, state=state, decision_event=event)


def submit_appeal(
    case: ReviewCase,
    *,
    appeal_id: str,
    appellant_id: str,
    rationale: str,
    submitted_at: datetime,
) -> ReviewCase:
    """Append an appeal as a new immutable snapshot; preserve the first decision."""
    if not isinstance(case, ReviewCase):
        raise TypeError("case must be a ReviewCase")
    if case.state not in (ReviewCaseState.APPROVED, ReviewCaseState.REJECTED):
        raise ValueError("only_a_final_review_decision_can_be_appealed")
    event = AppealEvent(
        appeal_id=appeal_id,
        case_id=case.case_id,
        appellant_id=appellant_id,
        rationale=rationale,
        occurred_at=submitted_at,
    )
    if submitted_at < case.decision_event.occurred_at:
        raise ValueError("appeal cannot precede the review decision")
    return replace(case, state=ReviewCaseState.APPEALED, appeal_event=event)


def create_re_review_case(
    previous_case: ReviewCase,
    appeal: AppealEvent,
    *,
    case_id: str,
    created_by: str,
    created_at: datetime,
) -> ReviewCase:
    """Create a new linked case and exclude the previous reviewer from re-review."""
    if not isinstance(previous_case, ReviewCase) or not isinstance(appeal, AppealEvent):
        raise TypeError("previous_case and appeal must be review domain records")
    if previous_case.state is not ReviewCaseState.APPEALED or previous_case.appeal_event != appeal:
        raise ValueError("a matching recorded appeal is required for re-review")
    if case_id == previous_case.case_id:
        raise ValueError("re-review must use a new case_id")
    _aware(created_at, "created_at")
    if created_at < appeal.occurred_at:
        raise ValueError("re-review case cannot precede its appeal")
    previous_reviewer = previous_case.decision_event.reviewer_id
    excluded = tuple(sorted(set(previous_case.excluded_reviewer_ids) | {previous_reviewer}))
    return ReviewCase(
        case_id=case_id,
        tenant_id=previous_case.tenant_id,
        subject_id=previous_case.subject_id,
        purpose=previous_case.purpose,
        policy_id=previous_case.policy_id,
        policy_version=previous_case.policy_version,
        evidence_ids=previous_case.evidence_ids,
        created_by=created_by,
        created_at=created_at,
        prior_case_id=previous_case.case_id,
        excluded_reviewer_ids=excluded,
        evidence_correction_actor_ids=previous_case.evidence_correction_actor_ids,
    )
