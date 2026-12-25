"""PostgreSQL 16 integration tests for governed tenant membership lifecycle.

These tests use disposable databases, signed tenant contexts and the actual
nexora_api_runtime role. They verify tenant isolation, independent approval,
single-use invitations, atomic session invalidation and registration races.
"""
from __future__ import annotations

import hashlib
import os
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import pytest

from nexora.security.identity import AuthenticatedPrincipal, VerifiedTokenClaims
from nexora.security.postgres_identity import PostgresTokenRevocationStore
from nexora.security.postgres_membership import PostgresMembershipLifecycleStore


ADMIN_SCOPES = (
    "identity:session:revoke",
    "identity:invitation:create",
    "identity:membership:approve",
    "identity:membership:suspend",
    "identity:membership:offboard",
)


@pytest.fixture(scope="module")
def lifecycle_database():
    dsn = os.getenv("NEXORA_TEST_POSTGRES_DSN")
    if not dsn:
        pytest.skip("NEXORA_TEST_POSTGRES_DSN is not configured")
    psycopg = pytest.importorskip("psycopg")
    from psycopg import sql
    from psycopg.conninfo import make_conninfo
    from nexora.storage.migrations import apply_migrations

    database_name = f"nexora_membership_{uuid4().hex[:16]}"
    admin = psycopg.connect(dsn, autocommit=True)
    target = None
    try:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database_name)))
        target = psycopg.connect(make_conninfo(dsn, dbname=database_name), autocommit=True)
        result = apply_migrations(target, Path("db/postgresql"))
        assert result.applied_versions == tuple(f"{number:04d}" for number in range(1, 36))
        yield make_conninfo(dsn, dbname=database_name)
    finally:
        if target is not None:
            target.close()
        admin.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname=%s",
            (database_name,),
        )
        admin.execute(sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(database_name)))
        admin.close()


class _ConnectionProvider:
    def __init__(self, dsn: str):
        self._dsn = dsn

    @contextmanager
    def connection(self):
        import psycopg
        with psycopg.connect(self._dsn) as connection:
            yield connection


class _Verifier:
    def __init__(self, claims_by_token: dict[str, VerifiedTokenClaims]):
        self.claims_by_token = claims_by_token

    def verify(self, token: str, *, issuer: str, audience: str, now_ts: int):
        claims = self.claims_by_token.get(token)
        if claims is None or issuer != claims.issuer or audience not in claims.audiences:
            raise ValueError("invalid test token")
        return claims


def _seed(dsn: str, *, target_subject: str = "target-user"):
    import psycopg

    tenant_id = uuid4()
    key_id = f"p2-membership-{tenant_id.hex[:12]}"
    signing_key = hashlib.sha256(b"NEXORA P2 membership test key:" + tenant_id.bytes).digest()
    with psycopg.connect(dsn, autocommit=True) as connection:
        connection.execute(
            """INSERT INTO nexora.tenants
               (tenant_id,tenant_key,display_name,territory_code)
               VALUES (%s,%s,'P2 lifecycle integration tenant','DE')""",
            (tenant_id, f"p2-membership-{tenant_id}"),
        )
        connection.execute(
            """INSERT INTO nexora_private.tenant_context_keys
               (key_id,tenant_id,secret,active,revoked_at)
               VALUES (%s,%s,%s,true,NULL)""",
            (key_id, tenant_id, signing_key),
        )
        connection.execute(
            """INSERT INTO nexora.tenant_memberships
               (tenant_id,subject_id,role_code,status,scopes)
               VALUES (%s,'admin-1','tenant_admin','active',%s),
                      (%s,'admin-2','tenant_admin','active',%s),
                      (%s,%s,'analyst','active',ARRAY['portfolio:read'])""",
            (tenant_id, list(ADMIN_SCOPES), tenant_id, list(ADMIN_SCOPES),
             tenant_id, target_subject),
        )
    return tenant_id, key_id, signing_key


def _principal(tenant_id, subject: str, scopes=ADMIN_SCOPES, *, now_ts=None, mfa_age=10):
    now_ts = int(time.time()) if now_ts is None else now_ts
    return AuthenticatedPrincipal(
        subject=subject,
        tenant_id=str(tenant_id),
        roles=frozenset({"tenant_admin"}),
        scopes=frozenset(scopes),
        authenticated_at=now_ts,
        session_expires_at=now_ts + 600,
        mfa_authenticated_at=now_ts - mfa_age,
    )


