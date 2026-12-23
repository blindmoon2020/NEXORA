from __future__ import annotations

import pytest

from nexora.security.identity import (
    AuthenticationBoundary, AuthenticationError, TenantMembership,
    VerifiedTokenClaims,
)


class FakeVerifier:
    def __init__(self, claims):
        self.claims = claims

    def verify(self, token, *, issuer, audience, now_ts):
        assert token == "opaque-token"
        return self.claims


class FakeMemberships:
    def __init__(self, membership):
        self.membership = membership

    def __init__(self, membership):
        self.membership = membership
        self.calls = 0

    def get_membership(self, *, subject, tenant_id):
        self.calls += 1
        return self.membership


def claims(**changes):
    values = dict(subject="user-1", issuer="https://issuer.example",
        audiences=("nexora-api",), issued_at=900, not_before=900,
        expires_at=1800, token_id="jti-1", mfa_authenticated_at=990)
    values.update(changes)
    return VerifiedTokenClaims(**values)


def boundary(claims_value=None, membership=None):
    return AuthenticationBoundary(
        verifier=FakeVerifier(claims_value or claims()),
        memberships=FakeMemberships((None if membership is False else membership) or TenantMembership(
            "user-1", "tenant-a", frozenset({"analyst"}),
            frozenset({"portfolio:read"}), True)),
        issuer="https://issuer.example", audience="nexora-api",
        revocations=NeverRevoked(),
    )


def test_authentication_derives_permissions_from_server_membership():
    principal = boundary().authenticate("opaque-token", requested_tenant_id="tenant-a", now_ts=1000)
    assert principal.subject == "user-1"
    assert principal.tenant_id == "tenant-a"
    assert principal.roles == frozenset({"analyst"})
    assert principal.scopes == frozenset({"portfolio:read"})


@pytest.mark.parametrize("bad_claims", [
    claims(issuer="https://attacker.example"),
    claims(audiences=("other-api",)),
    claims(expires_at=900),
    claims(not_before=1100),
    claims(issued_at=-1),
    claims(subject=""),
])
def test_authentication_rejects_invalid_claims(bad_claims):
    with pytest.raises(AuthenticationError):
        boundary(bad_claims).authenticate("opaque-token", requested_tenant_id="tenant-a", now_ts=1000)


def test_authentication_rejects_missing_or_inactive_tenant_membership():
    with pytest.raises(AuthenticationError):
        boundary(membership=False).authenticate("opaque-token", requested_tenant_id="tenant-b", now_ts=1000)
    inactive = TenantMembership("user-1", "tenant-a", frozenset(), frozenset(), False)
    with pytest.raises(AuthenticationError):
        boundary(membership=inactive).authenticate("opaque-token", requested_tenant_id="tenant-a", now_ts=1000)


def test_authentication_rejects_missing_token():
    with pytest.raises(AuthenticationError):
        boundary().authenticate("", requested_tenant_id="tenant-a", now_ts=1000)


class NeverRevoked:
    def register_session_and_check(
        self, *, issuer: str, token_id: str, subject: str,
        tenant_id: str, expires_at: int,
    ) -> bool:
        return False



def test_authentication_checks_revocation_only_after_active_tenant_membership():
    class Revoked:
        def register_session_and_check(
            self, *, issuer, token_id, subject, tenant_id, expires_at
        ):
            assert issuer == "https://issuer.example"
            assert token_id == "jti-1"
            assert subject == "user-1"
            assert tenant_id == "tenant-a"
            assert expires_at == 1800
            return True

    memberships = FakeMemberships(TenantMembership(
        "user-1", "tenant-a", frozenset({"analyst"}),
        frozenset({"portfolio:read"}), True,
    ))
    auth = AuthenticationBoundary(
        verifier=FakeVerifier(claims()),
        memberships=memberships,
        issuer="https://issuer.example",
        audience="nexora-api",
        revocations=Revoked(),
    )
    with pytest.raises(AuthenticationError, match="revoked"):
        auth.authenticate("opaque-token", requested_tenant_id="tenant-a", now_ts=1000)
    assert memberships.calls == 1


def test_authentication_fails_closed_when_revocation_store_is_missing_or_unavailable():
    auth = AuthenticationBoundary(
        verifier=FakeVerifier(claims()),
        memberships=FakeMemberships(TenantMembership(
            "user-1", "tenant-a", frozenset({"analyst"}),
            frozenset({"portfolio:read"}), True,
        )),
        issuer="https://issuer.example",
        audience="nexora-api",
    )
    with pytest.raises(AuthenticationError, match="revocation store is not configured"):
        auth.authenticate("opaque-token", requested_tenant_id="tenant-a", now_ts=1000)

    class Unavailable:
        def register_session_and_check(
            self, *, issuer, token_id, subject, tenant_id, expires_at
        ):
            raise OSError("database unavailable")

    unavailable = AuthenticationBoundary(
        verifier=FakeVerifier(claims()),
        memberships=FakeMemberships(TenantMembership(
            "user-1", "tenant-a", frozenset({"analyst"}),
            frozenset({"portfolio:read"}), True,
        )),
        issuer="https://issuer.example",
        audience="nexora-api",
        revocations=Unavailable(),
    )
    with pytest.raises(AuthenticationError, match="revocation check is unavailable"):
        unavailable.authenticate("opaque-token", requested_tenant_id="tenant-a", now_ts=1000)


def test_authentication_requires_strict_boolean_revocation_result():
    class InvalidResult:
        def register_session_and_check(
            self, *, issuer, token_id, subject, tenant_id, expires_at
        ):
            return 0

    auth = AuthenticationBoundary(
        verifier=FakeVerifier(claims()),
        memberships=FakeMemberships(TenantMembership(
            "user-1", "tenant-a", frozenset({"analyst"}),
            frozenset({"portfolio:read"}), True,
        )),
        issuer="https://issuer.example",
        audience="nexora-api",
        revocations=InvalidResult(),
    )
    with pytest.raises(AuthenticationError, match="invalid result"):
        auth.authenticate("opaque-token", requested_tenant_id="tenant-a", now_ts=1000)



def test_sensitive_action_requires_authorized_scope_and_recent_mfa():
    from nexora.security.identity import require_step_up

    principal = boundary().authenticate(
        "opaque-token", requested_tenant_id="tenant-a", now_ts=1000
    )
    require_step_up(
        principal,
        required_scope="portfolio:read",
        now_ts=1000,
        maximum_mfa_age_seconds=30,
    )
    with pytest.raises(AuthenticationError, match="scope"):
        require_step_up(
            principal,
            required_scope="paper_order:create",
            now_ts=1000,
            maximum_mfa_age_seconds=30,
        )


@pytest.mark.parametrize("mfa_timestamp", [None, 900, 1100, True])
def test_sensitive_action_rejects_missing_stale_future_or_malformed_mfa(mfa_timestamp):
    from nexora.security.identity import AuthenticatedPrincipal, require_step_up

    principal = AuthenticatedPrincipal(
        subject="user-1",
        tenant_id="tenant-a",
        roles=frozenset({"analyst"}),
        scopes=frozenset({"paper_order:create"}),
        authenticated_at=1000,
        session_expires_at=1800,
        mfa_authenticated_at=mfa_timestamp,
    )
    with pytest.raises(AuthenticationError, match="MFA"):
        require_step_up(
            principal,
            required_scope="paper_order:create",
            now_ts=1000,
            maximum_mfa_age_seconds=30,
        )
