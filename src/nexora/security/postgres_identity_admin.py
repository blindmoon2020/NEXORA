"""PostgreSQL tenant-scoped membership administration with independent approval.

This module deliberately exposes no HTTP routes. A deployment must supply a
trusted ApprovalSignatureVerifier backed by an approved signing-key provider.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import re
from typing import Any, Callable
import time
from uuid import UUID

from nexora.security.approval import (
    ApprovalDenied,
    ApprovalEvidence,
    ApprovalReplayStore,
    ApprovalSignatureVerifier,
    authorize_sensitive_action,
)
from nexora.security.identity import AuthenticatedPrincipal, require_step_up
from nexora.security.tenant_context import establish_tenant_context


_HASH = re.compile(r"^[0-9a-f]{64}$")
_SCOPE = re.compile(r"^[a-z][a-z0-9:_-]{0,127}$")
_ROLES = frozenset({"viewer", "analyst", "portfolio_manager", "risk_officer", "tenant_admin"})
_CHANGE_ACTIONS = frozenset({"change_permissions", "reactivate"})
_CHANGE_REASONS = frozenset({
    "role_change", "scope_change", "reactivation", "compliance_review", "user_request",
})
_SUSPEND_REASONS = frozenset({
    "offboarding", "security_incident", "compliance_review", "user_request",
})
_PRIVILEGED_ROLES = frozenset({"tenant_admin", "risk_officer"})


class IdentityAdminError(RuntimeError):
    """A membership administration request is missing, stale or inconsistent."""


@dataclass(frozen=True, slots=True)
class MembershipChangeRequest:
    request_id: str
    tenant_id: str
    target_subject: str
    action: str
    expected_role: str
    expected_scopes: tuple[str, ...]
    expected_status: str
    requested_role: str | None
    requested_scopes: tuple[str, ...]
    reason_code: str
    evidence_ref_sha256: str | None
    initiator_subject: str
    decision_sha256: str
    expires_at: datetime
    status: str


def _required_text(name: str, value: object, *, maximum: int) -> str:
    if (
        not isinstance(value, str)
        or not value.strip()
        or value != value.strip()
        or len(value) > maximum
    ):
        raise ValueError(f"{name} must be a normalized non-empty string")
    return value


def _hash_or_none(name: str, value: object) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not _HASH.fullmatch(value):
        raise ValueError(f"{name} must be a lowercase SHA-256 digest")
    return value


def _canonical_sha256(payload: dict[str, Any]) -> str:
    encoded = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _utc_datetime(value: datetime, name: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise ValueError(f"{name} must be a timezone-aware datetime")
    return value.astimezone(timezone.utc)


def _principal(
    principal: AuthenticatedPrincipal,
    *,
    required_scope: str,
    now_ts: int,
) -> tuple[str, str]:
    if not isinstance(principal, AuthenticatedPrincipal):
        raise TypeError("an authenticated principal is required")
    tenant_id = _required_text("tenant_id", principal.tenant_id, maximum=64)
    subject = _required_text("subject", principal.subject, maximum=255)
    try:
        tenant_id = str(UUID(tenant_id))
    except ValueError as exc:
        raise ValueError("principal tenant_id must be a UUID") from exc
    if "tenant_admin" not in principal.roles:
        raise PermissionError("active tenant administrator role is required")
    require_step_up(principal, required_scope=required_scope, now_ts=now_ts)
    return tenant_id, subject


class PostgresApprovalReplayStore(ApprovalReplayStore):
    """Consume an approval nonce inside the caller's membership transaction."""

    def __init__(
        self,
        *,
        connection: Any,
        tenant_id: str,
        decision_sha256: str,
    ) -> None:
        if not callable(getattr(connection, "execute", None)):
            raise TypeError("connection must provide execute()")
        self._connection = connection
        self._tenant_id = str(UUID(tenant_id))
        if not _HASH.fullmatch(decision_sha256):
            raise ValueError("decision_sha256 must be a lowercase SHA-256 digest")
        self._decision_sha256 = decision_sha256

    def consume_once(
        self, *, tenant_id: str, nonce: str, expires_at: int, now_ts: int
    ) -> bool:
        if tenant_id != self._tenant_id:
            return False
        nonce = _required_text("nonce", nonce, maximum=255)
        if (
            isinstance(expires_at, bool)
            or not isinstance(expires_at, int)
            or isinstance(now_ts, bool)
            or not isinstance(now_ts, int)
            or expires_at <= now_ts
        ):
            return False
        expiry = datetime.fromtimestamp(expires_at, tz=timezone.utc)
        row = self._connection.execute(
            "SELECT nexora_private.consume_identity_approval_nonce(%s,%s,%s)",
            (nonce, expiry, self._decision_sha256),
        ).fetchone()
        if row is None or type(row[0]) is not bool:
            raise RuntimeError("identity approval nonce function returned an invalid result")
        return row[0]