def _store(dsn, key_id, signing_key):
    current_time = int(time.time())

    def claims(subject: str, token_id: str) -> VerifiedTokenClaims:
        return VerifiedTokenClaims(
            subject=subject, issuer="https://issuer.example",
            audiences=("nexora-api",), issued_at=current_time - 20,
            not_before=current_time - 20, expires_at=current_time + 600,
            token_id=token_id, mfa_authenticated_at=current_time - 10,
        )

    verifier = _Verifier({
        "verified-oidc-token": claims("new-user", "invite-acceptance-" + uuid4().hex),
        "admin-1-token": claims("admin-1", "admin-1-session-" + uuid4().hex),
        "admin-2-token": claims("admin-2", "admin-2-session-" + uuid4().hex),
        "target-user-token": claims("target-user", "target-user-session-" + uuid4().hex),
    })
    return PostgresMembershipLifecycleStore(
        pool=_ConnectionProvider(dsn),
        tenant_context_signing_key=signing_key,
        tenant_context_key_id=key_id,
        token_verifier=verifier,
        issuer="https://issuer.example",
        audience="nexora-api",
    )


def test_privileged_invitation_requires_independent_mfa_approval_and_is_single_use(lifecycle_database):
    import psycopg

    tenant_id, key_id, signing_key = _seed(lifecycle_database)
    store = _store(lifecycle_database, key_id, signing_key)
    now = int(time.time())
    invitation_expiry = datetime.fromtimestamp(now + 600, tz=timezone.utc)
    invitation = store.create_invitation(
        _principal(tenant_id, "admin-1", now_ts=now),
        bearer_token="admin-1-token",
        idempotency_key="admin1-invite-privileged-0001",
        target_subject="new-user", role_code="tenant_admin",
        expires_at=invitation_expiry,
        reason_code="business_need", correlation_id=uuid4(), now_ts=now,
    )
    replayed = store.create_invitation(
        _principal(tenant_id, "admin-1", now_ts=now),
        bearer_token="admin-1-token",
        idempotency_key="admin1-invite-privileged-0001",
        target_subject="new-user", role_code="tenant_admin",
        expires_at=invitation_expiry, reason_code="business_need",
        correlation_id=uuid4(), now_ts=now,
    )
    assert replayed.replayed is True
    assert replayed.invitation_id == invitation.invitation_id
    assert replayed.invitation_token is None
    with pytest.raises(psycopg.errors.UniqueViolation):
        store.create_invitation(
            _principal(tenant_id, "admin-1", now_ts=now),
            bearer_token="admin-1-token",
            idempotency_key="admin1-invite-privileged-0001",
            target_subject="new-user", role_code="viewer",
            expires_at=invitation_expiry, reason_code="business_need",
            correlation_id=uuid4(), now_ts=now,
        )

    digest = hashlib.sha256(invitation.invitation_token.encode("ascii")).hexdigest()

    with psycopg.connect(lifecycle_database, autocommit=True) as connection:
        stored = connection.execute(
            """SELECT token_sha256,approval_required,approved_at
               FROM nexora_private.membership_invitations
               WHERE tenant_id=%s AND invitation_id=%s""",
            (tenant_id, invitation.invitation_id),
        ).fetchone()
        assert stored == (digest, True, None)
        assert invitation.invitation_token not in repr(stored)

    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        store.approve_invitation(
            _principal(tenant_id, "admin-1", now_ts=now),
            bearer_token="admin-1-token",
            invitation_id=invitation.invitation_id, now_ts=now,
        )

    assert store.approve_invitation(
        _principal(tenant_id, "admin-2", now_ts=now),
        bearer_token="admin-2-token",
        invitation_id=invitation.invitation_id, now_ts=now,
    ) is True

    accepted = store.accept_invitation(
        "verified-oidc-token", tenant_id=str(tenant_id),
        invitation_token=invitation.invitation_token, now_ts=int(time.time()),
    )
    assert accepted.subject == "new-user"
    assert accepted.role_code == "tenant_admin"

    with psycopg.connect(lifecycle_database, autocommit=True) as connection:
        membership = connection.execute(
            """SELECT role_code,status,scopes,version
               FROM nexora.tenant_memberships
               WHERE tenant_id=%s AND subject_id='new-user'""",
            (tenant_id,),
        ).fetchone()
        assert membership == (
            "tenant_admin", "active",
            ["market:read", "portfolio:read", "identity:membership:read",
             "identity:invitation:create", "identity:membership:approve",
             "identity:membership:suspend", "identity:membership:offboard",
             "identity:session:revoke"],
            1,
        )
        assert connection.execute(
            """SELECT count(*) FROM nexora_private.membership_lifecycle_audit
               WHERE tenant_id=%s""",
            (tenant_id,),
        ).fetchone() == (3,)

    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        store.accept_invitation(
            "verified-oidc-token", tenant_id=str(tenant_id),
            invitation_token=invitation.invitation_token, now_ts=int(time.time()),
        )


