"""Synthetic-only in-memory P3 repository adapter.

This adapter is a deterministic contract-test implementation, not durable
storage, not multi-process concurrency control, and not a production security
boundary. It accepts synthetic test principals only by design; authentication
and tenant authority must be supplied by a trusted P2 boundary in a future
production adapter.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import re
from threading import RLock

from .assessment import AssessmentResult
from .audit_chain import AuditEvent, append_audit_event, verify_audit_chain
from .review import ReviewCase, ReviewCaseState


_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_SUPPORTED_CONTRACT_VERSIONS = frozenset({"1.0.0"})


class RepositoryContractError(ValueError):
    """Base error for deterministic synthetic repository contract failures."""


class IdempotencyConflict(RepositoryContractError):
    """An idempotency key or event ID was reused for different content."""


class StaleVersion(RepositoryContractError):
    """The expected aggregate version does not match the stored version."""


class ResourceNotFound(RepositoryContractError):
    """The resource does not exist inside the supplied tenant scope."""


class InvalidTenantScope(RepositoryContractError):
    """The resource does not belong to the supplied tenant scope."""


@dataclass(frozen=True, slots=True)
class VersionedReviewCase:
    version: int
    case: ReviewCase

    def __post_init__(self) -> None:
        if type(self.version) is not int or self.version < 1:
            raise ValueError("review_version_must_be_positive_integer")
        if not isinstance(self.case, ReviewCase):
            raise TypeError("case_must_be_ReviewCase")


class SyntheticSuitabilityRepository:
    """Process-local, lock-protected repository for synthetic P3 tests only.

    Atomicity is limited to threads sharing this Python object. State is lost
    on process exit and is not shared across workers or hosts. Never inject this
    adapter into production service composition.
    """

    def __init__(self) -> None:
        self._lock = RLock()
        self._assessments: dict[tuple[str, str], AssessmentResult] = {}
        self._assessment_idempotency: dict[
            tuple[str, str, str, str], tuple[str, AssessmentResult]
        ] = {}
        self._reviews: dict[tuple[str, str], VersionedReviewCase] = {}
        self._review_idempotency: dict[
            tuple[str, str, str, str], tuple[str, VersionedReviewCase]
        ] = {}
        self._review_transition_receipts: dict[
            tuple[str, str, str], tuple[str, VersionedReviewCase]
        ] = {}
        self._audit_chains: dict[tuple[str, str], tuple[AuditEvent, ...]] = {}
        self._audit_event_index: dict[tuple[str, str], tuple[str, str, AuditEvent]] = {}

    @staticmethod
    def _validate_common(
        *, tenant_id: str, idempotency_key: str, request_sha256: str,
        contract_version: str,
    ) -> None:
        for name, value in (
            ("tenant_id", tenant_id),
            ("idempotency_key", idempotency_key),
            ("contract_version", contract_version),
        ):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name}_must_be_non_empty")
        if contract_version not in _SUPPORTED_CONTRACT_VERSIONS:
            raise ValueError("unsupported_contract_version")
        if not isinstance(request_sha256, str) or not _SHA256_RE.fullmatch(request_sha256):
            raise ValueError("request_sha256_must_be_lowercase_sha256")

    @staticmethod
    def review_case_payload_sha256(case: ReviewCase) -> str:
        """Canonical digest binding every immutable and decision-bearing case field."""
        if not isinstance(case, ReviewCase):
            raise TypeError("case_must_be_ReviewCase")
        decision = case.decision_event
        appeal = case.appeal_event
        payload = {
            "case_id": case.case_id,
            "tenant_id": case.tenant_id,
            "subject_id": case.subject_id,
            "purpose": case.purpose,
            "policy_id": case.policy_id,
            "policy_version": case.policy_version,
            "evidence_ids": list(case.evidence_ids),
            "created_by": case.created_by,
            "created_at": case.created_at.isoformat(),
            "prior_case_id": case.prior_case_id,
            "excluded_reviewer_ids": list(case.excluded_reviewer_ids),
            "evidence_correction_actor_ids": list(case.evidence_correction_actor_ids),
            "state": case.state.value,
            "decision": None if decision is None else {
                "reviewer_id": decision.reviewer_id,
                "reviewer_role": decision.reviewer_role,
                "decision": decision.decision.value,
                "rationale": decision.rationale,
                "occurred_at": decision.occurred_at.isoformat(),
            },
            "appeal": None if appeal is None else {
                "appeal_id": appeal.appeal_id,
                "case_id": appeal.case_id,
                "appellant_id": appeal.appellant_id,
                "rationale": appeal.rationale,
                "occurred_at": appeal.occurred_at.isoformat(),
            },
        }
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    @staticmethod
    def _assert_immutable_review_identity(before: ReviewCase, after: ReviewCase) -> None:
        immutable_fields = (
            "case_id", "tenant_id", "subject_id", "purpose", "policy_id",
            "policy_version", "evidence_ids", "created_by", "created_at",
            "prior_case_id", "excluded_reviewer_ids", "evidence_correction_actor_ids",
        )
        if any(getattr(before, field) != getattr(after, field) for field in immutable_fields):
            raise RepositoryContractError("review_case_identity_or_snapshot_is_immutable")

    @staticmethod
    def _validate_review_transition(before: ReviewCase, after: ReviewCase) -> None:
        allowed = {
            ReviewCaseState.PENDING: {
                ReviewCaseState.APPROVED, ReviewCaseState.REJECTED,
            },
            ReviewCaseState.APPROVED: {ReviewCaseState.APPEALED},
            ReviewCaseState.REJECTED: {ReviewCaseState.APPEALED},
        }
        if after.state not in allowed.get(before.state, set()):
            raise RepositoryContractError("invalid_review_case_state_transition")
        if before.state is ReviewCaseState.PENDING and after.decision_event is None:
            raise RepositoryContractError("review_decision_event_required")
        if before.state in (ReviewCaseState.APPROVED, ReviewCaseState.REJECTED):
            if after.appeal_event is None or after.decision_event != before.decision_event:
                raise RepositoryContractError("appeal_must_preserve_original_decision")
        if after.state is ReviewCaseState.APPEALED and after.appeal_event is not None:
            if after.appeal_event.case_id != before.case_id:
                raise RepositoryContractError("appeal_case_reference_mismatch")

    def create_assessment_idempotent(
        self, *, tenant_id: str, idempotency_key: str, request_sha256: str,
        assessment: AssessmentResult, contract_version: str = "1.0.0",
    ) -> AssessmentResult:
        self._validate_common(
            tenant_id=tenant_id, idempotency_key=idempotency_key,
            request_sha256=request_sha256, contract_version=contract_version,
        )
        if not isinstance(assessment, AssessmentResult):
            raise TypeError("assessment_must_be_AssessmentResult")
        if assessment.tenant_id != tenant_id:
            raise InvalidTenantScope("assessment_tenant_scope_mismatch")
        if not verify_audit_chain(assessment.audit_events)[0]:
            raise RepositoryContractError("assessment_audit_chain_invalid")
        if any(
            event.tenant_id != tenant_id or event.aggregate_id != assessment.assessment_id
            for event in assessment.audit_events
        ):
            raise InvalidTenantScope("assessment_audit_chain_scope_mismatch")
        idem_key = (tenant_id, "create_assessment", contract_version, idempotency_key)
        resource_key = (tenant_id, assessment.assessment_id)
        audit_key = (tenant_id, assessment.assessment_id)
        with self._lock:
            previous = self._assessment_idempotency.get(idem_key)
            if previous is not None:
                old_digest, old_result = previous
                if old_digest != request_sha256:
                    raise IdempotencyConflict("idempotency_key_reused_with_different_request")
                return old_result
            if resource_key in self._assessments:
                raise IdempotencyConflict("assessment_id_already_exists")
            if audit_key in self._audit_chains:
                raise IdempotencyConflict("assessment_audit_chain_already_exists")
            for event in assessment.audit_events:
                indexed = self._audit_event_index.get((tenant_id, event.event_id))
                if indexed is not None:
                    raise IdempotencyConflict("assessment_audit_event_id_already_used")
            # Assessment, idempotency receipt and original audit chain commit together.
            self._assessments[resource_key] = assessment
            self._assessment_idempotency[idem_key] = (request_sha256, assessment)
            self._audit_chains[audit_key] = assessment.audit_events
            for event in assessment.audit_events:
                self._audit_event_index[(tenant_id, event.event_id)] = (
                    assessment.assessment_id, event.event_hash, event,
                )
            return assessment

    def get_assessment(self, *, tenant_id: str, assessment_id: str) -> AssessmentResult | None:
        if not isinstance(tenant_id, str) or not tenant_id.strip():
            raise ValueError("tenant_id_must_be_non_empty")
        if not isinstance(assessment_id, str) or not assessment_id.strip():
            raise ValueError("assessment_id_must_be_non_empty")
        with self._lock:
            # Cross-tenant and missing resources intentionally have the same result.
            return self._assessments.get((tenant_id, assessment_id))

    def create_review_case_idempotent(
        self, *, tenant_id: str, idempotency_key: str, request_sha256: str,
        case: ReviewCase, audit_event: AuditEvent | None = None,
        expected_audit_sequence: int = 0, contract_version: str = "1.0.0",
    ) -> VersionedReviewCase:
        self._validate_common(
            tenant_id=tenant_id, idempotency_key=idempotency_key,
            request_sha256=request_sha256, contract_version=contract_version,
        )
        if not isinstance(case, ReviewCase):
            raise TypeError("case_must_be_ReviewCase")
        if case.tenant_id != tenant_id:
            raise InvalidTenantScope("review_case_tenant_scope_mismatch")
        if case.state is not ReviewCaseState.PENDING:
            raise RepositoryContractError("new_review_case_must_be_pending")
        if audit_event is None:
            audit_event = append_audit_event(
                (), event_id=f"{case.case_id}:created", tenant_id=tenant_id,
                aggregate_id=case.case_id, event_type="suitability.review.pending",
                actor_ref=case.created_by, occurred_at=case.created_at,
                payload_sha256=self.review_case_payload_sha256(case),
            )[-1]
        if not isinstance(audit_event, AuditEvent):
            raise TypeError("audit_event_must_be_AuditEvent")
        if audit_event.tenant_id != tenant_id or audit_event.aggregate_id != case.case_id:
            raise InvalidTenantScope("review_case_creation_audit_scope_mismatch")
        if audit_event.event_type != "suitability.review.pending":
            raise RepositoryContractError("review_case_creation_audit_event_type_mismatch")
        if audit_event.actor_ref != case.created_by or audit_event.occurred_at != case.created_at:
            raise RepositoryContractError("review_case_creation_audit_actor_or_time_mismatch")
        if audit_event.payload_sha256 != self.review_case_payload_sha256(case):
            raise RepositoryContractError("review_case_creation_audit_payload_mismatch")
        if type(expected_audit_sequence) is not int or expected_audit_sequence < 0:
            raise ValueError("expected_audit_sequence_must_be_non_negative_integer")
        idem_key = (tenant_id, "create_review_case", contract_version, idempotency_key)
        resource_key = (tenant_id, case.case_id)
        audit_key = (tenant_id, case.case_id)
        event_key = (tenant_id, audit_event.event_id)
        with self._lock:
            previous = self._review_idempotency.get(idem_key)
            if previous is not None:
                old_digest, old_result = previous
                if old_digest != request_sha256:
                    raise IdempotencyConflict("idempotency_key_reused_with_different_request")
                if old_result.case != case:
                    raise IdempotencyConflict("idempotent_review_case_snapshot_mismatch")
                return old_result
            if resource_key in self._reviews or audit_key in self._audit_chains:
                raise IdempotencyConflict("review_case_id_already_exists")
            if len(self._audit_chains.get(audit_key, ())) != expected_audit_sequence:
                raise StaleVersion("review_creation_audit_sequence_mismatch")
            if event_key in self._audit_event_index:
                raise IdempotencyConflict("audit_event_id_already_used")
            new_chain = append_audit_event(
                (), event_id=audit_event.event_id, tenant_id=tenant_id,
                aggregate_id=case.case_id, event_type=audit_event.event_type,
                actor_ref=audit_event.actor_ref, occurred_at=audit_event.occurred_at,
                payload_sha256=audit_event.payload_sha256,
            )
            if new_chain[-1] != audit_event:
                raise RepositoryContractError("review_creation_audit_chain_position_or_hash_mismatch")
            stored = VersionedReviewCase(version=1, case=case)
            # Review aggregate, idempotency receipt and creation audit commit together.
            self._reviews[resource_key] = stored
            self._review_idempotency[idem_key] = (request_sha256, stored)
            self._audit_chains[audit_key] = new_chain
            self._audit_event_index[event_key] = (
                case.case_id, audit_event.event_hash, audit_event,
            )
            return stored

    def get_review_case(self, *, tenant_id: str, case_id: str) -> VersionedReviewCase | None:
        if not isinstance(tenant_id, str) or not tenant_id.strip():
            raise ValueError("tenant_id_must_be_non_empty")
        if not isinstance(case_id, str) or not case_id.strip():
            raise ValueError("case_id_must_be_non_empty")
        with self._lock:
            return self._reviews.get((tenant_id, case_id))

    def compare_and_swap_review(
        self, *, tenant_id: str, case_id: str, expected_version: int,
        next_case: ReviewCase, audit_event: AuditEvent,
        expected_audit_sequence: int,
    ) -> VersionedReviewCase:
        if not isinstance(tenant_id, str) or not tenant_id.strip():
            raise ValueError("tenant_id_must_be_non_empty")
        if not isinstance(case_id, str) or not case_id.strip():
            raise ValueError("case_id_must_be_non_empty")
        if type(expected_version) is not int or expected_version < 1:
            raise ValueError("expected_version_must_be_positive_integer")
        if type(expected_audit_sequence) is not int or expected_audit_sequence < 0:
            raise ValueError("expected_audit_sequence_must_be_non_negative_integer")
        if not isinstance(next_case, ReviewCase):
            raise TypeError("next_case_must_be_ReviewCase")
        if not isinstance(audit_event, AuditEvent):
            raise TypeError("audit_event_must_be_AuditEvent")
        if next_case.tenant_id != tenant_id or next_case.case_id != case_id:
            raise InvalidTenantScope("review_transition_scope_mismatch")
        if audit_event.tenant_id != tenant_id or audit_event.aggregate_id != case_id:
            raise InvalidTenantScope("review_audit_scope_mismatch")
        if audit_event.event_type != f"suitability.review.{next_case.state.value}":
            raise RepositoryContractError("review_audit_event_type_mismatch")
        if audit_event.payload_sha256 != self.review_case_payload_sha256(next_case):
            raise RepositoryContractError("review_audit_payload_does_not_bind_case_snapshot")
        if next_case.state in (ReviewCaseState.APPROVED, ReviewCaseState.REJECTED):
            if next_case.decision_event is None or (
                audit_event.actor_ref != next_case.decision_event.reviewer_id
                or audit_event.occurred_at != next_case.decision_event.occurred_at
            ):
                raise RepositoryContractError("review_audit_actor_or_time_mismatch")
        elif next_case.state is ReviewCaseState.APPEALED:
            if next_case.appeal_event is None or (
                audit_event.actor_ref != next_case.appeal_event.appellant_id
                or audit_event.occurred_at != next_case.appeal_event.occurred_at
            ):
                raise RepositoryContractError("appeal_audit_actor_or_time_mismatch")

        transition_digest = audit_event.event_hash
        receipt_key = (tenant_id, case_id, audit_event.event_id)
        resource_key = (tenant_id, case_id)
        with self._lock:
            receipt = self._review_transition_receipts.get(receipt_key)
            if receipt is not None:
                old_digest, old_result = receipt
                if old_digest != transition_digest:
                    raise IdempotencyConflict("review_event_id_reused_with_different_transition")
                return old_result

            current = self._reviews.get(resource_key)
            if current is None:
                raise ResourceNotFound("review_case_not_found")
            if current.version != expected_version:
                raise StaleVersion("review_case_version_mismatch")
            self._assert_immutable_review_identity(current.case, next_case)
            self._validate_review_transition(current.case, next_case)

            chain_key = (tenant_id, case_id)
            chain = self._audit_chains.get(chain_key, ())
            if len(chain) != expected_audit_sequence:
                raise StaleVersion("audit_sequence_mismatch")
            new_chain = append_audit_event(
                chain, event_id=audit_event.event_id, tenant_id=tenant_id,
                aggregate_id=case_id, event_type=audit_event.event_type,
                actor_ref=audit_event.actor_ref, occurred_at=audit_event.occurred_at,
                payload_sha256=audit_event.payload_sha256,
            )
            if new_chain[-1] != audit_event:
                raise RepositoryContractError("audit_event_chain_position_or_hash_mismatch")
            indexed = self._audit_event_index.get((tenant_id, audit_event.event_id))
            if indexed is not None and indexed != (case_id, audit_event.event_hash, audit_event):
                raise IdempotencyConflict("audit_event_id_already_used")
            stored = VersionedReviewCase(version=current.version + 1, case=next_case)

            # State, audit chain, event index and replay receipt commit under one lock.
            self._reviews[resource_key] = stored
            self._audit_chains[chain_key] = new_chain
            self._audit_event_index[(tenant_id, audit_event.event_id)] = (
                case_id, audit_event.event_hash, audit_event,
            )
            self._review_transition_receipts[receipt_key] = (transition_digest, stored)
            return stored

    def append_audit_once(
        self, *, tenant_id: str, aggregate_id: str, expected_sequence: int,
        event: AuditEvent,
    ) -> tuple[AuditEvent, ...]:
        for name, value in (("tenant_id", tenant_id), ("aggregate_id", aggregate_id)):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name}_must_be_non_empty")
        if type(expected_sequence) is not int or expected_sequence < 0:
            raise ValueError("expected_sequence_must_be_non_negative_integer")
        if not isinstance(event, AuditEvent):
            raise TypeError("event_must_be_AuditEvent")
        if event.tenant_id != tenant_id or event.aggregate_id != aggregate_id:
            raise InvalidTenantScope("audit_event_scope_mismatch")
        key = (tenant_id, aggregate_id)
        event_key = (tenant_id, event.event_id)
        with self._lock:
            indexed = self._audit_event_index.get(event_key)
            if indexed is not None:
                if indexed != (aggregate_id, event.event_hash, event):
                    raise IdempotencyConflict("audit_event_id_already_used")
                return self._audit_chains[key]
            chain = self._audit_chains.get(key, ())
            if len(chain) != expected_sequence:
                raise StaleVersion("audit_sequence_mismatch")
            if not verify_audit_chain(chain)[0]:
                raise RepositoryContractError("stored_audit_chain_invalid")
            new_chain = append_audit_event(
                chain, event_id=event.event_id, tenant_id=tenant_id,
                aggregate_id=aggregate_id, event_type=event.event_type,
                actor_ref=event.actor_ref, occurred_at=event.occurred_at,
                payload_sha256=event.payload_sha256,
            )
            if new_chain[-1] != event:
                raise RepositoryContractError("audit_event_chain_position_or_hash_mismatch")
            self._audit_chains[key] = new_chain
            self._audit_event_index[event_key] = (aggregate_id, event.event_hash, event)
            return new_chain

    def get_audit_chain(
        self, *, tenant_id: str, aggregate_id: str,
    ) -> tuple[AuditEvent, ...]:
        with self._lock:
            return self._audit_chains.get((tenant_id, aggregate_id), ())
