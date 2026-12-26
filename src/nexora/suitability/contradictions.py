"""Synthetic-only contradiction detection over verified evidence assertions.

Values are caller-normalized under a separately governed contract. This module
uses exact equality only; it does not infer, average, rank, or select values.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import Enum

from .governance import EvidenceRecord, EvidenceStatus, evaluate_evidence


class ContradictionStatus(str, Enum):
    UNASSESSED_NO_EVIDENCE = "unassessed_no_evidence"
    BLOCKED_INVALID_EVIDENCE = "blocked_invalid_evidence"
    CONFLICT_REQUIRES_REVIEW = "conflict_requires_review"
    CLEAR = "clear"


@dataclass(frozen=True, slots=True)
class EvidenceAssertion:
    """A synthetic normalized claim linked to its provenance record."""

    evidence: EvidenceRecord
    claim_key: str
    canonical_value: str

    def __post_init__(self) -> None:
        if not isinstance(self.evidence, EvidenceRecord):
            raise TypeError("evidence must be an EvidenceRecord")
        if not isinstance(self.claim_key, str) or not self.claim_key.strip():
            raise ValueError("claim_key must be a non-empty string")
        if not isinstance(self.canonical_value, str) or not self.canonical_value.strip():
            raise ValueError("canonical_value must be a non-empty string")


@dataclass(frozen=True, slots=True)
class Contradiction:
    claim_key: str
    evidence_ids: tuple[str, ...]
    distinct_value_count: int


@dataclass(frozen=True, slots=True)
class ContradictionReport:
    status: ContradictionStatus
    conflicts: tuple[Contradiction, ...]
    blocked_evidence: tuple[tuple[str, tuple[str, ...]], ...]


def detect_contradictions(
    assertions: tuple[EvidenceAssertion, ...],
    *,
    tenant_id: str,
    subject_id: str,
    purpose: str,
    as_of: datetime,
    max_age: timedelta | None = None,
    jurisdiction: str | None = None,
) -> ContradictionReport:
    """Compare only provenance-valid assertions; never average conflicts.

    canonical_value must be supplied by a caller-owned, versioned normalization
    contract. This function performs exact equality only and invents no tolerance.
    """
    if not isinstance(assertions, tuple) or any(
        not isinstance(item, EvidenceAssertion) for item in assertions
    ):
        raise TypeError("assertions must be a tuple of EvidenceAssertion records")
    if not assertions:
        return ContradictionReport(
            ContradictionStatus.UNASSESSED_NO_EVIDENCE, (), ()
        )

    grouped: dict[str, dict[str, set[str]]] = {}
    blocked: list[tuple[str, tuple[str, ...]]] = []
    for assertion in assertions:
        status, reasons = evaluate_evidence(
            assertion.evidence,
            tenant_id=tenant_id,
            subject_id=subject_id,
            purpose=purpose,
            as_of=as_of,
            max_age=max_age,
            jurisdiction=jurisdiction,
        )
        if status is EvidenceStatus.BLOCKED:
            blocked.append((assertion.evidence.evidence_id, reasons))
            continue
        grouped.setdefault(assertion.claim_key, {}).setdefault(
            assertion.canonical_value, set()
        ).add(assertion.evidence.evidence_id)

    conflicts: list[Contradiction] = []
    for claim_key in sorted(grouped):
        values = grouped[claim_key]
        if len(values) > 1:
            evidence_ids = tuple(sorted({
                evidence_id for ids in values.values() for evidence_id in ids
            }))
            conflicts.append(Contradiction(
                claim_key=claim_key,
                evidence_ids=evidence_ids,
                distinct_value_count=len(values),
            ))

    blocked_result = tuple(sorted(blocked, key=lambda item: item[0]))
    conflict_result = tuple(conflicts)
    if blocked_result:
        result_status = ContradictionStatus.BLOCKED_INVALID_EVIDENCE
    elif conflict_result:
        result_status = ContradictionStatus.CONFLICT_REQUIRES_REVIEW
    else:
        result_status = ContradictionStatus.CLEAR
    return ContradictionReport(result_status, conflict_result, blocked_result)