def test_non_privileged_invitation_is_policy_derived_and_cross_tenant_acceptance_fails(lifecycle_database):
    import psycopg

    tenant_id, key_id, signing_key = _seed(lifecycle_database)
    store = _store(lifecycle_database, key_id, signing_key)
    invitation = store.create_invitation(
        _principal(tenant_id, "admin-1"),
        bearer_token="admin-1-token",
        idempotency_key="admin1-invite-analyst-0001",
        target_subject="new-user", role_code="analyst",
        expires_at=datetime.fromtimestamp(int(time.time()) + 600, tz=timezone.utc),
        reason_code="business_need", correlation_id=uuid4(), now_ts=int(time.time()),
    )
    with psycopg.connect(lifecycle_database, autocommit=True) as connection:
        assert connection.execute(
            "SELECT approval_required FROM nexora_private.membership_invitations WHERE invitation_id=%s",
            (invitation.invitation_id,),
        ).fetchone() == (False,)

    with pytest.raises(psycopg.errors.UniqueViolation):
        store.create_invitation(
            _principal(tenant_id, "admin-1"),
            bearer_token="admin-1-token",
            idempotency_key="admin1-invite-analyst-0002",
            target_subject="new-user", role_code="viewer",
            expires_at=datetime.fromtimestamp(int(time.time()) + 600, tz=timezone.utc),
            reason_code="business_need", correlation_id=uuid4(), now_ts=int(time.time()),
        )

    other_tenant, _, _ = _seed(lifecycle_database, target_subject="other-target")
    with pytest.raises(psycopg.errors.InvalidAuthorizationSpecification):
        store.accept_invitation(
            "verified-oidc-token", tenant_id=str(other_tenant),
            invitation_token=invitation.invitation_token, now_ts=int(time.time()),
        )

    accepted = store.accept_invitation(
        "verified-oidc-token", tenant_id=str(tenant_id),
        invitation_token=invitation.invitation_token, now_ts=int(time.time()),
    )
    assert accepted.role_code == "analyst"
    assert accepted.subject == "new-user"


def test_suspension_atomically_revokes_registered_sessions_and_rejects_stale_version(lifecycle_database):
    import psycopg

    tenant_id, key_id, signing_key = _seed(lifecycle_database)
    token_store = PostgresTokenRevocationStore(
        pool=_ConnectionProvider(lifecycle_database),
        tenant_context_signing_key=signing_key,
        tenant_context_key_id=key_id,
    )
    token_id = "suspend-session-" + uuid4().hex
    expires_at = int((datetime.now(timezone.utc) + timedelta(minutes=10)).timestamp())
    assert token_store.register_session_and_check(
        issuer="https://issuer.example", token_id=token_id,
        subject="target-user", tenant_id=str(tenant_id), expires_at=expires_at,
    ) is False

    store = _store(lifecycle_database, key_id, signing_key)
    new_version = store.suspend_member(
        _principal(tenant_id, "admin-1"),
        bearer_token="admin-1-token",
        target_subject="target-user", expected_version=1,
        correlation_id=uuid4(), now_ts=int(time.time()),
    )
    assert new_version == 2

    with psycopg.connect(lifecycle_database, autocommit=True) as connection:
        assert connection.execute(
            """SELECT status,version FROM nexora.tenant_memberships
               WHERE tenant_id=%s AND subject_id='target-user'""",
            (tenant_id,),
        ).fetchone() == ("suspended", 2)
        assert connection.execute(
            """SELECT count(*) FROM nexora_private.tenant_revoked_tokens
               WHERE tenant_id=%s AND target_subject='target-user'""",
            (tenant_id,),
        ).fetchone() == (1,)
        assert connection.execute(
            """SELECT count(*) FROM nexora_private.membership_lifecycle_audit
               WHERE tenant_id=%s AND event_type='membership_suspended'""",
            (tenant_id,),
        ).fetchone() == (1,)

    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        token_store.register_session_and_check(
            issuer="https://issuer.example", token_id=token_id,
            subject="target-user", tenant_id=str(tenant_id), expires_at=expires_at,
        )
    with pytest.raises(psycopg.errors.SerializationFailure):
        store.suspend_member(
            _principal(tenant_id, "admin-1"),
            bearer_token="admin-1-token",
            target_subject="target-user", expected_version=1,
            correlation_id=uuid4(), now_ts=int(time.time()),
        )


