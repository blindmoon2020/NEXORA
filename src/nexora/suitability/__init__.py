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
from .audit_chain import AuditEvent, append_audit_event, verify_audit_chain
from .review import (
    AppealEvent,
    ReviewCase,
    ReviewCaseState,
    ReviewDecisionEvent,
    ReviewDecisionKind,
    create_re_review_case,
    decide_review,
    submit_appeal,
)

__all__ = [
    "AuditEvent",
    "append_audit_event",
    "verify_audit_chain",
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
    "AppealEvent",
    "ReviewCase",
    "ReviewCaseState",
    "ReviewDecisionEvent",
    "ReviewDecisionKind",
    "consent_is_valid",
    "create_re_review_case",
    "decide_review",
    "detect_contradictions",
    "evaluate_evidence",
    "revoke_consent",
    "select_policy",
    "submit_appeal",
]
