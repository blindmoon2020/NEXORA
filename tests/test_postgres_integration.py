"""Real PostgreSQL integration checks; skipped unless NEXORA_TEST_POSTGRES_DSN is set."""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import pytest


@pytest.fixture(scope="module")
def postgres():
    dsn = os.getenv("NEXORA_TEST_POSTGRES_DSN")
    if not dsn:
        pytest.skip("NEXORA_TEST_POSTGRES_DSN is not configured")
    psycopg = pytest.importorskip("psycopg")
    connection = psycopg.connect(dsn, autocommit=True)
    migration_files = sorted(Path("db/postgresql").glob("*.sql"))
    assert migration_files
    for migration_file in migration_files:
        connection.execute(migration_file.read_text(encoding="utf-8"))
    connection.execute("""
        DO $$
        BEGIN
          IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'nexora_runtime_test') THEN
            CREATE ROLE nexora_runtime_test NOLOGIN NOSUPERUSER NOBYPASSRLS;
          END IF;
        END $$;
    """)
    connection.execute("GRANT USAGE ON SCHEMA nexora TO nexora_runtime_test")
    connection.execute(
        "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA nexora TO nexora_runtime_test"
    )
    yield connection
    connection.close()


def _tenant_transaction(connection, tenant_id):
    connection.execute("BEGIN")
    connection.execute("SET LOCAL ROLE nexora_runtime_test")
    connection.execute(
        "SELECT set_config('nexora.tenant_id', %s, true)", (str(tenant_id),)
    )


def test_migration_applies_and_rls_isolates_tenant_rows(postgres):
    connection = postgres
    tenant_a, tenant_b = uuid4(), uuid4()
    connection.execute(
        "INSERT INTO nexora.tenants(tenant_id, tenant_key, display_name) VALUES (%s,%s,%s),(%s,%s,%s)",
        (tenant_a, f"test-{tenant_a}", "Tenant A", tenant_b, f"test-{tenant_b}", "Tenant B"),
    )
    portfolio_a, portfolio_b = uuid4(), uuid4()
    connection.execute(
        "INSERT INTO nexora.portfolios(tenant_id,portfolio_id,name,base_currency) VALUES (%s,%s,%s,%s),(%s,%s,%s,%s)",
        (tenant_a, portfolio_a, "A portfolio", "EUR", tenant_b, portfolio_b, "B portfolio", "EUR"),
    )
    instrument_id = uuid4()
    connection.execute(
        "INSERT INTO nexora.instruments(instrument_id,canonical_symbol,asset_class,quote_currency) VALUES (%s,%s,%s,%s)",
        (instrument_id, f"TEST_{instrument_id.hex[:8].upper()}", "other", "EUR"),
    )
    observed_at = datetime.now(timezone.utc)
    connection.execute(
        """INSERT INTO nexora.market_observations
           (tenant_id,observed_at,instrument_id,interval_code,source_id,fetched_at,
            open,high,low,close,volume)
           VALUES (%s,%s,%s,'1d','test-source',%s,10,11,9,10.5,100),
                  (%s,%s,%s,'1d','test-source',%s,20,21,19,20.5,200)""",
        (tenant_a, observed_at, instrument_id, observed_at,
         tenant_b, observed_at, instrument_id, observed_at),
    )

    _tenant_transaction(connection, tenant_a)
    rows = connection.execute(
        "SELECT name FROM nexora.portfolios ORDER BY name"
    ).fetchall()
    assert rows == [("A portfolio",)]
    parent_rows = connection.execute(
        "SELECT tenant_id FROM nexora.market_observations"
    ).fetchall()
    child_rows = connection.execute(
        "SELECT tenant_id FROM nexora.market_observations_default"
    ).fetchall()
    assert parent_rows == [(tenant_a,)]
    assert child_rows == [(tenant_a,)]
    connection.execute("ROLLBACK")

    _tenant_transaction(connection, tenant_a)
    psycopg = pytest.importorskip("psycopg")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        connection.execute(
            "INSERT INTO nexora.portfolios(tenant_id,portfolio_id,name,base_currency) VALUES (%s,%s,%s,%s)",
            (tenant_b, uuid4(), "cross-tenant write", "EUR"),
        )
    connection.execute("ROLLBACK")


def test_missing_tenant_context_fails_closed(postgres):
    connection = postgres
    connection.execute("BEGIN")
    connection.execute("SET LOCAL ROLE nexora_runtime_test")
    rows = connection.execute("SELECT tenant_id FROM nexora.portfolios").fetchall()
    assert rows == []
    connection.execute("ROLLBACK")


def test_audit_events_are_append_only(postgres):
    connection = postgres
    tenant_id = uuid4()
    connection.execute(
        "INSERT INTO nexora.tenants(tenant_id,tenant_key,display_name) VALUES (%s,%s,%s)",
        (tenant_id, f"audit-{tenant_id}", "Audit Tenant"),
    )
    _tenant_transaction(connection, tenant_id)
    event_id = uuid4()
    connection.execute(
        """INSERT INTO nexora.audit_events
           (event_id,tenant_id,actor_subject,correlation_id,event_type,payload_hash)
           VALUES (%s,%s,%s,%s,%s,%s)""",
        (event_id, tenant_id, "subject-1", "corr-1", "test.event", "a" * 64),
    )
    psycopg = pytest.importorskip("psycopg")
    with pytest.raises(psycopg.errors.RaiseException):
        connection.execute(
            "UPDATE nexora.audit_events SET event_type='tampered' WHERE event_id=%s",
            (event_id,),
        )
    connection.execute("ROLLBACK")


