"""Fail-closed, in-memory P3 governance primitives for synthetic test data only.

Approval metadata here is descriptive test/domain data, not a cryptographic
signature, independent assurance, or proof of a real person's authority.
No persistence, API, client data, recommendation, allocation, or execution
integration is provided by this module.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from enum import Enum
import hashlib
import re


_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


class PolicyLifecycle(str, Enum):
    DRAFT = "draft"
    APPROVED = "approved"
    RETIRED = "retired"


class EvidenceState(str, Enum):
    UNVERIFIED = "unverified"
    VERIFIED = "verified"
    REJECTED = "rejected"


class EvidenceStatus(str, Enum):
    VALID = "valid"
    BLOCKED = "blocked"


class PolicySelectionError(ValueError):
    """An exact policy version is missing, unapproved, or out of scope."""


def _require_text(value: str, field: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string")


def _require_aware(value: datetime, field: str) -> None:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be a timezone-aware datetime")


def _require_digest(value: str, field: str) -> None:
    if not isinstance(value, str) or not _SHA256_RE.fullmatch(value):
        raise ValueError(f"{field} must be a lowercase SHA-256 hex digest")


@dataclass(frozen=True, slots=True)
class PolicyApproval:
    """Approval metadata; this object does not establish real-world authority."""

    approver_id: str
    role: str
    approved_at: datetime
    approved: bool = True

    def __post_init__(self) -> None:
        _require_text(self.approver_id, "approver_id")
        _require_text(self.role, "role")
        _require_aware(self.approved_at, "approved_at")
        if type(self.approved) is not bool:
            raise ValueError("approved must be a boolean")


@dataclass(frozen=True, slots=True)
class PolicyVersion:
    policy_id: str
    version: str
    jurisdiction: str
    effective_from: datetime
    effective_until: datetime | None
    owner_id: str
    allowed_purposes: tuple[str, ...]
    required_evidence_types: tuple[str, ...]
    document_sha256: str
    document_content: str
    lifecycle: PolicyLifecycle = PolicyLifecycle.DRAFT
    approvals: tuple[PolicyApproval, ...] = ()

    def __post_init__(self) -> None:
        for field in ("policy_id", "version", "jurisdiction", "owner_id"):
            _require_text(getattr(self, field), field)
        _require_aware(self.effective_from, "effective_from")
        if self.effective_until is not None:
            _require_aware(self.effective_until, "effective_until")
            if self.effective_until <= self.effective_from:
                raise ValueError("effective_until must be later than effective_from")
        _require_digest(self.document_sha256, "document_sha256")
        _require_text(self.document_content, "document_content")
        actual_digest = hashlib.sha256(self.document_content.encode("utf-8")).hexdigest()
        if actual_digest != self.document_sha256:
            raise ValueError("policy_document_digest_mismatch")
        if not isinstance(self.lifecycle, PolicyLifecycle):
            raise ValueError("lifecycle must be a PolicyLifecycle")
        for field in ("allowed_purposes", "required_evidence_types", "approvals"):
            value = getattr(self, field)
            if not isinstance(value, tuple):
                raise ValueError(f"{field} must be an immutable tuple")
        if not self.allowed_purposes or any(not isinstance(x, str) or not x.strip() for x in self.allowed_purposes):
            raise ValueError("allowed_purposes must contain non-empty values")
        if len(set(self.allowed_purposes)) != len(self.allowed_purposes):
            raise ValueError("allowed_purposes must be unique")
        if any(not isinstance(x, str) or not x.strip() for x in self.required_evidence_types):
            raise ValueError("required_evidence_types must contain non-empty values")
        if len(set(self.required_evidence_types)) != len(self.required_evidence_types):
            raise ValueError("required_evidence_types must be unique")
        if any(not isinstance(item, PolicyApproval) for item in self.approvals):
            raise ValueError("approvals must contain PolicyApproval records")
        approvers = [item.approver_id for item in self.approvals]
        if len(set(approvers)) != len(approvers):
            raise ValueError("policy approver identities must be unique")

    @property
    def has_independent_approval_metadata(self) -> bool:
        return any(
            item.approved and item.approver_id != self.owner_id
            for item in self.approvals
        )

    def is_selectable(self, *, purpose: str, as_of: datetime) -> bool:
        _require_text(purpose, "purpose")
        _require_aware(as_of, "as_of")
        return (
            self.lifecycle is PolicyLifecycle.APPROVED
            and self.has_independent_approval_metadata
            and all(item.approved_at <= as_of for item in self.approvals if item.approved)
            and purpose in self.allowed_purposes
            and self.effective_from <= as_of
            and (self.effective_until is None or as_of < self.effective_until)
        )


def select_policy(
    policies: tuple[PolicyVersion, ...],
    *,
    policy_id: str,
    version: str,
    jurisdiction: str,
    purpose: str,
    as_of: datetime,
) -> PolicyVersion:
    """Select an exact approved policy version; never silently fall back."""
    for field, value in (
        ("policy_id", policy_id),
        ("version", version),
        ("jurisdiction", jurisdiction),
        ("purpose", purpose),
    ):
        _require_text(value, field)
    _require_aware(as_of, "as_of")
    if not isinstance(policies, tuple) or any(not isinstance(p, PolicyVersion) for p in policies):
        raise TypeError("policies must be a tuple of PolicyVersion records")
    matches = [
        item for item in policies
        if item.policy_id == policy_id and item.version == version
    ]
    if len(matches) != 1:
        raise PolicySelectionError("exact_policy_version_missing_or_ambiguous")
    selected = matches[0]
    if selected.jurisdiction != jurisdiction:
        raise PolicySelectionError("policy_jurisdiction_mismatch")
    if not selected.is_selectable(purpose=purpose, as_of=as_of):
        raise PolicySelectionError("policy_not_approved_or_out_of_scope_or_effective_window")
    return selected


@dataclass(frozen=True, slots=True)
class ConsentRecord:
    consent_id: str
    tenant_id: str
    subject_id: str
    purpose: str
    data_categories: tuple[str, ...]
    notice_version: str
    locale: str
    policy_id: str
    policy_version: str
    granted_at: datetime
    granted_by: str
    revoked_at: datetime | None = None
    revoked_by: str | None = None

    def __post_init__(self) -> None:
        for field in (
            "consent_id", "tenant_id", "subject_id", "purpose", "notice_version",
            "locale", "policy_id", "policy_version", "granted_by",
        ):
            _require_text(getattr(self, field), field)
        if not isinstance(self.data_categories, tuple) or not self.data_categories:
            raise ValueError("data_categories must be a non-empty immutable tuple")
        if any(not isinstance(item, str) or not item.strip() for item in self.data_categories):
            raise ValueError("data_categories must contain non-empty values")
        if len(set(self.data_categories)) != len(self.data_categories):
            raise ValueError("data_categories must be unique")
        _require_aware(self.granted_at, "granted_at")
        if self.revoked_at is None and self.revoked_by is not None:
            raise ValueError("revoked_by requires revoked_at")
        if self.revoked_at is not None:
            _require_aware(self.revoked_at, "revoked_at")
            _require_text(self.revoked_by or "", "revoked_by")
            if self.revoked_at < self.granted_at:
                raise ValueError("revoked_at cannot precede granted_at")


def consent_is_valid(
    consent: ConsentRecord,
    *,
    tenant_id: str,
    subject_id: str,
    purpose: str,
    policy_id: str,
    policy_version: str,
    as_of: datetime,
) -> bool:
    """Require exact tenant, subject, purpose and policy binding."""
    if not isinstance(consent, ConsentRecord):
        raise TypeError("consent must be a ConsentRecord")
    _require_aware(as_of, "as_of")
    return (
        consent.tenant_id == tenant_id
        and consent.subject_id == subject_id
        and consent.purpose == purpose
        and consent.policy_id == policy_id
        and consent.policy_version == policy_version
        and consent.granted_at <= as_of
        and (consent.revoked_at is None or as_of < consent.revoked_at)
    )


def revoke_consent(consent: ConsentRecord, *, revoked_at: datetime, revoked_by: str) -> ConsentRecord:
    """Return a new immutable consent snapshot; never mutate the original."""
    if not isinstance(consent, ConsentRecord):
        raise TypeError("consent must be a ConsentRecord")
    _require_aware(revoked_at, "revoked_at")
    _require_text(revoked_by, "revoked_by")
    if consent.revoked_at is not None:
        raise ValueError("consent_already_revoked")
    if revoked_at < consent.granted_at:
        raise ValueError("revoked_at cannot precede granted_at")
    return replace(consent, revoked_at=revoked_at, revoked_by=revoked_by)


@dataclass(frozen=True, slots=True)
class EvidenceRecord:
    evidence_id: str
    tenant_id: str
    subject_id: str
    evidence_type: str
    purpose: str
    source_id: str
    acquisition_method: str
    collected_at: datetime
    observed_at: datetime
    document_sha256: str
    verification_state: EvidenceState
    verifier_id: str | None = None
    valid_from: datetime | None = None
    expires_at: datetime | None = None
    jurisdiction: str | None = None
    locale: str | None = None

    def __post_init__(self) -> None:
        for field in (
            "evidence_id", "tenant_id", "subject_id", "evidence_type", "purpose",
            "source_id", "acquisition_method",
        ):
            _require_text(getattr(self, field), field)
        for field in ("collected_at", "observed_at"):
            _require_aware(getattr(self, field), field)
        for field in ("valid_from", "expires_at"):
            value = getattr(self, field)
            if value is not None:
                _require_aware(value, field)
        if self.valid_from is not None and self.expires_at is not None and self.expires_at <= self.valid_from:
            raise ValueError("expires_at must be later than valid_from")
        _require_digest(self.document_sha256, "document_sha256")
        if not isinstance(self.verification_state, EvidenceState):
            raise ValueError("verification_state must be an EvidenceState")
        if self.verification_state is EvidenceState.VERIFIED:
            _require_text(self.verifier_id or "", "verifier_id")
        if self.verification_state is not EvidenceState.VERIFIED and self.verifier_id is not None:
            _require_text(self.verifier_id, "verifier_id")
        for field in ("jurisdiction", "locale"):
            value = getattr(self, field)
            if value is not None:
                _require_text(value, field)


def evaluate_evidence(
    evidence: EvidenceRecord,
    *,
    tenant_id: str,
    subject_id: str,
    purpose: str,
    as_of: datetime,
    max_age: timedelta | None = None,
    jurisdiction: str | None = None,
) -> tuple[EvidenceStatus, tuple[str, ...]]:
    """Evaluate provenance/freshness without treating presence as verification."""
    if not isinstance(evidence, EvidenceRecord):
        raise TypeError("evidence must be an EvidenceRecord")
    _require_aware(as_of, "as_of")
    for field, value in (("tenant_id", tenant_id), ("subject_id", subject_id), ("purpose", purpose)):
        _require_text(value, field)
    if max_age is not None and (not isinstance(max_age, timedelta) or max_age < timedelta(0)):
        raise ValueError("max_age must be a non-negative timedelta or None")

    reasons: list[str] = []
    if evidence.tenant_id != tenant_id:
        reasons.append("evidence_tenant_mismatch")
    if evidence.subject_id != subject_id:
        reasons.append("evidence_subject_mismatch")
    if evidence.purpose != purpose:
        reasons.append("evidence_purpose_mismatch")
    if evidence.verification_state is not EvidenceState.VERIFIED:
        reasons.append("evidence_not_verified")
    if evidence.collected_at > as_of or evidence.observed_at > as_of:
        reasons.append("evidence_future_dated")
    if evidence.valid_from is not None and evidence.valid_from > as_of:
        reasons.append("evidence_not_yet_valid")
    if evidence.expires_at is not None and as_of >= evidence.expires_at:
        reasons.append("evidence_expired")
    if max_age is not None and as_of - evidence.observed_at > max_age:
        reasons.append("evidence_stale")
    if jurisdiction is not None:
        _require_text(jurisdiction, "jurisdiction")
        if evidence.jurisdiction != jurisdiction:
            reasons.append("evidence_jurisdiction_mismatch")

    if reasons:
        return EvidenceStatus.BLOCKED, tuple(reasons)
    return EvidenceStatus.VALID, ()