def test_suspend_and_session_registration_race_cannot_leave_live_session(lifecycle_database):
    import psycopg

    tenant_id, key_id, signing_key = _seed(lifecycle_database)
    token_store = PostgresTokenRevocationStore(
        pool=_ConnectionProvider(lifecycle_database),
        tenant_context_signing_key=signing_key,
        tenant_context_key_id=key_id,
    )
    store = _store(lifecycle_database, key_id, signing_key)
    token_id = "race-session-" + uuid4().hex
    expires_at = int((datetime.now(timezone.utc) + timedelta(minutes=10)).timestamp())
    barrier = Barrier(2)

    def register():
        barrier.wait(timeout=10)
        try:
            return token_store.register_session_and_check(
                issuer="https://issuer.example", token_id=token_id,
                subject="target-user", tenant_id=str(tenant_id), expires_at=expires_at,
            )
        except psycopg.errors.InsufficientPrivilege:
            return "rejected"

    def suspend():
        barrier.wait(timeout=10)
        return store.suspend_member(
            _principal(tenant_id, "admin-1"),
            bearer_token="admin-1-token",
            target_subject="target-user", expected_version=1,
            correlation_id=uuid4(), now_ts=int(time.time()),
        )

    with ThreadPoolExecutor(max_workers=2) as executor:
        registered, version = list(executor.map(lambda fn: fn(), (register, suspend)))
    assert version == 2
    assert registered in (False, "rejected")

    digest = hashlib.sha256(token_id.encode("utf-8")).hexdigest()
    with psycopg.connect(lifecycle_database, autocommit=True) as connection:
        session_count = connection.execute(
            """SELECT count(*) FROM nexora_private.verified_token_sessions
               WHERE tenant_id=%s AND token_id_sha256=%s""",
            (tenant_id, digest),
        ).fetchone()[0]
        revoked_count = connection.execute(
            """SELECT count(*) FROM nexora_private.tenant_revoked_tokens
               WHERE tenant_id=%s AND token_id_sha256=%s""",
            (tenant_id, digest),
        ).fetchone()[0]
        assert (session_count, revoked_count) in ((0, 0), (1, 1))
        assert connection.execute(
            """SELECT status,version FROM nexora.tenant_memberships
               WHERE tenant_id=%s AND subject_id='target-user'""",
            (tenant_id,),
        ).fetchone() == ("suspended", 2)


def test_lifecycle_audit_is_append_only_and_runtime_cannot_read_private_tables(lifecycle_database):
    import psycopg

    tenant_id, key_id, signing_key = _seed(lifecycle_database)
    store = _store(lifecycle_database, key_id, signing_key)
    store.create_invitation(
        _principal(tenant_id, "admin-1"),
        bearer_token="admin-1-token",
        idempotency_key="admin1-invite-audit-0001",
        target_subject="new-user", role_code="viewer",
        expires_at=datetime.fromtimestamp(int(time.time()) + 600, tz=timezone.utc),
        reason_code="user_request", correlation_id=uuid4(), now_ts=int(time.time()),
    )
    with psycopg.connect(lifecycle_database, autocommit=True) as connection:
        privileges = connection.execute(
            """SELECT has_table_privilege('nexora_api_runtime',
                       'nexora_private.membership_invitations','SELECT'),
                      has_table_privilege('nexora_api_runtime',
                       'nexora_private.membership_invitations','INSERT'),
                      has_table_privilege('nexora_api_runtime',
                       'nexora_private.membership_lifecycle_audit','SELECT'),
                      has_table_privilege('nexora_api_runtime',
                       'nexora_private.tenant_role_policies','SELECT'),
                      has_table_privilege('nexora_api_runtime',
                       'nexora.tenant_memberships','INSERT'),
                      has_table_privilege('nexora_api_runtime',
                       'nexora.tenant_memberships','UPDATE'),
                      has_function_privilege('nexora_api_runtime',
                       'nexora_private.create_membership_invitation(text,text,text,text,text,timestamptz,text,uuid)','EXECUTE')"""
        ).fetchone()
        assert privileges == (False, False, False, False, False, False, True)
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            connection.execute(
                """UPDATE nexora_private.membership_lifecycle_audit
                   SET reason_code='tampered' WHERE tenant_id=%s""",
                (tenant_id,),
            )
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            connection.execute("TRUNCATE nexora_private.membership_lifecycle_audit")


def test_lifecycle_requires_recent_mfa_and_does_not_accept_forged_oidc_token(lifecycle_database):
    from nexora.security.identity import AuthenticationError

    tenant_id, key_id, signing_key = _seed(lifecycle_database)
    store = _store(lifecycle_database, key_id, signing_key)
    now = int(time.time())
    stale = _principal(tenant_id, "admin-1", now_ts=now, mfa_age=301)
    with pytest.raises(AuthenticationError):
        store.create_invitation(
            stale, bearer_token="admin-1-token", idempotency_key="admin1-invite-stale-0001",
            target_subject="new-user", role_code="viewer",
            expires_at=datetime.fromtimestamp(now + 600, tz=timezone.utc),
            reason_code="business_need", correlation_id=uuid4(), now_ts=now,
        )
    expired_principal = _principal(tenant_id, "admin-1", now_ts=now - 601)
    expired_principal = AuthenticatedPrincipal(
        subject=expired_principal.subject, tenant_id=expired_principal.tenant_id,
        roles=expired_principal.roles, scopes=expired_principal.scopes,
        authenticated_at=expired_principal.authenticated_at,
        session_expires_at=now - 1,
        mfa_authenticated_at=expired_principal.mfa_authenticated_at,
    )
    with pytest.raises(AuthenticationError):
        store.create_invitation(
            expired_principal, bearer_token="admin-1-token", idempotency_key="admin1-invite-expired-0001",
            target_subject="new-user", role_code="viewer",
            expires_at=datetime.fromtimestamp(now + 600, tz=timezone.utc),
            reason_code="business_need", correlation_id=uuid4(), now_ts=now,
        )

    with pytest.raises(AuthenticationError):
        store.accept_invitation(
            "attacker-controlled-token", tenant_id=str(tenant_id),
            invitation_token="x" * 43, now_ts=now,
        )


