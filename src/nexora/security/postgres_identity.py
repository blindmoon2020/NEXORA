"""PostgreSQL-backed tenant membership and JWT revocation stores.

Membership is resolved after cryptographic token verification and inside a
signed tenant context. A verified token session is registered only after active
tenant membership is established. Revocation checks fail closed on database
unavailability. Raw JWT identifiers are never stored.
"""
from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
import hashlib
import re
from typing import Any
from uuid import UUID

from nexora.security.identity import TenantMembership
from nexora.security.tenant_context import establish_tenant_context


_SCOPE = re.compile(r"^[a-z][a-z0-9:_-]{0,127}$")
_ALLOWED_ROLES = frozenset({
    "viewer", "analyst", "portfolio_manager", "risk_officer", "tenant_admin",
})


class TokenRevocationReason(str, Enum):
    USER_REQUEST = "user_request"
    SECURITY_INCIDENT = "security_incident"
    OFFBOARDING = "offboarding"
    COMPLIANCE = "compliance"


def _required_text(name: str, value: object, *, maximum: int) -> str:
    if (not isinstance(value, str) or not value.strip()
            or value != value.strip() or len(value) > maximum):
        raise ValueError(f"{name} must be a normalized non-empty string")
    return value


def _token_digest(token_id: str) -> str:
    normalized = _required_text("token_id", token_id, maximum=256)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


class PostgresTenantMembershipStore:
    """Resolve one tenant membership under signed PostgreSQL RLS context."""

    def __init__(
        self,
        *,
        pool: Any,
        tenant_context_signing_key: bytes,
        tenant_context_key_id: str,
        database_role: str = "nexora_api_runtime",
    ) -> None:
        if not callable(getattr(pool, "connection", None)):
            raise TypeError("pool must provide connection()")
        if not isinstance(tenant_context_signing_key, bytes) or len(tenant_context_signing_key) < 32:
            raise ValueError("tenant_context_signing_key must contain at least 32 bytes")
        if not isinstance(tenant_context_key_id, str) or not tenant_context_key_id.strip():
            raise ValueError("tenant_context_key_id is required")
        if database_role != "nexora_api_runtime":
            raise ValueError("membership lookup must use nexora_api_runtime")
        self._pool = pool
        self._signing_key = tenant_context_signing_key
        self._key_id = tenant_context_key_id
        self._role = database_role

    def get_membership(self, *, subject: str, tenant_id: str) -> TenantMembership | None:
        subject = _required_text("subject", subject, maximum=255)
        try:
            tenant_uuid = UUID(tenant_id)
        except (TypeError, ValueError, AttributeError) as exc:
            raise ValueError("tenant_id must be a UUID") from exc

        with self._pool.connection() as connection:
            with connection.transaction():
                connection.execute("SET LOCAL ROLE nexora_api_runtime")
                establish_tenant_context(
                    connection,
                    tenant_id=str(tenant_uuid),
                    subject_id=subject,
                    scopes=("identity:membership:read",),
                    signing_key=self._signing_key,
                    key_id=self._key_id,
                )
                row = connection.execute(
                    """SELECT role_code,scopes,status
                       FROM nexora.tenant_memberships
                       WHERE tenant_id=%s AND subject_id=%s""",
                    (tenant_uuid, subject),
                ).fetchone()

        if row is None:
            return None
        role_code, raw_scopes, status = row
        if role_code not in _ALLOWED_ROLES or status not in {"active", "suspended", "disabled"}:
            raise ValueError("stored tenant membership is malformed")
        if not isinstance(raw_scopes, (list, tuple)):
            raise ValueError("stored tenant membership scopes are malformed")
        scopes = frozenset(raw_scopes)
        if any(not isinstance(scope, str) or not _SCOPE.fullmatch(scope) for scope in scopes):
            raise ValueError("stored tenant membership contains invalid scopes")
        if len(scopes) != len(raw_scopes):
            raise ValueError("stored tenant membership contains duplicate scopes")
        return TenantMembership(
            subject=subject,
            tenant_id=str(tenant_uuid),
            roles=frozenset({role_code}),
            scopes=scopes,
            active=(status == "active"),
        )


