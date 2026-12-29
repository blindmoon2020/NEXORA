"""Real PostgreSQL 16 identity membership and token-revocation integration tests.

A uniquely named disposable database is created for this module. The tests exercise
PostgresTenantMembershipStore and PostgresTokenRevocationStore using the actual
nexora_api_runtime role, signed tenant context, RLS and database constraints.
"""
from __future__ import annotations

from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
from threading import Barrier
from uuid import uuid4

from nexora.security.postgres_identity import PostgresTokenRevocationStore

import pytest


KEY_ID_PREFIX = "p2-identity-test"


@pytest.fixture(scope="module")
def identity_database():
    dsn = os.getenv("NEXORA_TEST_POSTGRES_DSN")
    if not dsn:
        pytest.skip("NEXORA_TEST_POSTGRES_DSN is not configured")
    psycopg = pytest.importorskip("psycopg")
    from psycopg import sql
    from psycopg.conninfo import make_conninfo
    from nexora.storage.migrations import apply_migrations

    database_name = f"nexora_identity_{uuid4().hex[:16]}"
    admin = psycopg.connect(dsn, autocommit=True)
    target = None
    try:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database_name)))
        isolated_dsn = make_conninfo(dsn, dbname=database_name)
        target = psycopg.connect(isolated_dsn, autocommit=True)
        result = apply_migrations(target, Path("db/postgresql"))
        assert result.applied_versions == tuple(f"{number:04d}" for number in range(1, 39))
        yield isolated_dsn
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



def _operations_provider(dsn: str):
    """Create a unique non-superuser login that may SET ROLE to operations runtime."""
    import psycopg
    from psycopg import sql
    from psycopg.conninfo import make_conninfo

    login = "nexora_ops_" + uuid4().hex[:16]
    password = "ops-test-" + uuid4().hex
    with psycopg.connect(dsn, autocommit=True) as admin:
        admin.execute(
            sql.SQL(
                "CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOBYPASSRLS "
                "NOINHERIT NOCREATEDB NOCREATEROLE NOREPLICATION"
            ).format(sql.Identifier(login), sql.Literal(password))
        )
        admin.execute(
            sql.SQL("GRANT nexora_operations_runtime TO {}").format(sql.Identifier(login))
        )
    provider = _ConnectionProvider(make_conninfo(dsn, user=login, password=password))

    def cleanup():
        with psycopg.connect(dsn, autocommit=True) as admin:
            admin.execute(
                sql.SQL("REVOKE nexora_operations_runtime FROM {}").format(sql.Identifier(login))
            )
            admin.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(login)))

    return provider, cleanup


