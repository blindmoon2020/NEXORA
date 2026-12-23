"""PostgreSQL tenant membership lifecycle with trusted MFA and OIDC boundaries.

This adapter never accepts caller-supplied roles or scopes. Administrative
operations require an AuthenticatedPrincipal produced by AuthenticationBoundary;
invitation acceptance verifies the OIDC token cryptographically before creating
the signed, one-time tenant context used by the database routines.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import re
import secrets
from typing import Any
from uuid import UUID

from nexora.security.identity import (
    AuthenticatedPrincipal,
    AuthenticationError,
    TokenVerifier,
    VerifiedTokenClaims,
    require_step_up,
)
from nexora.security.tenant_context import establish_tenant_context


_ALLOWED_ROLES = frozenset({
    "viewer", "analyst", "portfolio_manager", "risk_officer", "tenant_admin",
})
_REASON_CODES = frozenset({
    "business_need", "user_request", "security_incident", "compliance",
})
_SUBJECT = re.compile(r"^[^\s\x00-\x1f]{1,255}$")
_TOKEN = re.compile(r"^[A-Za-z0-9_-]{40,64}$")


@dataclass(frozen=True, slots=True)
class CreatedMembershipInvitation:
    invitation_id: UUID
    invitation_token: str
    tenant_id: str
    target_subject: str
    role_code: str
    expires_at: datetime


@dataclass(frozen=True, slots=True)
class AcceptedMembershipInvitation:
    tenant_id: str
    subject: str
    role_code: str
    session_expires_at: int


def _normalized_text(name: str, value: object, *, maximum: int) -> str:
    if (
        not isinstance(value, str) or not value or value != value.strip()
        or len(value) > maximum or any(ord(char) < 32 for char in value)
    ):
        raise ValueError(f"{name} must be a normalized non-empty string")
    return value


def _uuid(name: str, value: object) -> UUID:
    if isinstance(value, UUID):
        return value
    try:
        return UUID(str(value))
    except (TypeError, ValueError, AttributeError) as exc:
        raise ValueError(f"{name} must be a UUID") from exc


def _token_digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


class PostgresMembershipLifecycleStore:
    """Governed invitation, approval, suspension and offboarding operations."""

    def __init__(
        self,
        *,
        pool: Any,
        tenant_context_signing_key: bytes,
        tenant_context_key_id: str,
        token_verifier: TokenVerifier,
        issuer: str,
        audience: str,
        database_role: str = "nexora_api_runtime",
        maximum_token_age_seconds: int = 3600,
        clock_skew_seconds: int = 60,
        maximum_mfa_age_seconds: int = 300,
    ) -> None:
        if not callable(getattr(pool, "connection", None)):
            raise TypeError("pool must provide connection()")
        if not isinstance(tenant_context_signing_key, bytes) or len(tenant_context_signing_key) < 32:
            raise ValueError("tenant_context_signing_key must contain at least 32 bytes")
        if not isinstance(tenant_context_key_id, str) or not tenant_context_key_id.strip():
            raise ValueError("tenant_context_key_id is required")
        if database_role != "nexora_api_runtime":
            raise ValueError("membership lifecycle must use nexora_api_runtime")
        if not callable(getattr(token_verifier, "verify", None)):
            raise TypeError("token_verifier must provide cryptographic verify()")
        self._pool = pool
        self._signing_key = tenant_context_signing_key
        self._key_id = tenant_context_key_id
        self._verifier = token_verifier
        self._issuer = _normalized_text("issuer", issuer, maximum=512)
        self._audience = _normalized_text("audience", audience, maximum=255)
        for name, value in (
            ("maximum_token_age_seconds", maximum_token_age_seconds),
            ("clock_skew_seconds", clock_skew_seconds),
            ("maximum_mfa_age_seconds", maximum_mfa_age_seconds),
        ):
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{name} must be a non-negative integer")
        self._maximum_token_age = maximum_token_age_seconds
        self._clock_skew = clock_skew_seconds
        self._maximum_mfa_age = maximum_mfa_age_seconds

    def _verify_oidc_token(
        self, bearer_token: str, *, now_ts: int
    ) -> tuple[VerifiedTokenClaims, str, str, datetime]:
        if not isinstance(bearer_token, str) or not bearer_token.strip() or len(bearer_token) > 16384:
            raise AuthenticationError("bearer token is missing or exceeds the accepted size")
        try:
            claims = self._verifier.verify(
                bearer_token, issuer=self._issuer,
                audience=self._audience, now_ts=now_ts,
            )
        except Exception as exc:
            raise AuthenticationError("OIDC token verification failed") from exc
        if not isinstance(claims, VerifiedTokenClaims):
            raise AuthenticationError("OIDC verifier returned invalid claims")
        subject = _normalized_text("token subject", claims.subject, maximum=255)
        token_id = _normalized_text("token id", claims.token_id, maximum=256)
        if (
            claims.issuer != self._issuer
            or not isinstance(claims.audiences, tuple)
            or not claims.audiences
            or any(not isinstance(item, str) for item in claims.audiences)
            or self._audience not in claims.audiences
        ):
            raise AuthenticationError("OIDC issuer or audience mismatch")
        times = (claims.issued_at, claims.not_before, claims.expires_at)
        if any(isinstance(value, bool) or not isinstance(value, int) or value < 0 for value in times):
            raise AuthenticationError("OIDC time claims are invalid")
        if (
            claims.issued_at > now_ts + self._clock_skew
            or claims.not_before > now_ts + self._clock_skew
            or claims.expires_at <= now_ts - self._clock_skew
            or claims.expires_at <= claims.issued_at
            or now_ts - claims.issued_at > self._maximum_token_age + self._clock_skew
        ):
            raise AuthenticationError("OIDC token is expired, premature or too old")
        mfa_time = claims.mfa_authenticated_at
        if mfa_time is not None and (
            isinstance(mfa_time, bool) or not isinstance(mfa_time, int)
            or mfa_time < 0 or mfa_time > now_ts + self._clock_skew
        ):
            raise AuthenticationError("OIDC MFA timestamp is invalid")
        try:
            expiry = datetime.fromtimestamp(claims.expires_at, tz=timezone.utc)
        except (OverflowError, OSError, ValueError) as exc:
            raise AuthenticationError("OIDC token expiry is outside the supported range") from exc
        return claims, subject, token_id, expiry

    @staticmethod
    def _register_actor_session(
        connection: Any, *, claims: VerifiedTokenClaims,
        subject: str, token_id: str, expiry: datetime,
    ) -> None:
        row = connection.execute(
            """SELECT nexora_private.register_verified_token_session(
                   %s,%s,%s,%s)""",
            (claims.issuer, _token_digest(token_id), subject, expiry),
        ).fetchone()
        if row is None or type(row[0]) is not bool:
            raise RuntimeError("verified session registration returned an invalid result")
        if row[0]:
            raise AuthenticationError("administrative OIDC session is revoked")

    def _verify_admin_token(
        self, principal: AuthenticatedPrincipal, bearer_token: str,
        *, actor: str, now_ts: int,
    ) -> tuple[VerifiedTokenClaims, str, datetime]:
        claims, subject, token_id, expiry = self._verify_oidc_token(
            bearer_token, now_ts=now_ts
        )
        if (
            subject != actor
            or claims.expires_at != principal.session_expires_at
            or claims.mfa_authenticated_at != principal.mfa_authenticated_at
        ):
            raise AuthenticationError("authenticated principal does not match the verified bearer token")
        return claims, token_id, expiry

    def _require_admin(
        self, principal: AuthenticatedPrincipal, *, scope: str, now_ts: int
    ) -> tuple[UUID, str]:
        if not isinstance(principal, AuthenticatedPrincipal):
            raise TypeError("an authenticated principal is required")
        tenant_id = _uuid("principal.tenant_id", principal.tenant_id)
        actor = _normalized_text("principal.subject", principal.subject, maximum=255)
        if (
            not isinstance(principal.roles, frozenset)
            or not isinstance(principal.scopes, frozenset)
            or isinstance(principal.authenticated_at, bool)
            or not isinstance(principal.authenticated_at, int)
            or isinstance(principal.session_expires_at, bool)
            or not isinstance(principal.session_expires_at, int)
            or principal.authenticated_at > now_ts
            or principal.session_expires_at <= now_ts
        ):
            raise AuthenticationError("principal session is invalid or expired")
        if "tenant_admin" not in principal.roles:
            raise AuthenticationError("tenant administrator role is required")
        require_step_up(
            principal,
            required_scope=scope,
            now_ts=now_ts,
            maximum_mfa_age_seconds=self._maximum_mfa_age,
        )
        return tenant_id, actor

    def create_invitation(
        self,
        principal: AuthenticatedPrincipal,
        *,
        bearer_token: str,
        target_subject: str,
        role_code: str,
        expires_at: datetime,
        reason_code: str,
        correlation_id: UUID,
        now_ts: int,
    ) -> CreatedMembershipInvitation:
        tenant_id, actor = self._require_admin(
            principal, scope="identity:invitation:create", now_ts=now_ts
        )
        claims, token_id, token_expiry = self._verify_admin_token(
            principal, bearer_token, actor=actor, now_ts=now_ts
        )
        target = _normalized_text("target_subject", target_subject, maximum=255)
        if not _SUBJECT.fullmatch(target):
            raise ValueError("target_subject contains unsupported characters")
        if role_code not in _ALLOWED_ROLES:
            raise ValueError("role_code is not an allowed server-defined role")
        if reason_code not in _REASON_CODES:
            raise ValueError("reason_code is not an allowed reason code")
        if not isinstance(expires_at, datetime) or expires_at.tzinfo is None or expires_at.utcoffset() is None:
            raise ValueError("expires_at must be timezone-aware")
        expiry = expires_at.astimezone(timezone.utc)
        if int(expiry.timestamp()) <= now_ts:
            raise ValueError("invitation expiry must be in the future")
        correlation = _uuid("correlation_id", correlation_id)
        raw_token = secrets.token_urlsafe(32)
        digest = _token_digest(raw_token)

        with self._pool.connection() as connection:
            with connection.transaction():
                connection.execute("SET LOCAL ROLE nexora_api_runtime")
                establish_tenant_context(
                    connection,
                    tenant_id=str(tenant_id),
                    subject_id=actor,
                    scopes=(
                        "identity:session:register",
                        "identity:invitation:create",
                        "identity:membership:manage:mfa",
                    ),
                    signing_key=self._signing_key,
                    key_id=self._key_id,
                )
                self._register_actor_session(
                    connection, claims=claims, subject=actor,
                    token_id=token_id, expiry=token_expiry,
                )
                row = connection.execute(
                    """SELECT nexora_private.create_membership_invitation(
                           %s,%s,%s,%s,%s,%s)""",
                    (target, role_code, digest, expiry, reason_code, correlation),
                ).fetchone()
        if row is None:
            raise RuntimeError("membership invitation creation returned no result")
        return CreatedMembershipInvitation(
            invitation_id=_uuid("invitation_id", row[0]),
            invitation_token=raw_token,
            tenant_id=str(tenant_id),
            target_subject=target,
            role_code=role_code,
            expires_at=expiry,
        )

    def approve_invitation(
        self,
        principal: AuthenticatedPrincipal,
        *,
        bearer_token: str,
        invitation_id: UUID,
        now_ts: int,
    ) -> bool:
        tenant_id, actor = self._require_admin(
            principal, scope="identity:membership:approve", now_ts=now_ts
        )
        claims, token_id, token_expiry = self._verify_admin_token(
            principal, bearer_token, actor=actor, now_ts=now_ts
        )
        invitation = _uuid("invitation_id", invitation_id)
        with self._pool.connection() as connection:
            with connection.transaction():
                connection.execute("SET LOCAL ROLE nexora_api_runtime")
                establish_tenant_context(
                    connection,
                    tenant_id=str(tenant_id),
                    subject_id=actor,
                    scopes=(
                        "identity:session:register",
                        "identity:membership:approve",
                        "identity:membership:manage:mfa",
                    ),
                    signing_key=self._signing_key,
                    key_id=self._key_id,
                )
                self._register_actor_session(
                    connection, claims=claims, subject=actor,
                    token_id=token_id, expiry=token_expiry,
                )
                row = connection.execute(
                    "SELECT nexora_private.approve_membership_invitation(%s)",
                    (invitation,),
                ).fetchone()
        if row is None or type(row[0]) is not bool:
            raise RuntimeError("membership invitation approval returned an invalid result")
        return row[0]

    def suspend_member(
        self,
        principal: AuthenticatedPrincipal,
        *,
        bearer_token: str,
        target_subject: str,
        expected_version: int,
        correlation_id: UUID,
        now_ts: int,
    ) -> int:
        return self._change_state(
            principal,
            bearer_token=bearer_token,
            target_subject=target_subject,
            expected_version=expected_version,
            correlation_id=correlation_id,
            now_ts=now_ts,
            terminal=False,
        )

    def offboard_member(
        self,
        principal: AuthenticatedPrincipal,
        *,
        bearer_token: str,
        target_subject: str,
        expected_version: int,
        correlation_id: UUID,
        now_ts: int,
    ) -> int:
        return self._change_state(
            principal,
            target_subject=target_subject,
            expected_version=expected_version,
            correlation_id=correlation_id,
            now_ts=now_ts,
            terminal=True,
        )

    def _change_state(
        self,
        principal: AuthenticatedPrincipal,
        *,
        bearer_token: str,
        target_subject: str,
        expected_version: int,
        correlation_id: UUID,
        now_ts: int,
        terminal: bool,
    ) -> int:
        scope = (
            "identity:membership:offboard"
            if terminal else "identity:membership:suspend"
        )
        tenant_id, actor = self._require_admin(principal, scope=scope, now_ts=now_ts)
        claims, token_id, token_expiry = self._verify_admin_token(
            principal, bearer_token, actor=actor, now_ts=now_ts
        )
        target = _normalized_text("target_subject", target_subject, maximum=255)
        if not _SUBJECT.fullmatch(target) or target == actor:
            raise ValueError("target_subject must be another valid tenant subject")
        if isinstance(expected_version, bool) or not isinstance(expected_version, int) or expected_version <= 0:
            raise ValueError("expected_version must be a positive integer")
        correlation = _uuid("correlation_id", correlation_id)
        reason = "offboarding" if terminal else "security_incident"
        with self._pool.connection() as connection:
            with connection.transaction():
                connection.execute("SET LOCAL ROLE nexora_api_runtime")
                establish_tenant_context(
                    connection,
                    tenant_id=str(tenant_id),
                    subject_id=actor,
                    scopes=("identity:session:register", scope, "identity:membership:manage:mfa"),
                    signing_key=self._signing_key,
                    key_id=self._key_id,
                )
                self._register_actor_session(
                    connection, claims=claims, subject=actor,
                    token_id=token_id, expiry=token_expiry,
                )
                row = connection.execute(
                    """SELECT nexora_private.change_membership_state(
                           %s,%s,%s,%s,%s)""",
                    (target, expected_version, terminal, reason, correlation),
                ).fetchone()
        if row is None or isinstance(row[0], bool) or not isinstance(row[0], int):
            raise RuntimeError("membership state transition returned an invalid version")
        return row[0]

    def accept_invitation(
        self,
        bearer_token: str,
        *,
        tenant_id: str,
        invitation_token: str,
        now_ts: int,
    ) -> AcceptedMembershipInvitation:
        """Verify OIDC independently of membership, consume invite and register session."""
        if not isinstance(bearer_token, str) or not bearer_token.strip() or len(bearer_token) > 16384:
            raise AuthenticationError("bearer token is missing or exceeds the accepted size")
        if not isinstance(invitation_token, str) or not _TOKEN.fullmatch(invitation_token):
            raise AuthenticationError("invitation token is invalid")
        tenant = _uuid("tenant_id", tenant_id)
        if isinstance(now_ts, bool) or not isinstance(now_ts, int) or now_ts < 0:
            raise ValueError("now_ts must be a non-negative integer")
        try:
            claims = self._verifier.verify(
                bearer_token, issuer=self._issuer,
                audience=self._audience, now_ts=now_ts,
            )
        except Exception as exc:
            raise AuthenticationError("invitation token verification failed") from exc
        if not isinstance(claims, VerifiedTokenClaims):
            raise AuthenticationError("OIDC verifier returned invalid claims")
        subject = _normalized_text("token subject", claims.subject, maximum=255)
        token_id = _normalized_text("token id", claims.token_id, maximum=256)
        if (
            claims.issuer != self._issuer
            or not isinstance(claims.audiences, tuple)
            or self._audience not in claims.audiences
        ):
            raise AuthenticationError("OIDC issuer or audience mismatch")
        times = (claims.issued_at, claims.not_before, claims.expires_at)
        if any(isinstance(value, bool) or not isinstance(value, int) or value < 0 for value in times):
            raise AuthenticationError("OIDC time claims are invalid")
        if (
            claims.issued_at > now_ts + self._clock_skew
            or claims.not_before > now_ts + self._clock_skew
            or claims.expires_at <= now_ts - self._clock_skew
            or claims.expires_at <= claims.issued_at
            or now_ts - claims.issued_at > self._maximum_token_age + self._clock_skew
        ):
            raise AuthenticationError("OIDC token is expired, premature or too old")
        expiry = datetime.fromtimestamp(claims.expires_at, tz=timezone.utc)

        with self._pool.connection() as connection:
            with connection.transaction():
                connection.execute("SET LOCAL ROLE nexora_api_runtime")
                establish_tenant_context(
                    connection,
                    tenant_id=str(tenant),
                    subject_id=subject,
                    scopes=("identity:invitation:accept", "identity:session:register"),
                    signing_key=self._signing_key,
                    key_id=self._key_id,
                )
                row = connection.execute(
                    "SELECT nexora_private.accept_membership_invitation(%s)",
                    (_token_digest(invitation_token),),
                ).fetchone()
                if row is None or not isinstance(row[0], str):
                    raise RuntimeError("membership invitation acceptance returned an invalid role")
                registration = connection.execute(
                    """SELECT nexora_private.register_verified_token_session(
                           %s,%s,%s,%s)""",
                    (
                        claims.issuer, _token_digest(token_id), subject, expiry,
                    ),
                ).fetchone()
                if registration is None or type(registration[0]) is not bool:
                    raise RuntimeError("verified session registration returned an invalid result")
                if registration[0]:
                    raise AuthenticationError("verified OIDC session is revoked")
        return AcceptedMembershipInvitation(
            tenant_id=str(tenant), subject=subject, role_code=row[0],
            session_expires_at=claims.expires_at,
        )