def test_offboarding_is_terminal_and_records_tenant_scoped_revocation(lifecycle_database):
    import psycopg

    tenant_id, key_id, signing_key = _seed(lifecycle_database)
    token_store = PostgresTokenRevocationStore(
        pool=_ConnectionProvider(lifecycle_database),
        tenant_context_signing_key=signing_key,
        tenant_context_key_id=key_id,
    )
    token_id = "offboard-session-" + uuid4().hex
    expires_at = int((datetime.now(timezone.utc) + timedelta(minutes=10)).timestamp())
    assert token_store.register_session_and_check(
        issuer="https://issuer.example", token_id=token_id,
        subject="target-user", tenant_id=str(tenant_id), expires_at=expires_at,
    ) is False

    store = _store(lifecycle_database, key_id, signing_key)
    new_version = store.offboard_member(
        _principal(tenant_id, "admin-1"),
        bearer_token="admin-1-token",
        target_subject="target-user", expected_version=1,
        correlation_id=uuid4(), now_ts=int(time.time()),
    )
    assert new_version == 2

    with psycopg.connect(lifecycle_database, autocommit=True) as connection:
        assert connection.execute(
            """SELECT status,version,disabled_at IS NOT NULL
               FROM nexora.tenant_memberships
               WHERE tenant_id=%s AND subject_id='target-user'""",
            (tenant_id,),
        ).fetchone() == ("disabled", 2, True)
        assert connection.execute(
            """SELECT reason_code FROM nexora_private.tenant_revoked_tokens
               WHERE tenant_id=%s AND target_subject='target-user'""",
            (tenant_id,),
        ).fetchone() == ("offboarding",)
        connection.execute("SET ROLE nexora_api_runtime")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            connection.execute(
                """UPDATE nexora.tenant_memberships SET role_code='tenant_admin'
                   WHERE tenant_id=%s AND subject_id='target-user'""",
                (tenant_id,),
            )



def test_revoked_admin_session_cannot_commit_membership_changes(lifecycle_database):
    import psycopg
    from nexora.security.identity import AuthenticationError

    tenant_id, key_id, signing_key = _seed(lifecycle_database)
    store = _store(lifecycle_database, key_id, signing_key)
    claims = store._verifier.claims_by_token["admin-1-token"]
    token_digest = hashlib.sha256(claims.token_id.encode("utf-8")).hexdigest()
    with psycopg.connect(lifecycle_database, autocommit=True) as connection:
        connection.execute(
            """INSERT INTO nexora_private.revoked_tokens
               (issuer,token_id_sha256,expires_at,revoked_by,reason)
               VALUES (%s,%s,%s,'security-test','compromised administrative session')""",
            (
                claims.issuer, token_digest,
                datetime.fromtimestamp(claims.expires_at, tz=timezone.utc),
            ),
        )

    now = int(time.time())
    with pytest.raises(AuthenticationError):
        store.create_invitation(
            _principal(tenant_id, "admin-1", now_ts=now),
            bearer_token="admin-1-token",
            idempotency_key="admin1-invite-revoked-0001",
            target_subject="new-user", role_code="viewer",
            expires_at=datetime.fromtimestamp(now + 600, tz=timezone.utc),
            reason_code="business_need", correlation_id=uuid4(), now_ts=now,
        )
    with psycopg.connect(lifecycle_database, autocommit=True) as connection:
        assert connection.execute(
            """SELECT count(*) FROM nexora_private.membership_invitations
               WHERE tenant_id=%s AND target_subject='new-user'""",
            (tenant_id,),
        ).fetchone() == (0,)


def test_write_capable_roles_require_independent_approval_and_policy_guard(lifecycle_database):
    import psycopg

    tenant_id, key_id, signing_key = _seed(lifecycle_database)
    store = _store(lifecycle_database, key_id, signing_key)
    now = int(time.time())
    invitation = store.create_invitation(
        _principal(tenant_id, "admin-1", now_ts=now),
        bearer_token="admin-1-token",
        idempotency_key="admin1-portfolio-manager-0001",
        target_subject="portfolio-user", role_code="portfolio_manager",
        expires_at=datetime.fromtimestamp(now + 600, tz=timezone.utc),
        reason_code="business_need", correlation_id=uuid4(), now_ts=now,
    )
    with psycopg.connect(lifecycle_database, autocommit=True) as connection:
        assert connection.execute(
            "SELECT approval_required FROM nexora_private.membership_invitations WHERE invitation_id=%s",
            (invitation.invitation_id,),
        ).fetchone() == (True,)
        policies = dict(connection.execute(
            """SELECT role_code,privileged FROM nexora_private.tenant_role_policies
               WHERE role_code IN ('portfolio_manager','risk_officer','tenant_admin')
                 AND active"""
        ).fetchall())
        assert policies == {
            "portfolio_manager": True, "risk_officer": True, "tenant_admin": True,
        }
        with pytest.raises(psycopg.errors.CheckViolation):
            connection.execute(
                """INSERT INTO nexora_private.tenant_role_policies
                   (role_code,policy_version,scopes,privileged,active)
                   VALUES ('portfolio_manager',99,
                           ARRAY['portfolio:write','paper:submit'],false,false)"""
            )


