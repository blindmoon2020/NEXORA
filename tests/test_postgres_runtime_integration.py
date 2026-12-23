"""Real PostgreSQL runtime-boundary acceptance tests.

These tests use the ephemeral PostgreSQL 16 service in GitHub Actions. They
exercise signed transaction-bound tenant identity and resource settings on a real pooled connection,
including rollback and connection reuse; they do not certify a production
network, TLS endpoint, or managed database deployment.
"""
from __future__ import annotations

import hashlib
import os

import pytest

from nexora.security.identity import (
    AuthenticationBoundary,
    TenantMembership,
    VerifiedTokenClaims,
)
from nexora.storage.postgres import PostgresTenantDatabase


TEST_CONTEXT_KEY = bytes.fromhex('11' * 32)
TEST_CONTEXT_KEY_ID = 'runtime-test-v1'


def _tenant_test_key(tenant_id):
    return hashlib.sha256(TEST_CONTEXT_KEY + tenant_id.encode("utf-8")).digest()
RUNTIME_TENANT_ID = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"


class _Verifier:
    def verify(self, token, *, issuer, audience, now_ts):
        assert token == "runtime-test-token"
        return VerifiedTokenClaims(
            subject="runtime-test-user",
            issuer=issuer,
            audiences=(audience,),
            issued_at=now_ts - 1,
            not_before=now_ts - 1,
            expires_at=now_ts + 300,
            token_id="runtime-test-token-id",
        )


class _Memberships:
    def get_membership(self, *, subject, tenant_id):
        if subject != "runtime-test-user" or tenant_id != RUNTIME_TENANT_ID:
            return None
        return TenantMembership(
            subject=subject,
            tenant_id=tenant_id,
            roles=frozenset({"analyst"}),
            scopes=frozenset({"portfolio:read", "investor_consent:record", "investor_consent:read"}),
            active=True,
        )


@pytest.fixture
def real_postgres_tenant_database():
    dsn = os.getenv("NEXORA_TEST_POSTGRES_DSN")
    if not dsn:
        pytest.skip("NEXORA_TEST_POSTGRES_DSN is not configured")
    psycopg = pytest.importorskip("psycopg")
    pool_module = pytest.importorskip("psycopg_pool")
    # Keep one physical connection so the test proves that transaction-local
    # state is cleared before the same pooled connection is checked out again.
    pool = pool_module.ConnectionPool(
        conninfo=dsn,
        min_size=1,
        max_size=1,
        timeout=3.0,
        max_waiting=1,
        open=True,
    )
    pool.wait(timeout=10.0)
    with pool.connection() as connection:
        with connection.transaction():
            connection.execute(
                """INSERT INTO nexora.tenants
                   (tenant_id,tenant_key,display_name,territory_code)
                   VALUES (%s,'runtime-test-tenant','Runtime Test Tenant','DE')
                   ON CONFLICT (tenant_id) DO NOTHING""",
                (RUNTIME_TENANT_ID,),
            )
            connection.execute(
                """INSERT INTO nexora_private.tenant_context_keys
                   (key_id,tenant_id,secret,active,revoked_at)
                   VALUES (%s,%s,%s,true,NULL)
                   ON CONFLICT (key_id,tenant_id) DO UPDATE
                   SET secret=EXCLUDED.secret,active=true,revoked_at=NULL""",
                (TEST_CONTEXT_KEY_ID, RUNTIME_TENANT_ID, _tenant_test_key(RUNTIME_TENANT_ID)),
            )
    auth = AuthenticationBoundary(
        verifier=_Verifier(),
        memberships=_Memberships(),
        issuer="https://issuer.example",
        revocations=NeverRevoked(),
        audience="nexora-api",
    )
    database = PostgresTenantDatabase(
        pool=pool,
        authentication=auth,
        tenant_context_signing_key=TEST_CONTEXT_KEY,
        tenant_context_key_id=TEST_CONTEXT_KEY_ID,
        statement_timeout_ms=4321,
        lock_timeout_ms=321,
        idle_transaction_timeout_ms=2345,
    )
    try:
        yield database
    finally:
        database.close()


