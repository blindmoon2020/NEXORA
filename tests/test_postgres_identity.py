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
import os
from pathlib import Path
from threading import Barrier
from uuid import uuid4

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
        assert result.applied_versions == tuple(f"{number:04d}" for number in range(1, 34))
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


def _seed_tenant(dsn: str, *, subject: str = "identity-user", role: str = "analyst",
                 scopes: tuple[str, ...] = ("portfolio:read",), status: str = "active",
                 admin_scopes: tuple[str, ...] = ("identity:session:revoke",)):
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
            (tenant_id, list(admin_scopes)),
        )
    return tenant_id, key_id, signing_key


def _revoke(dsn: str, *, tenant_id, key_id: str, signing_key: bytes,
            issuer: str, token_id: str, expires_at: datetime, subject: str = "security-admin"):
    import psycopg
    from nexora.security.postgres_identity import PostgresTokenRevocationStore
    from nexora.security.tenant_context import establish_tenant_context

    with psycopg.connect(dsn) as connection:
        with connection.transaction():
            connection.execute("SET LOCAL ROLE nexora_api_runtime")
            establish_tenant_context(
                connection,
                tenant_id=str(tenant_id),
                subject_id=subject,
                scopes=("identity:session:revoke",),
                signing_key=signing_key,
                key_id=key_id,
            )
            return PostgresTokenRevocationStore.revoke_in_transaction(
                connection,
                issuer=issuer,
                token_id=token_id,
                expires_at=expires_at,
                reason="P2 integration test revocation",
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
    from nexora.security.postgres_identity import PostgresTokenRevocationStore

    tenant_id, key_id, signing_key = _seed_tenant(identity_database)
    provider = _ConnectionProvider(identity_database)
    store = PostgresTokenRevocationStore(pool=provider)
    from nexora.security.postgres_identity import PostgresTenantMembershipStore
    admin_membership = PostgresTenantMembershipStore(
        pool=provider, tenant_context_signing_key=signing_key, tenant_context_key_id=key_id
    ).get_membership(subject="security-admin", tenant_id=str(tenant_id))
    assert admin_membership is not None and admin_membership.active is True
    assert admin_membership.roles == frozenset({"tenant_admin"})
    assert "identity:session:revoke" in admin_membership.scopes
    issuer = "https://issuer.example"
    token_id = "private-jwt-id-" + uuid4().hex
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=10)

    assert store.is_revoked(issuer=issuer, token_id=token_id) is False
    assert _revoke(
        identity_database, tenant_id=tenant_id, key_id=key_id, signing_key=signing_key,
        issuer=issuer, token_id=token_id, expires_at=expires_at,
    ) is True
    assert _revoke(
        identity_database, tenant_id=tenant_id, key_id=key_id, signing_key=signing_key,
        issuer=issuer, token_id=token_id, expires_at=expires_at,
    ) is False
    assert store.is_revoked(issuer=issuer, token_id=token_id) is True

    digest = hashlib.sha256(token_id.encode("utf-8")).hexdigest()
    with psycopg.connect(identity_database, autocommit=True) as connection:
        row = connection.execute(
            """SELECT token_id_sha256,revoked_by,reason
               FROM nexora_private.revoked_tokens WHERE issuer=%s AND token_id_sha256=%s""",
            (issuer, digest),
        ).fetchone()
        assert row is not None
        assert row[0] == digest
        assert token_id not in repr(row)
        assert connection.execute(
            """SELECT has_table_privilege('nexora_api_runtime',
                       'nexora_private.revoked_tokens','SELECT'),
                      has_table_privilege('nexora_api_runtime',
                       'nexora_private.revoked_tokens','INSERT'),
                      has_function_privilege('nexora_api_runtime',
                       'nexora_private.is_token_revoked(text,text)','EXECUTE'),
                      has_function_privilege('nexora_api_runtime',
                       'nexora_private.revoke_token(text,text,timestamptz,text)','EXECUTE')"""
        ).fetchone() == (False, False, True, True)

        # Revocation evidence is immutable even when attempted by the database owner.
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            connection.execute(
                "UPDATE nexora_private.revoked_tokens SET reason='tampered' WHERE issuer=%s AND token_id_sha256=%s",
                (issuer, digest),
            )
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            connection.execute(
                "DELETE FROM nexora_private.revoked_tokens WHERE issuer=%s AND token_id_sha256=%s",
                (issuer, digest),
            )


def test_postgres_revocation_requires_signed_tenant_scope(identity_database):
    import psycopg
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
                    reason="must be denied",
                )


def test_concurrent_postgres_revocation_has_one_winner(identity_database):
    tenant_id, key_id, signing_key = _seed_tenant(identity_database)
    issuer = "https://issuer.example"
    token_id = "concurrent-" + uuid4().hex
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=10)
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


def _insert_membership(dsn: str, *, tenant_id, subject: str, role: str, scopes: tuple[str, ...],
                       status: str = "active") -> None:
    import psycopg

    with psycopg.connect(dsn, autocommit=True) as connection:
        connection.execute(
            """INSERT INTO nexora.tenant_memberships
               (tenant_id,subject_id,role_code,status,scopes)
               VALUES (%s,%s,%s,%s,%s)""",
            (tenant_id, subject, role, status, list(scopes)),
        )


