"""Tenant-scoped PostgreSQL issuance and revocation for signed human approvals.

Signature verification is delegated to the existing ApprovalSignatureVerifier.
This module does not define or alter a signature format or cryptographic primitive.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from uuid import UUID

from nexora.security.approval import ApprovalDenied, ApprovalEvidence, ApprovalSignatureVerifier
from nexora.storage.postgres import PostgresTenantDatabase


def paper_order_subject_digest(
    *, tenant_id: str, portfolio_id: UUID, instrument_id: UUID,
    risk_decision_sha256: str, action_scope: str = "paper_order:create",
) -> str:
    """Bind a signed risk decision to its exact tenant, portfolio and instrument."""
    if not isinstance(tenant_id, str) or not tenant_id.strip():
        raise ValueError("tenant_id is required")
    if not isinstance(portfolio_id, UUID) or not isinstance(instrument_id, UUID):
        raise TypeError("portfolio_id and instrument_id must be UUID values")
    if (not isinstance(risk_decision_sha256, str) or len(risk_decision_sha256) != 64
            or any(char not in "0123456789abcdef" for char in risk_decision_sha256)):
        raise ValueError("risk_decision_sha256 must be a lowercase SHA-256 digest")
    if not isinstance(action_scope, str) or not action_scope.strip():
        raise ValueError("action_scope is required")
    payload = {
        "schema": "nexora.paper_order_approval_subject.v1",
        "tenant_id": tenant_id,
        "portfolio_id": str(portfolio_id),
        "instrument_id": str(instrument_id),
        "risk_decision_sha256": risk_decision_sha256,
        "action_scope": action_scope,
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _approval_evidence_digest(evidence: ApprovalEvidence) -> str:
    payload = {
        "approval_id": evidence.approval_id,
        "tenant_id": evidence.tenant_id,
        "approver_subject": evidence.approver_subject,
        "initiator_subject": evidence.initiator_subject,
        "decision_sha256": evidence.decision_sha256,
        "action_scope": evidence.action_scope,
        "reason": evidence.reason,
        "issued_at": evidence.issued_at,
        "expires_at": evidence.expires_at,
        "mfa_authenticated_at": evidence.mfa_authenticated_at,
        "nonce_sha256": hashlib.sha256(evidence.nonce.encode("utf-8")).hexdigest(),
        "signature_sha256": hashlib.sha256(evidence.signature).hexdigest(),
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _validate_signed_evidence(
    evidence: ApprovalEvidence,
    *,
    verifier: ApprovalSignatureVerifier,
    tenant_id: str,
    initiator_subject: str,
    decision_sha256: str,
    action_scope: str,
    now_ts: int,
    maximum_mfa_age_seconds: int,
) -> tuple[UUID, str, str]:
    if not isinstance(evidence, ApprovalEvidence):
        raise ApprovalDenied("signed approval evidence is required")
    if verifier is None or not callable(getattr(verifier, "verify", None)):
        raise ApprovalDenied("trusted approval signature verifier is required")
    strings = (
        tenant_id, initiator_subject, decision_sha256, action_scope,
        evidence.approval_id, evidence.tenant_id, evidence.approver_subject,
        evidence.initiator_subject, evidence.decision_sha256,
        evidence.action_scope, evidence.reason, evidence.nonce,
    )
    if any(not isinstance(value, str) or not value.strip() for value in strings):
        raise ApprovalDenied("approval identity, scope, reason and nonce are required")
    if evidence.tenant_id != tenant_id or evidence.initiator_subject != initiator_subject:
        raise ApprovalDenied("approval tenant or initiator mismatch")
    if evidence.approver_subject == evidence.initiator_subject:
        raise ApprovalDenied("separation of duties: initiator cannot approve own action")
    if evidence.decision_sha256 != decision_sha256 or evidence.action_scope != action_scope:
        raise ApprovalDenied("approval does not bind this decision and action")
    if len(decision_sha256) != 64 or any(c not in "0123456789abcdef" for c in decision_sha256):
        raise ApprovalDenied("decision hash must be a lowercase SHA-256 digest")
    if not isinstance(evidence.signature, bytes) or not evidence.signature:
        raise ApprovalDenied("signed approval evidence is required")
    for value in (now_ts, evidence.issued_at, evidence.expires_at, evidence.mfa_authenticated_at):
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ApprovalDenied("approval timestamps are invalid")
    if (evidence.issued_at > now_ts or evidence.expires_at <= now_ts
            or evidence.expires_at <= evidence.issued_at
            or evidence.mfa_authenticated_at > evidence.issued_at):
        raise ApprovalDenied("approval is not currently valid")
    if (evidence.mfa_authenticated_at > now_ts
            or now_ts - evidence.mfa_authenticated_at > maximum_mfa_age_seconds):
        raise ApprovalDenied("recent MFA authentication is required")
    try:
        approval_id = UUID(evidence.approval_id)
    except (ValueError, TypeError, AttributeError) as exc:
        raise ApprovalDenied("approval_id must be a UUID") from exc
    try:
        valid = verifier.verify(evidence)
    except Exception as exc:
        raise ApprovalDenied("approval signature verification failed") from exc
    if valid is not True:
        raise ApprovalDenied("approval signature is invalid")
    nonce_hash = hashlib.sha256(evidence.nonce.encode("utf-8")).hexdigest()
    return approval_id, nonce_hash, _approval_evidence_digest(evidence)


class PostgresApprovalStore:
    """Issue and revoke approvals using authenticated tenant transactions and RLS."""

    def __init__(
        self,
        database: PostgresTenantDatabase,
        *,
        verifier: ApprovalSignatureVerifier,
        maximum_mfa_age_seconds: int = 300,
    ):
        if not isinstance(database, PostgresTenantDatabase):
            raise TypeError("PostgresTenantDatabase is required")
        if verifier is None or not callable(getattr(verifier, "verify", None)):
            raise TypeError("trusted ApprovalSignatureVerifier is required")
        if (isinstance(maximum_mfa_age_seconds, bool)
                or not isinstance(maximum_mfa_age_seconds, int)
                or maximum_mfa_age_seconds < 1):
            raise ValueError("maximum_mfa_age_seconds must be a positive integer")
        self._database = database
        self._verifier = verifier
        self._maximum_mfa_age_seconds = maximum_mfa_age_seconds

    def issue(
        self,
        evidence: ApprovalEvidence,
        *,
        bearer_token: str,
        tenant_id: str,
        initiator_subject: str,
        decision_sha256: str,
        portfolio_id: UUID,
        instrument_id: UUID,
        action_scope: str,
        now_ts: int,
    ) -> UUID:
        if not isinstance(portfolio_id, UUID) or not isinstance(instrument_id, UUID):
            raise TypeError("portfolio_id and instrument_id must be UUID values")
        approval_subject_sha256 = paper_order_subject_digest(
            tenant_id=tenant_id, portfolio_id=portfolio_id, instrument_id=instrument_id,
            risk_decision_sha256=decision_sha256, action_scope=action_scope,
        )
        approval_id, nonce_hash, evidence_hash = _validate_signed_evidence(
            evidence, verifier=self._verifier, tenant_id=tenant_id,
            initiator_subject=initiator_subject, decision_sha256=approval_subject_sha256,
            action_scope=action_scope, now_ts=now_ts,
            maximum_mfa_age_seconds=self._maximum_mfa_age_seconds,
        )
        issued_at = datetime.fromtimestamp(evidence.issued_at, tz=timezone.utc)
        expires_at = datetime.fromtimestamp(evidence.expires_at, tz=timezone.utc)
        mfa_at = datetime.fromtimestamp(evidence.mfa_authenticated_at, tz=timezone.utc)
        with self._database.tenant_transaction(
            bearer_token=bearer_token, requested_tenant_id=tenant_id, now_ts=now_ts
        ) as (connection, principal):
            if principal.subject != initiator_subject:
                raise ApprovalDenied("authenticated initiator does not match approval")
            if "paper_approval:issue" not in principal.scopes:
                raise PermissionError("paper_approval:issue scope is required")
            approver_membership = connection.execute(
                """SELECT role_code, status FROM nexora.tenant_memberships
                   WHERE tenant_id=%s AND subject_id=%s""",
                (principal.tenant_id, evidence.approver_subject),
            ).fetchone()
            if (approver_membership is None or approver_membership[1] != "active"
                    or approver_membership[0] not in ("risk_officer", "tenant_admin")):
                raise ApprovalDenied("approver lacks an active risk_officer or tenant_admin membership")
            existing = connection.execute(
                """SELECT evidence_sha256, consumed_at, revoked_at, portfolio_id, instrument_id
                   FROM nexora.human_approvals
                   WHERE tenant_id=%s AND approval_id=%s FOR UPDATE""",
                (principal.tenant_id, approval_id),
            ).fetchone()
            if existing is not None:
                if (existing[0] == evidence_hash and existing[1] is None and existing[2] is None
                        and existing[3] == portfolio_id and existing[4] == instrument_id):
                    return approval_id
                raise ApprovalDenied("approval ID is already bound, consumed or revoked")
            connection.execute(
                """INSERT INTO nexora.human_approvals
                   (tenant_id, approval_id, nonce_hash, initiator_subject,
                    approver_subject, decision_hash, action_scope,
                    authentication_strength, mfa_verified_at, expires_at,
                    created_at, evidence_sha256, portfolio_id, instrument_id)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,'mfa',%s,%s,%s,%s,%s,%s)""",
                (
                    principal.tenant_id, approval_id, nonce_hash,
                    evidence.initiator_subject, evidence.approver_subject,
                    approval_subject_sha256, evidence.action_scope,
                    mfa_at, expires_at, issued_at, evidence_hash, portfolio_id, instrument_id,
                ),
            )
            audit_payload = {
                "approval_id": str(approval_id), "evidence_sha256": evidence_hash,
                "decision_sha256": approval_subject_sha256, "action_scope": action_scope,
                "portfolio_id": str(portfolio_id), "instrument_id": str(instrument_id),
                "expires_at": evidence.expires_at,
            }
            canonical = json.dumps(audit_payload, sort_keys=True, separators=(",", ":"))
            connection.execute(
                """INSERT INTO nexora.audit_events
                   (tenant_id, actor_subject, correlation_id, event_type,
                    payload_hash, payload)
                   VALUES (%s,%s,%s,'paper_approval.issued',%s,%s::jsonb)""",
                (
                    principal.tenant_id, principal.subject, str(approval_id),
                    hashlib.sha256(canonical.encode("utf-8")).hexdigest(), canonical,
                ),
            )
        return approval_id

    def revoke(
        self,
        *,
        bearer_token: str,
        tenant_id: str,
        approval_id: UUID,
        reason: str,
        now_ts: int,
    ) -> None:
        if not isinstance(approval_id, UUID):
            raise TypeError("approval_id must be a UUID")
        if not isinstance(reason, str) or not 1 <= len(reason.strip()) <= 500:
            raise ValueError("revocation reason must contain 1 to 500 characters")
        with self._database.tenant_transaction(
            bearer_token=bearer_token, requested_tenant_id=tenant_id, now_ts=now_ts
        ) as (connection, principal):
            if "paper_approval:revoke" not in principal.scopes:
                raise PermissionError("paper_approval:revoke scope is required")
            if not ({"risk_officer", "tenant_admin"} & set(principal.roles)):
                raise PermissionError("risk_officer or tenant_admin role is required")
            row = connection.execute(
                """SELECT initiator_subject, consumed_at, revoked_at
                   FROM nexora.human_approvals
                   WHERE tenant_id=%s AND approval_id=%s FOR UPDATE""",
                (principal.tenant_id, approval_id),
            ).fetchone()
            if row is None:
                raise ApprovalDenied("approval was not found")
            initiator_subject, consumed_at, revoked_at = row
            if principal.subject == initiator_subject:
                raise ApprovalDenied("initiator cannot revoke their own approval")
            if consumed_at is not None or revoked_at is not None:
                raise ApprovalDenied("consumed or already revoked approval cannot be revoked")
            connection.execute(
                """UPDATE nexora.human_approvals
                   SET revoked_at=clock_timestamp(), revoked_by=%s, revocation_reason=%s
                   WHERE tenant_id=%s AND approval_id=%s AND revoked_at IS NULL
                     AND consumed_at IS NULL""",
                (principal.subject, reason.strip(), principal.tenant_id, approval_id),
            )
            payload = {"approval_id": str(approval_id), "reason": reason.strip()}
            canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
            connection.execute(
                """INSERT INTO nexora.audit_events
                   (tenant_id, actor_subject, correlation_id, event_type,
                    payload_hash, payload)
                   VALUES (%s,%s,%s,'paper_approval.revoked',%s,%s::jsonb)""",
                (
                    principal.tenant_id, principal.subject, str(approval_id),
                    hashlib.sha256(canonical.encode("utf-8")).hexdigest(), canonical,
                ),
            )