def test_real_postgres_applies_tenant_and_resource_limits_transaction_locally(
    real_postgres_tenant_database,
):
    database = real_postgres_tenant_database
    with database.tenant_transaction(
        bearer_token="runtime-test-token",
        requested_tenant_id=RUNTIME_TENANT_ID,
        now_ts=1_800_000_000,
    ) as (connection, principal):
        assert principal.tenant_id == RUNTIME_TENANT_ID
        row = connection.execute(
            """
            SELECT current_setting('nexora.tenant_id', true),
                   nexora_private.current_tenant_id(),
                   nexora_private.current_subject_id(),
                   nexora_private.current_has_scope('portfolio:read'),
                   nexora_private.current_has_scope('outbox:quarantine:release'),
                   current_setting('statement_timeout'),
                   current_setting('lock_timeout'),
                   current_setting('idle_in_transaction_session_timeout')
            """
        ).fetchone()
        assert row == (
            RUNTIME_TENANT_ID, RUNTIME_TENANT_ID, "runtime-test-user",
            True, False, "4321ms", "321ms", "2345ms",
        )


def test_real_postgres_clears_tenant_and_timeout_context_after_rollback_and_reuse(
    real_postgres_tenant_database,
):
    database = real_postgres_tenant_database
    with pytest.raises(RuntimeError, match="force rollback"):
        with database.tenant_transaction(
            bearer_token="runtime-test-token",
            requested_tenant_id=RUNTIME_TENANT_ID,
            now_ts=1_800_000_000,
        ) as (connection, _):
            connection.execute("SELECT 1")
            raise RuntimeError("force rollback")

    # Re-check the same physical pooled connection outside a transaction.
    # SET LOCAL values must have been rolled back rather than leaking to the
    # next borrower of that connection.
    with database._pool.connection() as connection:
        row = connection.execute(
            """
            SELECT current_setting('nexora.tenant_id', true),
                   current_setting('statement_timeout'),
                   current_setting('lock_timeout'),
                   current_setting('idle_in_transaction_session_timeout'),
                   current_setting('nexora.tenant_assertion', true),
                   current_setting('nexora.tenant_signature', true)
            """
        ).fetchone()
        assert row[0] != "runtime-tenant"
        assert row[1] == "0"
        assert row[2:4] == ("0", "0")
        assert row[4] in (None, "")
        assert row[5] in (None, "")


def test_real_postgres_mutable_custom_guc_cannot_change_authenticated_tenant(
    real_postgres_tenant_database,
):
    database = real_postgres_tenant_database
    with database.tenant_transaction(
        bearer_token="runtime-test-token",
        requested_tenant_id=RUNTIME_TENANT_ID,
        now_ts=1_800_000_000,
    ) as (connection, _):
        connection.execute(
            "SELECT set_config('nexora.tenant_id', %s, true)",
            ("bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",),
        )
        assert connection.execute(
            "SELECT current_setting('nexora.tenant_id',true), "
            "nexora_private.current_tenant_id()"
        ).fetchone() == (
            "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb", RUNTIME_TENANT_ID
        )


def test_real_postgres_rejects_wrong_tenant_context_signing_key(
    real_postgres_tenant_database,
):
    from nexora.security.tenant_context import establish_tenant_context

    database = real_postgres_tenant_database
    with database._pool.connection() as connection:
        with pytest.raises(Exception, match="signature is invalid"):
            with connection.transaction():
                establish_tenant_context(
                    connection,
                    tenant_id=RUNTIME_TENANT_ID,
                    subject_id="runtime-test-user",
                    signing_key=bytes.fromhex("22" * 32),
                    key_id=TEST_CONTEXT_KEY_ID,
                )


def test_real_postgres_rejects_replay_of_context_from_prior_transaction(
    real_postgres_tenant_database,
):
    from nexora.security.tenant_context import establish_tenant_context

    database = real_postgres_tenant_database
    with database._pool.connection() as connection:
        with connection.transaction():
            original = establish_tenant_context(
                connection,
                tenant_id=RUNTIME_TENANT_ID,
                subject_id="runtime-test-user",
                signing_key=_tenant_test_key(RUNTIME_TENANT_ID),
                key_id=TEST_CONTEXT_KEY_ID,
            )
        assert connection.execute(
            "SELECT nexora_private.current_tenant_id()"
        ).fetchone() == (None,)
        with pytest.raises(Exception, match="not bound to this transaction"):
            with connection.transaction():
                connection.execute(
                    """SELECT nexora_private.establish_tenant_context(
                           %s::text,%s,%s::text[],%s,%s::xid8,%s,%s::uuid,%s,%s
                       )""",
                    (
                        original.tenant_id, original.subject_id, list(original.scopes),
                        original.backend_pid, original.transaction_id,
                        original.issued_at_ms, original.nonce,
                        original.key_id, original.signature_hex,
                    ),
                )