def test_data_entitlement_records_are_tenant_isolated(postgres):
    connection = postgres
    tenant_a, tenant_b = uuid4(), uuid4()
    connection.execute(
        "INSERT INTO nexora.tenants(tenant_id,tenant_key,display_name) VALUES (%s,%s,%s),(%s,%s,%s)",
        (tenant_a, f"lic-{tenant_a}", "Licence Tenant A",
         tenant_b, f"lic-{tenant_b}", "Licence Tenant B"),
    )
    now = datetime.now(timezone.utc)
    connection.execute(
        """INSERT INTO nexora.data_entitlements
           (tenant_id,provider_id,instrument_scope,purpose_scope,allow_storage,
            territory_code,valid_from,valid_until,agreement_hash)
           VALUES (%s,'provider-a',ARRAY['EURUSD'],ARRAY['research'],true,'DE',%s,%s,%s),
                  (%s,'provider-a',ARRAY['EURUSD'],ARRAY['research'],true,'DE',%s,%s,%s)""",
        (tenant_a, now, now + timedelta(days=1), "a" * 64,
         tenant_b, now, now + __import__("datetime").timedelta(days=1), "b" * 64),
    )
    _tenant_transaction(connection, tenant_a)
    rows = connection.execute(
        "SELECT tenant_id FROM nexora.data_entitlements"
    ).fetchall()
    assert rows == [(tenant_a,)]
    connection.execute("ROLLBACK")


def test_postgres_entitlement_resolver_uses_authenticated_rls_context(postgres):
    from contextlib import contextmanager

    from nexora.data.entitlements import DataUsePurpose, PostgresDataEntitlementResolver
    from nexora.security.identity import (
        AuthenticationBoundary, TenantMembership, VerifiedTokenClaims,
    )
    from nexora.storage.postgres import PostgresTenantDatabase

    connection = postgres
    tenant_id = uuid4()
    connection.execute(
        "INSERT INTO nexora.tenants(tenant_id,tenant_key,display_name) VALUES (%s,%s,%s)",
        (tenant_id, f"resolver-{tenant_id}", "Resolver Tenant"),
    )
    now = datetime.now(timezone.utc)
    connection.execute(
        """INSERT INTO nexora.data_entitlements
           (tenant_id,provider_id,instrument_scope,purpose_scope,allow_storage,
            territory_code,valid_from,valid_until,agreement_hash)
           VALUES (%s,'provider-a',ARRAY['EURUSD'],ARRAY['research'],true,'DE',%s,%s,%s)""",
        (tenant_id, now - timedelta(minutes=1), now + timedelta(hours=1), "c" * 64),
    )

    class Verifier:
        def verify(self, token, *, issuer, audience, now_ts):
            assert token == "valid-token"
            return VerifiedTokenClaims(
                subject="user-1", issuer=issuer, audiences=(audience,),
                issued_at=now_ts - 10, not_before=now_ts - 10,
                expires_at=now_ts + 300, token_id="pg-entitlement-token",
            )

    class Memberships:
        def get_membership(self, *, subject, tenant_id):
            if subject != "user-1" or tenant_id != str(tenant_id_expected):
                return None
            return TenantMembership(
                subject, tenant_id, frozenset({"analyst"}),
                frozenset({"market_data:read"}), True,
            )

    class RoleConnection:
        def __init__(self, raw):
            self.raw = raw

        @contextmanager
        def transaction(self):
            with self.raw.transaction():
                self.raw.execute("SET LOCAL ROLE nexora_runtime_test")
                yield self

        def execute(self, query, params=()):
            return self.raw.execute(query, params)

    class RolePool:
        def connection(self):
            return RoleConnectionContext(RoleConnection(connection))

        def close(self):
            return None

    @contextmanager
    def role_connection_context(role_connection):
        yield role_connection

    class RoleConnectionContext:
        def __init__(self, role_connection):
            self.role_connection = role_connection

        def __enter__(self):
            return self.role_connection

        def __exit__(self, exc_type, exc, tb):
            return False

    tenant_id_expected = tenant_id
    boundary = AuthenticationBoundary(
        verifier=Verifier(), memberships=Memberships(),
        issuer="https://issuer.example", audience="nexora-api",
    )
    database = PostgresTenantDatabase(pool=RolePool(), authentication=boundary)
    resolver = PostgresDataEntitlementResolver(database)
    entitlement = resolver.resolve(
        bearer_token="valid-token",
        tenant_id=str(tenant_id),
        provider_id="provider-a",
        instrument="EURUSD",
        purpose=DataUsePurpose.RESEARCH,
        now_ts=int(now.timestamp()),
    )
    assert entitlement is not None
    assert entitlement.tenant_id == str(tenant_id)
    assert entitlement.provider_id == "provider-a"
    assert entitlement.allow_storage is True
