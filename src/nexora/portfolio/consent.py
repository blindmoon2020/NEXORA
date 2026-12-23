"""Tenant-scoped, policy-versioned investor consent ledger.

Raw consent text and personal documents are never stored here. Only hashes and
minimal evidence metadata are persisted; consent is not a suitability approval.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
import re
from typing import Protocol
from uuid import UUID, uuid4

from nexora.security.approval import ApprovalDenied
from nexora.storage.postgres import PostgresTenantDatabase


class ConsentPurpose(str, Enum):
    SUITABILITY_ASSESSMENT = "suitability_assessment"
    BEHAVIORAL_PROFILING = "behavioral_profiling"


class ConsentDecision(str, Enum):
    GRANTED = "granted"
    WITHDRAWN = "withdrawn"


@dataclass(frozen=True, slots=True)
class SuitabilityPolicyReference:
    purpose: ConsentPurpose
    version: str
    sha256: str
    approved: bool


class SuitabilityPolicyRegistry(Protocol):
    def resolve(self, *, purpose: ConsentPurpose, version: str) -> SuitabilityPolicyReference | None:
        """Resolve a governance-approved, immutable policy reference."""


def _required_text(name: str, value: str, *, maximum: int) -> str:
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > maximum:
        raise ValueError(f"{name} must contain 1 to {maximum} characters")
    return value.strip()


def _sha256(name: str, value: str) -> str:
    if not isinstance(value, str) or len(value) != 64 or any(
        char not in "0123456789abcdef" for char in value
    ):
        raise ValueError(f"{name} must be a lowercase SHA-256 digest")
    return value


def _canonical_audit_hash(payload: dict) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


class PostgresConsentStore:
    """Persist explicit consent in the authenticated tenant's PostgreSQL transaction."""

    def __init__(
        self,
        database: PostgresTenantDatabase,
        *,
        policy_registry: SuitabilityPolicyRegistry,
    ):
        if not isinstance(database, PostgresTenantDatabase):
            raise TypeError("PostgresTenantDatabase is required")
        if not callable(getattr(policy_registry, "resolve", None)):
            raise TypeError("a trusted SuitabilityPolicyRegistry is required")
        self._database = database
        self._policy_registry = policy_registry

    def _require_approved_policy(
        self, *, purpose: ConsentPurpose, version: str, digest: str
    ) -> None:
        policy = self._policy_registry.resolve(purpose=purpose, version=version)
        if not isinstance(policy, SuitabilityPolicyReference):
            raise ApprovalDenied("suitability policy is not registered")
        if policy.purpose is not purpose or policy.version != version or policy.sha256 != digest:
            raise ApprovalDenied("consent does not match the registered policy version and digest")
        if policy.approved is not True:
            raise ApprovalDenied("suitability policy has not received governance approval")

    def record(
        self,
        *,
        bearer_token: str,
        tenant_id: str,
        subject_id: str,
        purpose: ConsentPurpose,
        decision: ConsentDecision,
        policy_version: str,
        policy_sha256: str,
        locale: str,
        capture_method: str,
        expires_at_ts: int,
        correlation_id: str,
        now_ts: int,
    ) -> UUID:
        tenant_id = _required_text("tenant_id", tenant_id, maximum=200)
        subject_id = _required_text("subject_id", subject_id, maximum=255)
        policy_version = _required_text("policy_version", policy_version, maximum=80)
        locale = _required_text("locale", locale, maximum=35)
        capture_method = _required_text("capture_method", capture_method, maximum=32)
        correlation_id = _required_text("correlation_id", correlation_id, maximum=200)
        if not re.fullmatch(r"[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*", locale):
            raise ValueError("locale must be a valid BCP-47-style language tag")
        policy_sha256 = _sha256("policy_sha256", policy_sha256)
        if not isinstance(purpose, ConsentPurpose):
            raise ValueError("purpose must be a ConsentPurpose")
        if not isinstance(decision, ConsentDecision):
            raise ValueError("decision must be a ConsentDecision")
        if decision is ConsentDecision.GRANTED:
            self._require_approved_policy(
                purpose=purpose, version=policy_version, digest=policy_sha256
            )
        if capture_method not in {"web", "mobile", "signed_document", "assisted"}:
            raise ValueError("unsupported consent capture_method")
        for name, value in (("now_ts", now_ts), ("expires_at_ts", expires_at_ts)):
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{name} must be a non-negative integer")
        if expires_at_ts <= now_ts:
            raise ValueError("consent expiry must be in the future")

        with self._database.tenant_transaction(
            bearer_token=bearer_token, requested_tenant_id=tenant_id, now_ts=now_ts
        ) as (connection, principal):
            if principal.tenant_id != tenant_id or principal.subject != subject_id:
                raise ApprovalDenied("consent must be recorded by the authenticated subject in the same tenant")
            if "investor_consent:record" not in principal.scopes:
                raise PermissionError("investor_consent:record scope is required")

            lock_key = f"{tenant_id}:{subject_id}:{purpose.value}"
            connection.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (lock_key,)
            )
            latest = connection.execute(
                """SELECT decision, policy_version, policy_sha256
                   FROM nexora.investor_consent_events
                   WHERE tenant_id=%s AND subject_id=%s AND purpose_code=%s
                   ORDER BY event_seq DESC LIMIT 1""",
                (principal.tenant_id, subject_id, purpose.value),
            ).fetchone()
            if decision is ConsentDecision.WITHDRAWN:
                if latest is None or latest[0] != ConsentDecision.GRANTED.value:
                    raise ApprovalDenied("there is no grant to withdraw")
                if latest[1] != policy_version or latest[2].strip() != policy_sha256:
                    raise ApprovalDenied("withdrawal must bind the exact policy version and digest previously granted")

            event_id = uuid4()
            try:
                expires_at = datetime.fromtimestamp(expires_at_ts, tz=timezone.utc)
            except (OverflowError, OSError, ValueError) as exc:
                raise ValueError("expires_at_ts is outside the supported timestamp range") from exc
            recorded_at = connection.execute("SELECT clock_timestamp()").fetchone()[0]
            evidence_payload = {
                "schema": "nexora.investor_consent_event.v1",
                "tenant_id": principal.tenant_id,
                "consent_event_id": str(event_id),
                "subject_id": subject_id,
                "purpose": purpose.value,
                "decision": decision.value,
                "policy_version": policy_version,
                "policy_sha256": policy_sha256,
                "locale": locale,
                "capture_method": capture_method,
                "recorded_by": principal.subject,
                "recorded_at": recorded_at.isoformat(),
                "expires_at": expires_at.isoformat(),
                "correlation_id": correlation_id,
            }
            evidence_sha256 = _canonical_audit_hash(evidence_payload)
            connection.execute(
                """INSERT INTO nexora.investor_consent_events
                   (tenant_id, consent_event_id, subject_id, purpose_code, decision,
                    policy_version, policy_sha256, evidence_sha256, locale,
                    capture_method, recorded_by, recorded_at, expires_at, correlation_id)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                (
                    principal.tenant_id, event_id, subject_id, purpose.value, decision.value,
                    policy_version, policy_sha256, evidence_sha256, locale,
                    capture_method, principal.subject, recorded_at, expires_at, correlation_id,
                ),
            )
            audit_payload = {
                "consent_event_id": str(event_id),
                "subject_id": subject_id,
                "purpose": purpose.value,
                "decision": decision.value,
                "policy_version": policy_version,
                "policy_sha256": policy_sha256,
                "evidence_sha256": evidence_sha256,
                "expires_at": expires_at_ts,
            }
            connection.execute(
                """INSERT INTO nexora.audit_events
                   (tenant_id, actor_subject, correlation_id, event_type, payload_hash, payload)
                   VALUES (%s,%s,%s,%s,%s,%s::jsonb)""",
                (
                    principal.tenant_id, principal.subject, correlation_id,
                    f"investor_consent.{decision.value}",
                    _canonical_audit_hash(audit_payload),
                    json.dumps(audit_payload, sort_keys=True, separators=(",", ":")),
                ),
            )
        return event_id

    def has_active_consent(
        self,
        *,
        bearer_token: str,
        tenant_id: str,
        subject_id: str,
        purpose: ConsentPurpose,
        policy_version: str,
        policy_sha256: str,
        now_ts: int,
    ) -> bool:
        tenant_id = _required_text("tenant_id", tenant_id, maximum=200)
        subject_id = _required_text("subject_id", subject_id, maximum=200)
        policy_version = _required_text("policy_version", policy_version, maximum=80)
        policy_sha256 = _sha256("policy_sha256", policy_sha256)
        if not isinstance(purpose, ConsentPurpose):
            raise ValueError("purpose must be a ConsentPurpose")
        self._require_approved_policy(
            purpose=purpose, version=policy_version, digest=policy_sha256
        )
        if isinstance(now_ts, bool) or not isinstance(now_ts, int) or now_ts < 0:
            raise ValueError("now_ts must be a non-negative integer")

        with self._database.tenant_transaction(
            bearer_token=bearer_token, requested_tenant_id=tenant_id, now_ts=now_ts
        ) as (connection, principal):
            if principal.tenant_id != tenant_id or principal.subject != subject_id:
                raise ApprovalDenied("consent may only be checked for the authenticated subject")
            if "investor_consent:read" not in principal.scopes:
                raise PermissionError("investor_consent:read scope is required")
            row = connection.execute(
                """SELECT decision, policy_version, policy_sha256,
                          expires_at > clock_timestamp() AS is_unexpired
                   FROM nexora.investor_consent_events
                   WHERE tenant_id=%s AND subject_id=%s AND purpose_code=%s
                   ORDER BY event_seq DESC LIMIT 1""",
                (principal.tenant_id, subject_id, purpose.value),
            ).fetchone()
            if row is None:
                return False
            decision, stored_version, stored_hash, is_unexpired = row
            return (
                decision == ConsentDecision.GRANTED.value
                and stored_version == policy_version
                and stored_hash == policy_sha256
                and is_unexpired is True
            )
