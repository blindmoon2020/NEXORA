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

__all__ = [
    "ConsentRecord",
    "EvidenceRecord",
    "EvidenceState",
    "EvidenceStatus",
    "PolicyApproval",
    "PolicyLifecycle",
    "PolicySelectionError",
    "PolicyVersion",
    "consent_is_valid",
    "evaluate_evidence",
    "revoke_consent",
    "select_policy",
]