class PostgresTokenRevocationStore:
    """Register verified tenant sessions and append tenant-scoped revocations."""

    def __init__(
        self, *, pool: Any, tenant_context_signing_key: bytes,
        tenant_context_key_id: str, database_role: str = "nexora_api_runtime",
    ) -> None:
        if not callable(getattr(pool, "connection", None)):
            raise TypeError("pool must provide connection()")
        if not isinstance(tenant_context_signing_key, bytes) or len(tenant_context_signing_key) < 32:
            raise ValueError("tenant_context_signing_key must contain at least 32 bytes")
        if not isinstance(tenant_context_key_id, str) or not tenant_context_key_id.strip():
            raise ValueError("tenant_context_key_id is required")
        if database_role != "nexora_api_runtime":
            raise ValueError("token session registry must use nexora_api_runtime")
        self._pool = pool
        self._signing_key = tenant_context_signing_key
        self._key_id = tenant_context_key_id

    def register_session_and_check(
        self, *, issuer: str, token_id: str, subject: str,
        tenant_id: str, expires_at: int,
    ) -> bool:
        """Atomically register a verified session inside its active tenant."""
        issuer = _required_text("issuer", issuer, maximum=512)
        subject = _required_text("subject", subject, maximum=255)
        digest = _token_digest(token_id)
        try:
            tenant_uuid = UUID(tenant_id)
        except (TypeError, ValueError, AttributeError) as exc:
            raise ValueError("tenant_id must be a UUID") from exc
        if isinstance(expires_at, bool) or not isinstance(expires_at, int) or expires_at <= 0:
            raise ValueError("expires_at must be a positive Unix timestamp")
        try:
            expiry = datetime.fromtimestamp(expires_at, tz=timezone.utc)
        except (OverflowError, OSError, ValueError) as exc:
            raise ValueError("expires_at is outside the supported timestamp range") from exc

        with self._pool.connection() as connection:
            with connection.transaction():
                connection.execute("SET LOCAL ROLE nexora_api_runtime")
                establish_tenant_context(
                    connection,
                    tenant_id=str(tenant_uuid),
                    subject_id=subject,
                    scopes=("identity:session:register",),
                    signing_key=self._signing_key,
                    key_id=self._key_id,
                )
                row = connection.execute(
                    "SELECT nexora_private.register_verified_token_session(%s,%s,%s,%s)",
                    (issuer, digest, subject, expiry),
                ).fetchone()
        if row is None or type(row[0]) is not bool:
            raise RuntimeError("token session registry returned an invalid result")
        return row[0]

    @staticmethod
    def revoke_in_transaction(
        connection: Any,
        *,
        issuer: str,
        token_id: str,
        expires_at: datetime,
        reason: TokenRevocationReason,
        correlation_id: UUID,
    ) -> bool:
        """Revoke only a previously registered session in the signed actor tenant.

        The database derives target subject and tenant from its private session
        registry; callers cannot nominate a different tenant or target subject.
        """
        issuer = _required_text("issuer", issuer, maximum=512)
        digest = _token_digest(token_id)
        if not isinstance(expires_at, datetime) or expires_at.tzinfo is None:
            raise ValueError("expires_at must be a timezone-aware datetime")
        # JWT exp is an integer Unix timestamp. Canonicalize to the same UTC
        # second used by register_session_and_check so revocation compares the
        # exact registered session expiry rather than caller microseconds.
        expires_at = datetime.fromtimestamp(
            int(expires_at.timestamp()), tz=timezone.utc
        )
        if not isinstance(reason, TokenRevocationReason):
            raise ValueError("reason must be a TokenRevocationReason code")
        if not isinstance(correlation_id, UUID):
            raise ValueError("correlation_id must be a UUID")
        row = connection.execute(
            "SELECT nexora_private.revoke_token(%s,%s,%s,%s,%s)",
            (issuer, digest, expires_at, reason.value, correlation_id),
        ).fetchone()
        if row is None or type(row[0]) is not bool:
            raise RuntimeError("token revocation function returned an invalid result")
        return row[0]