def test_real_postgres_tenant_context_key_rotation_and_revocation(
    real_postgres_tenant_database,
):
    from nexora.security.tenant_context import establish_tenant_context

    database = real_postgres_tenant_database
    rotated_key = bytes.fromhex("55" * 32)
    rotated_key_id = "runtime-test-v2"
    with database._pool.connection() as connection:
        with connection.transaction():
            connection.execute(
                """INSERT INTO nexora_private.tenant_context_keys
                   (key_id,tenant_id,secret,active,revoked_at) VALUES (%s,%s,%s,true,NULL)""",
                (rotated_key_id, RUNTIME_TENANT_ID, rotated_key),
            )
        with connection.transaction():
            establish_tenant_context(
                connection,
                tenant_id=RUNTIME_TENANT_ID,
                subject_id="runtime-test-user",
                scopes=("portfolio:read",),
                signing_key=rotated_key,
                key_id=rotated_key_id,
            )
            assert connection.execute(
                "SELECT nexora_private.current_has_scope('portfolio:read')"
            ).fetchone() == (True,)
        with connection.transaction():
            connection.execute(
                """UPDATE nexora_private.tenant_context_keys
                   SET active=false,revoked_at=clock_timestamp()
                   WHERE key_id=%s AND tenant_id=%s""",
                (TEST_CONTEXT_KEY_ID, RUNTIME_TENANT_ID),
            )
        with pytest.raises(Exception, match="signing key is unavailable"):
            with connection.transaction():
                establish_tenant_context(
                    connection,
                    tenant_id=RUNTIME_TENANT_ID,
                    subject_id="runtime-test-user",
                    signing_key=_tenant_test_key(RUNTIME_TENANT_ID),
                    key_id=TEST_CONTEXT_KEY_ID,
                )


@pytest.mark.parametrize("null_field", ["backend_pid", "transaction_id", "issued_at_ms"])
def test_real_postgres_rejects_null_tenant_assertion_fields(
    real_postgres_tenant_database, null_field,
):
    from uuid import uuid4

    database = real_postgres_tenant_database
    with database._pool.connection() as connection:
        with pytest.raises(Exception, match="invalid tenant context assertion"):
            with connection.transaction():
                backend_pid, transaction_id = connection.execute(
                    "SELECT pg_backend_pid(),pg_current_xact_id()::text"
                ).fetchone()
                values = {
                    "backend_pid": backend_pid,
                    "transaction_id": transaction_id,
                    "issued_at_ms": 1,
                }
                values[null_field] = None
                connection.execute(
                    """SELECT nexora_private.establish_tenant_context(
                           %s::text,%s,%s::text[],%s,%s::xid8,%s,%s::uuid,%s,%s
                       )""",
                    (
                        RUNTIME_TENANT_ID, "runtime-test-user", [],
                        values["backend_pid"], values["transaction_id"],
                        values["issued_at_ms"], str(uuid4()), TEST_CONTEXT_KEY_ID,
                        "0" * 64,
                    ),
                )


def test_completed_transaction_contexts_are_pruned_on_subsequent_establishment(
    real_postgres_tenant_database,
):
    from nexora.security.tenant_context import establish_tenant_context

    database = real_postgres_tenant_database
    with database._pool.connection() as connection:
        with connection.transaction():
            first = establish_tenant_context(
                connection,
                tenant_id=RUNTIME_TENANT_ID,
                subject_id="context-prune-test",
                signing_key=_tenant_test_key(RUNTIME_TENANT_ID),
                key_id=TEST_CONTEXT_KEY_ID,
            )
        with connection.transaction():
            establish_tenant_context(
                connection,
                tenant_id=RUNTIME_TENANT_ID,
                subject_id="context-prune-test",
                signing_key=_tenant_test_key(RUNTIME_TENANT_ID),
                key_id=TEST_CONTEXT_KEY_ID,
            )
            stale_count = connection.execute(
                """SELECT count(*) FROM nexora_private.tenant_contexts
                   WHERE backend_pid=%s AND transaction_id=%s::xid8""",
                (first.backend_pid, first.transaction_id),
            ).fetchone()[0]
            assert stale_count == 0


