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
    "consent_is_valid",
    "detect_contradictions",\n    "AppealEvent",\n    "ReviewCase",\n    "ReviewCaseState",\n    "ReviewDecisionEvent",\n    "ReviewDecisionKind",\n    "create_re_review_case",\n    "decide_review",\n    "submit_appeal",
    "evaluate_evidence",
    "revoke_consent",
    "select_policy",
]
