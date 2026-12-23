"""Provider-neutral OIDC authentication and tenant-membership boundary.

The TokenVerifier adapter MUST perform cryptographic JWT/JWS verification, trusted
JWKS key selection/rotation, issuer and audience checks, and reject alg=none,
unknown algorithms, malformed tokens and invalid signatures. This module deliberately
does not trust caller-constructed Principal objects or caller-supplied roles/scopes.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


class AuthenticationError(PermissionError):
    """Authentication or tenant authorization failed."""


@dataclass(frozen=True, slots=True)
class VerifiedTokenClaims:
    subject: str
    issuer: str
    audiences: tuple[str, ...]
    issued_at: int
    not_before: int
    expires_at: int
    token_id: str
    mfa_authenticated_at: int | None = None


@dataclass(frozen=True, slots=True)
class TenantMembership:
    subject: str
    tenant_id: str
    roles: frozenset[str]
    scopes: frozenset[str]
    active: bool


@dataclass(frozen=True, slots=True)
class AuthenticatedPrincipal:
    subject: str
    tenant_id: str
    roles: frozenset[str]
    scopes: frozenset[str]
    authenticated_at: int
    session_expires_at: int
    mfa_authenticated_at: int | None


class TokenVerifier(Protocol):
    def verify(self, token: str, *, issuer: str, audience: str, now_ts: int) -> VerifiedTokenClaims:
        """Return claims only after full cryptographic JWT verification."""


class TenantMembershipStore(Protocol):
    def get_membership(self, *, subject: str, tenant_id: str) -> TenantMembership | None:
        """Resolve active tenant membership and permissions from trusted storage."""


class TokenRevocationStore(Protocol):
    def register_session_and_check(
        self, *, issuer: str, token_id: str, subject: str,
        tenant_id: str, expires_at: int,
    ) -> bool:
        """Atomically register this verified tenant session and report revocation."""


class AuthenticationBoundary:
    def __init__(
        self,
        *,
        verifier: TokenVerifier,
        memberships: TenantMembershipStore,
        issuer: str,
        revocations: TokenRevocationStore | None = None,
        audience: str,
        clock_skew_seconds: int = 60,
        maximum_token_age_seconds: int = 3600,
    ) -> None:
        if not isinstance(issuer, str) or not issuer.strip():
            raise ValueError("trusted OIDC issuer is required")
        if not isinstance(audience, str) or not audience.strip():
            raise ValueError("trusted OIDC audience is required")
        for name, value in (("clock_skew_seconds", clock_skew_seconds),
                            ("maximum_token_age_seconds", maximum_token_age_seconds)):
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{name} must be a non-negative integer")
        self._verifier = verifier
        self._memberships = memberships
        self._revocations = revocations
        self._issuer = issuer
        self._audience = audience
        self._skew = clock_skew_seconds
        self._max_age = maximum_token_age_seconds

    @property
    def revocation_enforced(self) -> bool:
        return self._revocations is not None and callable(
            getattr(self._revocations, "register_session_and_check", None)
        )

    def authenticate(self, bearer_token: str, *, requested_tenant_id: str, now_ts: int) -> AuthenticatedPrincipal:
        if not isinstance(bearer_token, str) or not bearer_token.strip():
            raise AuthenticationError("bearer token is required")
        if not isinstance(requested_tenant_id, str) or not requested_tenant_id.strip():
            raise AuthenticationError("tenant context is required")
        if isinstance(now_ts, bool) or not isinstance(now_ts, int) or now_ts < 0:
            raise ValueError("now_ts must be a non-negative integer")
        try:
            claims = self._verifier.verify(
                bearer_token, issuer=self._issuer, audience=self._audience, now_ts=now_ts
            )
        except Exception as exc:
            raise AuthenticationError("token verification failed") from exc
        if not isinstance(claims, VerifiedTokenClaims):
            raise AuthenticationError("token verifier returned an invalid claims object")
        if (not isinstance(claims.subject, str) or not claims.subject.strip()
                or claims.subject != claims.subject.strip()
                or not isinstance(claims.token_id, str) or not claims.token_id.strip()
                or claims.token_id != claims.token_id.strip()
                or len(claims.token_id) > 256):
            raise AuthenticationError("required token identity claims are missing or invalid")
        if not isinstance(claims.issuer, str) or not isinstance(claims.audiences, tuple) or any(not isinstance(a, str) for a in claims.audiences):
            raise AuthenticationError("token issuer or audience claims are invalid")
        if claims.issuer != self._issuer or self._audience not in claims.audiences:
            raise AuthenticationError("token issuer or audience mismatch")
        times = (claims.issued_at, claims.not_before, claims.expires_at)
        if any(isinstance(v, bool) or not isinstance(v, int) or v < 0 for v in times):
            raise AuthenticationError("token time claims are invalid")
        if claims.issued_at > now_ts + self._skew or claims.not_before > now_ts + self._skew:
            raise AuthenticationError("token is not yet valid")
        if claims.expires_at <= now_ts - self._skew:
            raise AuthenticationError("token has expired")
        if claims.expires_at <= claims.issued_at or now_ts - claims.issued_at > self._max_age + self._skew:
            raise AuthenticationError("token lifetime or age exceeds policy")
        mfa_ts = claims.mfa_authenticated_at
        if mfa_ts is not None and (
            isinstance(mfa_ts, bool) or not isinstance(mfa_ts, int)
            or mfa_ts < 0 or mfa_ts > now_ts + self._skew
        ):
            raise AuthenticationError("MFA authentication timestamp is invalid")
        # Membership must be established before the verified token can be
        # registered against a tenant. This prevents a caller from choosing an
        # arbitrary tenant to create or revoke a session.
        if self._revocations is None:
            raise AuthenticationError("token revocation store is not configured")

        try:
            membership = self._memberships.get_membership(
                subject=claims.subject, tenant_id=requested_tenant_id
            )
        except Exception as exc:
            raise AuthenticationError("tenant membership lookup is unavailable") from exc
        if not isinstance(membership, TenantMembership):
            raise AuthenticationError("tenant membership is not established")
        if not membership.active or membership.subject != claims.subject or membership.tenant_id != requested_tenant_id:
            raise AuthenticationError("tenant membership is inactive or mismatched")
        # The store registers only this verified subject in the signed tenant
        # context and checks both legacy global denies and tenant-scoped revokes.
        try:
            revoked = self._revocations.register_session_and_check(
                issuer=claims.issuer,
                token_id=claims.token_id,
                subject=claims.subject,
                tenant_id=requested_tenant_id,
                expires_at=claims.expires_at,
            )
        except Exception as exc:
            raise AuthenticationError("token session registration or revocation check is unavailable") from exc
        if type(revoked) is not bool:
            raise AuthenticationError("token revocation store returned an invalid result")
        if revoked:
            raise AuthenticationError("token has been revoked")

        if not isinstance(membership.roles, frozenset) or not isinstance(membership.scopes, frozenset):
            raise AuthenticationError("tenant permissions must be immutable sets")
        if any(not isinstance(role, str) or not role.strip() for role in membership.roles):
            raise AuthenticationError("tenant role data is invalid")
        if any(not isinstance(scope, str) or not scope.strip() for scope in membership.scopes):
            raise AuthenticationError("tenant scope data is invalid")
        return AuthenticatedPrincipal(
            subject=claims.subject, tenant_id=requested_tenant_id,
            roles=membership.roles, scopes=membership.scopes,
            authenticated_at=now_ts, session_expires_at=claims.expires_at,
            mfa_authenticated_at=mfa_ts,
        )



def require_step_up(
    principal: AuthenticatedPrincipal,
    *,
    required_scope: str,
    now_ts: int,
    maximum_mfa_age_seconds: int,
) -> None:
    """Enforce action-specific permission and recent MFA before a sensitive action."""
    if not isinstance(principal, AuthenticatedPrincipal):
        raise TypeError("principal must be an AuthenticatedPrincipal")
    if (not isinstance(required_scope, str) or not required_scope.strip()
            or required_scope != required_scope.strip()):
        raise ValueError("required_scope must be a normalized non-empty string")
    if isinstance(now_ts, bool) or not isinstance(now_ts, int) or now_ts < 0:
        raise ValueError("now_ts must be a non-negative integer")
    if (isinstance(maximum_mfa_age_seconds, bool)
            or not isinstance(maximum_mfa_age_seconds, int)
            or maximum_mfa_age_seconds < 0):
        raise ValueError("maximum_mfa_age_seconds must be a non-negative integer")
    if required_scope not in principal.scopes:
        raise AuthenticationError("sensitive action scope is not authorized")
    verified_at = principal.mfa_authenticated_at
    if verified_at is None:
        raise AuthenticationError("recent MFA is required for this sensitive action")
    if (isinstance(verified_at, bool) or not isinstance(verified_at, int)
            or verified_at < 0 or verified_at > now_ts
            or now_ts - verified_at > maximum_mfa_age_seconds):
        raise AuthenticationError("MFA verification is missing, future-dated or too old")