def _identity_principal(*, subject: str, tenant_id, scopes: tuple[str, ...], now_ts: int,
                        mfa_age_seconds: int = 10):
    from nexora.security.identity import AuthenticatedPrincipal

    return AuthenticatedPrincipal(
        subject=subject,
        tenant_id=str(tenant_id),
        roles=frozenset({"tenant_admin"}),
        scopes=frozenset(scopes),
        authenticated_at=now_ts - mfa_age_seconds,
        session_expires_at=now_ts + 3600,
        mfa_authenticated_at=now_ts - mfa_age_seconds,
    )


def _approval_payload(evidence) -> bytes:
    import json

    return json.dumps(
        {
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
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


class _TestApprovalVerifier:
    def __init__(self, secret: bytes):
        self._secret = secret

    def sign(self, evidence) -> bytes:
        import hmac
        import hashlib

        return hmac.new(self._secret, _approval_payload(evidence), hashlib.sha256).digest()

    def verify(self, evidence) -> bool:
        import hmac

        return hmac.compare_digest(evidence.signature, self.sign(evidence))


def _signed_identity_approval(
    verifier: _TestApprovalVerifier,
    *,
    tenant_id,
    initiator_subject: str,
    approver_subject: str,
    decision_sha256: str,
    reason: str,
    now_ts: int,
):
    from dataclasses import replace
    from uuid import uuid4
    from nexora.security.approval import ApprovalEvidence

    unsigned = ApprovalEvidence(
        approval_id=str(uuid4()),
        tenant_id=str(tenant_id),
        approver_subject=approver_subject,
        initiator_subject=initiator_subject,
        decision_sha256=decision_sha256,
        action_scope="identity:membership:change",
        reason=reason,
        issued_at=now_ts - 1,
        expires_at=now_ts + 300,
        mfa_authenticated_at=now_ts - 10,
        nonce=str(uuid4()),
        signature=b"unsigned-test-evidence",
    )
    return replace(unsigned, signature=verifier.sign(unsigned))


def test_postgres_identity_membership_change_requires_independent_signed_approval(identity_database):
    from nexora.security.postgres_identity import PostgresTenantMembershipStore
    from nexora.security.postgres_identity_admin import PostgresIdentityAdminStore

    tenant_id, key_id, signing_key = _seed_tenant(
        identity_database,
        subject="target-user",
        role="analyst",
        scopes=("portfolio:read",),
        admin_scopes=("identity:membership:request", "identity:membership:suspend"),
    )
    _insert_membership(
        identity_database,
        tenant_id=tenant_id,
        subject="approval-admin",
        role="tenant_admin",
        scopes=("identity:membership:approve", "identity:membership:approve_privileged"),
    )
    now_ts = int(datetime.now(timezone.utc).timestamp())
    verifier = _TestApprovalVerifier(b"ephemeral identity approval test key")
    store = PostgresIdentityAdminStore(
        pool=_ConnectionProvider(identity_database),
        tenant_context_signing_key=signing_key,
        tenant_context_key_id=key_id,
        approval_verifier=verifier,
    )
    initiator = _identity_principal(
        subject="security-admin", tenant_id=tenant_id,
        scopes=("identity:membership:request",), now_ts=now_ts,
    )
    approver = _identity_principal(
        subject="approval-admin", tenant_id=tenant_id,
        scopes=("identity:membership:approve", "identity:membership:approve_privileged"),
        now_ts=now_ts,
    )

    request = store.request_change(
        principal=initiator,
        target_subject="target-user",
        action="change_permissions",
        expected_role="analyst",
        expected_scopes=("portfolio:read",),
        expected_status="active",
        requested_role="portfolio_manager",
        requested_scopes=("portfolio:read", "portfolio:write"),
        reason_code="role_change",
        idempotency_key="membership-change-001",
    )
    evidence = _signed_identity_approval(
        verifier,
        tenant_id=tenant_id,
        initiator_subject="security-admin",
        approver_subject="approval-admin",
        decision_sha256=request.decision_sha256,
        reason="role_change",
        now_ts=now_ts,
    )

    assert store.approve_change(
        principal=approver, request_id=request.request_id, evidence=evidence
    ) is True
    assert store.approve_change(
        principal=approver, request_id=request.request_id, evidence=evidence
    ) is False
    applied_retry = store.request_change(
        principal=initiator,
        target_subject="target-user",
        action="change_permissions",
        expected_role="analyst",
        expected_scopes=("portfolio:read",),
        expected_status="active",
        requested_role="portfolio_manager",
        requested_scopes=("portfolio:read", "portfolio:write"),
        reason_code="role_change",
        idempotency_key="membership-change-001",
    )
    assert applied_retry.request_id == request.request_id
    assert applied_retry.status == "applied"

    membership = PostgresTenantMembershipStore(
        pool=_ConnectionProvider(identity_database),
        tenant_context_signing_key=signing_key,
        tenant_context_key_id=key_id,
    ).get_membership(subject="target-user", tenant_id=str(tenant_id))
    assert membership is not None and membership.active is True
    assert membership.roles == frozenset({"portfolio_manager"})
    assert membership.scopes == frozenset({"portfolio:read", "portfolio:write"})

    import psycopg
    with psycopg.connect(identity_database) as connection:
        request_row = connection.execute(
            """SELECT status,approved_by,approval_evidence_sha256
               FROM nexora_private.identity_membership_change_requests
               WHERE tenant_id=%s AND request_id=%s""",
            (tenant_id, request.request_id),
        ).fetchone()
        assert request_row[0] == "applied"
        assert request_row[1] == "approval-admin"
        assert len(request_row[2].strip()) == 64
        audit = connection.execute(
            """SELECT event_type,actor_subject,target_subject
               FROM nexora_private.identity_membership_audit
               WHERE tenant_id=%s AND request_id=%s ORDER BY occurred_at""",
            (tenant_id, request.request_id),
        ).fetchall()
        assert [row[0] for row in audit] == ["change_requested", "change_applied"]
        assert audit[0][1:] == ("security-admin", "target-user")
        assert audit[1][1:] == ("approval-admin", "target-user")
        assert connection.execute(
            "SELECT count(*) FROM nexora_private.identity_approval_nonces WHERE tenant_id=%s",
            (tenant_id,),
        ).fetchone()[0] == 1


def test_postgres_identity_membership_change_idempotency_and_conflict(identity_database):
    from nexora.security.postgres_identity_admin import PostgresIdentityAdminStore

    tenant_id, key_id, signing_key = _seed_tenant(
        identity_database,
        subject="target-user",
        role="analyst",
        scopes=("portfolio:read",),
        admin_scopes=("identity:membership:request",),
    )
    verifier = _TestApprovalVerifier(b"ephemeral idempotency test key")
    store = PostgresIdentityAdminStore(
        pool=_ConnectionProvider(identity_database),
        tenant_context_signing_key=signing_key,
        tenant_context_key_id=key_id,
        approval_verifier=verifier,
    )
    now_ts = int(datetime.now(timezone.utc).timestamp())
    initiator = _identity_principal(
        subject="security-admin", tenant_id=tenant_id,
        scopes=("identity:membership:request",), now_ts=now_ts,
    )
    kwargs = dict(
        principal=initiator,
        target_subject="target-user",
        action="change_permissions",
        expected_role="analyst",
        expected_scopes=("portfolio:read",),
        expected_status="active",
        requested_role="portfolio_manager",
        requested_scopes=("portfolio:read", "portfolio:write"),
        reason_code="role_change",
        idempotency_key="same-membership-request",
    )
    first = store.request_change(**kwargs)
    second = store.request_change(**kwargs)
    assert first.request_id == second.request_id
    import psycopg
    with pytest.raises(psycopg.errors.UniqueViolation):
        store.request_change(**{**kwargs, "requested_role": "risk_officer"})
    with pytest.raises(PermissionError):
        store.request_change(**{
            **kwargs,
            "idempotency_key": "cannot-grant-global-revoke",
            "requested_role": "tenant_admin",
            "requested_scopes": ("identity:session:revoke",),
        })
    with pytest.raises(PermissionError):
        store.request_change(**{
            **kwargs,
            "idempotency_key": "admin-scope-on-analyst",
            "requested_role": "analyst",
            "requested_scopes": ("identity:membership:suspend",),
        })


def test_postgres_identity_membership_change_rejects_self_approval_and_cross_tenant(identity_database):
    from nexora.security.approval import ApprovalDenied
    from nexora.security.postgres_identity_admin import IdentityAdminError, PostgresIdentityAdminStore

    tenant_a, key_a, signing_a = _seed_tenant(
        identity_database,
        subject="target-a",
        role="analyst",
        scopes=("portfolio:read",),
        admin_scopes=("identity:membership:request", "identity:membership:approve"),
    )
    tenant_b, key_b, signing_b = _seed_tenant(
        identity_database,
        subject="target-b",
        role="analyst",
        scopes=("portfolio:read",),
        admin_scopes=("identity:membership:approve",),
    )
    verifier = _TestApprovalVerifier(b"ephemeral separation-of-duties test key")
    store = PostgresIdentityAdminStore(
        pool=_ConnectionProvider(identity_database),
        tenant_context_signing_key=signing_a,
        tenant_context_key_id=key_a,
        approval_verifier=verifier,
    )
    now_ts = int(datetime.now(timezone.utc).timestamp())
    self_admin = _identity_principal(
        subject="security-admin", tenant_id=tenant_a,
        scopes=("identity:membership:request", "identity:membership:approve"),
        now_ts=now_ts,
    )
    request = store.request_change(
        principal=self_admin,
        target_subject="target-a",
        action="change_permissions",
        expected_role="analyst",
        expected_scopes=("portfolio:read",),
        expected_status="active",
        requested_role="portfolio_manager",
        requested_scopes=("portfolio:read",),
        reason_code="role_change",
        idempotency_key="self-approval-denial",
    )
    self_evidence = _signed_identity_approval(
        verifier,
        tenant_id=tenant_a,
        initiator_subject="security-admin",
        approver_subject="security-admin",
        decision_sha256=request.decision_sha256,
        reason="role_change",
        now_ts=now_ts,
    )
    with pytest.raises(ApprovalDenied):
        store.approve_change(
            principal=self_admin, request_id=request.request_id,
            evidence=self_evidence,
        )

    cross_tenant_approver = _identity_principal(
        subject="security-admin", tenant_id=tenant_b,
        scopes=("identity:membership:approve",), now_ts=now_ts,
    )
    store_b = PostgresIdentityAdminStore(
        pool=_ConnectionProvider(identity_database),
        tenant_context_signing_key=signing_b,
        tenant_context_key_id=key_b,
        approval_verifier=verifier,
    )
    cross_evidence = _signed_identity_approval(
        verifier,
        tenant_id=tenant_a,
        initiator_subject="security-admin",
        approver_subject="security-admin",
        decision_sha256=request.decision_sha256,
        reason="role_change",
        now_ts=now_ts,
    )
    with pytest.raises(IdentityAdminError):
        store_b.approve_change(
            principal=cross_tenant_approver, request_id=request.request_id,
            evidence=cross_evidence,
        )


def test_postgres_identity_membership_suspension_is_tenant_scoped_and_step_up_protected(identity_database):
    from nexora.security.postgres_identity import PostgresTenantMembershipStore
    from nexora.security.postgres_identity_admin import PostgresIdentityAdminStore

    tenant_a, key_a, signing_a = _seed_tenant(
        identity_database,
        subject="shared-subject",
        role="analyst",
        scopes=("portfolio:read",),
        admin_scopes=("identity:membership:suspend",),
    )
    tenant_b, key_b, signing_b = _seed_tenant(
        identity_database,
        subject="shared-subject",
        role="analyst",
        scopes=("portfolio:read",),
        admin_scopes=("identity:membership:suspend",),
    )
    verifier = _TestApprovalVerifier(b"ephemeral suspension test key")
    store = PostgresIdentityAdminStore(
        pool=_ConnectionProvider(identity_database),
        tenant_context_signing_key=signing_a,
        tenant_context_key_id=key_a,
        approval_verifier=verifier,
    )
    now_ts = int(datetime.now(timezone.utc).timestamp())
    admin = _identity_principal(
        subject="security-admin", tenant_id=tenant_a,
        scopes=("identity:membership:suspend",), now_ts=now_ts,
    )
    assert store.suspend_membership(
        principal=admin, target_subject="shared-subject",
        reason_code="offboarding",
    ) is True
    assert store.suspend_membership(
        principal=admin, target_subject="shared-subject",
        reason_code="offboarding",
    ) is False

    membership_a = PostgresTenantMembershipStore(
        pool=_ConnectionProvider(identity_database),
        tenant_context_signing_key=signing_a,
        tenant_context_key_id=key_a,
    ).get_membership(subject="shared-subject", tenant_id=str(tenant_a))
    membership_b = PostgresTenantMembershipStore(
        pool=_ConnectionProvider(identity_database),
        tenant_context_signing_key=signing_b,
        tenant_context_key_id=key_b,
    ).get_membership(subject="shared-subject", tenant_id=str(tenant_b))
    assert membership_a is not None and membership_a.active is False
    assert membership_b is not None and membership_b.active is True

    stale_admin = _identity_principal(
        subject="security-admin", tenant_id=tenant_a,
        scopes=("identity:membership:suspend",), now_ts=now_ts,
        mfa_age_seconds=400,
    )
    with pytest.raises(PermissionError):
        store.suspend_membership(
            principal=stale_admin, target_subject="shared-subject",
            reason_code="offboarding",
        )
    with pytest.raises(PermissionError):
        store.suspend_membership(
            principal=admin, target_subject="security-admin",
            reason_code="security_incident",
        )


def test_postgres_identity_membership_change_rollback_does_not_consume_approval_nonce(identity_database):
    import psycopg
    from nexora.security.postgres_identity_admin import PostgresIdentityAdminStore

    tenant_id, key_id, signing_key = _seed_tenant(
        identity_database,
        subject="target-user",
        role="analyst",
        scopes=("portfolio:read",),
        admin_scopes=("identity:membership:request",),
    )
    _insert_membership(
        identity_database,
        tenant_id=tenant_id,
        subject="approval-admin",
        role="tenant_admin",
        scopes=("identity:membership:approve",),
    )
    verifier = _TestApprovalVerifier(b"ephemeral rollback test key")
    store = PostgresIdentityAdminStore(
        pool=_ConnectionProvider(identity_database),
        tenant_context_signing_key=signing_key,
        tenant_context_key_id=key_id,
        approval_verifier=verifier,
    )
    now_ts = int(datetime.now(timezone.utc).timestamp())
    initiator = _identity_principal(
        subject="security-admin", tenant_id=tenant_id,
        scopes=("identity:membership:request",), now_ts=now_ts,
    )
    approver = _identity_principal(
        subject="approval-admin", tenant_id=tenant_id,
        scopes=("identity:membership:approve",), now_ts=now_ts,
    )
    request = store.request_change(
        principal=initiator,
        target_subject="target-user",
        action="change_permissions",
        expected_role="analyst",
        expected_scopes=("portfolio:read",),
        expected_status="active",
        requested_role="portfolio_manager",
        requested_scopes=("portfolio:read", "portfolio:write"),
        reason_code="role_change",
        idempotency_key="rollback-membership-change",
    )
    evidence = _signed_identity_approval(
        verifier,
        tenant_id=tenant_id,
        initiator_subject="security-admin",
        approver_subject="approval-admin",
        decision_sha256=request.decision_sha256,
        reason="role_change",
        now_ts=now_ts,
    )

    with psycopg.connect(identity_database, autocommit=True) as connection:
        connection.execute(
            """UPDATE nexora.tenant_memberships SET role_code='viewer'
               WHERE tenant_id=%s AND subject_id='target-user'""",
            (tenant_id,),
        )
    with pytest.raises(psycopg.errors.SerializationFailure):
        store.approve_change(
            principal=approver, request_id=request.request_id,
            evidence=evidence,
        )
    with psycopg.connect(identity_database) as connection:
        assert connection.execute(
            "SELECT count(*) FROM nexora_private.identity_approval_nonces WHERE tenant_id=%s",
            (tenant_id,),
        ).fetchone()[0] == 0

    with psycopg.connect(identity_database, autocommit=True) as connection:
        connection.execute(
            """UPDATE nexora.tenant_memberships SET role_code='analyst'
               WHERE tenant_id=%s AND subject_id='target-user'""",
            (tenant_id,),
        )
    assert store.approve_change(
        principal=approver, request_id=request.request_id,
        evidence=evidence,
    ) is True


def test_postgres_identity_admin_runtime_has_no_direct_dml_and_audit_is_append_only(identity_database):
    import psycopg

    tenant_id, key_id, signing_key = _seed_tenant(
        identity_database,
        subject="target-user",
        role="analyst",
        scopes=("portfolio:read",),
        admin_scopes=("identity:membership:request",),
    )
    verifier = _TestApprovalVerifier(b"ephemeral privilege test key")
    from nexora.security.postgres_identity_admin import PostgresIdentityAdminStore
    store = PostgresIdentityAdminStore(
        pool=_ConnectionProvider(identity_database),
        tenant_context_signing_key=signing_key,
        tenant_context_key_id=key_id,
        approval_verifier=verifier,
    )
    now_ts = int(datetime.now(timezone.utc).timestamp())
    principal = _identity_principal(
        subject="security-admin", tenant_id=tenant_id,
        scopes=("identity:membership:request",), now_ts=now_ts,
    )
    request = store.request_change(
        principal=principal,
        target_subject="target-user",
        action="change_permissions",
        expected_role="analyst",
        expected_scopes=("portfolio:read",),
        expected_status="active",
        requested_role="portfolio_manager",
        requested_scopes=("portfolio:read", "portfolio:write"),
        reason_code="role_change",
        idempotency_key="privilege-boundary-request",
    )
    with psycopg.connect(identity_database, autocommit=True) as connection:
        privileges = connection.execute(
            """SELECT
                 has_table_privilege('nexora_api_runtime',
                   'nexora_private.identity_membership_change_requests','SELECT'),
                 has_table_privilege('nexora_api_runtime',
                   'nexora_private.identity_membership_change_requests','INSERT'),
                 has_table_privilege('nexora_api_runtime',
                   'nexora_private.identity_membership_change_requests','UPDATE'),
                 has_table_privilege('nexora_api_runtime',
                   'nexora_private.identity_membership_audit','INSERT'),
                 has_table_privilege('nexora_api_runtime',
                   'nexora.tenant_memberships','UPDATE'),
                 has_function_privilege('nexora_api_runtime',
                   'nexora_private.request_identity_membership_change(text,text,text,text[],text,text,text[],text,text,text,text,timestamptz)','EXECUTE')"""
        ).fetchone()
        assert privileges == (False, False, False, False, False, True)
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            connection.execute(
                """UPDATE nexora_private.identity_membership_audit
                   SET reason_code='tampered' WHERE tenant_id=%s""",
                (tenant_id,),
            )
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            connection.execute(
                """DELETE FROM nexora_private.identity_membership_change_requests
                   WHERE tenant_id=%s AND request_id=%s""",
                (tenant_id, request.request_id),
            )
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            connection.execute(
                """UPDATE nexora_private.identity_membership_change_requests
                   SET decision_sha256=repeat('0',64)
                   WHERE tenant_id=%s AND request_id=%s""",
                (tenant_id, request.request_id),
            )


def test_postgres_identity_admin_invalid_signature_preserves_pending_request_and_nonce(identity_database):
    import psycopg
    from dataclasses import replace
    from nexora.security.approval import ApprovalDenied
    from nexora.security.postgres_identity_admin import PostgresIdentityAdminStore

    tenant_id, key_id, signing_key = _seed_tenant(
        identity_database,
        subject="target-user",
        role="analyst",
        scopes=("portfolio:read",),
        admin_scopes=("identity:membership:request",),
    )
    _insert_membership(
        identity_database,
        tenant_id=tenant_id,
        subject="approval-admin",
        role="tenant_admin",
        scopes=("identity:membership:approve",),
    )
    now_ts = int(datetime.now(timezone.utc).timestamp())
    verifier = _TestApprovalVerifier(b"ephemeral invalid-signature test key")
    store = PostgresIdentityAdminStore(
        pool=_ConnectionProvider(identity_database),
        tenant_context_signing_key=signing_key,
        tenant_context_key_id=key_id,
        approval_verifier=verifier,
    )
    initiator = _identity_principal(
        subject="security-admin", tenant_id=tenant_id,
        scopes=("identity:membership:request",), now_ts=now_ts,
    )
    approver = _identity_principal(
        subject="approval-admin", tenant_id=tenant_id,
        scopes=("identity:membership:approve",), now_ts=now_ts,
    )
    request = store.request_change(
        principal=initiator,
        target_subject="target-user",
        action="change_permissions",
        expected_role="analyst",
        expected_scopes=("portfolio:read",),
        expected_status="active",
        requested_role="portfolio_manager",
        requested_scopes=("portfolio:read", "portfolio:write"),
        reason_code="role_change",
        idempotency_key="invalid-signature-preserves-request",
    )
    valid = _signed_identity_approval(
        verifier,
        tenant_id=tenant_id,
        initiator_subject="security-admin",
        approver_subject="approval-admin",
        decision_sha256=request.decision_sha256,
        reason="role_change",
        now_ts=now_ts,
    )
    invalid = replace(valid, signature=b"invalid-signature")
    with pytest.raises(ApprovalDenied):
        store.approve_change(
            principal=approver, request_id=request.request_id,
            evidence=invalid,
        )
    with psycopg.connect(identity_database) as connection:
        assert connection.execute(
            "SELECT count(*) FROM nexora_private.identity_approval_nonces WHERE tenant_id=%s",
            (tenant_id,),
        ).fetchone()[0] == 0
        assert connection.execute(
            """SELECT status FROM nexora_private.identity_membership_change_requests
               WHERE tenant_id=%s AND request_id=%s""",
            (tenant_id, request.request_id),
        ).fetchone()[0] == "pending"
    assert store.approve_change(
        principal=approver, request_id=request.request_id,
        evidence=valid,
    ) is True


def test_postgres_identity_privileged_role_grant_requires_privileged_approver(identity_database):
    from nexora.security.postgres_identity_admin import PostgresIdentityAdminStore

    tenant_id, key_id, signing_key = _seed_tenant(
        identity_database,
        subject="target-user",
        role="analyst",
        scopes=("portfolio:read",),
        admin_scopes=("identity:membership:request",),
    )
    _insert_membership(
        identity_database,
        tenant_id=tenant_id,
        subject="approval-admin",
        role="tenant_admin",
        scopes=("identity:membership:approve", "identity:membership:approve_privileged"),
    )
    now_ts = int(datetime.now(timezone.utc).timestamp())
    verifier = _TestApprovalVerifier(b"ephemeral privileged-approval test key")
    store = PostgresIdentityAdminStore(
        pool=_ConnectionProvider(identity_database),
        tenant_context_signing_key=signing_key,
        tenant_context_key_id=key_id,
        approval_verifier=verifier,
    )
    initiator = _identity_principal(
        subject="security-admin", tenant_id=tenant_id,
        scopes=("identity:membership:request",), now_ts=now_ts,
    )
    request = store.request_change(
        principal=initiator,
        target_subject="target-user",
        action="change_permissions",
        expected_role="analyst",
        expected_scopes=("portfolio:read",),
        expected_status="active",
        requested_role="tenant_admin",
        requested_scopes=(
            "identity:membership:request",
            "identity:membership:approve",
            "identity:membership:approve_privileged",
            "identity:membership:suspend",
        ),
        reason_code="role_change",
        idempotency_key="privileged-role-grant",
    )
    evidence = _signed_identity_approval(
        verifier,
        tenant_id=tenant_id,
        initiator_subject="security-admin",
        approver_subject="approval-admin",
        decision_sha256=request.decision_sha256,
        reason="role_change",
        now_ts=now_ts,
    )
    ordinary_approver = _identity_principal(
        subject="approval-admin", tenant_id=tenant_id,
        scopes=("identity:membership:approve",), now_ts=now_ts,
    )
    with pytest.raises(PermissionError):
        store.approve_change(
            principal=ordinary_approver, request_id=request.request_id,
            evidence=evidence,
        )
    privileged_approver = _identity_principal(
        subject="approval-admin", tenant_id=tenant_id,
        scopes=("identity:membership:approve", "identity:membership:approve_privileged"),
        now_ts=now_ts,
    )
    assert store.approve_change(
        principal=privileged_approver, request_id=request.request_id,
        evidence=evidence,
    ) is True


def test_postgres_identity_approval_nonce_is_one_time_and_tenant_scoped(identity_database):
    import psycopg
    from datetime import timedelta
    from uuid import uuid4
    from nexora.security.tenant_context import establish_tenant_context

    tenant_id, key_id, signing_key = _seed_tenant(
        identity_database,
        subject="target-user",
        role="analyst",
        scopes=("portfolio:read",),
        admin_scopes=("identity:membership:request", "identity:membership:approve"),
    )
    now = datetime.now(timezone.utc)
    nonce = str(uuid4())
    decision_hash = hashlib.sha256(b"nonce replay test").hexdigest()
    expiry = now + timedelta(minutes=5)
    with psycopg.connect(identity_database) as connection:
        with connection.transaction():
            connection.execute("SET LOCAL ROLE nexora_api_runtime")
            establish_tenant_context(
                connection,
                tenant_id=str(tenant_id),
                subject_id="security-admin",
                scopes=("identity:membership:approve",),
                signing_key=signing_key,
                key_id=key_id,
            )
            first = connection.execute(
                "SELECT nexora_private.consume_identity_approval_nonce(%s,%s,%s)",
                (nonce, expiry, decision_hash),
            ).fetchone()[0]
            second = connection.execute(
                "SELECT nexora_private.consume_identity_approval_nonce(%s,%s,%s)",
                (nonce, expiry, decision_hash),
            ).fetchone()[0]
            assert first is True
            assert second is False
    with psycopg.connect(identity_database) as connection:
        assert connection.execute(
            """SELECT count(*) FROM nexora_private.identity_approval_nonces
               WHERE tenant_id=%s AND nonce=%s""",
            (tenant_id, nonce),
        ).fetchone()[0] == 1


def test_postgres_identity_admin_rejects_duplicate_and_invalid_scopes(identity_database):
    from nexora.security.postgres_identity_admin import PostgresIdentityAdminStore

    tenant_id, key_id, signing_key = _seed_tenant(
        identity_database,
        subject="target-user",
        role="analyst",
        scopes=("portfolio:read",),
        admin_scopes=("identity:membership:request",),
    )
    now_ts = int(datetime.now(timezone.utc).timestamp())
    verifier = _TestApprovalVerifier(b"ephemeral scope-validation test key")
    store = PostgresIdentityAdminStore(
        pool=_ConnectionProvider(identity_database),
        tenant_context_signing_key=signing_key,
        tenant_context_key_id=key_id,
        approval_verifier=verifier,
    )
    initiator = _identity_principal(
        subject="security-admin", tenant_id=tenant_id,
        scopes=("identity:membership:request",), now_ts=now_ts,
    )
    common = dict(
        principal=initiator,
        target_subject="target-user",
        action="change_permissions",
        expected_role="analyst",
        expected_scopes=("portfolio:read",),
        expected_status="active",
        requested_role="portfolio_manager",
        requested_scopes=("portfolio:read", "portfolio:write"),
        reason_code="role_change",
        idempotency_key="scope-validation",
    )
    with pytest.raises(ValueError):
        store.request_change(**{**common, "expected_scopes": ("portfolio:read", "portfolio:read")})
    with pytest.raises(ValueError):
        store.request_change(**{**common, "requested_scopes": ("portfolio:read", "bad scope")})


def test_postgres_identity_admin_idempotent_retry_returns_original_expiry(identity_database):
    from nexora.security.postgres_identity_admin import PostgresIdentityAdminStore

    tenant_id, key_id, signing_key = _seed_tenant(
        identity_database,
        subject="target-user",
        role="analyst",
        scopes=("portfolio:read",),
        admin_scopes=("identity:membership:request",),
    )
    now_ts = int(datetime.now(timezone.utc).timestamp())
    clock_value = [now_ts]
    verifier = _TestApprovalVerifier(b"ephemeral stable-idempotency test key")
    store = PostgresIdentityAdminStore(
        pool=_ConnectionProvider(identity_database),
        tenant_context_signing_key=signing_key,
        tenant_context_key_id=key_id,
        approval_verifier=verifier,
        clock=lambda: clock_value[0],
    )
    first_principal = _identity_principal(
        subject="security-admin", tenant_id=tenant_id,
        scopes=("identity:membership:request",), now_ts=now_ts,
    )
    kwargs = dict(
        target_subject="target-user",
        action="change_permissions",
        expected_role="analyst",
        expected_scopes=("portfolio:read",),
        expected_status="active",
        requested_role="portfolio_manager",
        requested_scopes=("portfolio:read", "portfolio:write"),
        reason_code="role_change",
        idempotency_key="stable-expiry-idempotency",
    )
    first = store.request_change(principal=first_principal, **kwargs)
    clock_value[0] = now_ts + 600
    retry_principal = _identity_principal(
        subject="security-admin", tenant_id=tenant_id,
        scopes=("identity:membership:request",), now_ts=clock_value[0],
    )
    second = store.request_change(principal=retry_principal, **kwargs)
    assert second.request_id == first.request_id
    assert second.expires_at == first.expires_at
    assert second.status == "pending"


def test_postgres_identity_admin_rechecks_approver_scopes_at_database_boundary(identity_database):
    import psycopg
    from nexora.security.approval import ApprovalDenied
    from nexora.security.postgres_identity_admin import PostgresIdentityAdminStore

    tenant_id, key_id, signing_key = _seed_tenant(
        identity_database,
        subject="target-user",
        role="analyst",
        scopes=("portfolio:read",),
        admin_scopes=("identity:membership:request",),
    )
    _insert_membership(
        identity_database,
        tenant_id=tenant_id,
        subject="approval-admin",
        role="tenant_admin",
        scopes=("identity:membership:approve",),
    )
    now_ts = int(datetime.now(timezone.utc).timestamp())
    verifier = _TestApprovalVerifier(b"ephemeral stale-approver-scope test key")
    store = PostgresIdentityAdminStore(
        pool=_ConnectionProvider(identity_database),
        tenant_context_signing_key=signing_key,
        tenant_context_key_id=key_id,
        approval_verifier=verifier,
    )
    initiator = _identity_principal(
        subject="security-admin", tenant_id=tenant_id,
        scopes=("identity:membership:request",), now_ts=now_ts,
    )
    request = store.request_change(
        principal=initiator,
        target_subject="target-user",
        action="change_permissions",
        expected_role="analyst",
        expected_scopes=("portfolio:read",),
        expected_status="active",
        requested_role="portfolio_manager",
        requested_scopes=("portfolio:read", "portfolio:write"),
        reason_code="role_change",
        idempotency_key="stale-approver-scope",
    )
    evidence = _signed_identity_approval(
        verifier,
        tenant_id=tenant_id,
        initiator_subject="security-admin",
        approver_subject="approval-admin",
        decision_sha256=request.decision_sha256,
        reason="role_change",
        now_ts=now_ts,
    )
    with psycopg.connect(identity_database, autocommit=True) as connection:
        connection.execute(
            """UPDATE nexora.tenant_memberships SET scopes='{}'
               WHERE tenant_id=%s AND subject_id='approval-admin'""",
            (tenant_id,),
        )
    stale_principal = _identity_principal(
        subject="approval-admin", tenant_id=tenant_id,
        scopes=("identity:membership:approve",), now_ts=now_ts,
    )
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        store.approve_change(
            principal=stale_principal, request_id=request.request_id,
            evidence=evidence,
        )
    with psycopg.connect(identity_database) as connection:
        assert connection.execute(
            "SELECT count(*) FROM nexora_private.identity_approval_nonces WHERE tenant_id=%s",
            (tenant_id,),
        ).fetchone()[0] == 0


def test_postgres_identity_admin_requires_initiator_to_remain_authorized_until_apply(identity_database):
    import psycopg
    from nexora.security.postgres_identity_admin import PostgresIdentityAdminStore

    tenant_id, key_id, signing_key = _seed_tenant(
        identity_database,
        subject="target-user",
        role="analyst",
        scopes=("portfolio:read",),
        admin_scopes=("identity:membership:request",),
    )
    _insert_membership(
        identity_database,
        tenant_id=tenant_id,
        subject="approval-admin",
        role="tenant_admin",
        scopes=("identity:membership:approve",),
    )
    now_ts = int(datetime.now(timezone.utc).timestamp())
    verifier = _TestApprovalVerifier(b"ephemeral initiator-offboarding test key")
    store = PostgresIdentityAdminStore(
        pool=_ConnectionProvider(identity_database),
        tenant_context_signing_key=signing_key,
        tenant_context_key_id=key_id,
        approval_verifier=verifier,
    )
    initiator = _identity_principal(
        subject="security-admin", tenant_id=tenant_id,
        scopes=("identity:membership:request",), now_ts=now_ts,
    )
    approver = _identity_principal(
        subject="approval-admin", tenant_id=tenant_id,
        scopes=("identity:membership:approve",), now_ts=now_ts,
    )
    request = store.request_change(
        principal=initiator,
        target_subject="target-user",
        action="change_permissions",
        expected_role="analyst",
        expected_scopes=("portfolio:read",),
        expected_status="active",
        requested_role="portfolio_manager",
        requested_scopes=("portfolio:read", "portfolio:write"),
        reason_code="role_change",
        idempotency_key="initiator-offboarded-before-approval",
    )
    evidence = _signed_identity_approval(
        verifier,
        tenant_id=tenant_id,
        initiator_subject="security-admin",
        approver_subject="approval-admin",
        decision_sha256=request.decision_sha256,
        reason="role_change",
        now_ts=now_ts,
    )
    with psycopg.connect(identity_database, autocommit=True) as connection:
        connection.execute(
            """UPDATE nexora.tenant_memberships SET status='disabled'
               WHERE tenant_id=%s AND subject_id='security-admin'""",
            (tenant_id,),
        )
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        store.approve_change(
            principal=approver, request_id=request.request_id,
            evidence=evidence,
        )
    with psycopg.connect(identity_database) as connection:
        assert connection.execute(
            "SELECT count(*) FROM nexora_private.identity_approval_nonces WHERE tenant_id=%s",
            (tenant_id,),
        ).fetchone()[0] == 0
        assert connection.execute(
            """SELECT status FROM nexora_private.identity_membership_change_requests
               WHERE tenant_id=%s AND request_id=%s""",
            (tenant_id, request.request_id),
        ).fetchone()[0] == "pending"


def test_postgres_identity_admin_does_not_trust_legacy_tenant_guc(identity_database):
    import psycopg
    from uuid import uuid4

    tenant_id, _, _ = _seed_tenant(
        identity_database,
        subject="target-user",
        role="analyst",
        scopes=("portfolio:read",),
        admin_scopes=("identity:membership:request", "identity:membership:approve"),
    )
    with psycopg.connect(identity_database) as connection:
        with connection.transaction():
            connection.execute("SET LOCAL ROLE nexora_api_runtime")
            connection.execute(
                "SELECT set_config('nexora.tenant_id', %s, true)",
                (str(tenant_id),),
            )
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                connection.execute(
                    "SELECT * FROM nexora_private.get_identity_membership_change_request(%s)",
                    (uuid4(),),
                ).fetchall()


def test_postgres_identity_admin_database_rejects_global_revocation_scope_grant(identity_database):
    import psycopg
    from datetime import timedelta
    from nexora.security.tenant_context import establish_tenant_context

    tenant_id, key_id, signing_key = _seed_tenant(
        identity_database,
        subject="target-user",
        role="analyst",
        scopes=("portfolio:read",),
        admin_scopes=("identity:membership:request",),
    )
    now = datetime.now(timezone.utc)
    decision_hash = hashlib.sha256(b"forbidden global revocation scope grant").hexdigest()
    with psycopg.connect(identity_database) as connection:
        with connection.transaction():
            connection.execute("SET LOCAL ROLE nexora_api_runtime")
            establish_tenant_context(
                connection,
                tenant_id=str(tenant_id),
                subject_id="security-admin",
                scopes=("identity:membership:request",),
                signing_key=signing_key,
                key_id=key_id,
            )
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                connection.execute(
                    """SELECT nexora_private.request_identity_membership_change(
                       %s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (
                        "target-user", "change_permissions", "analyst",
                        ["portfolio:read"], "active", "tenant_admin",
                        ["identity:session:revoke"], "role_change", None,
                        "forbidden-global-revoke", decision_hash,
                        now + timedelta(hours=1),
                    ),
                )