def _seed_tenant(dsn: str, *, subject: str = "identity-user", role: str = "analyst",
                 scopes: tuple[str, ...] = ("portfolio:read",), status: str = "active"):
    import psycopg

    tenant_id = uuid4()
    key_id = f"{KEY_ID_PREFIX}-{tenant_id.hex[:12]}"
    signing_key = hashlib.sha256(b"NEXORA P2 integration test key:" + tenant_id.bytes).digest()
    with psycopg.connect(dsn, autocommit=True) as connection:
        connection.execute(
            """INSERT INTO nexora.tenants
               (tenant_id,tenant_key,display_name,territory_code)
               VALUES (%s,%s,'P2 identity integration tenant','DE')""",
            (tenant_id, f"p2-{tenant_id}",),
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
               VALUES (%s,%s,%s,%s,%s)""",
            (tenant_id, subject, role, status, list(scopes)),
        )
        connection.execute(
            """INSERT INTO nexora.tenant_memberships
               (tenant_id,subject_id,role_code,status,scopes)
               VALUES (%s,'security-admin','tenant_admin','active',%s)""",
            (tenant_id, ["identity:session:revoke"]),
        )
    return tenant_id, key_id, signing_key


def _revoke(
    dsn: str, *, tenant_id, key_id: str, signing_key: bytes,
    issuer: str, token_id: str, expires_at: datetime,
    subject: str = "security-admin", mfa_step_up: bool = True,
    correlation_id=None,
):
    import psycopg
    from nexora.security.postgres_identity import (
        PostgresTokenRevocationStore,
        TokenRevocationReason,
    )
    from nexora.security.tenant_context import establish_tenant_context

    if correlation_id is None:
        correlation_id = uuid4()
    scopes = ("identity:session:revoke",)
    if mfa_step_up:
        scopes += ("identity:session:revoke:mfa",)
    with psycopg.connect(dsn) as connection:
        with connection.transaction():
            connection.execute("SET LOCAL ROLE nexora_api_runtime")
            establish_tenant_context(
                connection,
                tenant_id=str(tenant_id),
                subject_id=subject,
                scopes=scopes,
                signing_key=signing_key,
                key_id=key_id,
            )
            return PostgresTokenRevocationStore.revoke_in_transaction(
                connection,
                issuer=issuer,
                token_id=token_id,
                expires_at=expires_at,
                reason=TokenRevocationReason.USER_REQUEST,
                correlation_id=correlation_id,
            )


def test_postgres_membership_store_resolves_active_disabled_and_cross_tenant_membership(identity_database):
    from nexora.security.postgres_identity import PostgresTenantMembershipStore

    tenant_a, key_a, signing_a = _seed_tenant(
        identity_database, subject="same-subject", scopes=("portfolio:read", "risk:read")
    )
    tenant_b, key_b, signing_b = _seed_tenant(
        identity_database, subject="same-subject", scopes=("portfolio:read",), status="disabled"
    )
    provider_a = _ConnectionProvider(identity_database)
    store_a = PostgresTenantMembershipStore(
        pool=provider_a, tenant_context_signing_key=signing_a, tenant_context_key_id=key_a
    )
    active = store_a.get_membership(subject="same-subject", tenant_id=str(tenant_a))
    assert active is not None
    assert active.active is True
    assert active.tenant_id == str(tenant_a)
    assert active.roles == frozenset({"analyst"})
    assert active.scopes == frozenset({"portfolio:read", "risk:read"})

    # A tenant-A signing key cannot establish a context for tenant B.
    import psycopg
    with pytest.raises(psycopg.errors.InvalidAuthorizationSpecification):
        store_a.get_membership(subject="same-subject", tenant_id=str(tenant_b))

    store_b = PostgresTenantMembershipStore(
        pool=_ConnectionProvider(identity_database),
        tenant_context_signing_key=signing_b,
        tenant_context_key_id=key_b,
    )
    disabled = store_b.get_membership(subject="same-subject", tenant_id=str(tenant_b))
    assert disabled is not None
    assert disabled.active is False


def test_postgres_revocation_is_digest_only_idempotent_and_runtime_role_is_least_privilege(identity_database):
    import psycopg
    from nexora.security.postgres_identity import PostgresTokenRevocationStore, TokenRevocationReason

    tenant_id, key_id, signing_key = _seed_tenant(identity_database)
    provider = _ConnectionProvider(identity_database)
    store = PostgresTokenRevocationStore(
        pool=provider, tenant_context_signing_key=signing_key,
        tenant_context_key_id=key_id,
    )
    from nexora.security.postgres_identity import PostgresTenantMembershipStore
    admin_membership = PostgresTenantMembershipStore(
        pool=provider, tenant_context_signing_key=signing_key, tenant_context_key_id=key_id
    ).get_membership(subject="security-admin", tenant_id=str(tenant_id))
    assert admin_membership is not None and admin_membership.active is True
    assert admin_membership.roles == frozenset({"tenant_admin"})
    assert "identity:session:revoke" in admin_membership.scopes
    issuer = "https://issuer.example"
    token_id = "private-jwt-id-" + uuid4().hex
    expires_at = datetime.fromtimestamp(
        int((datetime.now(timezone.utc) + timedelta(minutes=10)).timestamp()),
        tz=timezone.utc,
    )

    assert store.register_session_and_check(
        issuer=issuer, token_id=token_id, subject="identity-user",
        tenant_id=str(tenant_id), expires_at=int(expires_at.timestamp()),
    ) is False
    assert store.register_session_and_check(
        issuer=issuer, token_id=token_id, subject="identity-user",
        tenant_id=str(tenant_id), expires_at=int(expires_at.timestamp()),
    ) is False
    correlation_id = uuid4()
    assert _revoke(
        identity_database, tenant_id=tenant_id, key_id=key_id, signing_key=signing_key,
        issuer=issuer, token_id=token_id, expires_at=expires_at,
        correlation_id=correlation_id,
    ) is True
    assert _revoke(
        identity_database, tenant_id=tenant_id, key_id=key_id, signing_key=signing_key,
        issuer=issuer, token_id=token_id, expires_at=expires_at,
        correlation_id=correlation_id,
    ) is False
    assert store.register_session_and_check(
        issuer=issuer, token_id=token_id, subject="identity-user",
        tenant_id=str(tenant_id), expires_at=int(expires_at.timestamp()),
    ) is True

    digest = hashlib.sha256(token_id.encode("utf-8")).hexdigest()
    with psycopg.connect(identity_database, autocommit=True) as connection:
        row = connection.execute(
            """SELECT token_id_sha256,target_subject,revoked_by,reason_code,
                      correlation_id,context_nonce,context_key_id
               FROM nexora_private.tenant_revoked_tokens
               WHERE issuer=%s AND token_id_sha256=%s AND tenant_id=%s""",
            (issuer, digest, tenant_id),
        ).fetchone()
        assert row is not None
        assert row[0] == digest
        assert row[1] == "identity-user"
        assert row[3] == "user_request"
        assert row[4] == correlation_id
        assert row[5] is not None
        assert row[6] == key_id
        assert token_id not in repr(row)
        assert connection.execute(
            """SELECT has_table_privilege('nexora_api_runtime',
                       'nexora_private.tenant_revoked_tokens','SELECT'),
                      has_table_privilege('nexora_api_runtime',
                       'nexora_private.tenant_revoked_tokens','INSERT'),
                      has_table_privilege('nexora_api_runtime',
                       'nexora_private.verified_token_sessions','SELECT'),
                      has_schema_privilege('nexora_security_owner','nexora','USAGE'),
                      has_table_privilege('nexora_security_owner',
                       'nexora.tenant_memberships','SELECT'),
                      has_function_privilege('nexora_api_runtime',
                       'nexora_private.register_verified_token_session(text,text,text,timestamptz)','EXECUTE'),
                      has_function_privilege('nexora_api_runtime',
                       'nexora_private.is_token_revoked(text,text)','EXECUTE'),
                      has_function_privilege('nexora_api_runtime',
                       'nexora_private.revoke_token(text,text,timestamptz,text,uuid)','EXECUTE'),
                      to_regprocedure('nexora_private.revoke_token(text,text,timestamptz,text)') IS NULL"""
        ).fetchone() == (False, False, False, True, True, True, False, True, True)

        # Tenant-scoped revocation evidence is immutable.
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            connection.execute(
                """UPDATE nexora_private.tenant_revoked_tokens SET reason_code='tampered'
                   WHERE issuer=%s AND token_id_sha256=%s AND tenant_id=%s""",
                (issuer, digest, tenant_id),
            )
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            connection.execute(
                """DELETE FROM nexora_private.tenant_revoked_tokens
                   WHERE issuer=%s AND token_id_sha256=%s AND tenant_id=%s""",
                (issuer, digest, tenant_id),
            )
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            connection.execute("TRUNCATE nexora_private.tenant_revoked_tokens")


def test_non_admin_with_misassigned_revoke_scope_cannot_revoke(identity_database):
    import psycopg
    tenant_id, key_id, signing_key = _seed_tenant(
        identity_database, scopes=("identity:session:revoke",)
    )
    expires_at = datetime.fromtimestamp(
        int((datetime.now(timezone.utc) + timedelta(minutes=5)).timestamp()),
        tz=timezone.utc,
    )
    token_id = "non-admin-" + uuid4().hex
    store = PostgresTokenRevocationStore(
        pool=_ConnectionProvider(identity_database),
        tenant_context_signing_key=signing_key,
        tenant_context_key_id=key_id,
    )
    assert store.register_session_and_check(
        issuer="https://issuer.example", token_id=token_id,
        subject="identity-user", tenant_id=str(tenant_id),
        expires_at=int(expires_at.timestamp()),
    ) is False
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        _revoke(
            identity_database, tenant_id=tenant_id, key_id=key_id,
            signing_key=signing_key, issuer="https://issuer.example",
            token_id=token_id, expires_at=expires_at, subject="identity-user",
        )


def test_session_registration_rejects_nonmember_and_expired_tokens(identity_database):
    import psycopg
    tenant_id, key_id, signing_key = _seed_tenant(identity_database)
    store = PostgresTokenRevocationStore(
        pool=_ConnectionProvider(identity_database),
        tenant_context_signing_key=signing_key,
        tenant_context_key_id=key_id,
    )
    future = int((datetime.now(timezone.utc) + timedelta(minutes=5)).timestamp())
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        store.register_session_and_check(
            issuer="https://issuer.example", token_id="not-member-" + uuid4().hex,
            subject="not-a-tenant-member", tenant_id=str(tenant_id), expires_at=future,
        )
    with pytest.raises(psycopg.errors.InvalidParameterValue):
        store.register_session_and_check(
            issuer="https://issuer.example", token_id="expired-" + uuid4().hex,
            subject="identity-user", tenant_id=str(tenant_id),
            expires_at=int((datetime.now(timezone.utc) - timedelta(minutes=1)).timestamp()),
        )


def test_tenant_admin_cannot_revoke_a_session_registered_in_another_tenant(identity_database):
    import psycopg
    tenant_a, key_a, signing_a = _seed_tenant(identity_database)
    tenant_b, key_b, signing_b = _seed_tenant(identity_database)
    issuer = "https://issuer.example"
    token_id = "cross-tenant-" + uuid4().hex
    expires_at = datetime.fromtimestamp(
        int((datetime.now(timezone.utc) + timedelta(minutes=10)).timestamp()),
        tz=timezone.utc,
    )
    store_b = PostgresTokenRevocationStore(
        pool=_ConnectionProvider(identity_database),
        tenant_context_signing_key=signing_b,
        tenant_context_key_id=key_b,
    )
    assert store_b.register_session_and_check(
        issuer=issuer, token_id=token_id, subject="identity-user",
        tenant_id=str(tenant_b), expires_at=int(expires_at.timestamp()),
    ) is False

    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        _revoke(
            identity_database, tenant_id=tenant_a, key_id=key_a,
            signing_key=signing_a, issuer=issuer, token_id=token_id,
            expires_at=expires_at,
        )

    # The denied tenant-A attempt must not invalidate the tenant-B session.
    assert store_b.register_session_and_check(
        issuer=issuer, token_id=token_id, subject="identity-user",
        tenant_id=str(tenant_b), expires_at=int(expires_at.timestamp()),
    ) is False


def test_postgres_revocation_requires_recent_mfa_step_up(identity_database):
    import psycopg
    tenant_id, key_id, signing_key = _seed_tenant(identity_database)
    issuer = "https://issuer.example"
    token_id = "mfa-step-up-" + uuid4().hex
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=10)
    store = PostgresTokenRevocationStore(
        pool=_ConnectionProvider(identity_database),
        tenant_context_signing_key=signing_key,
        tenant_context_key_id=key_id,
    )
    assert store.register_session_and_check(
        issuer=issuer, token_id=token_id, subject="identity-user",
        tenant_id=str(tenant_id), expires_at=int(expires_at.timestamp()),
    ) is False
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        _revoke(
            identity_database, tenant_id=tenant_id, key_id=key_id,
            signing_key=signing_key, issuer=issuer, token_id=token_id,
            expires_at=expires_at, mfa_step_up=False,
        )
    assert _revoke(
        identity_database, tenant_id=tenant_id, key_id=key_id,
        signing_key=signing_key, issuer=issuer, token_id=token_id,
        expires_at=expires_at, mfa_step_up=True,
    ) is True


def test_same_token_can_be_revoked_in_one_tenant_without_affecting_another(identity_database):
    tenant_a, key_a, signing_a = _seed_tenant(identity_database, subject="same-subject")
    tenant_b, key_b, signing_b = _seed_tenant(identity_database, subject="same-subject")
    issuer = "https://issuer.example"
    token_id = "same-token-multi-tenant-" + uuid4().hex
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=10)
    store_a = PostgresTokenRevocationStore(
        pool=_ConnectionProvider(identity_database),
        tenant_context_signing_key=signing_a,
        tenant_context_key_id=key_a,
    )
    store_b = PostgresTokenRevocationStore(
        pool=_ConnectionProvider(identity_database),
        tenant_context_signing_key=signing_b,
        tenant_context_key_id=key_b,
    )
    assert store_a.register_session_and_check(
        issuer=issuer, token_id=token_id, subject="same-subject",
        tenant_id=str(tenant_a), expires_at=int(expires_at.timestamp()),
    ) is False
    assert store_b.register_session_and_check(
        issuer=issuer, token_id=token_id, subject="same-subject",
        tenant_id=str(tenant_b), expires_at=int(expires_at.timestamp()),
    ) is False
    correlation_id = uuid4()
    assert _revoke(
        identity_database, tenant_id=tenant_a, key_id=key_a, signing_key=signing_a,
        issuer=issuer, token_id=token_id, expires_at=expires_at,
        correlation_id=correlation_id,
    ) is True
    assert store_a.register_session_and_check(
        issuer=issuer, token_id=token_id, subject="same-subject",
        tenant_id=str(tenant_a), expires_at=int(expires_at.timestamp()),
    ) is True
    assert store_b.register_session_and_check(
        issuer=issuer, token_id=token_id, subject="same-subject",
        tenant_id=str(tenant_b), expires_at=int(expires_at.timestamp()),
    ) is False


def test_postgres_revocation_requires_signed_tenant_scope(identity_database):
    import psycopg
    from nexora.security.postgres_identity import TokenRevocationReason
    from nexora.security.tenant_context import establish_tenant_context

    tenant_id, key_id, signing_key = _seed_tenant(identity_database)
    issuer = "https://issuer.example"
    token_id = "unauthorized-" + uuid4().hex
    with psycopg.connect(identity_database) as connection:
        with connection.transaction():
            connection.execute("SET LOCAL ROLE nexora_api_runtime")
            establish_tenant_context(
                connection, tenant_id=str(tenant_id), subject_id="identity-user",
                scopes=("portfolio:read",), signing_key=signing_key, key_id=key_id,
            )
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                from nexora.security.postgres_identity import PostgresTokenRevocationStore
                PostgresTokenRevocationStore.revoke_in_transaction(
                    connection, issuer=issuer, token_id=token_id,
                    expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
                    reason=TokenRevocationReason.USER_REQUEST, correlation_id=uuid4(),
                )


def test_concurrent_postgres_revocation_has_one_winner(identity_database):
    tenant_id, key_id, signing_key = _seed_tenant(identity_database)
    issuer = "https://issuer.example"
    token_id = "concurrent-" + uuid4().hex
    expires_at = datetime.fromtimestamp(
        int((datetime.now(timezone.utc) + timedelta(minutes=10)).timestamp()),
        tz=timezone.utc,
    )
    store = PostgresTokenRevocationStore(
        pool=_ConnectionProvider(identity_database),
        tenant_context_signing_key=signing_key,
        tenant_context_key_id=key_id,
    )
    assert store.register_session_and_check(
        issuer=issuer, token_id=token_id, subject="identity-user",
        tenant_id=str(tenant_id), expires_at=int(expires_at.timestamp()),
    ) is False
    barrier = Barrier(2)

    def revoke_once():
        barrier.wait(timeout=5)
        return _revoke(
            identity_database, tenant_id=tenant_id, key_id=key_id, signing_key=signing_key,
            issuer=issuer, token_id=token_id, expires_at=expires_at,
        )

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = sorted(executor.map(lambda _: revoke_once(), range(2)))
    assert results == [False, True]


def test_session_cleanup_fails_closed_without_approved_retention_policy(identity_database):
    import psycopg
    from nexora.security.postgres_identity import PostgresSessionRegistryMaintenanceStore

    tenant_id, key_id, signing_key = _seed_tenant(identity_database)
    issuer = "https://issuer.example"
    token_id = "retention-no-policy-" + uuid4().hex
    expired_at = datetime.now(timezone.utc) - timedelta(minutes=5)
    digest = hashlib.sha256(token_id.encode("utf-8")).hexdigest()
    with psycopg.connect(identity_database, autocommit=True) as connection:
        connection.execute(
            """INSERT INTO nexora_private.verified_token_sessions
               (issuer,token_id_sha256,tenant_id,subject_id,expires_at)
               VALUES (%s,%s,%s,'identity-user',%s)""",
            (issuer, digest, tenant_id, expired_at),
        )

    provider, cleanup = _operations_provider(identity_database)
    try:
        store = PostgresSessionRegistryMaintenanceStore(
            pool=provider,
            tenant_context_signing_key=signing_key,
            tenant_context_key_id=key_id,
        )
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            store.purge_expired_sessions(
                tenant_id=str(tenant_id), actor_subject="session-retention-worker",
                batch_size=10,
            )
    finally:
        cleanup()

    with psycopg.connect(identity_database) as connection:
        assert connection.execute(
            """SELECT count(*) FROM nexora_private.verified_token_sessions
               WHERE tenant_id=%s AND token_id_sha256=%s""",
            (tenant_id, digest),
        ).fetchone() == (1,)
        assert connection.execute(
            """SELECT count(*) FROM nexora_private.identity_session_cleanup_audit
               WHERE tenant_id=%s""",
            (tenant_id,),
        ).fetchone() == (0,)


def test_session_cleanup_obeys_approved_policy_batches_and_preserves_audit_ledgers(identity_database):
    import psycopg
    from nexora.security.postgres_identity import PostgresSessionRegistryMaintenanceStore

    tenant_id, key_id, signing_key = _seed_tenant(identity_database)
    issuer = "https://issuer.example"
    now_at = datetime.now(timezone.utc)
    sessions = [
        ("retention-old-" + uuid4().hex, now_at - timedelta(minutes=5)),
        ("retention-old-2-" + uuid4().hex, now_at - timedelta(minutes=4)),
        ("retention-recent-" + uuid4().hex, now_at - timedelta(seconds=30)),
        ("retention-future-" + uuid4().hex, now_at + timedelta(hours=1)),
    ]
    digests = {
        hashlib.sha256(token_id.encode("utf-8")).hexdigest(): expiry
        for token_id, expiry in sessions
    }
    with psycopg.connect(identity_database, autocommit=True) as connection:
        connection.execute(
            """INSERT INTO nexora_private.identity_session_retention_policies
               (tenant_id,policy_version,retention_after_expiry_seconds,enabled,
                approved_by,approval_evidence_sha256,approved_at)
               VALUES (%s,1,60,true,'independent-compliance-reviewer',%s,%s)""",
            (tenant_id, "a" * 64, now_at),
        )
        for digest, expiry in digests.items():
            connection.execute(
                """INSERT INTO nexora_private.verified_token_sessions
                   (issuer,token_id_sha256,tenant_id,subject_id,expires_at)
                   VALUES (%s,%s,%s,'identity-user',%s)""",
                (issuer, digest, tenant_id, expiry),
            )
        revoked_before = connection.execute(
            "SELECT count(*) FROM nexora_private.tenant_revoked_tokens WHERE tenant_id=%s",
            (tenant_id,),
        ).fetchone()[0]

    provider, cleanup = _operations_provider(identity_database)
    try:
        store = PostgresSessionRegistryMaintenanceStore(
            pool=provider,
            tenant_context_signing_key=signing_key,
            tenant_context_key_id=key_id,
        )
        assert store.purge_expired_sessions(
            tenant_id=str(tenant_id), actor_subject="session-retention-worker",
            batch_size=1,
        ) == 1
        assert store.purge_expired_sessions(
            tenant_id=str(tenant_id), actor_subject="session-retention-worker",
            batch_size=1,
        ) == 1
        # A third empty batch is still audited, making the maintenance run observable.
        assert store.purge_expired_sessions(
            tenant_id=str(tenant_id), actor_subject="session-retention-worker",
            batch_size=1,
        ) == 0
    finally:
        cleanup()

    with psycopg.connect(identity_database, autocommit=True) as connection:
        remaining = connection.execute(
            """SELECT token_id_sha256 FROM nexora_private.verified_token_sessions
               WHERE tenant_id=%s ORDER BY token_id_sha256""",
            (tenant_id,),
        ).fetchall()
        expected_remaining = sorted(
            digest for digest, expiry in digests.items()
            if expiry > now_at - timedelta(seconds=60)
        )
        assert [row[0].strip() for row in remaining] == expected_remaining
        audit = connection.execute(
            """SELECT actor_subject,policy_version,retention_after_expiry_seconds,
                      batch_size,deleted_count,context_nonce,context_key_id
               FROM nexora_private.identity_session_cleanup_audit
               WHERE tenant_id=%s ORDER BY cleanup_id""",
            (tenant_id,),
        ).fetchall()
        assert [row[4] for row in audit] == [1, 1, 0]
        assert all(row[0] == "session-retention-worker" for row in audit)
        assert all(row[1:3] == (1, 60) for row in audit)
        assert all(row[3] == 1 and row[5] is not None and row[6] == key_id for row in audit)
        assert connection.execute(
            "SELECT count(*) FROM nexora_private.tenant_revoked_tokens WHERE tenant_id=%s",
            (tenant_id,),
        ).fetchone()[0] == revoked_before
        assert connection.execute(
            """SELECT has_table_privilege('nexora_operations_runtime',
                       'nexora_private.verified_token_sessions','SELECT'),
                      has_table_privilege('nexora_operations_runtime',
                       'nexora_private.verified_token_sessions','DELETE'),
                      has_table_privilege('nexora_api_runtime',
                       'nexora_private.identity_session_cleanup_audit','SELECT'),
                      has_table_privilege('nexora_operations_runtime',
                       'nexora_private.identity_session_retention_policies','SELECT'),
                      has_table_privilege('nexora_operations_runtime',
                       'nexora_private.identity_session_retention_policies','INSERT'),
                      has_function_privilege('nexora_operations_runtime',
                       'nexora_private.purge_expired_verified_token_sessions(integer)','EXECUTE'),
                      has_function_privilege('nexora_api_runtime',
                       'nexora_private.purge_expired_verified_token_sessions(integer)','EXECUTE')"""
        ).fetchone() == (False, False, False, False, False, True, False)
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            connection.execute(
                """UPDATE nexora_private.identity_session_cleanup_audit
                   SET deleted_count=999 WHERE tenant_id=%s""",
                (tenant_id,),
            )
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            connection.execute(
                """DELETE FROM nexora_private.identity_session_retention_policies
                   WHERE tenant_id=%s""",
                (tenant_id,),
            )


def test_session_cleanup_requires_latest_enabled_policy_and_privileged_policy_provisioning(identity_database):
    import psycopg
    from nexora.security.tenant_context import establish_tenant_context
    from nexora.security.postgres_identity import PostgresSessionRegistryMaintenanceStore

    tenant_id, key_id, signing_key = _seed_tenant(identity_database)
    provider, cleanup = _operations_provider(identity_database)
    store = PostgresSessionRegistryMaintenanceStore(
        pool=provider,
        tenant_context_signing_key=signing_key,
        tenant_context_key_id=key_id,
    )
    now_at = datetime.now(timezone.utc)
    with psycopg.connect(identity_database, autocommit=True) as connection:
        connection.execute(
            """INSERT INTO nexora_private.identity_session_retention_policies
               (tenant_id,policy_version,retention_after_expiry_seconds,enabled,
                approved_by,approval_evidence_sha256,approved_at)
               VALUES (%s,1,60,true,'independent-compliance-reviewer',%s,%s)""",
            (tenant_id, "b" * 64, now_at),
        )
        connection.execute(
            """INSERT INTO nexora_private.identity_session_retention_policies
               (tenant_id,policy_version,retention_after_expiry_seconds,enabled)
               VALUES (%s,2,60,false)""",
            (tenant_id,),
        )
    try:
        # A newer disabled policy is authoritative and fails closed.
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            store.purge_expired_sessions(
                tenant_id=str(tenant_id), actor_subject="session-retention-worker",
            )
        # The operations identity cannot read or provision retention policy.
        with provider.connection() as connection:
            with connection.transaction():
                connection.execute("SET LOCAL ROLE nexora_operations_runtime")
                establish_tenant_context(
                    connection, tenant_id=str(tenant_id),
                    subject_id="session-retention-worker",
                    scopes=("identity:session:cleanup",),
                    signing_key=signing_key, key_id=key_id,
                )
                with pytest.raises(psycopg.errors.InsufficientPrivilege):
                    connection.execute(
                        """INSERT INTO nexora_private.identity_session_retention_policies
                           (tenant_id,policy_version,retention_after_expiry_seconds,enabled)
                           VALUES (%s,3,60,false)""",
                        (tenant_id,),
                    )
    finally:
        cleanup()
    with psycopg.connect(identity_database) as connection:
        assert connection.execute(
            """SELECT has_table_privilege('nexora_operations_runtime',
                       'nexora_private.identity_session_retention_policies','SELECT'),
                      has_table_privilege('nexora_operations_runtime',
                       'nexora_private.identity_session_retention_policies','INSERT')"""
        ).fetchone() == (False, False)
    for invalid in (True, 0, 1001):
        with pytest.raises(ValueError):
            store.purge_expired_sessions(
                tenant_id=str(tenant_id), actor_subject="session-retention-worker",
                batch_size=invalid,
            )

def test_session_cleanup_is_tenant_bound_and_rejects_foreign_context_key(identity_database):
    import psycopg
    from nexora.security.postgres_identity import PostgresSessionRegistryMaintenanceStore

    tenant_a, key_a, signing_a = _seed_tenant(identity_database)
    tenant_b, _, _ = _seed_tenant(identity_database)
    token_digest = hashlib.sha256(("cross-tenant-cleanup-" + uuid4().hex).encode()).hexdigest()
    with psycopg.connect(identity_database, autocommit=True) as connection:
        connection.execute(
            """INSERT INTO nexora_private.identity_session_retention_policies
               (tenant_id,policy_version,retention_after_expiry_seconds,enabled,
                approved_by,approval_evidence_sha256,approved_at)
               VALUES (%s,1,0,true,'independent-reviewer',%s,clock_timestamp())""",
            (tenant_b, "d" * 64),
        )
        connection.execute(
            """INSERT INTO nexora_private.verified_token_sessions
               (issuer,token_id_sha256,tenant_id,subject_id,expires_at)
               VALUES ('https://issuer.example',%s,%s,'identity-user',clock_timestamp()-interval '5 minutes')""",
            (token_digest, tenant_b),
        )
    provider, cleanup = _operations_provider(identity_database)
    try:
        store = PostgresSessionRegistryMaintenanceStore(
            pool=provider, tenant_context_signing_key=signing_a,
            tenant_context_key_id=key_a,
        )
        with pytest.raises(
            (psycopg.errors.InvalidAuthorizationSpecification, psycopg.errors.InsufficientPrivilege)
        ):
            store.purge_expired_sessions(
                tenant_id=str(tenant_b), actor_subject="session-retention-worker",
            )
    finally:
        cleanup()
    with psycopg.connect(identity_database) as connection:
        assert connection.execute(
            """SELECT count(*) FROM nexora_private.verified_token_sessions
               WHERE tenant_id=%s AND token_id_sha256=%s""",
            (tenant_b, token_digest),
        ).fetchone() == (1,)
        assert connection.execute(
            "SELECT count(*) FROM nexora_private.identity_session_cleanup_audit WHERE tenant_id=%s",
            (tenant_b,),
        ).fetchone() == (0,)


def test_concurrent_session_cleanup_uses_skip_locked_without_duplicate_audit(identity_database):
    import psycopg
    from nexora.security.postgres_identity import PostgresSessionRegistryMaintenanceStore

    tenant_id, key_id, signing_key = _seed_tenant(identity_database)
    with psycopg.connect(identity_database, autocommit=True) as connection:
        connection.execute(
            """INSERT INTO nexora_private.identity_session_retention_policies
               (tenant_id,policy_version,retention_after_expiry_seconds,enabled,
                approved_by,approval_evidence_sha256,approved_at)
               VALUES (%s,1,0,true,'independent-reviewer',%s,clock_timestamp())""",
            (tenant_id, "e" * 64),
        )
        for index in range(4):
            digest = hashlib.sha256(f"parallel-cleanup-{tenant_id}-{index}".encode()).hexdigest()
            connection.execute(
                """INSERT INTO nexora_private.verified_token_sessions
                   (issuer,token_id_sha256,tenant_id,subject_id,expires_at)
                   VALUES ('https://issuer.example',%s,%s,'identity-user',clock_timestamp()-interval '5 minutes')""",
                (digest, tenant_id),
            )
    provider, cleanup = _operations_provider(identity_database)
    try:
        store = PostgresSessionRegistryMaintenanceStore(
            pool=provider, tenant_context_signing_key=signing_key,
            tenant_context_key_id=key_id,
        )
        barrier = Barrier(2)

        def purge_two():
            barrier.wait(timeout=10)
            return store.purge_expired_sessions(
                tenant_id=str(tenant_id), actor_subject="session-retention-worker",
                batch_size=2,
            )

        with ThreadPoolExecutor(max_workers=2) as executor:
            deleted = sorted(executor.map(lambda _: purge_two(), range(2)))
        assert deleted == [2, 2]
    finally:
        cleanup()
    with psycopg.connect(identity_database) as connection:
        assert connection.execute(
            "SELECT count(*) FROM nexora_private.verified_token_sessions WHERE tenant_id=%s",
            (tenant_id,),
        ).fetchone() == (0,)
        assert connection.execute(
            """SELECT count(*),sum(deleted_count)
               FROM nexora_private.identity_session_cleanup_audit WHERE tenant_id=%s""",
            (tenant_id,),
        ).fetchone() == (2, 4)


def test_session_cleanup_delete_and_audit_roll_back_together(identity_database):
    import psycopg
    from nexora.security.postgres_identity import PostgresSessionRegistryMaintenanceStore

    tenant_id, key_id, signing_key = _seed_tenant(identity_database)
    digest = hashlib.sha256(("cleanup-rollback-" + uuid4().hex).encode()).hexdigest()
    with psycopg.connect(identity_database, autocommit=True) as connection:
        connection.execute(
            """INSERT INTO nexora_private.identity_session_retention_policies
               (tenant_id,policy_version,retention_after_expiry_seconds,enabled,
                approved_by,approval_evidence_sha256,approved_at)
               VALUES (%s,1,0,true,'independent-reviewer',%s,clock_timestamp())""",
            (tenant_id, "f" * 64),
        )
        connection.execute(
            """INSERT INTO nexora_private.verified_token_sessions
               (issuer,token_id_sha256,tenant_id,subject_id,expires_at)
               VALUES ('https://issuer.example',%s,%s,'identity-user',clock_timestamp()-interval '5 minutes')""",
            (digest, tenant_id),
        )
        connection.execute(
            """CREATE FUNCTION nexora_private.test_fail_session_cleanup_audit()
               RETURNS trigger LANGUAGE plpgsql AS $$
               BEGIN RAISE EXCEPTION 'injected cleanup audit failure'; END
               $$"""
        )
        connection.execute(
            """CREATE TRIGGER test_fail_session_cleanup_audit
               BEFORE INSERT ON nexora_private.identity_session_cleanup_audit
               FOR EACH ROW EXECUTE FUNCTION nexora_private.test_fail_session_cleanup_audit()"""
        )
    provider, cleanup = _operations_provider(identity_database)
    try:
        store = PostgresSessionRegistryMaintenanceStore(
            pool=provider, tenant_context_signing_key=signing_key,
            tenant_context_key_id=key_id,
        )
        with pytest.raises(psycopg.errors.RaiseException, match="injected cleanup audit failure"):
            store.purge_expired_sessions(
                tenant_id=str(tenant_id), actor_subject="session-retention-worker",
            )
    finally:
        cleanup()
        with psycopg.connect(identity_database, autocommit=True) as connection:
            connection.execute(
                "DROP TRIGGER IF EXISTS test_fail_session_cleanup_audit ON nexora_private.identity_session_cleanup_audit"
            )
            connection.execute(
                "DROP FUNCTION IF EXISTS nexora_private.test_fail_session_cleanup_audit()"
            )
    with psycopg.connect(identity_database) as connection:
        assert connection.execute(
            """SELECT count(*) FROM nexora_private.verified_token_sessions
               WHERE tenant_id=%s AND token_id_sha256=%s""",
            (tenant_id, digest),
        ).fetchone() == (1,)
        assert connection.execute(
            "SELECT count(*) FROM nexora_private.identity_session_cleanup_audit WHERE tenant_id=%s",
            (tenant_id,),
        ).fetchone() == (0,)


def test_postgres_backup_rewrap_ledger_is_idempotent_tenant_scoped_and_terminal(identity_database):
    import psycopg
    from nexora.security.tenant_context import establish_tenant_context

    tenant_id, key_id, signing_key = _seed_tenant(
        identity_database, scopes=("backup:rewrap",)
    )
    lease_token = uuid4()
    source_digest = "a" * 64
    idempotency_key = "rewrap-request-" + uuid4().hex
    source_locator = "vault/tenant-a/legacy-backup"
    source_version = "legacy-version-7"
    backup_id = "backup-legacy-1"
    with psycopg.connect(identity_database) as connection:
        with connection.transaction():
            connection.execute("SET LOCAL ROLE nexora_runtime")
            establish_tenant_context(
                connection, tenant_id=str(tenant_id), subject_id="identity-user",
                scopes=("backup:rewrap",), signing_key=signing_key, key_id=key_id,
            )
            reservation = connection.execute(
                """SELECT operation_id,state,lease_token
                     FROM nexora.begin_backup_rewrap(%s,%s,%s,%s,%s,%s,%s,%s)""",
                (idempotency_key, backup_id, source_locator, source_version,
                 source_digest, 4096, lease_token, 300),
            ).fetchone()
            assert reservation[1:] == ("RESERVED", lease_token)
            # Same request while its lease is active is not allowed to start a second worker.
            in_progress = connection.execute(
                """SELECT operation_id,state,lease_token
                     FROM nexora.begin_backup_rewrap(%s,%s,%s,%s,%s,%s,%s,%s)""",
                (idempotency_key, backup_id, source_locator, source_version,
                 source_digest, 4096, uuid4(), 300),
            ).fetchone()
            assert in_progress == (reservation[0], "IN_PROGRESS", None)

            receipt = {
                "tenant_id": str(tenant_id),
                "backup_id": backup_id,
                "source_sha256": source_digest,
                "source_bytes": 4096,
                "source_locator": source_locator,
                "source_version": source_version,
                "destination_backup_id": "rewrap-" + reservation[0].hex,
                "source_key_id": "legacy-key-1",
                "destination_key_id": "purpose-bound-key-2",
                "plaintext_bytes": 2048,
                "plaintext_sha256": "d" * 64,
                "completed_at": datetime.now(timezone.utc).isoformat(),
                "destination_object_ref": "nexora/backups/tenant-a/rewrap-object#version=v2",
                "destination_version_id": "v2",
                "destination_sha256": "b" * 64,
                "destination_bytes": 4200,
                "destination_etag": "etag-v2",
                "destination_retention_until": "2027-12-29T00:00:00+00:00",
                "destination_immutable": True,
                "destination_legal_hold": False,
                "manifest_id": "trusted-manifest-1",
                "approval_ids": ["reviewer-a", "reviewer-b"],
            }
            assert connection.execute(
                "SELECT nexora.complete_backup_rewrap(%s,%s,%s::jsonb)",
                (reservation[0], lease_token, json.dumps(receipt)),
            ).fetchone() == (True,)
            completed = connection.execute(
                """SELECT operation_id,state,receipt
                     FROM nexora.begin_backup_rewrap(%s,%s,%s,%s,%s,%s,%s,%s)""",
                (idempotency_key, backup_id, source_locator, source_version,
                 source_digest, 4096, uuid4(), 300),
            ).fetchone()
            assert completed[0] == reservation[0]
            assert completed[1] == "COMPLETED"
            stored_receipt = completed[2]
            if isinstance(stored_receipt, str):
                stored_receipt = json.loads(stored_receipt)
            assert stored_receipt == receipt
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                connection.execute(
                    "UPDATE nexora.backup_rewrap_operations SET backup_id='tampered' WHERE operation_id=%s",
                    (reservation[0],),
                )


def test_postgres_backup_rewrap_rejects_source_replay_under_new_idempotency_key(identity_database):
    import psycopg
    from nexora.security.tenant_context import establish_tenant_context

    tenant_id, key_id, signing_key = _seed_tenant(
        identity_database, scopes=("backup:rewrap",)
    )
    source_locator = "vault/tenant-a/replay-source"
    source_version = "version-1"
    source_digest = "c" * 64
    with psycopg.connect(identity_database) as connection:
        with connection.transaction():
            connection.execute("SET LOCAL ROLE nexora_runtime")
            establish_tenant_context(
                connection, tenant_id=str(tenant_id), subject_id="identity-user",
                scopes=("backup:rewrap",), signing_key=signing_key, key_id=key_id,
            )
            connection.execute(
                """SELECT * FROM nexora.begin_backup_rewrap(%s,%s,%s,%s,%s,%s,%s,%s)""",
                ("rewrap-request-" + uuid4().hex, "backup-replay", source_locator,
                 source_version, source_digest, 1024, uuid4(), 300),
            )
            with pytest.raises(psycopg.errors.UniqueViolation, match="replay conflict"):
                connection.execute(
                    """SELECT * FROM nexora.begin_backup_rewrap(%s,%s,%s,%s,%s,%s,%s,%s)""",
                    ("rewrap-request-" + uuid4().hex, "backup-replay", source_locator,
                     source_version, source_digest, 1024, uuid4(), 300),
                )
