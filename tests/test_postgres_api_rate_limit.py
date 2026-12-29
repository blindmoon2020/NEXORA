"""PostgreSQL 16 integration tests for signed tenant-scoped API quotas."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import uuid

import pytest

psycopg = pytest.importorskip("psycopg")
pool_module = pytest.importorskip("psycopg_pool")

from nexora.api_rate_limit_postgres import PostgresAtomicWindowStore
from nexora.api_security import RateLimitPolicy
from nexora.security.tenant_context import establish_tenant_context


DSN = os.getenv("NEXORA_TEST_POSTGRES_DSN")
pytestmark = pytest.mark.skipif(not DSN, reason="NEXORA_TEST_POSTGRES_DSN is not configured")
CONTEXT_KEY = bytes.fromhex("66" * 32)
CONTEXT_KEY_ID = "api-rate-limit-test-v1"


@pytest.fixture(scope="module")
def api_database_dsn():
    from psycopg import sql
    from psycopg.conninfo import make_conninfo

    database_name = f"nexora_api_rate_limit_{uuid.uuid4().hex[:16]}"
    admin = psycopg.connect(DSN, autocommit=True)
    try:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database_name)))
        isolated_dsn = make_conninfo(DSN, dbname=database_name)
        with psycopg.connect(isolated_dsn, autocommit=True) as database:
            for migration in sorted(Path("db/postgresql").glob("*.sql")):
                database.execute(migration.read_text(encoding="utf-8"))
            database.execute(Path("ops/staging/free/worker-roles.sql").read_text(encoding="utf-8"))
            database.execute("""
                DO $api_test_role$
                BEGIN
                    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='nexora_api_ci') THEN
                        CREATE ROLE nexora_api_ci LOGIN PASSWORD 'nexora-api-ci-only'
                            NOSUPERUSER NOBYPASSRLS NOINHERIT NOCREATEDB NOCREATEROLE NOREPLICATION;
                    ELSE
                        ALTER ROLE nexora_api_ci LOGIN PASSWORD 'nexora-api-ci-only'
                            NOSUPERUSER NOBYPASSRLS NOINHERIT NOCREATEDB NOCREATEROLE NOREPLICATION;
                    END IF;
                END
                $api_test_role$
            """)
            database.execute("GRANT nexora_api_runtime TO nexora_api_ci")
            database.execute("""
                CREATE OR REPLACE FUNCTION public.nexora_api_test_provision_key()
                RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
                SET search_path=pg_catalog,nexora_private
                AS $test$
                BEGIN
                  INSERT INTO nexora_private.tenant_context_keys
                      (key_id,tenant_id,secret,active,revoked_at)
                  VALUES ('api-rate-limit-test-v1',NEW.tenant_id,public.digest(decode(repeat('66',32),'hex') || convert_to(NEW.tenant_id::text,'UTF8'),'sha256'),true,NULL)
                  ON CONFLICT (key_id,tenant_id) DO UPDATE
                     SET secret=EXCLUDED.secret,active=true,revoked_at=NULL;
                  RETURN NEW;
                END
                $test$;
                DROP TRIGGER IF EXISTS nexora_api_test_key ON nexora.tenants;
                CREATE TRIGGER nexora_api_test_key AFTER INSERT ON nexora.tenants
                FOR EACH ROW EXECUTE FUNCTION public.nexora_api_test_provision_key();
            """)
        yield isolated_dsn
    finally:
        admin.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname=%s",
            (database_name,),
        )
        admin.execute(sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(database_name)))
        admin.close()


@pytest.fixture(scope="module")
def api_pool(api_database_dsn):
    from psycopg.conninfo import make_conninfo

    api_dsn = make_conninfo(
        api_database_dsn, user="nexora_api_ci", password="nexora-api-ci-only"
    )

    def configure(connection):
        connection.execute("SET ROLE nexora_api_runtime")
        connection.commit()

    pool = pool_module.ConnectionPool(
        conninfo=api_dsn, min_size=1, max_size=3, timeout=5,
        configure=configure, open=True,
    )
    pool.wait(timeout=10)
    try:
        yield pool
    finally:
        pool.close()


@pytest.fixture
def rate_limit_store(api_pool):
    return PostgresAtomicWindowStore(
        pool=api_pool,
        tenant_context_signing_key=CONTEXT_KEY,
        tenant_context_key_id=CONTEXT_KEY_ID,
    )




def _create_tenant(tenant_id, dsn):
    with psycopg.connect(dsn, autocommit=True) as admin:
        admin.execute(
            """INSERT INTO nexora.tenants
               (tenant_id,tenant_key,display_name,territory_code)
               VALUES (%s,%s,'API Rate Limit Test Tenant','DE')
               ON CONFLICT (tenant_id) DO NOTHING""",
            (tenant_id, f"api-rate-limit-{tenant_id}"),
        )

def test_api_rate_limit_role_isolated_and_counter_is_atomic(rate_limit_store, api_pool, api_database_dsn):
    tenant_id = str(uuid.uuid4())
    _create_tenant(tenant_id, api_database_dsn)
    policy = RateLimitPolicy(requests=2, window_seconds=60)

    first = rate_limit_store.consume(tenant_id, 1_800_000_000, policy)
    second = rate_limit_store.consume(tenant_id, 1_800_000_001, policy)
    third = rate_limit_store.consume(tenant_id, 1_800_000_002, policy)

    assert first.allowed is True
    assert second.allowed is True
    assert third.allowed is False
    assert third.retry_after_seconds >= 1

    with api_pool.connection() as connection:
        assert connection.execute(
            "SELECT has_table_privilege(current_user,'nexora.tenant_rate_limits','UPDATE'), "
            "has_table_privilege(current_user,'nexora.transactional_outbox','SELECT')"
        ).fetchone() == (True, False)


def test_api_rate_limit_rls_ignores_mutable_tenant_guc(rate_limit_store, api_pool, api_database_dsn):
    tenant_a = str(uuid.uuid4())
    tenant_b = str(uuid.uuid4())
    _create_tenant(tenant_a, api_database_dsn)
    _create_tenant(tenant_b, api_database_dsn)
    policy = RateLimitPolicy(requests=10, window_seconds=60)
    rate_limit_store.consume(tenant_a, 1_800_000_000, policy)
    rate_limit_store.consume(tenant_b, 1_800_000_000, policy)

    with api_pool.connection() as connection:
        with connection.transaction():
            establish_tenant_context(
                connection,
                tenant_id=tenant_a,
                subject_id="nexora-api-rate-limiter",
                scopes=("api:rate-limit",),
                signing_key=hashlib.sha256(CONTEXT_KEY + tenant_a.encode("utf-8")).digest(),
                key_id=CONTEXT_KEY_ID,
            )
            connection.execute(
                "SELECT set_config('nexora.tenant_id',%s,true)", (tenant_b,)
            )
            rows = connection.execute(
                "SELECT tenant_id FROM nexora.tenant_rate_limits ORDER BY tenant_id"
            ).fetchall()
            assert rows == [(tenant_a,)]
            assert connection.execute(
                "SELECT nexora_private.current_tenant_id(), "
                "nexora_private.current_has_scope('api:rate-limit')"
            ).fetchone() == (tenant_a, True)


def test_api_rate_limit_role_has_no_bypass_or_unrelated_privileges(api_pool):
    with api_pool.connection() as connection:
        flags = connection.execute(
            "SELECT rolcanlogin,rolsuper,rolbypassrls,rolinherit,rolcreaterole,rolcreatedb,rolreplication "
            "FROM pg_roles WHERE rolname='nexora_api_runtime'"
        ).fetchone()
        assert flags == (False, False, False, False, False, False, False)
        assert connection.execute(
            "SELECT has_table_privilege('nexora_api_runtime','nexora.tenant_rate_limits','SELECT'), "
            "has_table_privilege('nexora_api_runtime','nexora.outbox_audit','INSERT'), "
            "has_table_privilege('nexora_api_runtime','nexora.transactional_outbox','UPDATE')"
        ).fetchone() == (True, False, False)


class _ApiTokenVerifier:
    def verify(self, token, *, issuer, audience, now_ts):
        from nexora.security.identity import VerifiedTokenClaims

        assert token == "stage5-api-token"
        return VerifiedTokenClaims(
            subject="stage5-api-subject",
            issuer=issuer,
            audiences=(audience,),
            issued_at=now_ts - 1,
            not_before=now_ts - 1,
            expires_at=now_ts + 300,
            token_id="stage5-api-jti",
        )


class _ApiMembershipStore:
    def get_membership(self, *, subject, tenant_id):
        from nexora.security.identity import TenantMembership

        if subject != "stage5-api-subject" or tenant_id != self.tenant_id:
            return None
        return TenantMembership(
            subject=subject,
            tenant_id=tenant_id,
            roles=frozenset({"api-client"}),
            scopes=frozenset({"api:rate-limit"}),
            active=True,
        )


def test_authenticated_application_boundary_enforces_rls_with_real_api_login(api_pool, rate_limit_store, api_database_dsn):
    from nexora.security.identity import AuthenticationBoundary
    from nexora.storage.postgres import PostgresTenantDatabase

    tenant_a = str(uuid.uuid4())
    tenant_b = str(uuid.uuid4())
    _create_tenant(tenant_a, api_database_dsn)
    _create_tenant(tenant_b, api_database_dsn)
    policy = RateLimitPolicy(requests=10, window_seconds=60)
    rate_limit_store.consume(tenant_a, 1_800_000_000, policy)
    rate_limit_store.consume(tenant_b, 1_800_000_000, policy)

    memberships = _ApiMembershipStore()
    memberships.tenant_id = tenant_a
    authentication = AuthenticationBoundary(
        verifier=_ApiTokenVerifier(),
        memberships=memberships,
        issuer="https://issuer.example",
        revocations=NeverRevoked(),
        audience="nexora-api",
    )
    database = PostgresTenantDatabase(
        pool=api_pool,
        authentication=authentication,
        tenant_context_signing_key=CONTEXT_KEY,
        tenant_context_key_id=CONTEXT_KEY_ID,
    )

    with api_pool.connection() as connection:
        assert connection.execute("SELECT session_user,current_user").fetchone() == (
            "nexora_api_ci", "nexora_api_runtime"
        )
        for index, statement in enumerate((
            "SET LOCAL ROLE nexora_security_owner",
            "SET SESSION AUTHORIZATION nexora_security_owner",
        )):
            savepoint = f"api_role_escalation_{index}"
            connection.execute(f"SAVEPOINT {savepoint}")
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                connection.execute(statement)
            connection.execute(f"ROLLBACK TO SAVEPOINT {savepoint}")
            connection.execute(f"RELEASE SAVEPOINT {savepoint}")

    with database.tenant_transaction(
        bearer_token="stage5-api-token",
        requested_tenant_id=tenant_a,
        now_ts=1_800_000_010,
    ) as (connection, principal):
        assert principal.subject == "stage5-api-subject"
        assert principal.tenant_id == tenant_a
        assert connection.execute(
            "SELECT session_user,current_user,effective_role.rolsuper,"
            "effective_role.rolbypassrls,effective_role.rolinherit "
            "FROM pg_roles AS login_role "
            "JOIN pg_roles AS effective_role ON effective_role.rolname=current_user "
            "WHERE login_role.rolname=session_user"
        ).fetchone() == ("nexora_api_ci", "nexora_api_runtime", False, False, False)

        connection.execute(
            "SELECT set_config('nexora.tenant_id',%s,true)", (tenant_b,)
        )
        visible = connection.execute(
            "SELECT tenant_id FROM nexora.tenant_rate_limits ORDER BY tenant_id"
        ).fetchall()
        assert visible == [(tenant_a,)]

        hidden_update = connection.execute(
            "UPDATE nexora.tenant_rate_limits SET request_count=99 WHERE tenant_id=%s",
            (tenant_b,),
        )
        assert hidden_update.rowcount == 0

        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            with connection.transaction():
                connection.execute(
                    """INSERT INTO nexora.tenant_rate_limits
                       (tenant_id,window_started_at,request_count,last_seen_at)
                       VALUES (%s,now(),1,now())""",
                    (tenant_b,),
                )

        assert connection.execute(
            "SELECT nexora_private.current_tenant_id(),"
            "nexora_private.current_subject_id(),"
            "nexora_private.current_has_scope('api:rate-limit')"
        ).fetchone() == (tenant_a, "stage5-api-subject", True)
        assertion_hex, signature_hex = connection.execute(
            "SELECT current_setting('nexora.tenant_assertion'),"
            "current_setting('nexora.tenant_signature')"
        ).fetchone()
        assertion_fields = bytes.fromhex(assertion_hex).decode("utf-8").split("\n")
        assert len(assertion_fields) == 8

        # Mutating the signed tenant or scope while retaining the signature must
        # fail closed at the database RLS helper, even though custom GUCs are mutable.
        for field_index, forged_value in (
            (0, tenant_b),
            (1, "attacker-subject"),
            (2, "api:rate-limit,tenant:admin"),
        ):
            forged_fields = list(assertion_fields)
            forged_fields[field_index] = forged_value
            forged_hex = bytes("\n".join(forged_fields), "utf-8").hex()
            connection.execute(
                "SELECT set_config('nexora.tenant_assertion',%s,true)",
                (forged_hex,),
            )
            assert connection.execute(
                "SELECT nexora_private.current_tenant_id(),"
                "nexora_private.current_has_scope('api:rate-limit'),"
                "nexora_private.current_has_scope('tenant:admin')"
            ).fetchone() == (None, False, False)
            assert connection.execute(
                "SELECT tenant_id FROM nexora.tenant_rate_limits"
            ).fetchall() == []
            connection.execute(
                "SELECT set_config('nexora.tenant_assertion',%s,true)",
                (assertion_hex,),
            )

        connection.execute(
            "SELECT set_config('nexora.tenant_signature',%s,true)",
            ("0" * 64,),
        )
        assert connection.execute(
            "SELECT nexora_private.current_tenant_id()"
        ).fetchone() == (None,)
        connection.execute(
            "SELECT set_config('nexora.tenant_signature',%s,true)",
            (signature_hex,),
        )
        assert connection.execute(
            "SELECT nexora_private.current_tenant_id()"
        ).fetchone() == (tenant_a,)


class NeverRevoked:
    def register_session_and_check(
        self, *, issuer: str, token_id: str, subject: str,
        tenant_id: str, expires_at: int,
    ) -> bool:
        return False
