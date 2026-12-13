"""PostgreSQL 16 integration tests for signed tenant-scoped API quotas."""
from __future__ import annotations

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
def api_pool():
    with psycopg.connect(DSN, autocommit=True) as admin:
        for migration in sorted(Path("db/postgresql").glob("*.sql")):
            admin.execute(migration.read_text(encoding="utf-8"))
        admin.execute(Path("ops/staging/free/worker-roles.sql").read_text(encoding="utf-8"))
        admin.execute("""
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
        admin.execute("GRANT nexora_api_runtime TO nexora_api_ci")
        admin.execute(
            """INSERT INTO nexora_private.tenant_context_keys(key_id,secret,active,revoked_at)
               VALUES (%s,%s,true,NULL)
               ON CONFLICT (key_id) DO UPDATE
               SET secret=EXCLUDED.secret,active=true,revoked_at=NULL""",
            (CONTEXT_KEY_ID, CONTEXT_KEY),
        )

    from psycopg.conninfo import make_conninfo
    api_dsn = make_conninfo(DSN, user="nexora_api_ci", password="nexora-api-ci-only")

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


def test_api_rate_limit_role_isolated_and_counter_is_atomic(rate_limit_store, api_pool):
    tenant_id = "tenant-" + uuid.uuid4().hex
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


def test_api_rate_limit_rls_ignores_mutable_tenant_guc(rate_limit_store, api_pool):
    tenant_a = "tenant-a-" + uuid.uuid4().hex
    tenant_b = "tenant-b-" + uuid.uuid4().hex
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
                signing_key=CONTEXT_KEY,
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