def test_expired_invitation_transition_is_audited_before_reinvitation(lifecycle_database):
    import psycopg

    tenant_id, key_id, signing_key = _seed(lifecycle_database)
    store = _store(lifecycle_database, key_id, signing_key)
    now = int(time.time())
    first = store.create_invitation(
        _principal(tenant_id, "admin-1", now_ts=now),
        bearer_token="admin-1-token",
        idempotency_key="admin1-expiring-invitation-0001",
        target_subject="reinvite-user", role_code="viewer",
        expires_at=datetime.fromtimestamp(now + 600, tz=timezone.utc),
        reason_code="business_need", correlation_id=uuid4(), now_ts=now,
    )
    with psycopg.connect(lifecycle_database, autocommit=True) as connection:
        connection.execute(
            """UPDATE nexora_private.membership_invitations
               SET created_at=clock_timestamp()-interval '10 minutes',
                   expires_at=clock_timestamp()-interval '1 second'
               WHERE invitation_id=%s""",
            (first.invitation_id,),
        )
    second = store.create_invitation(
        _principal(tenant_id, "admin-1", now_ts=now),
        bearer_token="admin-1-token",
        idempotency_key="admin1-reinvite-after-expiry-0001",
        target_subject="reinvite-user", role_code="viewer",
        expires_at=datetime.fromtimestamp(now + 600, tz=timezone.utc),
        reason_code="business_need", correlation_id=uuid4(), now_ts=now,
    )
    assert second.invitation_id != first.invitation_id
    with psycopg.connect(lifecycle_database, autocommit=True) as connection:
        assert connection.execute(
            "SELECT status FROM nexora_private.membership_invitations WHERE invitation_id=%s",
            (first.invitation_id,),
        ).fetchone() == ("expired",)
        event = connection.execute(
            """SELECT event_type,evidence->>'invitation_id'
               FROM nexora_private.membership_lifecycle_audit
               WHERE tenant_id=%s AND event_type='invitation_expired'
                 AND evidence->>'invitation_id'=%s""",
            (tenant_id, str(first.invitation_id)),
        ).fetchone()
        assert event == ("invitation_expired", str(first.invitation_id))


def test_concurrent_invitation_idempotency_creates_one_audited_invitation(lifecycle_database):
    import psycopg

    tenant_id, key_id, signing_key = _seed(lifecycle_database)
    store = _store(lifecycle_database, key_id, signing_key)
    now = int(time.time())
    expiry = datetime.fromtimestamp(now + 600, tz=timezone.utc)
    barrier = Barrier(2)

    def create():
        barrier.wait(timeout=10)
        return store.create_invitation(
            _principal(tenant_id, "admin-1", now_ts=now),
            bearer_token="admin-1-token",
            idempotency_key="admin1-concurrent-idempotency-0001",
            target_subject="concurrent-user", role_code="analyst",
            expires_at=expiry, reason_code="business_need",
            correlation_id=uuid4(), now_ts=now,
        )

    with ThreadPoolExecutor(max_workers=2) as executor:
        first, second = list(executor.map(lambda _: create(), range(2)))
    assert first.invitation_id == second.invitation_id
    assert sum(result.invitation_token is not None for result in (first, second)) == 1
    assert sum(result.replayed for result in (first, second)) == 1
    with psycopg.connect(lifecycle_database, autocommit=True) as connection:
        assert connection.execute(
            """SELECT count(*) FROM nexora_private.membership_invitations
               WHERE tenant_id=%s AND target_subject='concurrent-user'""",
            (tenant_id,),
        ).fetchone() == (1,)
        assert connection.execute(
            """SELECT count(*) FROM nexora_private.membership_lifecycle_audit
               WHERE tenant_id=%s AND target_subject='concurrent-user'
                 AND event_type='invitation_created'""",
            (tenant_id,),
        ).fetchone() == (1,)