def test_signed_tenant_context_works_in_repeatable_read_read_only_transaction(
    real_postgres_tenant_database,
):
    psycopg = pytest.importorskip("psycopg")
    from nexora.security.tenant_context import (
        current_has_scope, current_subject_id, current_tenant_id,
        establish_tenant_context,
    )

    database = real_postgres_tenant_database
    with database._pool.connection() as connection:
        with connection.transaction():
            connection.execute(
                "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"
            )
            context = establish_tenant_context(
                connection,
                tenant_id=RUNTIME_TENANT_ID,
                subject_id="readonly-restore-verifier",
                signing_key=_tenant_test_key(RUNTIME_TENANT_ID),
                key_id=TEST_CONTEXT_KEY_ID,
                scopes=("backup:verify",),
            )
            assert current_tenant_id(connection) == RUNTIME_TENANT_ID
            assert current_subject_id(connection) == "readonly-restore-verifier"
            assert current_has_scope(connection, "backup:verify") is True
            assert context.transaction_id
            signed_assertion = connection.execute(
                "SELECT current_setting('nexora.tenant_assertion'),current_setting('nexora.tenant_signature')"
            ).fetchone()
            with pytest.raises(psycopg.Error) as repeated_context:
                with connection.transaction():
                    establish_tenant_context(
                        connection,
                        tenant_id=RUNTIME_TENANT_ID,
                        subject_id="readonly-restore-verifier",
                        signing_key=_tenant_test_key(RUNTIME_TENANT_ID),
                        key_id=TEST_CONTEXT_KEY_ID,
                        scopes=("backup:verify",),
                    )
            assert repeated_context.value.sqlstate == "25001"
            connection.execute(
                "SELECT set_config('nexora.tenant_assertion',%s,true)",
                ("Zm9yZ2VkLXRlbmFudC1jb250ZXh0",),
            )
            connection.execute(
                "SELECT set_config('nexora.tenant_signature',%s,true)",
                ("0" * 64,),
            )
            assert current_tenant_id(connection) is None
            assert current_has_scope(connection, "backup:verify") is False
        with connection.transaction():
            assert current_tenant_id(connection) is None
            assert current_subject_id(connection) is None
            assert current_has_scope(connection, "backup:verify") is False
            connection.execute(
                "SELECT set_config('nexora.tenant_assertion',%s,true)",
                (signed_assertion[0],),
            )
            connection.execute(
                "SELECT set_config('nexora.tenant_signature',%s,true)",
                (signed_assertion[1],),
            )
            assert current_tenant_id(connection) is None
            assert current_has_scope(connection, "backup:verify") is False


def test_read_only_tenant_context_cannot_be_replaced_after_caller_clears_gucs(
    real_postgres_tenant_database,
):
    import psycopg
    from nexora.security.tenant_context import (
        current_has_scope, current_tenant_id, establish_tenant_context,
    )

    database = real_postgres_tenant_database
    tenant_a = RUNTIME_TENANT_ID
    tenant_b = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
    with database._pool.connection() as connection:
        with connection.transaction():
            connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            establish_tenant_context(
                connection,
                tenant_id=tenant_a,
                subject_id="readonly-snapshot-verifier",
                scopes=("backup:verify",),
                signing_key=_tenant_test_key(RUNTIME_TENANT_ID),
                key_id=TEST_CONTEXT_KEY_ID,
            )
            original_assertion, original_signature = connection.execute(
                "SELECT current_setting('nexora.tenant_assertion'),"
                "current_setting('nexora.tenant_signature')"
            ).fetchone()
            assert current_tenant_id(connection) == tenant_a
            assert current_has_scope(connection, "backup:verify") is True

            # A caller can change custom GUCs, but cannot release a transaction
            # advisory lock. A second valid signed assertion must still be rejected.
            connection.execute(
                "SELECT set_config('nexora.tenant_assertion','',true)"
            )
            connection.execute(
                "SELECT set_config('nexora.tenant_signature','',true)"
            )
            with pytest.raises(psycopg.Error) as repeated:
                with connection.transaction():
                    establish_tenant_context(
                        connection,
                        tenant_id=tenant_b,
                        subject_id="attacker-selected-subject",
                        scopes=("tenant:admin",),
                        signing_key=_tenant_test_key(tenant_b),
                        key_id=TEST_CONTEXT_KEY_ID,
                    )
            assert repeated.value.sqlstate == "25001"
            assert current_tenant_id(connection) is None
            assert current_has_scope(connection, "tenant:admin") is False

            # Restoring the original assertion restores only the original context.
            connection.execute(
                "SELECT set_config('nexora.tenant_assertion',%s,true)",
                (original_assertion,),
            )
            connection.execute(
                "SELECT set_config('nexora.tenant_signature',%s,true)",
                (original_signature,),
            )
            assert current_tenant_id(connection) == tenant_a
            assert current_has_scope(connection, "backup:verify") is True
            assert current_has_scope(connection, "tenant:admin") is False