class PostgresIdentityAdminStore:
    """Tenant-scoped membership change requests, approval and suspension.

    No invitation, global JWT revocation or HTTP route is implemented here.
    """

    def __init__(
        self,
        *,
        pool: Any,
        tenant_context_signing_key: bytes,
        tenant_context_key_id: str,
        approval_verifier: ApprovalSignatureVerifier,
        database_role: str = "nexora_api_runtime",
        clock: Callable[[], float] | None = None,
    ) -> None:
        if not callable(getattr(pool, "connection", None)):
            raise TypeError("pool must provide connection()")
        if not isinstance(tenant_context_signing_key, bytes) or len(tenant_context_signing_key) < 32:
            raise ValueError("tenant_context_signing_key must contain at least 32 bytes")
        if not isinstance(tenant_context_key_id, str) or not tenant_context_key_id.strip():
            raise ValueError("tenant_context_key_id is required")
        if not callable(getattr(approval_verifier, "verify", None)):
            raise TypeError("approval_verifier must provide verify()")
        if database_role != "nexora_api_runtime":
            raise ValueError("identity administration must use nexora_api_runtime")
        self._pool = pool
        self._signing_key = tenant_context_signing_key
        self._key_id = tenant_context_key_id
        self._verifier = approval_verifier
        self._role = database_role
        if clock is not None and not callable(clock):
            raise TypeError("clock must be callable")
        self._clock = time.time if clock is None else clock

    def _now_ts(self) -> int:
        value = self._clock()
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
            raise RuntimeError("trusted identity administration clock returned an invalid timestamp")
        return int(value)

    def request_change(
        self,
        *,
        principal: AuthenticatedPrincipal,
        target_subject: str,
        action: str,
        expected_role: str,
        expected_scopes: tuple[str, ...] | list[str] | frozenset[str],
        expected_status: str,
        requested_role: str | None,
        requested_scopes: tuple[str, ...] | list[str] | frozenset[str],
        reason_code: str,
        idempotency_key: str,
        ttl_seconds: int = 3600,
        evidence_ref_sha256: str | None = None,
    ) -> MembershipChangeRequest:
        now_ts = self._now_ts()
        tenant_id, actor = _principal(
            principal, required_scope="identity:membership:request", now_ts=now_ts
        )
        target_subject = _required_text("target_subject", target_subject, maximum=255)
        if target_subject == actor:
            raise ValueError("an administrator cannot change their own membership")
        if action not in _CHANGE_ACTIONS:
            raise ValueError("unsupported membership change action")
        if expected_role not in _ROLES or expected_status not in {"active", "disabled"}:
            raise ValueError("invalid expected membership state")
        if action == "change_permissions" and requested_role not in _ROLES:
            raise ValueError("change_permissions requires a valid requested_role")
        if action == "reactivate" and requested_role is not None:
            raise ValueError("reactivate preserves existing role and scopes")
        if reason_code not in _CHANGE_REASONS:
            raise ValueError("unsupported membership change reason_code")
        if action == "change_permissions" and reason_code not in {"role_change", "scope_change", "compliance_review", "user_request"}:
            raise ValueError("reason_code is not valid for a permission change")
        if action == "reactivate" and reason_code not in {"reactivation", "compliance_review", "user_request"}:
            raise ValueError("reason_code is not valid for reactivation")
        idempotency_key = _required_text("idempotency_key", idempotency_key, maximum=128)
        evidence_ref_sha256 = _hash_or_none("evidence_ref_sha256", evidence_ref_sha256)
        if isinstance(now_ts, bool) or not isinstance(now_ts, int) or now_ts < 0:
            raise ValueError("now_ts must be a non-negative integer")
        if isinstance(ttl_seconds, bool) or not isinstance(ttl_seconds, int) or not 60 <= ttl_seconds <= 86400:
            raise ValueError("ttl_seconds must be between 60 and 86400")
        if not isinstance(expected_scopes, (tuple, list, frozenset)):
            raise TypeError("expected_scopes must be a sequence of scope strings")
        if not isinstance(requested_scopes, (tuple, list, frozenset)):
            raise TypeError("requested_scopes must be a sequence of scope strings")
        expected_raw = tuple(expected_scopes)
        requested_raw = tuple(requested_scopes)
        if len(set(expected_raw)) != len(expected_raw) or len(set(requested_raw)) != len(requested_raw):
            raise ValueError("membership scope sets must not contain duplicates")
        expected = tuple(sorted(expected_raw))
        requested = tuple(sorted(requested_raw))
        for scope in expected + requested:
            if not isinstance(scope, str) or not _SCOPE.fullmatch(scope):
                raise ValueError("membership scopes contain an invalid value")
        if len(expected) > 128 or len(requested) > 128:
            raise ValueError("membership scope count exceeds 128")
        if "identity:session:revoke" in requested:
            raise PermissionError("tenant membership changes cannot grant global session revocation")
        if any(scope.startswith("identity:membership:") for scope in requested) and requested_role != "tenant_admin":
            raise PermissionError("membership administration scopes may only be assigned to tenant_admin")
        if action == "change_permissions" and expected_status != "active":
            raise ValueError("permission changes require an active membership")
        if action == "reactivate" and (expected_status != "disabled" or requested):
            raise ValueError("reactivation requires disabled membership and preserves scopes")
        expires_at = datetime.fromtimestamp(now_ts + ttl_seconds, tz=timezone.utc)
        decision_sha256 = _canonical_sha256({
            "tenant_id": tenant_id,
            "target_subject": target_subject,
            "action": action,
            "expected_role": expected_role,
            "expected_scopes": expected,
            "expected_status": expected_status,
            "requested_role": requested_role,
            "requested_scopes": requested,
            "reason_code": reason_code,
            "evidence_ref_sha256": evidence_ref_sha256,
            "initiator_subject": actor,
            "idempotency_key": idempotency_key,
        })

        with self._pool.connection() as connection:
            with connection.transaction():
                connection.execute(f"SET LOCAL ROLE {self._role}")
                establish_tenant_context(
                    connection,
                    tenant_id=tenant_id,
                    subject_id=actor,
                    scopes=("identity:membership:request",),
                    signing_key=self._signing_key,
                    key_id=self._key_id,
                )
                row = connection.execute(
                    "SELECT nexora_private.request_identity_membership_change(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                    (
                        target_subject, action, expected_role, list(expected), expected_status,
                        requested_role, list(requested), reason_code, evidence_ref_sha256,
                        idempotency_key, decision_sha256, expires_at,
                    ),
                ).fetchone()
                if row is None or row[0] is None:
                    raise RuntimeError("identity membership request function returned no request id")
                request_row = connection.execute(
                    "SELECT * FROM nexora_private.get_identity_membership_change_request(%s)",
                    (row[0],),
                ).fetchone()
                if request_row is None:
                    raise RuntimeError("identity membership request could not be read back")
        (
            request_id, db_target, db_action, db_expected_role, db_expected_scopes,
            db_expected_status, db_requested_role, db_requested_scopes, db_reason_code,
            db_evidence_ref, db_initiator, db_decision_hash, db_expires_at, db_status,
        ) = request_row
        return MembershipChangeRequest(
            request_id=str(request_id),
            tenant_id=tenant_id,
            target_subject=str(db_target),
            action=str(db_action),
            expected_role=str(db_expected_role),
            expected_scopes=tuple(db_expected_scopes or ()),
            expected_status=str(db_expected_status),
            requested_role=db_requested_role,
            requested_scopes=tuple(db_requested_scopes or ()),
            reason_code=str(db_reason_code),
            evidence_ref_sha256=(str(db_evidence_ref).strip() if db_evidence_ref else None),
            initiator_subject=str(db_initiator),
            decision_sha256=str(db_decision_hash).strip(),
            expires_at=_utc_datetime(db_expires_at, "request expires_at"),
            status=str(db_status),
        )

    def approve_change(
        self,
        *,
        principal: AuthenticatedPrincipal,
        request_id: str,
        evidence: ApprovalEvidence,
    ) -> bool:
        now_ts = self._now_ts()
        tenant_id, approver = _principal(
            principal, required_scope="identity:membership:approve", now_ts=now_ts
        )
        try:
            request_uuid = UUID(request_id)
        except (TypeError, ValueError, AttributeError) as exc:
            raise ValueError("request_id must be a UUID") from exc

        with self._pool.connection() as connection:
            with connection.transaction():
                connection.execute(f"SET LOCAL ROLE {self._role}")
                scopes = ["identity:membership:approve"]
                establish_tenant_context(
                    connection,
                    tenant_id=tenant_id,
                    subject_id=approver,
                    scopes=tuple(scopes),
                    signing_key=self._signing_key,
                    key_id=self._key_id,
                )
                row = connection.execute(
                    "SELECT * FROM nexora_private.get_identity_membership_change_request(%s)",
                    (request_uuid,),
                ).fetchone()
                if row is None:
                    raise IdentityAdminError("membership change request was not found in this tenant")
                (
                    db_request_id, target_subject, action, expected_role, expected_scopes,
                    expected_status, requested_role, requested_scopes, reason_code,
                    evidence_ref_sha256, initiator, decision_sha256, expires_at, status,
                ) = row
                if status == "applied":
                    return False
                expires_at = _utc_datetime(expires_at, "request expires_at")
                if expires_at <= datetime.fromtimestamp(now_ts, tz=timezone.utc):
                    raise IdentityAdminError("membership change request has expired")
                privileged = (
                    requested_role in _PRIVILEGED_ROLES
                    or expected_role in _PRIVILEGED_ROLES
                    or "identity:membership:approve_privileged" in (requested_scopes or ())
                    or "identity:membership:approve_privileged" in (expected_scopes or ())
                )
                if privileged:
                    require_step_up(
                        principal,
                        required_scope="identity:membership:approve_privileged",
                        now_ts=now_ts,
                    )
                    scopes.append("identity:membership:approve_privileged")
                    establish_tenant_context(
                        connection,
                        tenant_id=tenant_id,
                        subject_id=approver,
                        scopes=tuple(scopes),
                        signing_key=self._signing_key,
                        key_id=self._key_id,
                    )
                if not isinstance(evidence, ApprovalEvidence):
                    raise ApprovalDenied("signed identity approval evidence is required")
                if evidence.approver_subject != approver or evidence.reason != reason_code:
                    raise ApprovalDenied("approval approver or reason does not match the request")
                if evidence.expires_at > int(expires_at.timestamp()):
                    raise ApprovalDenied("approval expiry cannot exceed the membership request expiry")
                replay_store = PostgresApprovalReplayStore(
                    connection=connection,
                    tenant_id=tenant_id,
                    decision_sha256=str(decision_sha256),
                )
                authorize_sensitive_action(
                    evidence,
                    verifier=self._verifier,
                    replay_store=replay_store,
                    tenant_id=tenant_id,
                    initiator_subject=str(initiator),
                    decision_sha256=str(decision_sha256),
                    action_scope="identity:membership:change",
                    now_ts=now_ts,
                    maximum_mfa_age_seconds=300,
                )
                evidence_hash = _canonical_sha256({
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
                    "nonce": evidence.nonce,
                    "signature_sha256": hashlib.sha256(evidence.signature).hexdigest(),
                })
                applied = connection.execute(
                    "SELECT nexora_private.apply_identity_membership_change(%s,%s,%s,%s)",
                    (request_uuid, str(decision_sha256), evidence.nonce, evidence_hash),
                ).fetchone()
                if applied is None or type(applied[0]) is not bool:
                    raise RuntimeError("identity membership apply function returned an invalid result")
                return applied[0]

    def suspend_membership(
        self,
        *,
        principal: AuthenticatedPrincipal,
        target_subject: str,
        reason_code: str,
        evidence_ref_sha256: str | None = None,
    ) -> bool:
        now_ts = self._now_ts()
        tenant_id, actor = _principal(
            principal, required_scope="identity:membership:suspend", now_ts=now_ts
        )
        target_subject = _required_text("target_subject", target_subject, maximum=255)
        if target_subject == actor:
            raise PermissionError("an administrator cannot suspend their own membership")
        if reason_code not in _SUSPEND_REASONS:
            raise ValueError("unsupported membership suspension reason_code")
        evidence_ref_sha256 = _hash_or_none("evidence_ref_sha256", evidence_ref_sha256)
        decision_sha256 = _canonical_sha256({
            "tenant_id": tenant_id,
            "actor_subject": actor,
            "target_subject": target_subject,
            "action": "suspend",
            "reason_code": reason_code,
            "evidence_ref_sha256": evidence_ref_sha256,
            "occurred_at": datetime.fromtimestamp(now_ts, tz=timezone.utc).isoformat(),
        })
        with self._pool.connection() as connection:
            with connection.transaction():
                connection.execute(f"SET LOCAL ROLE {self._role}")
                establish_tenant_context(
                    connection,
                    tenant_id=tenant_id,
                    subject_id=actor,
                    scopes=("identity:membership:suspend",),
                    signing_key=self._signing_key,
                    key_id=self._key_id,
                )
                row = connection.execute(
                    "SELECT nexora_private.suspend_identity_membership(%s,%s,%s,%s)",
                    (target_subject, reason_code, evidence_ref_sha256, decision_sha256),
                ).fetchone()
        if row is None or type(row[0]) is not bool:
            raise RuntimeError("identity membership suspension function returned an invalid result")
        return row[0]
