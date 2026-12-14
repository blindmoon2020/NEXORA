"""Fail-closed operational controls and auditable recovery evidence contracts.

This layer never claims that a backup is encrypted or immutable by itself: those
properties must be attested by the configured KMS/backup provider.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from typing import Protocol


class HaltReason(str, Enum):
    SECURITY_INCIDENT = "security_incident"
    RISK_BREACH = "risk_breach"
    RECONCILIATION_BREAK = "reconciliation_break"
    DATA_INTEGRITY = "data_integrity"
    OPERATOR_REQUEST = "operator_request"


@dataclass(frozen=True, slots=True)
class ControlState:
    tenant_id: str
    halted: bool
    reason: str | None
    generation: int

    def __post_init__(self) -> None:
        if not isinstance(self.tenant_id, str) or not self.tenant_id.strip():
            raise ValueError("tenant_id is required")
        if type(self.halted) is not bool:
            raise TypeError("halted must be a strict boolean")
        if isinstance(self.generation, bool) or not isinstance(self.generation, int) or self.generation < 0:
            raise ValueError("generation must be a non-negative integer")
        if self.halted != bool(self.reason and self.reason.strip()):
            raise ValueError("halted state requires a reason; running state must not have one")


class ControlStateStore(Protocol):
    def read(self, *, tenant_id: str, bearer_token: str, now_ts: int) -> ControlState: ...
    def compare_and_set(self, *, tenant_id: str, expected_generation: int,
                        halted: bool, reason: str | None, actor: str,
                        bearer_token: str, now_ts: int,
                        clearance_evidence: str | None = None) -> ControlState: ...


class KillSwitch:
    """Tenant-scoped emergency halt; storage errors deny permission to proceed."""

    def __init__(self, store: ControlStateStore):
        if store is None:
            raise TypeError("durable control-state store is mandatory")
        self.store = store

    def is_halted(self, *, tenant_id: str, bearer_token: str, now_ts: int) -> bool:
        # Deliberately do not catch store failures: callers must fail closed.
        return self.store.read(tenant_id=tenant_id, bearer_token=bearer_token,
                               now_ts=now_ts).halted

    def halt(self, *, tenant_id: str, reason: HaltReason, actor: str,
             bearer_token: str, now_ts: int) -> ControlState:
        if not isinstance(reason, HaltReason) or not actor.strip():
            raise ValueError("typed halt reason and authenticated actor are required")
        current = self.store.read(tenant_id=tenant_id, bearer_token=bearer_token, now_ts=now_ts)
        if current.halted:
            return current
        return self.store.compare_and_set(
            tenant_id=tenant_id, expected_generation=current.generation,
            halted=True, reason=reason.value, actor=actor,
            bearer_token=bearer_token, now_ts=now_ts,
        )

    def resume(self, *, tenant_id: str, actor: str, independent_clearance: str,
               bearer_token: str, now_ts: int) -> ControlState:
        import re
        if not isinstance(actor, str) or not actor.strip():
            raise ValueError("actor is required")
        if not isinstance(independent_clearance, str) or not re.fullmatch(r"[0-9a-f]{64}", independent_clearance):
            raise ValueError("independent clearance must be a SHA-256 evidence digest")
        current = self.store.read(tenant_id=tenant_id, bearer_token=bearer_token, now_ts=now_ts)
        if not current.halted:
            return current
        return self.store.compare_and_set(
            tenant_id=tenant_id, expected_generation=current.generation,
            halted=False, reason=None, actor=actor,
            bearer_token=bearer_token, now_ts=now_ts,
            clearance_evidence=independent_clearance,
        )


@dataclass(frozen=True, slots=True)
class ReconciliationBreak:
    tenant_id: str
    source_system: str
    entity_type: str
    entity_key: str
    expected_hash: str
    observed_hash: str
    severity: str

    def __post_init__(self) -> None:
        import re
        for name in ("tenant_id", "source_system", "entity_type", "entity_key"):
            if not getattr(self, name).strip():
                raise ValueError(f"{name} is required")
        for name in ("expected_hash", "observed_hash"):
            if not re.fullmatch(r"[0-9a-f]{64}", getattr(self, name)):
                raise ValueError(f"{name} must be a SHA-256 digest")
        if self.severity not in {"low", "medium", "high", "critical"}:
            raise ValueError("invalid reconciliation severity")


class RecoveryEvidenceVerifier(Protocol):
    """Trusted adapter that verifies provider/KMS receipts independently of caller flags."""

    def verify(
        self, evidence: "RecoveryEvidence", *, tenant_id: str, now_ts: int
    ) -> bool: ...


class OperationalApprovalVerifier(Protocol):
    """Resolves and verifies a signed, tenant-bound independent operational approval."""

    def verify(
        self, *, tenant_id: str, actor: str, action: str,
        evidence_sha256: str, now_ts: int,
    ) -> bool: ...


@dataclass(frozen=True, slots=True)
class RecoveryEvidence:
    tenant_id: str
    operation: str
    provider: str
    immutable_reference: str
    manifest_sha256: str
    encryption_key_id: str
    source_watermark: datetime
    completed_at: datetime
    duration_seconds: float
    integrity_verified: bool
    tenant_scope_verified: bool

    def __post_init__(self) -> None:
        import math, re
        for name in ("tenant_id", "provider", "immutable_reference", "encryption_key_id"):
            if not getattr(self, name).strip():
                raise ValueError(f"{name} is required")
        if self.operation not in {"backup", "restore", "restore_drill"}:
            raise ValueError("invalid recovery operation")
        if not re.fullmatch(r"[0-9a-f]{64}", self.manifest_sha256):
            raise ValueError("manifest_sha256 must be a SHA-256 digest")
        if (not isinstance(self.source_watermark, datetime)
                or not isinstance(self.completed_at, datetime)
                or self.source_watermark.tzinfo is None or self.completed_at.tzinfo is None
                or self.source_watermark.utcoffset() is None or self.completed_at.utcoffset() is None):
            raise ValueError("recovery timestamps must be timezone-aware")
        if self.completed_at < self.source_watermark:
            raise ValueError("recovery completion cannot precede the source watermark")
        if (isinstance(self.duration_seconds, bool)
                or not isinstance(self.duration_seconds, (int, float))
                or not math.isfinite(float(self.duration_seconds)) or self.duration_seconds < 0):
            raise ValueError("duration_seconds must be finite and non-negative")
        if type(self.integrity_verified) is not bool or type(self.tenant_scope_verified) is not bool:
            raise TypeError("recovery verification flags must be strict booleans")
        if not self.integrity_verified or not self.tenant_scope_verified:
            raise ValueError("recovery evidence cannot be accepted without integrity and tenant checks")


@dataclass(frozen=True, slots=True)
class RecoveryObjective:
    rpo_seconds: int
    rto_seconds: int

    def __post_init__(self) -> None:
        for name in ("rpo_seconds", "rto_seconds"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{name} must be a non-negative integer")


def assess_recovery(evidence: RecoveryEvidence, objectives: RecoveryObjective) -> tuple[bool, float, float]:
    """Return (meets_objectives, measured_RPO_seconds, measured_RTO_seconds)."""
    if not isinstance(evidence, RecoveryEvidence) or not isinstance(objectives, RecoveryObjective):
        raise TypeError("validated recovery evidence and objectives are required")
    rpo = max(0.0, (evidence.completed_at - evidence.source_watermark).total_seconds())
    rto = evidence.duration_seconds if evidence.operation in {"restore", "restore_drill"} else 0.0
    return rpo <= objectives.rpo_seconds and rto <= objectives.rto_seconds, rpo, rto