def test_invitation_cancellation_is_tenant_bound_audited_and_blocks_token_acceptance(lifecycle_database):
    import psycopg

    tenant_id, key_id, signing_key = _seed(lifecycle_database)
    store = _store(lifecycle_database, key_id, signing_key)
    now = int(time.time())
    invitation = store.create_invitation(
        _principal(tenant_id, "admin-1"), bearer_token="admin-1-token",
        idempotency_key="admin1-cancel-invitation-0001",
        target_subject="new-user", role_code="viewer",
        expires_at=datetime.fromtimestamp(now + 600, tz=timezone.utc),
        reason_code="user_request", correlation_id=uuid4(), now_ts=now,
    )
    assert store.cancel_invitation(
        _principal(tenant_id, "admin-1"), bearer_token="admin-1-token",
        invitation_id=invitation.invitation_id, reason_code="user_request",
        correlation_id=uuid4(), now_ts=int(time.time()),
    ) is True
    with psycopg.connect(lifecycle_database, autocommit=True) as connection:
        assert connection.execute(
            "SELECT status FROM nexora_private.membership_invitations WHERE invitation_id=%s",
            (invitation.invitation_id,),
        ).fetchone() == ("revoked",)
        assert connection.execute(
            """SELECT count(*) FROM nexora_private.membership_lifecycle_audit
               WHERE tenant_id=%s AND event_type='invitation_cancelled'
                 AND evidence->>'invitation_id'=%s""",
            (tenant_id, str(invitation.invitation_id)),
        ).fetchone() == (1,)
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        store.accept_invitation(
            "verified-oidc-token", tenant_id=str(tenant_id),
            invitation_token=invitation.invitation_token, now_ts=int(time.time()),
        )


def test_role_change_requires_two_distinct_admins_and_consumes_approval_once(lifecycle_database):
    import psycopg

    tenant_id, key_id, signing_key = _seed(lifecycle_database)
    store = _store(lifecycle_database, key_id, signing_key)
    now = int(time.time())
    decision = hashlib.sha256(b"role-change-decision").hexdigest()
    request_id = store.request_role_change(
        _principal(tenant_id, "admin-1", now_ts=now),
        bearer_token="admin-1-token", target_subject="target-user",
        expected_version=1, role_code="portfolio_manager",
        reason_code="business_need", correlation_id=uuid4(),
        decision_sha256=decision, now_ts=now,
    )
    with psycopg.connect(lifecycle_database, autocommit=True) as connection:
        stored_digest = connection.execute(
            """SELECT decision_sha256 FROM nexora_private.membership_governance_requests
               WHERE tenant_id=%s AND request_id=%s""",
            (tenant_id, request_id),
        ).fetchone()[0]
        assert stored_digest != decision
        assert len(stored_digest) == 64
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        store.approve_governance_request(
            _principal(tenant_id, "admin-1", now_ts=now),
            bearer_token="admin-1-token", request_id=request_id,
            decision_sha256=decision, now_ts=now,
        )
    assert store.approve_governance_request(
        _principal(tenant_id, "admin-2", now_ts=now),
        bearer_token="admin-2-token", request_id=request_id,
        decision_sha256=decision, now_ts=now,
    ) == 2
    with psycopg.connect(lifecycle_database, autocommit=True) as connection:
        assert connection.execute(
            """SELECT role_code,scopes,version FROM nexora.tenant_memberships
               WHERE tenant_id=%s AND subject_id='target-user'""",
            (tenant_id,),
        ).fetchone() == (
            "portfolio_manager",
            ["market:read","portfolio:read","portfolio:write","research:read","risk:read","paper:submit"],
            2,
        )
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        store.approve_governance_request(
            _principal(tenant_id, "admin-2", now_ts=now),
            bearer_token="admin-2-token", request_id=request_id,
            decision_sha256=decision, now_ts=now,
        )



def test_governance_approval_rejects_initiator_after_admin_privilege_is_revoked(lifecycle_database):
    import psycopg

    tenant_id, key_id, signing_key = _seed(lifecycle_database)
    store = _store(lifecycle_database, key_id, signing_key)
    now = int(time.time())
    request_id = store.request_role_change(
        _principal(tenant_id, "admin-1", now_ts=now),
        bearer_token="admin-1-token", target_subject="target-user",
        expected_version=1, role_code="portfolio_manager",
        reason_code="business_need", correlation_id=uuid4(),
        decision_sha256=hashlib.sha256(b"untrusted-client-input").hexdigest(),
        now_ts=now,
    )
    with psycopg.connect(lifecycle_database, autocommit=True) as connection:
        connection.execute(
            """UPDATE nexora.tenant_memberships
               SET status='suspended',version=version+1
               WHERE tenant_id=%s AND subject_id='admin-1'""",
            (tenant_id,),
        )
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        store.approve_governance_request(
            _principal(tenant_id, "admin-2", now_ts=now),
            bearer_token="admin-2-token", request_id=request_id,
            decision_sha256=hashlib.sha256(b"arbitrary-approval-input").hexdigest(),
            now_ts=now,
        )


