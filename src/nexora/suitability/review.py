"""Immutable human-review and appeal workflow for synthetic P3 fixtures only.

This module is pure in-memory domain logic. It does not authenticate reviewers,
persist records, establish real-world authority, or grant investment/execution rights.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from enum import Enum


class ReviewState(str, Enum):
    PENDING = "pending_human_review"
    APPROVED = "review_approved_for_stated_purpose"
    REJECTED = "review_rejected"
    APPEALED = "appealed"
    RE_REVIEW_PENDING = "re_review_pending"


class ReviewOutcome(str, Enum):
    APPROVE_FOR_STATED_PURPOSE = "approve_for_stated_purpose"
    REJECT = "reject"


@dataclass(frozen=True, slots=True)
class ReviewEvent:
    event_id: str
    actor_id: str
    action: str
    occurred_at: datetime
    prior_state: ReviewState
    new_state: ReviewState
    rationale: str


@dataclass(frozen=True, slots=True)
class ReviewCase:
    case_id: str
    tenant_id: str
    subject_id: str
    purpose: str
    policy_id: str
    policy_version: str
    evidence_ids: tuple[str, ...]
    opened_by: str
    opened_at: datetime
    state: ReviewState = ReviewState.PENDING
    evidence_correction_actors: tuple[str, ...] = ()
    reviewer_id: str | None = None
    decision_id: str | None = None
    appellant_id: str | None = None
    appeal_id: str | None = None
    prior_decision_id: str | None = None
    prior_reviewer_id: str | None = None
    events: tuple[ReviewEvent, ...] = ()

    def __post_init__(self) -> None:
        for field in ("case_id", "tenant_id", "subject_id", "purpose", "policy_id", "policy_version", "opened_by"):
            _text(getattr(self, field), field)
        _aware(self.opened_at, "opened_at")
        if not isinstance(self.evidence_ids, tuple) or not self.evidence_ids:
            raise ValueError("evidence_ids_must_be_non_empty_immutable_tuple")
        if any(not isinstance(item, str) or not item.strip() for item in self.evidence_ids):
            raise ValueError("evidence_ids_must_contain_non_empty_values")
        if len(set(self.evidence_ids)) != len(self.evidence_ids):
            raise ValueError("evidence_ids_must_be_unique")
        for field in ("evidence_correction_actors", "events"):
            if not isinstance(getattr(self, field), tuple):
                raise ValueError(f"{field}_must_be_immutable_tuple")
        if any(not isinstance(actor, str) or not actor.strip() for actor in self.evidence_correction_actors):
            raise ValueError("evidence_correction_actors_invalid")
        if not isinstance(self.state, ReviewState):
            raise ValueError("invalid_review_state")
        if self.state is not ReviewState.PENDING and self.state is not ReviewState.RE_REVIEW_PENDING:
            if self.reviewer_id is None or self.decision_id is None:
                raise ValueError("completed_review_requires_reviewer_and_decision")
        if self.state is ReviewState.APPEALED and (self.appellant_id is None or self.appeal_id is None):
            raise ValueError("appealed_case_requires_appeal_metadata")


@dataclass(frozen=True, slots=True)
class ReviewDecision:
    decision_id: str
    case_id: str
    reviewer_id: str
    outcome: ReviewOutcome
    rationale: str
    decided_at: datetime
    tenant_id: str
    subject_id: str
    purpose: str
    policy_id: str
    policy_version: str
    evidence_ids: tuple[str, ...]
    is_investment_recommendation: bool = False
    allocation_authorized: bool = False
    execution_authorized: bool = False


def _text(value: str, field: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field}_must_be_non_empty")


def _aware(value: datetime, field: str) -> None:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field}_must_be_timezone_aware")


def _event(case: ReviewCase, event_id: str, actor_id: str, action: str,
           occurred_at: datetime, new_state: ReviewState, rationale: str) -> ReviewEvent:
    _text(event_id, "event_id")
    _text(actor_id, "actor_id")
    _text(rationale, "rationale")
    _aware(occurred_at, "occurred_at")
    if occurred_at < case.opened_at:
        raise ValueError("event_cannot_precede_case")
    if case.events and occurred_at < case.events[-1].occurred_at:
        raise ValueError("event_timestamps_must_be_monotonic")
    if any(item.event_id == event_id for item in case.events):
        raise ValueError("duplicate_event_id")
    return ReviewEvent(event_id, actor_id, action, occurred_at, case.state, new_state, rationale)


def open_review_case(*, case_id: str, tenant_id: str, subject_id: str, purpose: str,
                     policy_id: str, policy_version: str, evidence_ids: tuple[str, ...],
                     opened_by: str, opened_at: datetime,
                     evidence_correction_actors: tuple[str, ...] = ()) -> ReviewCase:
    return ReviewCase(
        case_id=case_id, tenant_id=tenant_id, subject_id=subject_id, purpose=purpose,
        policy_id=policy_id, policy_version=policy_version, evidence_ids=evidence_ids,
        opened_by=opened_by, opened_at=opened_at,
        evidence_correction_actors=evidence_correction_actors,
    )


def decide_review(case: ReviewCase, *, event_id: str, decision_id: str,
                  reviewer_id: str, outcome: ReviewOutcome, rationale: str,
                  decided_at: datetime) -> tuple[ReviewCase, ReviewDecision]:
    if not isinstance(case, ReviewCase) or not isinstance(outcome, ReviewOutcome):
        raise TypeError("case_and_outcome_types_invalid")
    if case.state not in (ReviewState.PENDING, ReviewState.RE_REVIEW_PENDING):
        raise ValueError("case_not_pending_review")
    _text(decision_id, "decision_id")
    _text(reviewer_id, "reviewer_id")
    _text(rationale, "rationale")
    _aware(decided_at, "decided_at")
    if decided_at < case.opened_at:
        raise ValueError("decision_cannot_precede_case")
    prohibited = {case.opened_by, *case.evidence_correction_actors}
    if case.prior_reviewer_id:
        prohibited.add(case.prior_reviewer_id)
    if case.appellant_id:
        prohibited.add(case.appellant_id)
    if reviewer_id in prohibited:
        raise ValueError("reviewer_separation_of_duties_violation")
    new_state = (
        ReviewState.APPROVED
        if outcome is ReviewOutcome.APPROVE_FOR_STATED_PURPOSE
        else ReviewState.REJECTED
    )
    event = _event(case, event_id, reviewer_id, "review_decided", decided_at, new_state, rationale)
    updated = replace(
        case, state=new_state, reviewer_id=reviewer_id, decision_id=decision_id,
        events=case.events + (event,),
    )
    decision = ReviewDecision(
        decision_id=decision_id, case_id=case.case_id, reviewer_id=reviewer_id,
        outcome=outcome, rationale=rationale, decided_at=decided_at,
        tenant_id=case.tenant_id, subject_id=case.subject_id, purpose=case.purpose,
        policy_id=case.policy_id, policy_version=case.policy_version,
        evidence_ids=case.evidence_ids,
    )
    return updated, decision


def submit_appeal(case: ReviewCase, *, event_id: str, appeal_id: str,
                  appellant_id: str, reason: str, submitted_at: datetime) -> ReviewCase:
    if not isinstance(case, ReviewCase):
        raise TypeError("case_must_be_ReviewCase")
    if case.state not in (ReviewState.APPROVED, ReviewState.REJECTED):
        raise ValueError("only_completed_decisions_can_be_appealed")
    _text(appeal_id, "appeal_id")
    _text(appellant_id, "appellant_id")
    _text(reason, "reason")
    _aware(submitted_at, "submitted_at")
    if submitted_at < case.events[-1].occurred_at:
        raise ValueError("appeal_cannot_precede_decision")
    event = _event(case, event_id, appellant_id, "appeal_submitted", submitted_at, ReviewState.APPEALED, reason)
    return replace(case, state=ReviewState.APPEALED, appellant_id=appellant_id,
                   appeal_id=appeal_id, events=case.events + (event,))


def open_rereview(case: ReviewCase, *, new_case_id: str, event_id: str,
                  opened_by: str, opened_at: datetime) -> ReviewCase:
    if not isinstance(case, ReviewCase) or case.state is not ReviewState.APPEALED:
        raise ValueError("rereview_requires_submitted_appeal")
    _text(new_case_id, "new_case_id")
    if new_case_id == case.case_id:
        raise ValueError("rereview_requires_new_case_id")
    event = _event(case, event_id, opened_by, "rereview_opened", opened_at,
                   ReviewState.RE_REVIEW_PENDING, "appeal accepted for independent re-review")
    return ReviewCase(
        case_id=new_case_id, tenant_id=case.tenant_id, subject_id=case.subject_id,
        purpose=case.purpose, policy_id=case.policy_id, policy_version=case.policy_version,
        evidence_ids=case.evidence_ids, opened_by=opened_by, opened_at=opened_at,
        evidence_correction_actors=case.evidence_correction_actors,
        prior_decision_id=case.decision_id, prior_reviewer_id=case.reviewer_id,
        appellant_id=case.appellant_id,
        state=ReviewState.RE_REVIEW_PENDING, events=(event,),
    )
