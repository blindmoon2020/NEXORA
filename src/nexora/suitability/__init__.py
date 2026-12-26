"""Synthetic-only suitability governance primitives.

These domain objects are not wired to APIs, persistence, investor data, allocation,
or execution. Production use remains blocked by the independent P2 acceptance gate.
"""
from .governance import (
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
from .contradictions import (
    Contradiction,
    ContradictionReport,
    ContradictionStatus,
    EvidenceAssertion,
    detect_contradictions,
)
from .review import (
    ReviewCase,
    ReviewDecision,
    ReviewEvent,
    ReviewOutcome,
    ReviewState,
    decide_review,
    open_rereview,
    open_review_case,
    submit_appeal,
)

__all__ = [
    "ConsentRecord",
    "Contradiction",
    "ContradictionReport",
    "ContradictionStatus",
    "EvidenceAssertion",
    "EvidenceRecord",
    "EvidenceState",
    "EvidenceStatus",
    "PolicyApproval",
    "PolicyLifecycle",
    "PolicySelectionError",
    "PolicyVersion",
    "ReviewCase",
    "ReviewDecision",
    "ReviewEvent",
    "ReviewOutcome",
    "ReviewState",
    "consent_is_valid",
    "detect_contradictions",
    "evaluate_evidence",
    "revoke_consent",
    "select_policy",
    "decide_review",
    "open_rereview",
    "open_review_case",
    "submit_appeal",
]