class PostgresSessionRegistryMaintenanceStore:
    """Run bounded session cleanup only under an approved tenant retention policy.

    This adapter cannot create or modify retention policy. The database refuses
    cleanup until an independently approved, versioned policy exists for the
    requested tenant. Revocation and membership audit evidence is never purged.
    """

    def __init__(
        self,
        *,
        pool: Any,
        tenant_context_signing_key: bytes,
        tenant_context_key_id: str,
        database_role: str = "nexora_operations_runtime",
    ) -> None:
        if not callable(getattr(pool, "connection", None)):
            raise TypeError("pool must provide connection()")
        if not isinstance(tenant_context_signing_key, bytes) or len(tenant_context_signing_key) < 32:
            raise ValueError("tenant_context_signing_key must contain at least 32 bytes")
        if not isinstance(tenant_context_key_id, str) or not tenant_context_key_id.strip():
            raise ValueError("tenant_context_key_id is required")
        if database_role != "nexora_operations_runtime":
            raise ValueError("session registry maintenance must use nexora_operations_runtime")
        self._pool = pool
        self._signing_key = tenant_context_signing_key
        self._key_id = tenant_context_key_id

    def purge_expired_sessions(
        self,
        *,
        tenant_id: str,
        actor_subject: str,
        batch_size: int = 250,
    ) -> int:
        """Purge one bounded batch; returns the deleted row count.

        The signed service context is tenant-bound. A missing, disabled or
        self-approved retention policy fails closed inside PostgreSQL.
        """
        actor_subject = _required_text("actor_subject", actor_subject, maximum=255)
        try:
            tenant_uuid = UUID(tenant_id)
        except (TypeError, ValueError, AttributeError) as exc:
            raise ValueError("tenant_id must be a UUID") from exc
        if (
            isinstance(batch_size, bool)
            or not isinstance(batch_size, int)
            or not 1 <= batch_size <= 1000
        ):
            raise ValueError("batch_size must be an integer between 1 and 1000")

        with self._pool.connection() as connection:
            with connection.transaction():
                connection.execute("SET LOCAL ROLE nexora_operations_runtime")
                establish_tenant_context(
                    connection,
                    tenant_id=str(tenant_uuid),
                    subject_id=actor_subject,
                    scopes=("identity:session:cleanup",),
                    signing_key=self._signing_key,
                    key_id=self._key_id,
                )
                row = connection.execute(
                    "SELECT nexora_private.purge_expired_verified_token_sessions(%s)",
                    (batch_size,),
                ).fetchone()
        if row is None or isinstance(row[0], bool) or not isinstance(row[0], int) or row[0] < 0:
            raise RuntimeError("session registry cleanup returned an invalid result")
        return row[0]


def build_postgres_authentication_boundary(
    *,
    pool: Any,
    issuer: str,
    audience: str,
    jwks_url: str,
    jwks_allowed_hosts: tuple[str, ...] = (),
    tenant_context_signing_key: bytes,
    tenant_context_key_id: str,
    clock_skew_seconds: int = 60,
    maximum_token_age_seconds: int = 3600,
    jwks_timeout_seconds: int = 5,
    jwks_cache_lifespan_seconds: int = 300,
):
    """Compose cryptographic OIDC, PostgreSQL membership and revocation checks."""
    from urllib.parse import urlsplit

    from nexora.security.identity import AuthenticationBoundary
    from nexora.security.oidc import PyJWTJWKSVerifier

    issuer_parts = urlsplit(issuer) if isinstance(issuer, str) else None
    jwks_parts = urlsplit(jwks_url) if isinstance(jwks_url, str) else None
    if (issuer_parts is None or issuer_parts.scheme != "https"
            or not issuer_parts.hostname or issuer_parts.username is not None
            or issuer_parts.password is not None or issuer_parts.fragment):
        raise ValueError("production OIDC issuer must be an HTTPS URL without credentials or fragment")
    if (jwks_parts is None or jwks_parts.scheme != "https"
            or not jwks_parts.hostname or jwks_parts.username is not None
            or jwks_parts.password is not None or jwks_parts.fragment):
        raise ValueError("production JWKS URL must be an HTTPS URL without credentials or fragment")
    if not isinstance(jwks_allowed_hosts, tuple) or any(
        not isinstance(host, str) or not host.strip()
        or host != host.strip() or host.lower() != host
        for host in jwks_allowed_hosts
    ):
        raise ValueError("jwks_allowed_hosts must be a tuple of normalized lowercase hostnames")
    if len(set(jwks_allowed_hosts)) != len(jwks_allowed_hosts):
        raise ValueError("jwks_allowed_hosts must be unique")
    if jwks_parts.hostname.lower() != issuer_parts.hostname.lower() and (
        jwks_parts.hostname.lower() not in jwks_allowed_hosts
    ):
        raise ValueError("JWKS host must match the trusted issuer host or explicit allowlist")

    verifier = PyJWTJWKSVerifier.from_jwks_url(
        jwks_url,
        clock_skew_seconds=clock_skew_seconds,
        maximum_token_age_seconds=maximum_token_age_seconds,
        timeout_seconds=jwks_timeout_seconds,
        cache_lifespan_seconds=jwks_cache_lifespan_seconds,
    )
    memberships = PostgresTenantMembershipStore(
        pool=pool,
        tenant_context_signing_key=tenant_context_signing_key,
        tenant_context_key_id=tenant_context_key_id,
    )
    revocations = PostgresTokenRevocationStore(
        pool=pool,
        tenant_context_signing_key=tenant_context_signing_key,
        tenant_context_key_id=tenant_context_key_id,
    )
    return AuthenticationBoundary(
        verifier=verifier,
        memberships=memberships,
        issuer=issuer,
        audience=audience,
        revocations=revocations,
        clock_skew_seconds=clock_skew_seconds,
        maximum_token_age_seconds=maximum_token_age_seconds,
    )
