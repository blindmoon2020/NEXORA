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
from .review import (\n    ReviewCase,\n    ReviewDecision,\n    ReviewEvent,\n    ReviewOutcome,\n    ReviewState,\n    decide_review,\n    open_rereview,\n    open_review_case,\n    submit_appeal,\n)\nfrom .contradictions import (
    Contradiction,
    ContradictionReport,
    ContradictionStatus,
    EvidenceAssertion,
    detect_contradictions,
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
    "PolicyVersion",\n    "ReviewCase",\n    "ReviewDecision",\n    "ReviewEvent",\n    "ReviewOutcome",\n    "ReviewState",
    "consent_is_valid",
    "detect_contradictions",
    "evaluate_evidence",
    "revoke_consent",\n    "decide_review",\n    "open_rereview",\n    "open_review_case",\n    "submit_appeal",
    "select_policy",
]