class NeverRevoked:
    def is_revoked(self, *, issuer: str, token_id: str) -> bool:
        return False


def test_real_postgres_consent_grant_withdrawal_and_audit_are_transactional(
    real_postgres_tenant_database,
):
    from datetime import datetime, timezone
    from uuid import uuid4

    from nexora.portfolio.consent import (
        ConsentDecision,
        ConsentPurpose,
        PostgresConsentStore,
        SuitabilityPolicyReference,
    )

    class PolicyRegistry:
        def resolve(self, *, purpose, version):
            if version != "runtime-suitability-v1":
                return None
            return SuitabilityPolicyReference(
                purpose=purpose, version=version, sha256="a" * 64, approved=True
            )

    database = real_postgres_tenant_database
    store = PostgresConsentStore(database, policy_registry=PolicyRegistry())
    now_ts = int(datetime.now(timezone.utc).timestamp())
    correlation_id = f"runtime-consent-{uuid4()}"
    common = dict(
        bearer_token="runtime-test-token",
        tenant_id=RUNTIME_TENANT_ID,
        subject_id="runtime-test-user",
        purpose=ConsentPurpose.SUITABILITY_ASSESSMENT,
        policy_version="runtime-suitability-v1",
        policy_sha256="a" * 64,
        locale="en-GB",
        capture_method="web",
        expires_at_ts=now_ts + 3600,
        correlation_id=correlation_id,
        now_ts=now_ts,
    )

    grant_id = store.record(
        **common, decision=ConsentDecision.GRANTED
    )
    assert grant_id is not None
    assert store.has_active_consent(
        bearer_token="runtime-test-token",
        tenant_id=RUNTIME_TENANT_ID,
        subject_id="runtime-test-user",
        purpose=ConsentPurpose.SUITABILITY_ASSESSMENT,
        policy_version="runtime-suitability-v1",
        policy_sha256="a" * 64,
        now_ts=now_ts,
    ) is True

    withdrawal_id = store.record(
        **common, decision=ConsentDecision.WITHDRAWN
    )
    assert withdrawal_id != grant_id
    assert store.has_active_consent(
        bearer_token="runtime-test-token",
        tenant_id=RUNTIME_TENANT_ID,
        subject_id="runtime-test-user",
        purpose=ConsentPurpose.SUITABILITY_ASSESSMENT,
        policy_version="runtime-suitability-v1",
        policy_sha256="a" * 64,
        now_ts=now_ts,
    ) is False

    with database.tenant_transaction(
        bearer_token="runtime-test-token",
        requested_tenant_id=RUNTIME_TENANT_ID,
        now_ts=now_ts,
    ) as (connection, _):
        assert connection.execute(
            """SELECT count(*) FROM nexora.investor_consent_events
               WHERE tenant_id=%s AND subject_id=%s AND correlation_id=%s""",
            (RUNTIME_TENANT_ID, "runtime-test-user", correlation_id),
        ).fetchone() == (2,)
        assert connection.execute(
            """SELECT count(*) FROM nexora.audit_events
               WHERE tenant_id=%s AND correlation_id=%s
                 AND event_type IN ('investor_consent.granted','investor_consent.withdrawn')""",
            (RUNTIME_TENANT_ID, correlation_id),
        ).fetchone() == (2,)
        evidence = connection.execute(
            """SELECT count(*),count(DISTINCT evidence_sha256)
               FROM nexora.investor_consent_events
               WHERE tenant_id=%s AND correlation_id=%s
                 AND evidence_sha256 ~ '^[0-9a-f]{64}""",
            (RUNTIME_TENANT_ID, correlation_id),
        ).fetchone()
        assert evidence == (2, 2)