def test_recovery_case_requires_independent_human_review_and_is_single_decision(lifecycle_database):
    import psycopg

    tenant_id, key_id, signing_key = _seed(lifecycle_database)
    store = _store(lifecycle_database, key_id, signing_key)
    now = int(time.time())
    store.suspend_member(
        _principal(tenant_id, "admin-1", now_ts=now),
        bearer_token="admin-1-token", target_subject="target-user",
        expected_version=1, correlation_id=uuid4(), now_ts=now,
    )
    case_id = store.submit_recovery_case(
        "target-user-token", tenant_id=str(tenant_id), case_type="appeal",
        reason_code="user_request", evidence_sha256=hashlib.sha256(b"evidence").hexdigest(),
        correlation_id=uuid4(),
        expires_at=datetime.fromtimestamp(now + 600, tz=timezone.utc), now_ts=now,
    )
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        store.review_recovery_case(
             _principal(tenant_id, "target-user", now_ts=now),
            bearer_token="target-user-token", case_id=case_id,
            approve=True, review_reason="self review", now_ts=now,
        )
    assert store.review_recovery_case(
        _principal(tenant_id, "admin-2", now_ts=now),
        bearer_token="admin-2-token", case_id=case_id,
        approve=True, review_reason="independent evidence review", now_ts=now,
    ) is True
    with psycopg.connect(lifecycle_database, autocommit=True) as connection:
        assert connection.execute(
            """SELECT status,reviewer_subject FROM nexora_private.membership_recovery_cases
               WHERE tenant_id=%s AND case_id=%s""",
            (tenant_id, case_id),
        ).fetchone() == ("approved", "admin-2")
        assert connection.execute(
            """SELECT count(*) FROM nexora_private.membership_lifecycle_audit
               WHERE tenant_id=%s AND target_subject='target-user'
                 AND event_type='membership_appeal_decided'
                 AND evidence->>'case_id'=%s""",
            (tenant_id, str(case_id)),
        ).fetchone() == (1,)
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        store.review_recovery_case(
            _principal(tenant_id, "admin-2", now_ts=now),
            bearer_token="admin-2-token", case_id=case_id,
            approve=True, review_reason="replay", now_ts=now,
        )
    decision = hashlib.sha256(b"suspended-member-recovery").hexdigest()
    request_id = store.request_role_change(
        _principal(tenant_id, "admin-1", now_ts=now),
        bearer_token="admin-1-token", target_subject="target-user",
        expected_version=2, role_code="analyst", reason_code="user_request",
        correlation_id=uuid4(), decision_sha256=decision, now_ts=now,
    )
    assert store.approve_governance_request(
        _principal(tenant_id, "admin-2", now_ts=now),
        bearer_token="admin-2-token", request_id=request_id,
        decision_sha256=decision, now_ts=now,
    ) == 3
    with psycopg.connect(lifecycle_database, autocommit=True) as connection:
        assert connection.execute(
            """SELECT status,role_code,version FROM nexora.tenant_memberships
               WHERE tenant_id=%s AND subject_id='target-user'""",
            (tenant_id,),
        ).fetchone() == ("active", "analyst", 3)


def test_suspended_tenant_admin_reinstatement_requires_two_other_independent_admin_actions(lifecycle_database):
    import psycopg

    tenant_id, key_id, signing_key = _seed(lifecycle_database, target_subject="admin-3")
    with psycopg.connect(lifecycle_database, autocommit=True) as connection:
        connection.execute(
            """UPDATE nexora.tenant_memberships
               SET role_code='tenant_admin',scopes=%s
               WHERE tenant_id=%s AND subject_id='admin-3'""",
            (list(ADMIN_SCOPES), tenant_id),
        )
    store = _store(lifecycle_database, key_id, signing_key)
    now = int(time.time())
    store.suspend_member(
        _principal(tenant_id, "admin-1", now_ts=now),
        bearer_token="admin-1-token", target_subject="admin-3",
        expected_version=1, correlation_id=uuid4(), now_ts=now,
    )
    decision = hashlib.sha256(b"admin-reconstitution-decision").hexdigest()
    request_id = store.request_role_change(
        _principal(tenant_id, "admin-1", now_ts=now),
        bearer_token="admin-1-token", target_subject="admin-3",
        expected_version=2, role_code="tenant_admin",
        reason_code="compliance", correlation_id=uuid4(),
        decision_sha256=decision, now_ts=now,
    )
    assert store.approve_governance_request(
        _principal(tenant_id, "admin-2", now_ts=now),
        bearer_token="admin-2-token", request_id=request_id,
        decision_sha256=decision, now_ts=now,
    ) == 3
    with psycopg.connect(lifecycle_database, autocommit=True) as connection:
        assert connection.execute(
            """SELECT status,role_code,version FROM nexora.tenant_memberships
               WHERE tenant_id=%s AND subject_id='admin-3'""",
            (tenant_id,),
        ).fetchone() == ("active", "tenant_admin", 3)
        assert connection.execute(
            """SELECT count(*) FROM nexora_private.membership_lifecycle_audit
               WHERE tenant_id=%s AND target_subject='admin-3'
                 AND event_type='membership_reinstated'""",
            (tenant_id,),
        ).fetchone() == (1,)
