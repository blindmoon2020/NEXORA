"""Synthetic-only suitability governance primitives.

These domain objects are not wired to APIs, persistence, investor data, allocation,
or execution. Production use remains blocked by the independent P2 acceptance gate.
"""
from .governance import (
    ConsentRecord,\n    Contradiction,\n    ContradictionReport,\n    ContradictionStatus,\n    EvidenceAssertion,
    EvidenceRecord,
    EvidenceState,
    EvidenceStatus,
    PolicyApproval,
    PolicyLifecycle,
    PolicySelectionError,
    PolicyVersion,
    consent_is_valid,\n    detect_contradictions,
    evaluate_evidence,
    revoke_consent,
    select_policy,
)

__all__ = [
    "ConsentRecord",\n    "Contradiction",\n    "ContradictionReport",\n    "ContradictionStatus",\n    "EvidenceAssertion",
    "EvidenceRecord",
    "EvidenceState",
    "EvidenceStatus",
    "PolicyApproval",
    "PolicyLifecycle",
    "PolicySelectionError",
    "PolicyVersion",
    "consent_is_valid",\n    "detect_contradictions",
    "evaluate_evidence",
    "revoke_consent",
    "select_policy",
]
