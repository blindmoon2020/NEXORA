"""Real PostgreSQL integration checks; skipped unless NEXORA_TEST_POSTGRES_DSN is set."""
from __future__ import annotations

import hashlib
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import UUID, uuid4

import pytest

from nexora.security.tenant_context import establish_tenant_context, sign_tenant_context


TEST_CONTEXT_KEY = bytes.fromhex("dd" * 32)


def _tenant_test_key(tenant_id):
    """Deterministic test-only key material unique to one tenant UUID."""
    return hashlib.sha256(TEST_CONTEXT_KEY + str(UUID(str(tenant_id))).encode("ascii")).digest()


TEST_CONTEXT_KEY_ID = "postgres-integration-v1"
TEST_CONTEXT_SCOPES = (
    "api:rate-limit", "audit:write", "market_data:read",
    "outbox:quarantine:release", "data_rights:admin", "paper_accounting:write",
    "paper_order:create", "portfolio:read", "research:write",
)



def _create_test_tenant(connection, tenant_id, *, label="context-test"):
    connection.execute(
        """INSERT INTO nexora.tenants
           (tenant_id,tenant_key,display_name,territory_code)
           VALUES (%s,%s,%s,'DE')
           ON CONFLICT (tenant_id) DO NOTHING""",
        (str(tenant_id), f"{label}-{tenant_id}", f"{label} tenant"),
    )


def _bind_test_tenant(
    connection, tenant_id, *, subject_id="postgres-integration-test",
    scopes=TEST_CONTEXT_SCOPES,
):
    return establish_tenant_context(
        connection,
        tenant_id=str(tenant_id),
        subject_id=subject_id,
        scopes=scopes,
        signing_key=_tenant_test_key(tenant_id),
        key_id=TEST_CONTEXT_KEY_ID,
    )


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
            CREATE ROLE nexora_runtime_test NOLOGIN NOSUPERUSER NOBYPASSRLS NOINHERIT
                NOCREATEROLE NOCREATEDB NOREPLICATION;
          END IF;
        END $$;
    """)
    connection.execute("ALTER ROLE nexora_runtime_test NOLOGIN NOSUPERUSER NOBYPASSRLS NOINHERIT NOCREATEROLE NOCREATEDB NOREPLICATION")
    # Test-only provisioning fixture: every inserted tenant receives a separate
    # (key_id, tenant_id) row. Production keys are independently generated per tenant.
    connection.execute("""
        CREATE OR REPLACE FUNCTION public.nexora_test_provision_tenant_context_key()
        RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
        SET search_path=pg_catalog,nexora_private
        AS $test$
        BEGIN
          INSERT INTO nexora_private.tenant_context_keys
              (key_id,tenant_id,secret,active,revoked_at)
          VALUES ('postgres-integration-v1',NEW.tenant_id,public.digest(decode(repeat('dd',32),'hex') || convert_to(NEW.tenant_id::text,'UTF8'),'sha256'),true,NULL)
          ON CONFLICT (key_id,tenant_id) DO UPDATE
             SET secret=EXCLUDED.secret,active=true,revoked_at=NULL;
          RETURN NEW;
        END
        $test$;
        DROP TRIGGER IF EXISTS nexora_test_tenant_context_key ON nexora.tenants;
        CREATE TRIGGER nexora_test_tenant_context_key
        AFTER INSERT ON nexora.tenants
        FOR EACH ROW EXECUTE FUNCTION public.nexora_test_provision_tenant_context_key();
    """)
    connection.execute("GRANT USAGE ON SCHEMA nexora_private TO nexora_runtime_test")
    connection.execute("""
        GRANT EXECUTE ON FUNCTION nexora_private.register_rights_trust_key(
            text,bytea,text,text,text[],boolean,bigint,bigint
        ) TO nexora_runtime_test;
        GRANT EXECUTE ON FUNCTION nexora_private.record_rights_approval(
            text,text,text,text,char,integer,char,text,text,text,text,boolean,bigint,text,bytea,bytea
        ) TO nexora_runtime_test;
        GRANT EXECUTE ON FUNCTION nexora_private.revoke_rights_trust_key(text,text),
            nexora_private.revoke_rights_approval(text,text) TO nexora_runtime_test;
        GRANT EXECUTE ON FUNCTION nexora_private.lock_active_rights_approval(
            text,text,text,char,char,bigint
        ) TO nexora_runtime_test;
        GRANT SELECT ON nexora_private.active_rights_approvals,
            nexora_private.rights_audit_events TO nexora_runtime_test;
    """)
    connection.execute("GRANT EXECUTE ON FUNCTION nexora_private.current_tenant_id(), nexora_private.current_subject_id(), nexora_private.current_has_scope(text) TO nexora_runtime_test")
    connection.execute(
        """GRANT EXECUTE ON FUNCTION nexora_private.establish_tenant_context(
            text,text,text[],integer,xid8,bigint,uuid,text,text
        ) TO nexora_runtime_test"""
    )
    connection.execute("GRANT USAGE ON SCHEMA nexora TO nexora_runtime_test")
    connection.execute(
        "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA nexora TO nexora_runtime_test"
    )
    connection.execute(
        """GRANT EXECUTE ON FUNCTION nexora.initialize_paper_account(uuid,character,numeric,text)
           TO nexora_runtime_test"""
    )
    connection.execute(
        """GRANT EXECUTE ON FUNCTION nexora.verify_paper_accounting_audit(uuid)
           TO nexora_runtime_test"""
    )
    connection.execute(
        """GRANT EXECUTE ON FUNCTION nexora.record_paper_fill_and_accounting(
               uuid,uuid,numeric,numeric,numeric,character,timestamptz,numeric,numeric,numeric
           ) TO nexora_runtime_test"""
    )
    yield connection
    connection.close()


def _tenant_transaction(connection, tenant_id):
    connection.execute("BEGIN")
    connection.execute("SET LOCAL ROLE nexora_runtime_test")
    _bind_test_tenant(connection, tenant_id)



def test_migration_applies_and_rls_isolates_tenant_rows(postgres):
    connection = postgres
    tenant_a, tenant_b = uuid4(), uuid4()
    connection.execute(
        "INSERT INTO nexora.tenants(tenant_id, tenant_key, display_name,territory_code) VALUES (%s,%s,%s,'DE'),(%s,%s,%s,'DE')",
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
        "INSERT INTO nexora.tenants(tenant_id,tenant_key,display_name,territory_code) VALUES (%s,%s,%s,'DE')",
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
        "INSERT INTO nexora.tenants(tenant_id,tenant_key,display_name,territory_code) VALUES (%s,%s,%s,'DE'),(%s,%s,%s,'FR')",
        (tenant_a, f"lic-{tenant_a}", "Licence Tenant A",
         tenant_b, f"lic-{tenant_b}", "Licence Tenant B"),
    )
    now = datetime.now(timezone.utc)
    connection.execute(
        """INSERT INTO nexora.data_entitlements
           (tenant_id,provider_id,instrument_scope,purpose_scope,allow_storage,
            territory_code,valid_from,valid_until,retention_until,agreement_hash)
           VALUES (%s,'provider-a',ARRAY['EURUSD'],ARRAY['research'],true,'DE',%s,%s,%s,%s),
                  (%s,'provider-a',ARRAY['EURUSD'],ARRAY['research'],true,'DE',%s,%s,%s,%s)""",
        (tenant_a, now, now + timedelta(days=1), now + timedelta(hours=12), "a" * 64,
         tenant_b, now, now + __import__("datetime").timedelta(days=1), now + timedelta(hours=12), "b" * 64),
    )
    matching_territories = connection.execute(
        """SELECT e.tenant_id FROM nexora.data_entitlements e
           JOIN nexora.tenants t ON t.tenant_id=e.tenant_id
           WHERE e.territory_code=t.territory_code
           ORDER BY e.tenant_id"""
    ).fetchall()
    assert matching_territories == [(tenant_a,)]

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
        "INSERT INTO nexora.tenants(tenant_id,tenant_key,display_name,territory_code) VALUES (%s,%s,%s,'DE')",
        (tenant_id, f"resolver-{tenant_id}", "Resolver Tenant"),
    )
    now = datetime.now(timezone.utc)
    connection.execute(
        """INSERT INTO nexora.data_entitlements
           (tenant_id,provider_id,instrument_scope,purpose_scope,allow_storage,
            territory_code,valid_from,valid_until,retention_until,agreement_hash)
           VALUES (%s,'provider-a',ARRAY['EURUSD'],ARRAY['research'],true,'DE',%s,%s,%s,%s)""",
        (tenant_id, now - timedelta(minutes=1), now + timedelta(hours=1), now + timedelta(minutes=30), "c" * 64),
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
        @contextmanager
        def connection(self):
            yield RoleConnection(connection)

        def close(self):
            return None

    tenant_id_expected = tenant_id
    boundary = AuthenticationBoundary(
        verifier=Verifier(), memberships=Memberships(),
        issuer="https://issuer.example", audience="nexora-api",
        revocations=NeverRevoked(),
    )
    database = PostgresTenantDatabase(
        pool=RolePool(), authentication=boundary,
        tenant_context_signing_key=TEST_CONTEXT_KEY,
        tenant_context_key_id=TEST_CONTEXT_KEY_ID,
    )
    resolver = PostgresDataEntitlementResolver(database)
    entitlement = resolver.resolve(
        bearer_token="valid-token",
        tenant_id=str(tenant_id),
        provider_id="provider-a",
        instrument="EURUSD",
        purpose=DataUsePurpose.RESEARCH,
        will_store=True,
        now_ts=int(now.timestamp()),
    )
    assert entitlement is not None
    assert entitlement.tenant_id == str(tenant_id)
    assert entitlement.provider_id == "provider-a"
    assert entitlement.allow_storage is True


def _seed_paper_order_case(connection, *, create_control_state=True):
    from datetime import datetime, timedelta, timezone

    tenant_id, portfolio_id, instrument_id, approval_id = (uuid4() for _ in range(4))
    now = datetime.now(timezone.utc)
    connection.execute(
        "INSERT INTO nexora.tenants(tenant_id,tenant_key,display_name,territory_code) VALUES (%s,%s,%s,'DE')",
        (tenant_id, f"paper-{tenant_id}", "Paper Order Tenant"),
    )
    connection.execute(
        """INSERT INTO nexora.portfolios
           (tenant_id,portfolio_id,name,base_currency)
           VALUES (%s,%s,'Paper portfolio','EUR')""",
        (tenant_id, portfolio_id),
    )
    connection.execute(
        """INSERT INTO nexora.instruments
           (instrument_id,canonical_symbol,asset_class,quote_currency)
           VALUES (%s,%s,'fx','EUR')""",
        (instrument_id, f"FX_{instrument_id.hex[:10].upper()}"),
    )
    connection.execute(
        """INSERT INTO nexora.human_approvals
           (tenant_id,approval_id,nonce_hash,initiator_subject,approver_subject,
            decision_hash,action_scope,authentication_strength,mfa_verified_at,expires_at,
            portfolio_id,instrument_id)
           VALUES (%s,%s,%s,'user-1','independent-approver',%s,'paper_order:create',
                   'mfa',%s,%s,%s,%s)""",
        (
            tenant_id, approval_id, uuid4().hex + "0" * 32,
            "d" * 64, now - timedelta(seconds=10), now + timedelta(minutes=5), portfolio_id, instrument_id,
        ),
    )
    if create_control_state:
        connection.execute(
            """INSERT INTO nexora.tenant_control_state
               (tenant_id,halted,halt_reason,generation,changed_by)
               VALUES (%s,false,NULL,0,NULL)""",
            (tenant_id,),
        )
    return tenant_id, portfolio_id, instrument_id, approval_id, now


def _make_real_postgres_order_store(connection, tenant_id):
    from contextlib import contextmanager

    from nexora.execution.postgres_store import PostgresPaperOrderStore
    from nexora.security.identity import (
        AuthenticationBoundary, TenantMembership, VerifiedTokenClaims,
    )
    from nexora.storage.postgres import PostgresTenantDatabase

    class Verifier:
        def verify(self, token, *, issuer, audience, now_ts):
            assert token == "integration-token"
            return VerifiedTokenClaims(
                subject="user-1", issuer=issuer, audiences=(audience,),
                issued_at=now_ts - 10, not_before=now_ts - 10,
                expires_at=now_ts + 300, token_id="integration-paper-token",
            )

    class Memberships:
        def get_membership(self, *, subject, tenant_id):
            if subject != "user-1" or tenant_id != str(tenant_id_expected):
                return None
            return TenantMembership(
                subject, tenant_id, frozenset({"portfolio_manager"}),
                frozenset({"paper_order:create", "paper_order:accept", "paper_order:cancel", "paper_order:reject", "paper_account:initialize", "paper_order:fill", "paper_accounting:audit:read", "paper_reconciliation:run"}), True,
            )

    class RuntimeConnection:
        def __init__(self, raw):
            self.raw = raw

        @contextmanager
        def transaction(self):
            with self.raw.transaction():
                self.raw.execute("SET LOCAL ROLE nexora_runtime_test")
                yield self

        def execute(self, query, params=()):
            return self.raw.execute(query, params)

    class RuntimePool:
        @contextmanager
        def connection(self):
            yield RuntimeConnection(connection)

        def close(self):
            return None

    tenant_id_expected = tenant_id
    authentication = AuthenticationBoundary(
        verifier=Verifier(), memberships=Memberships(),
        issuer="https://issuer.example", audience="nexora-api",
        revocations=NeverRevoked(),
    )
    database = PostgresTenantDatabase(
        pool=RuntimePool(), authentication=authentication,
        tenant_context_signing_key=TEST_CONTEXT_KEY,
        tenant_context_key_id=TEST_CONTEXT_KEY_ID,
        statement_timeout_ms=5000, lock_timeout_ms=1000,
        idle_transaction_timeout_ms=5000,
    )
    return PostgresPaperOrderStore(database, allow_legacy_unsigned_approval_rows=True)


def test_postgres_paper_order_consumption_is_atomic_and_idempotent(postgres):
    from decimal import Decimal

    connection = postgres
    tenant_id, portfolio_id, instrument_id, approval_id, now = _seed_paper_order_case(connection)
    store = _make_real_postgres_order_store(connection, tenant_id)
    order_id = store.create_approved_order(
        bearer_token="integration-token", tenant_id=str(tenant_id),
        now_ts=int(now.timestamp()), approval_id=approval_id,
        portfolio_id=portfolio_id, instrument_id=instrument_id,
        idempotency_key="integration-paper-order-1", decision_hash="d" * 64,
        side="buy", quantity=Decimal("1.250000000000"),
    )
    stored = connection.execute(
        "SELECT order_id, order_status FROM nexora.paper_orders WHERE tenant_id=%s AND order_id=%s",
        (tenant_id, order_id),
    ).fetchone()
    consumed = connection.execute(
        "SELECT consumed_at FROM nexora.human_approvals WHERE tenant_id=%s AND approval_id=%s",
        (tenant_id, approval_id),
    ).fetchone()
    assert stored == (order_id, "pending")
    assert consumed is not None and consumed[0] is not None

    retry_id = store.create_approved_order(
        bearer_token="integration-token", tenant_id=str(tenant_id),
        now_ts=int(now.timestamp()), approval_id=approval_id,
        portfolio_id=portfolio_id, instrument_id=instrument_id,
        idempotency_key="integration-paper-order-1", decision_hash="d" * 64,
        side="buy", quantity=Decimal("1.250000000000"),
    )
    assert retry_id == order_id


def test_postgres_paper_order_insert_failure_rolls_back_approval_consumption(postgres):
    from decimal import Decimal

    connection = postgres
    tenant_id, portfolio_id, _instrument_id, approval_id, now = _seed_paper_order_case(connection)
    store = _make_real_postgres_order_store(connection, tenant_id)
    with pytest.raises(Exception):
        store.create_approved_order(
            bearer_token="integration-token", tenant_id=str(tenant_id),
            now_ts=int(now.timestamp()), approval_id=approval_id,
            portfolio_id=portfolio_id, instrument_id=uuid4(),
            idempotency_key="integration-paper-order-fail", decision_hash="d" * 64,
            side="buy", quantity=Decimal("1"),
        )
    consumed = connection.execute(
        "SELECT consumed_at FROM nexora.human_approvals WHERE tenant_id=%s AND approval_id=%s",
        (tenant_id, approval_id),
    ).fetchone()
    assert consumed == (None,)
    orders = connection.execute(
        "SELECT order_id FROM nexora.paper_orders WHERE tenant_id=%s AND idempotency_key=%s",
        (tenant_id, "integration-paper-order-fail"),
    ).fetchall()
    assert orders == []


def test_postgres_paper_order_store_fails_closed_when_kill_switch_is_active(postgres):
    from decimal import Decimal
    from nexora.execution.postgres_store import ExecutionHalted

    connection = postgres
    tenant_id, portfolio_id, instrument_id, approval_id, now = _seed_paper_order_case(connection)
    connection.execute(
        """UPDATE nexora.tenant_control_state
           SET halted=true,halt_reason='risk_breach',generation=1,changed_by='risk-officer'
           WHERE tenant_id=%s""",
        (tenant_id,),
    )
    store = _make_real_postgres_order_store(connection, tenant_id)
    with pytest.raises(ExecutionHalted, match="kill switch is active"):
        store.create_approved_order(
            bearer_token="integration-token", tenant_id=str(tenant_id),
            now_ts=int(now.timestamp()), approval_id=approval_id,
            portfolio_id=portfolio_id, instrument_id=instrument_id,
            idempotency_key="halted-paper-order-1", decision_hash="d" * 64,
            side="buy", quantity=Decimal("1"),
        )
    consumed = connection.execute(
        "SELECT consumed_at FROM nexora.human_approvals WHERE tenant_id=%s AND approval_id=%s",
        (tenant_id, approval_id),
    ).fetchone()
    assert consumed == (None,)
    assert connection.execute(
        "SELECT count(*) FROM nexora.paper_orders WHERE tenant_id=%s",
        (tenant_id,),
    ).fetchone()[0] == 0


def test_postgres_paper_order_store_fails_closed_when_kill_switch_state_is_missing(postgres):
    from decimal import Decimal
    from nexora.execution.postgres_store import ExecutionHalted

    connection = postgres
    tenant_id, portfolio_id, instrument_id, approval_id, now = _seed_paper_order_case(
        connection, create_control_state=False
    )
    store = _make_real_postgres_order_store(connection, tenant_id)
    with pytest.raises(ExecutionHalted, match="state is missing"):
        store.create_approved_order(
            bearer_token="integration-token", tenant_id=str(tenant_id),
            now_ts=int(now.timestamp()), approval_id=approval_id,
            portfolio_id=portfolio_id, instrument_id=instrument_id,
            idempotency_key="missing-kill-state-order", decision_hash="d" * 64,
            side="buy", quantity=Decimal("1"),
        )
    consumed = connection.execute(
        "SELECT consumed_at FROM nexora.human_approvals WHERE tenant_id=%s AND approval_id=%s",
        (tenant_id, approval_id),
    ).fetchone()
    assert consumed == (None,)


def test_postgres_idempotent_order_retry_remains_readable_after_halt(postgres):
    from decimal import Decimal

    connection = postgres
    tenant_id, portfolio_id, instrument_id, approval_id, now = _seed_paper_order_case(connection)
    store = _make_real_postgres_order_store(connection, tenant_id)
    order_id = store.create_approved_order(
        bearer_token="integration-token", tenant_id=str(tenant_id),
        now_ts=int(now.timestamp()), approval_id=approval_id,
        portfolio_id=portfolio_id, instrument_id=instrument_id,
        idempotency_key="retry-after-halt-order", decision_hash="d" * 64,
        side="buy", quantity=Decimal("1"),
    )
    connection.execute(
        """UPDATE nexora.tenant_control_state
           SET halted=true,halt_reason='operator_request',generation=1,changed_by='risk-officer'
           WHERE tenant_id=%s""",
        (tenant_id,),
    )
    retry = store.create_approved_order(
        bearer_token="integration-token", tenant_id=str(tenant_id),
        now_ts=int(now.timestamp()), approval_id=approval_id,
        portfolio_id=portfolio_id, instrument_id=instrument_id,
        idempotency_key="retry-after-halt-order", decision_hash="d" * 64,
        side="buy", quantity=Decimal("1"),
    )
    assert retry == order_id


def test_postgres_market_observation_store_uses_rls_and_keyset_pages(postgres):
    from contextlib import contextmanager

    from nexora.data.postgres_store import PostgresMarketObservationStore
    from nexora.security.identity import (
        AuthenticationBoundary, TenantMembership, VerifiedTokenClaims,
    )
    from nexora.storage.postgres import PostgresTenantDatabase

    connection = postgres
    tenant_id, instrument_id = uuid4(), uuid4()
    now = datetime.now(timezone.utc)
    connection.execute(
        "INSERT INTO nexora.tenants(tenant_id,tenant_key,display_name,territory_code) VALUES (%s,%s,%s,'DE')",
        (tenant_id, f"market-page-{tenant_id}", "Market Page Tenant"),
    )
    canonical_symbol = f"PAGE_{instrument_id.hex[:10].upper()}"
    connection.execute(
        """INSERT INTO nexora.instruments
           (instrument_id,canonical_symbol,asset_class,quote_currency)
           VALUES (%s,%s,'fx','EUR')""",
        (instrument_id, canonical_symbol),
    )
    timestamps = [now - timedelta(hours=offset) for offset in (1, 2, 3)]
    for index, observed_at in enumerate(timestamps):
        connection.execute(
            """INSERT INTO nexora.market_observations
               (tenant_id,observed_at,instrument_id,interval_code,source_id,fetched_at,
                open,high,low,close,volume,quality_status)
               VALUES (%s,%s,%s,'1h','licensed-feed',%s,1.1,1.2,1.0,1.15,100,'accepted')""",
            (tenant_id, observed_at, instrument_id, observed_at + timedelta(seconds=index + 1)),
        )
    connection.execute(
        """INSERT INTO nexora.market_observations
           (tenant_id,observed_at,instrument_id,interval_code,source_id,fetched_at,
            open,high,low,close,volume,quality_status)
           VALUES (%s,%s,%s,'1h','unverified-feed',%s,1.1,1.2,1.0,1.15,100,'unverified')""",
        (tenant_id, now - timedelta(minutes=30), instrument_id, now),
    )
    connection.execute(
        """INSERT INTO nexora.market_observations
           (tenant_id,observed_at,instrument_id,interval_code,source_id,fetched_at,
            open,high,low,close,volume,quality_status)
           VALUES (%s,%s,%s,'1h','unlicensed-feed',%s,1.1,1.2,1.0,1.15,100,'accepted')""",
        (tenant_id, now - timedelta(minutes=20), instrument_id, now),
    )
    connection.execute(
        """INSERT INTO nexora.data_entitlements
           (tenant_id,provider_id,instrument_scope,purpose_scope,allow_storage,
            territory_code,valid_from,valid_until,retention_until,agreement_hash)
           VALUES (%s,'licensed-feed',ARRAY[%s],ARRAY['portfolio_analysis'],true,
                   'DE',%s,%s,%s,%s)""",
        (
            tenant_id, canonical_symbol, now - timedelta(hours=1),
            now + timedelta(days=1), now + timedelta(hours=12), "e" * 64,
        ),
    )

    class Verifier:
        def verify(self, token, *, issuer, audience, now_ts):
            assert token == "market-page-token"
            return VerifiedTokenClaims(
                subject="market-user", issuer=issuer, audiences=(audience,),
                issued_at=now_ts - 10, not_before=now_ts - 10,
                expires_at=now_ts + 300, token_id="market-page-integration",
            )

    class Memberships:
        def get_membership(self, *, subject, tenant_id):
            if subject != "market-user" or tenant_id != str(tenant_expected):
                return None
            return TenantMembership(
                subject, tenant_id, frozenset({"analyst"}),
                frozenset({"market:read", "market_data:read"}), True,
            )

    class RuntimeConnection:
        def __init__(self, raw):
            self.raw = raw

        @contextmanager
        def transaction(self):
            with self.raw.transaction():
                self.raw.execute("SET LOCAL ROLE nexora_runtime_test")
                yield self

        def execute(self, query, params=()):
            return self.raw.execute(query, params)

    class RuntimePool:
        @contextmanager
        def connection(self):
            yield RuntimeConnection(connection)

        def close(self):
            return None

    tenant_expected = tenant_id
    authentication = AuthenticationBoundary(
        verifier=Verifier(), memberships=Memberships(),
        issuer="https://issuer.example", audience="nexora-api",
        revocations=NeverRevoked(),
    )
    database = PostgresTenantDatabase(
        pool=RuntimePool(), authentication=authentication,
        tenant_context_signing_key=TEST_CONTEXT_KEY,
        tenant_context_key_id=TEST_CONTEXT_KEY_ID,
        statement_timeout_ms=5000, lock_timeout_ms=1000,
        idle_transaction_timeout_ms=5000,
    )
    store = PostgresMarketObservationStore(database)
    page_one = store.list_page(
        bearer_token="market-page-token", tenant_id=str(tenant_id),
        now_ts=int(now.timestamp()), instrument_id=instrument_id,
        interval_code="1h", start_at=now - timedelta(days=1),
        end_at=now + timedelta(seconds=1), page_size=2,
    )
    assert len(page_one.observations) == 2
    assert page_one.has_more is True
    assert all(item.quality_status == "accepted" for item in page_one.observations)

    # A tenant territory change invalidates a previously matching provider
    # entitlement for reads; the store must enforce this independently.
    connection.execute(
        "UPDATE nexora.tenants SET territory_code='FR' WHERE tenant_id=%s",
        (tenant_id,),
    )
    territory_mismatch_page = store.list_page(
        bearer_token="market-page-token", tenant_id=str(tenant_id),
        now_ts=int(now.timestamp()), instrument_id=instrument_id,
        interval_code="1h", start_at=now - timedelta(days=1),
        end_at=now + timedelta(seconds=1), page_size=10,
    )
    assert territory_mismatch_page.observations == ()
    connection.execute(
        "UPDATE nexora.tenants SET territory_code='DE' WHERE tenant_id=%s",
        (tenant_id,),
    )

    page_two = store.list_page(
        bearer_token="market-page-token", tenant_id=str(tenant_id),
        now_ts=int(now.timestamp()), instrument_id=instrument_id,
        interval_code="1h", start_at=now - timedelta(days=1),
        end_at=now + timedelta(seconds=1), page_size=2,
        cursor=page_one.next_cursor,
    )
    assert len(page_two.observations) == 1
    assert page_two.has_more is False
    assert page_one.observations[-1].observed_at > page_two.observations[0].observed_at
    from nexora.data.entitlements import DataUsePurpose
    display_page = store.list_page(
        bearer_token="market-page-token", tenant_id=str(tenant_id),
        now_ts=int(now.timestamp()), instrument_id=instrument_id,
        interval_code="1h", start_at=now - timedelta(days=1),
        end_at=now + timedelta(seconds=1), page_size=10,
        purpose=DataUsePurpose.DISPLAY,
    )
    assert display_page.observations == ()
    # Grant display rights only after proving the portfolio-analysis entitlement
    # does not implicitly authorize customer-facing display.
    connection.execute(
        """UPDATE nexora.data_entitlements
           SET purpose_scope=ARRAY['portfolio_analysis','display'], allow_display=true
           WHERE tenant_id=%s AND provider_id='licensed-feed'""",
        (tenant_id,),
    )
    import json
    from urllib.parse import urlencode

    from nexora.api import NexoraAPI

    api = NexoraAPI(
        authentication,
        clock=lambda: int(now.timestamp()),
        market_observation_store=store,
    )
    environ = {
        "REQUEST_METHOD": "GET",
        "PATH_INFO": "/v1/market-data/observations",
        "QUERY_STRING": urlencode({
            "instrument_id": str(instrument_id),
            "interval_code": "1h",
            "start_at": (now - timedelta(days=1)).isoformat(),
            "end_at": (now + timedelta(seconds=1)).isoformat(),
            "page_size": "10",
        }),
        "HTTP_AUTHORIZATION": "Bearer market-page-token",
        "HTTP_X_TENANT_ID": str(tenant_id),
    }
    response = {}

    def start_response(status, headers):
        response["status"] = status
        response["headers"] = dict(headers)

    payload = json.loads(b"".join(api(environ, start_response)))
    assert response["status"] == "200 OK"
    assert payload["purpose"] == "display"
    assert len(payload["observations"]) == 3
    assert payload["observations"][0]["close"] == "1.1500000000"
    assert payload["observations"][0]["quality_status"] == "accepted"
    assert response["headers"]["Cache-Control"] == "no-store"


def test_postgres_market_keyset_index_is_installed(postgres):
    rows = postgres.execute(
        """SELECT indexdef FROM pg_indexes
           WHERE schemaname='nexora' AND indexname='ix_market_observations_keyset'"""
    ).fetchall()
    assert len(rows) == 1
    assert "observed_at DESC" in rows[0][0]
    assert "observation_id DESC" in rows[0][0]


def test_postgres_portfolio_store_and_api_are_tenant_isolated(postgres):
    from contextlib import contextmanager
    import json
    from urllib.parse import urlencode

    from nexora.api import NexoraAPI
    from nexora.portfolio.postgres_store import PostgresPortfolioStore
    from nexora.security.identity import (
        AuthenticationBoundary, TenantMembership, VerifiedTokenClaims,
    )
    from nexora.storage.postgres import PostgresTenantDatabase

    connection = postgres
    tenant_a, tenant_b = uuid4(), uuid4()
    now = datetime.now(timezone.utc)
    connection.execute(
        "INSERT INTO nexora.tenants(tenant_id,tenant_key,display_name,territory_code) VALUES (%s,%s,%s,'DE'),(%s,%s,%s,'DE')",
        (tenant_a, f"portfolio-a-{tenant_a}", "Portfolio Tenant A",
         tenant_b, f"portfolio-b-{tenant_b}", "Portfolio Tenant B"),
    )
    for index in range(3):
        portfolio_id = uuid4()
        updated_at = now - timedelta(minutes=index)
        connection.execute(
            """INSERT INTO nexora.portfolios
               (tenant_id,portfolio_id,name,base_currency,version,created_at,updated_at)
               VALUES (%s,%s,%s,'EUR',%s,%s,%s)""",
            (
                tenant_a, portfolio_id, f"Tenant A Portfolio {index + 1}",
                index + 1, now - timedelta(days=10), updated_at,
            ),
        )
    connection.execute(
        """INSERT INTO nexora.portfolios
           (tenant_id,portfolio_id,name,base_currency)
           VALUES (%s,%s,'Tenant B Private Portfolio','USD')""",
        (tenant_b, uuid4()),
    )

    class Verifier:
        def verify(self, token, *, issuer, audience, now_ts):
            assert token == "portfolio-api-token"
            return VerifiedTokenClaims(
                subject="portfolio-user", issuer=issuer, audiences=(audience,),
                issued_at=now_ts - 10, not_before=now_ts - 10,
                expires_at=now_ts + 300, token_id="portfolio-api-integration",
            )

    class Memberships:
        def get_membership(self, *, subject, tenant_id):
            if subject != "portfolio-user" or tenant_id != str(tenant_a):
                return None
            return TenantMembership(
                subject, tenant_id, frozenset({"analyst"}),
                frozenset({"portfolio:read"}), True,
            )

    class RuntimeConnection:
        def __init__(self, raw):
            self.raw = raw

        @contextmanager
        def transaction(self):
            with self.raw.transaction():
                self.raw.execute("SET LOCAL ROLE nexora_runtime_test")
                yield self

        def execute(self, query, params=()):
            return self.raw.execute(query, params)

    class RuntimePool:
        @contextmanager
        def connection(self):
            yield RuntimeConnection(connection)

        def close(self):
            return None

    authentication = AuthenticationBoundary(
        verifier=Verifier(), memberships=Memberships(),
        issuer="https://issuer.example", audience="nexora-api",
        revocations=NeverRevoked(),
    )
    database = PostgresTenantDatabase(
        pool=RuntimePool(), authentication=authentication,
        tenant_context_signing_key=TEST_CONTEXT_KEY,
        tenant_context_key_id=TEST_CONTEXT_KEY_ID,
        statement_timeout_ms=5000, lock_timeout_ms=1000,
        idle_transaction_timeout_ms=5000,
    )
    store = PostgresPortfolioStore(database)
    first = store.list_page(
        bearer_token="portfolio-api-token", tenant_id=str(tenant_a),
        now_ts=int(now.timestamp()), page_size=2,
    )
    assert len(first.portfolios) == 2
    assert first.has_more is True
    second = store.list_page(
        bearer_token="portfolio-api-token", tenant_id=str(tenant_a),
        now_ts=int(now.timestamp()), page_size=2, cursor=first.next_cursor,
    )
    assert len(second.portfolios) == 1
    assert second.has_more is False
    assert {item.name for item in first.portfolios + second.portfolios} == {
        "Tenant A Portfolio 1", "Tenant A Portfolio 2", "Tenant A Portfolio 3",
    }

    api = NexoraAPI(
        authentication, clock=lambda: int(now.timestamp()),
        portfolio_store=store,
    )
    environ = {
        "REQUEST_METHOD": "GET",
        "PATH_INFO": "/v1/portfolios",
        "QUERY_STRING": urlencode({"page_size": "2"}),
        "HTTP_AUTHORIZATION": "Bearer portfolio-api-token",
        "HTTP_X_TENANT_ID": str(tenant_a),
    }
    response = {}

    def start_response(status, headers):
        response["status"] = status

    payload = json.loads(b"".join(api(environ, start_response)))
    assert response["status"] == "200 OK"
    assert len(payload["portfolios"]) == 2
    assert all(item["name"].startswith("Tenant A") for item in payload["portfolios"])
    index_rows = connection.execute(
        """SELECT indexdef FROM pg_indexes
           WHERE schemaname='nexora' AND indexname='ix_portfolios_keyset'"""
    ).fetchall()
    assert len(index_rows) == 1
    assert "updated_at DESC" in index_rows[0][0]
    assert "portfolio_id DESC" in index_rows[0][0]


def test_postgres_shared_rate_limiter_is_atomic_under_concurrency(postgres):
    """Real multi-connection test: parallel workers cannot exceed one tenant quota."""
    from concurrent.futures import ThreadPoolExecutor
    from contextlib import contextmanager
    import threading

    from psycopg_pool import ConnectionPool

    from nexora.api_rate_limit_postgres import PostgresAtomicWindowStore
    from nexora.api_security import RateLimitPolicy, TenantRateLimiter

    dsn = os.environ["NEXORA_TEST_POSTGRES_DSN"]
    raw_pool = ConnectionPool(conninfo=dsn, min_size=1, max_size=12, open=True)

    class RuntimeConnection:
        def __init__(self, raw):
            self.raw = raw

        @contextmanager
        def transaction(self):
            with self.raw.transaction():
                self.raw.execute("SET LOCAL ROLE nexora_runtime_test")
                yield self

        def execute(self, query, params=()):
            return self.raw.execute(query, params)

    class RuntimePool:
        @contextmanager
        def connection(self):
            with raw_pool.connection() as raw:
                yield RuntimeConnection(raw)

    try:
        store = PostgresAtomicWindowStore(
            pool=RuntimePool(),
            tenant_context_signing_key=TEST_CONTEXT_KEY,
            tenant_context_key_id=TEST_CONTEXT_KEY_ID,
        )
        policy = RateLimitPolicy(requests=5, window_seconds=60)
        limiter = TenantRateLimiter(store, policy, require_shared_store=True)
        tenant_a = str(uuid4())
        tenant_b = str(uuid4())
        _create_test_tenant(postgres, tenant_a, label="parallel-a")
        _create_test_tenant(postgres, tenant_b, label="parallel-b")
        barrier = threading.Barrier(12)

        def consume(_):
            barrier.wait(timeout=10)
            return limiter.check(tenant_a, now=0.0).allowed

        with ThreadPoolExecutor(max_workers=12) as executor:
            outcomes = list(executor.map(consume, range(12)))

        assert sum(outcomes) == 5
        assert limiter.check(tenant_b, now=0.0).allowed is True
        assert limiter.check(tenant_a, now=0.0).allowed is False

        # Forced RLS must prevent a runtime tenant from reading another tenant's quota.
        with raw_pool.connection() as raw:
            with raw.transaction():
                raw.execute("SET LOCAL ROLE nexora_runtime_test")
                _bind_test_tenant(
                    raw, tenant_a, subject_id="nexora-api-rate-limiter",
                    scopes=("api:rate-limit",),
                )
                visible = raw.execute(
                    "SELECT tenant_id FROM nexora.tenant_rate_limits ORDER BY tenant_id"
                ).fetchall()
                assert visible == [(tenant_a,)]
    finally:
        raw_pool.close()


def test_phase9_migration_enables_forced_rls_on_resilience_tables(postgres):
    rows = postgres.execute(
        """SELECT relname, relrowsecurity, relforcerowsecurity
           FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
           WHERE n.nspname='nexora'
             AND relname IN ('managed_keys','tenant_control_state',
                             'reconciliation_breaks','backup_restore_evidence')
           ORDER BY relname"""
    ).fetchall()
    assert len(rows) == 4
    assert all(enabled and forced for _, enabled, forced in rows)


def test_phase9_atomic_approval_order_function_is_idempotent(postgres):
    from decimal import Decimal
    connection = postgres
    tenant_id, portfolio_id, instrument_id, approval_id, now = _seed_paper_order_case(connection)
    connection.execute("BEGIN")
    connection.execute("SET LOCAL ROLE nexora_runtime_test")
    _bind_test_tenant(connection, tenant_id)
    args = (
        approval_id, "user-1", "d" * 64, "paper_order:create",
        "phase9-atomic-order-01", portfolio_id, instrument_id, "buy", Decimal("1.5"),
    )
    order_id = connection.execute(
        """SELECT nexora.create_approved_paper_order(%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
        args,
    ).fetchone()[0]
    retry_id = connection.execute(
        """SELECT nexora.create_approved_paper_order(%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
        args,
    ).fetchone()[0]
    assert retry_id == order_id
    connection.execute("COMMIT")
    consumed = connection.execute(
        "SELECT consumed_at FROM nexora.human_approvals WHERE tenant_id=%s AND approval_id=%s",
        (tenant_id, approval_id),
    ).fetchone()
    assert consumed is not None and consumed[0] is not None


def test_phase9_atomic_approval_rolls_back_consumption_on_order_failure(postgres):
    from decimal import Decimal
    connection = postgres
    tenant_id, portfolio_id, _instrument_id, approval_id, _now = _seed_paper_order_case(connection)
    connection.execute("BEGIN")
    connection.execute("SET LOCAL ROLE nexora_runtime_test")
    _bind_test_tenant(connection, tenant_id)
    with pytest.raises(Exception):
        connection.execute(
            """SELECT nexora.create_approved_paper_order(%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (
                approval_id, "user-1", "d" * 64, "paper_order:create",
                "phase9-atomic-order-fail", portfolio_id, uuid4(), "buy", Decimal("1"),
            ),
        )
    connection.execute("ROLLBACK")
    consumed = connection.execute(
        "SELECT consumed_at FROM nexora.human_approvals WHERE tenant_id=%s AND approval_id=%s",
        (tenant_id, approval_id),
    ).fetchone()
    assert consumed == (None,)


def test_phase9_kill_switch_state_is_tenant_isolated(postgres):
    connection = postgres
    tenant_a, tenant_b = uuid4(), uuid4()
    connection.execute(
        "INSERT INTO nexora.tenants(tenant_id,tenant_key,display_name,territory_code) VALUES (%s,%s,%s,'DE'),(%s,%s,%s,'DE')",
        (tenant_a, f"halt-a-{tenant_a}", "Halt Tenant A",
         tenant_b, f"halt-b-{tenant_b}", "Halt Tenant B"),
    )
    connection.execute(
        "INSERT INTO nexora.tenant_control_state(tenant_id,halted,halt_reason,generation,changed_by) VALUES (%s,true,'incident',1,'risk'),(%s,false,NULL,1,'risk')",
        (tenant_a, tenant_b),
    )
    _tenant_transaction(connection, tenant_a)
    visible = connection.execute(
        "SELECT tenant_id,halted FROM nexora.tenant_control_state"
    ).fetchall()
    assert visible == [(tenant_a, True)]
    connection.execute("ROLLBACK")


def test_phase10_point_in_time_schema_enforces_tenant_rls_and_immutable_evidence(postgres):
    connection = postgres
    tenant_a, tenant_b = uuid4(), uuid4()
    connection.execute(
        "INSERT INTO nexora.tenants(tenant_id,tenant_key,display_name,territory_code) VALUES (%s,%s,%s,'DE'),(%s,%s,%s,'DE')",
        (tenant_a, f"p10-{tenant_a}", "Phase10 A", tenant_b, f"p10-{tenant_b}", "Phase10 B"),
    )
    instrument_id = uuid4()
    connection.execute(
        "INSERT INTO nexora.instruments(instrument_id,canonical_symbol,asset_class,quote_currency) VALUES (%s,%s,'equity','EUR')",
        (instrument_id, f"PIT_{instrument_id.hex[:8].upper()}"),
    )
    snapshot_id = uuid4()
    connection.execute(
        """INSERT INTO nexora.dataset_snapshots
           (tenant_id,snapshot_id,dataset_id,as_of_ts,manifest_sha256,manifest)
           VALUES (%s,%s,'pit-test',100,%s,'{"sources":["vendor-a"]}'::jsonb)""",
        (tenant_a, snapshot_id, "a" * 64),
    )
    experiment_id = uuid4()
    _tenant_transaction(connection, tenant_a)
    connection.execute(
        """INSERT INTO nexora.point_in_time_universe
           (tenant_id,instrument_id,valid_from_ts,valid_to_ts,known_at_ts,source_id)
           VALUES (%s,%s,200,NULL,100,'index-vendor')""",
        (tenant_a, instrument_id),
    )
    connection.execute(
        """INSERT INTO nexora.research_experiment_registrations
           (tenant_id,experiment_id,registration_hash,snapshot_id,code_commit_sha,
            configuration_sha256,cost_assumptions,registered_by)
           VALUES (%s,%s,%s,%s,%s,%s,'{"spread_bps":1}'::jsonb,'author-a')""",
        (tenant_a, experiment_id, "b" * 64, snapshot_id, "c" * 40, "d" * 64),
    )
    connection.execute("SAVEPOINT invalid_replication")
    with pytest.raises(Exception):
        connection.execute(
            """INSERT INTO nexora.research_experiment_evaluations
               (tenant_id,experiment_id,evaluation_kind,split_number,train_start_ts,
                train_end_ts,test_start_ts,test_end_ts,embargo_seconds,metrics,result_sha256)
               VALUES (%s,%s,'replication',0,1,10,10,20,0,'{}'::jsonb,%s)""",
            (tenant_a, experiment_id, "e" * 64),
        )
    connection.execute("ROLLBACK TO SAVEPOINT invalid_replication")
    connection.execute("RELEASE SAVEPOINT invalid_replication")
    connection.execute(
        """INSERT INTO nexora.research_experiment_evaluations
           (tenant_id,experiment_id,evaluation_kind,split_number,train_start_ts,
            train_end_ts,test_start_ts,test_end_ts,embargo_seconds,metrics,result_sha256,
            reviewer_subject,independently_reproduced)
           VALUES (%s,%s,'replication',0,1,10,10,20,0,'{}'::jsonb,%s,'independent-reviewer',true)""",
        (tenant_a, experiment_id, "e" * 64),
    )
    connection.execute("COMMIT")

    _tenant_transaction(connection, tenant_b)
    visible = connection.execute(
        "SELECT count(*) FROM nexora.dataset_snapshots WHERE snapshot_id=%s", (snapshot_id,)
    ).fetchone()[0]
    assert visible == 0
    connection.execute("COMMIT")

    _tenant_transaction(connection, tenant_a)
    with pytest.raises(Exception, match="immutable research evidence"):
        connection.execute(
            "UPDATE nexora.dataset_snapshots SET dataset_id='tampered' WHERE snapshot_id=%s",
            (snapshot_id,),
        )
    connection.execute("ROLLBACK")

    rows = connection.execute(
        """SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity
           FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
           WHERE n.nspname='nexora' AND c.relname IN
             ('dataset_snapshots','point_in_time_universe','corporate_action_revisions',
              'research_experiment_registrations','research_experiment_evaluations')"""
    ).fetchall()
    assert len(rows) == 5
    assert all(enabled and forced for _, enabled, forced in rows)



def test_phase9_kill_switch_generation_cas_rejects_stale_writer(postgres):
    """Exercise the durable PostgreSQL kill-switch CAS and stale-writer path."""
    connection = postgres
    tenant_id = uuid4()
    connection.execute(
        "INSERT INTO nexora.tenants(tenant_id,tenant_key,display_name,territory_code) VALUES (%s,%s,%s,'DE')",
        (tenant_id, f"phase9-cas-{tenant_id}", "Phase 9 CAS Tenant"),
    )

    # First writer creates generation 1 from the absent/zero state.
    first = connection.execute(
        """INSERT INTO nexora.tenant_control_state
           (tenant_id,halted,halt_reason,generation,changed_by)
           SELECT %s,true,'risk incident',1,'risk-officer' WHERE %s=0
           ON CONFLICT (tenant_id) DO UPDATE SET
             halted=EXCLUDED.halted, halt_reason=EXCLUDED.halt_reason,
             generation=nexora.tenant_control_state.generation + 1,
             changed_by=EXCLUDED.changed_by, changed_at=clock_timestamp()
           WHERE nexora.tenant_control_state.generation=%s
           RETURNING halted,halt_reason,generation""",
        (tenant_id, 0, 0),
    ).fetchone()
    assert first == (True, "risk incident", 1)

    # A stale second writer must not overwrite the halt or advance generation.
    stale = connection.execute(
        """INSERT INTO nexora.tenant_control_state
           (tenant_id,halted,halt_reason,generation,changed_by)
           SELECT %s,false,NULL,1,'operator' WHERE %s=0
           ON CONFLICT (tenant_id) DO UPDATE SET
             halted=EXCLUDED.halted, halt_reason=EXCLUDED.halt_reason,
             generation=nexora.tenant_control_state.generation + 1,
             changed_by=EXCLUDED.changed_by, changed_at=clock_timestamp()
           WHERE nexora.tenant_control_state.generation=%s
           RETURNING halted,halt_reason,generation""",
        (tenant_id, 0, 0),
    ).fetchone()
    assert stale is None

    current = connection.execute(
        "SELECT halted,halt_reason,generation FROM nexora.tenant_control_state WHERE tenant_id=%s",
        (tenant_id,),
    ).fetchone()
    assert current == (True, "risk incident", 1)


def test_phase9_kill_switch_resume_requires_generation_and_reason_clear(postgres):
    """A resume is accepted only against the current generation."""
    connection = postgres
    tenant_id = uuid4()
    connection.execute(
        "INSERT INTO nexora.tenants(tenant_id,tenant_key,display_name,territory_code) VALUES (%s,%s,%s,'DE')",
        (tenant_id, f"phase9-resume-{tenant_id}", "Phase 9 Resume Tenant"),
    )
    connection.execute(
        """INSERT INTO nexora.tenant_control_state
           (tenant_id,halted,halt_reason,generation,changed_by)
           VALUES (%s,true,'security incident',4,'security')""",
        (tenant_id,),
    )
    resumed = connection.execute(
        """UPDATE nexora.tenant_control_state
           SET halted=false,halt_reason=NULL,generation=generation+1,
               changed_by=%s,changed_at=clock_timestamp()
           WHERE tenant_id=%s AND generation=4
           RETURNING halted,halt_reason,generation""",
        ("independent-operator|clearance:" + "f" * 64, tenant_id),
    ).fetchone()
    assert resumed == (False, None, 5)

    stale_resume = connection.execute(
        """UPDATE nexora.tenant_control_state
           SET halted=false,halt_reason=NULL,generation=generation+1
           WHERE tenant_id=%s AND generation=4
           RETURNING generation""",
        (tenant_id,),
    ).fetchone()
    assert stale_resume is None



def _make_real_postgres_operations_store(
    connection, tenant_id, scopes, *, recovery_evidence_verifier=None,
    operational_approval_verifier=None,
):
    from contextlib import contextmanager

    from nexora.operations.postgres import PostgresOperationsStore
    from nexora.security.identity import (
        AuthenticationBoundary, TenantMembership, VerifiedTokenClaims,
    )
    from nexora.storage.postgres import PostgresTenantDatabase

    class Verifier:
        def verify(self, token, *, issuer, audience, now_ts):
            assert token == "phase9-operations-token"
            return VerifiedTokenClaims(
                subject="risk-operator", issuer=issuer, audiences=(audience,),
                issued_at=now_ts - 10, not_before=now_ts - 10,
                expires_at=now_ts + 300, token_id="phase9-operations-token-id",
            )

    class Memberships:
        def get_membership(self, *, subject, tenant_id):
            if subject != "risk-operator" or tenant_id != str(expected_tenant):
                return None
            return TenantMembership(
                subject, tenant_id, frozenset({"risk_officer"}),
                frozenset(scopes), True,
            )

    class RuntimeConnection:
        def __init__(self, raw):
            self.raw = raw

        @contextmanager
        def transaction(self):
            with self.raw.transaction():
                self.raw.execute("SET LOCAL ROLE nexora_runtime_test")
                yield self

        def execute(self, query, params=()):
            return self.raw.execute(query, params)

    class RuntimePool:
        @contextmanager
        def connection(self):
            yield RuntimeConnection(connection)

        def close(self):
            return None

    expected_tenant = tenant_id
    authentication = AuthenticationBoundary(
        verifier=Verifier(), memberships=Memberships(),
        issuer="https://issuer.example", audience="nexora-api",
        revocations=NeverRevoked(),
    )
    database = PostgresTenantDatabase(
        pool=RuntimePool(), authentication=authentication,
        tenant_context_signing_key=TEST_CONTEXT_KEY,
        tenant_context_key_id=TEST_CONTEXT_KEY_ID,
        statement_timeout_ms=5000, lock_timeout_ms=1000,
        idle_transaction_timeout_ms=5000,
    )
    return PostgresOperationsStore(
        database, recovery_evidence_verifier=recovery_evidence_verifier,
        operational_approval_verifier=operational_approval_verifier,
    )


def test_phase9_postgres_kill_switch_adapter_end_to_end_and_scope_enforcement(postgres):
    from nexora.operations.resilience import HaltReason, KillSwitch

    connection = postgres
    tenant_id = uuid4()
    connection.execute(
        "INSERT INTO nexora.tenants(tenant_id,tenant_key,display_name,territory_code) VALUES (%s,%s,%s,'DE')",
        (tenant_id, f"phase9-ops-{tenant_id}", "Phase 9 Operations Tenant"),
    )
    class TestOperationalApprovalVerifier:
        def verify(self, *, tenant_id, actor, action, evidence_sha256, now_ts):
            return (
                str(tenant_id) == str(tenant_id_value)
                and actor == "risk-operator"
                and action == "risk:control:resume"
                and evidence_sha256 == "e" * 64
            )

    tenant_id_value = tenant_id
    store = _make_real_postgres_operations_store(
        connection, tenant_id, {"risk:control:read", "risk:control:write"},
        operational_approval_verifier=TestOperationalApprovalVerifier(),
    )
    switch = KillSwitch(store)
    token = "phase9-operations-token"

    initial = switch.is_halted(
        tenant_id=str(tenant_id), bearer_token=token, now_ts=1000
    )
    assert initial is False

    halted = switch.halt(
        tenant_id=str(tenant_id), reason=HaltReason.RISK_BREACH,
        actor="risk-operator", bearer_token=token, now_ts=1001,
    )
    assert (halted.halted, halted.reason, halted.generation) == (
        True, "risk_breach", 1
    )
    assert switch.is_halted(
        tenant_id=str(tenant_id), bearer_token=token, now_ts=1002
    ) is True

    # Repeated halt is idempotent and does not advance the generation.
    repeated = switch.halt(
        tenant_id=str(tenant_id), reason=HaltReason.OPERATOR_REQUEST,
        actor="risk-operator", bearer_token=token, now_ts=1003,
    )
    assert repeated == halted

    # Resume is accepted only with independent clearance evidence.
    resumed = switch.resume(
        tenant_id=str(tenant_id), actor="risk-operator",
        independent_clearance="e" * 64, bearer_token=token, now_ts=1004,
    )
    assert (resumed.halted, resumed.reason, resumed.generation) == (
        False, None, 2
    )

    # A caller with read-only scope cannot change the persisted control.
    read_only = _make_real_postgres_operations_store(
        connection, tenant_id, {"risk:control:read"}
    )
    with pytest.raises(PermissionError):
        read_only.compare_and_set(
            tenant_id=str(tenant_id), bearer_token=token, now_ts=1005,
            expected_generation=2, halted=True, reason="risk_breach",
            actor="risk-operator",
        )

    persisted = store.read(
        tenant_id=str(tenant_id), bearer_token=token, now_ts=1006
    )
    assert persisted == resumed



def test_postgres_shared_rate_limiter_uses_database_clock_and_rolls_window(postgres):
    """Caller clock values cannot shift the shared quota window; DB time controls rollover."""
    from contextlib import contextmanager
    from psycopg_pool import ConnectionPool

    from nexora.api_rate_limit_postgres import PostgresAtomicWindowStore
    from nexora.api_security import RateLimitPolicy, TenantRateLimiter

    raw_pool = ConnectionPool(
        conninfo=os.environ["NEXORA_TEST_POSTGRES_DSN"], min_size=1, max_size=3, open=True
    )

    class RuntimeConnection:
        def __init__(self, raw):
            self.raw = raw

        @contextmanager
        def transaction(self):
            with self.raw.transaction():
                self.raw.execute("SET LOCAL ROLE nexora_runtime_test")
                yield self

        def execute(self, query, params=()):
            return self.raw.execute(query, params)

    class RuntimePool:
        @contextmanager
        def connection(self):
            with raw_pool.connection() as raw:
                yield RuntimeConnection(raw)

    tenant = str(uuid4())
    _create_test_tenant(postgres, tenant, label="window")
    try:
        limiter = TenantRateLimiter(
            PostgresAtomicWindowStore(
            pool=RuntimePool(),
            tenant_context_signing_key=TEST_CONTEXT_KEY,
            tenant_context_key_id=TEST_CONTEXT_KEY_ID,
        ),
            RateLimitPolicy(requests=2, window_seconds=60),
            require_shared_store=True,
        )
        assert limiter.check(tenant, now=0.0).allowed
        assert limiter.check(tenant, now=10**12).allowed
        assert limiter.check(tenant, now=-10**12).allowed is False

        # Move only this tenant's persisted window beyond expiry using the DB clock.
        with raw_pool.connection() as raw:
            raw.execute(
                """UPDATE nexora.tenant_rate_limits
                   SET window_started_at = clock_timestamp() - INTERVAL '61 seconds'
                   WHERE tenant_id = %s""",
                (tenant,),
            )
        assert limiter.check(tenant, now=10**12).allowed
        with raw_pool.connection() as raw:
            count = raw.execute(
                "SELECT request_count FROM nexora.tenant_rate_limits WHERE tenant_id=%s",
                (tenant,),
            ).fetchone()[0]
            assert count == 1
    finally:
        raw_pool.close()


def test_postgres_shared_rate_limiter_pruning_is_tenant_scoped(postgres):
    """Maintenance deletes only the requested tenant's expired quota row."""
    from contextlib import contextmanager
    from psycopg_pool import ConnectionPool

    from nexora.api_rate_limit_postgres import PostgresAtomicWindowStore
    from nexora.api_security import RateLimitPolicy

    raw_pool = ConnectionPool(
        conninfo=os.environ["NEXORA_TEST_POSTGRES_DSN"], min_size=1, max_size=3, open=True
    )

    class RuntimeConnection:
        def __init__(self, raw):
            self.raw = raw

        @contextmanager
        def transaction(self):
            with self.raw.transaction():
                self.raw.execute("SET LOCAL ROLE nexora_runtime_test")
                yield self

        def execute(self, query, params=()):
            return self.raw.execute(query, params)

    class RuntimePool:
        @contextmanager
        def connection(self):
            with raw_pool.connection() as raw:
                yield RuntimeConnection(raw)

    tenant_a, tenant_b = str(uuid4()), str(uuid4())
    _create_test_tenant(postgres, tenant_a, label="prune-a")
    _create_test_tenant(postgres, tenant_b, label="prune-b")
    store = PostgresAtomicWindowStore(
            pool=RuntimePool(),
            tenant_context_signing_key=TEST_CONTEXT_KEY,
            tenant_context_key_id=TEST_CONTEXT_KEY_ID,
        )
    try:
        policy = RateLimitPolicy(requests=1, window_seconds=60)
        assert store.consume(tenant_a, 0.0, policy).allowed
        assert store.consume(tenant_b, 0.0, policy).allowed
        with raw_pool.connection() as raw:
            raw.execute(
                """UPDATE nexora.tenant_rate_limits
                   SET last_seen_at = clock_timestamp() - INTERVAL '2 seconds'
                   WHERE tenant_id IN (%s, %s)""",
                (tenant_a, tenant_b),
            )

        # A denied request refreshes activity and prevents cleanup from deleting
        # the active tenant's quota row and unintentionally resetting its limit.
        assert store.consume(tenant_a, 0.0, policy).allowed is False
        assert store.prune_expired(tenant_a, retention_seconds=1) == 0
        assert store.prune_expired(tenant_b, retention_seconds=1) == 1
        with raw_pool.connection() as raw:
            remaining = raw.execute(
                "SELECT tenant_id FROM nexora.tenant_rate_limits WHERE tenant_id IN (%s, %s) ORDER BY tenant_id",
                (tenant_a, tenant_b),
            ).fetchall()
        assert remaining == [(tenant_a,)]

        with raw_pool.connection() as raw:
            raw.execute(
                """UPDATE nexora.tenant_rate_limits
                   SET last_seen_at = clock_timestamp() - INTERVAL '2 seconds'
                   WHERE tenant_id = %s""",
                (tenant_a,),
            )
        assert store.prune_expired(tenant_a, retention_seconds=1) == 1

        for invalid in (0, -1, True, 1.5):
            with pytest.raises(ValueError):
                store.prune_expired(tenant_a, retention_seconds=invalid)
    finally:
        raw_pool.close()


# PostgreSQL atomic paper accounting acceptance (migration 0009).

def test_phase12_postgres_paper_fill_accounting_is_atomic_and_tenant_scoped(postgres):
    from decimal import Decimal

    connection = postgres
    tenant_id, portfolio_id, instrument_id = uuid4(), uuid4(), uuid4()
    approval_id = uuid4()
    buy_order_id, sell_order_id = uuid4(), uuid4()
    buy_fill_id, sell_fill_id = uuid4(), uuid4()
    now = datetime.now(timezone.utc)

    connection.execute(
        "INSERT INTO nexora.tenants(tenant_id,tenant_key,display_name,territory_code) VALUES (%s,%s,%s,'DE')",
        (tenant_id, f"p12-{tenant_id}", "Phase12 Accounting Tenant"),
    )
    connection.execute(
        """INSERT INTO nexora.portfolios(tenant_id,portfolio_id,name,base_currency)
           VALUES (%s,%s,'Phase12 paper portfolio','USD')""",
        (tenant_id, portfolio_id),
    )
    connection.execute(
        """INSERT INTO nexora.instruments(instrument_id,canonical_symbol,asset_class,quote_currency)
           VALUES (%s,%s,'fx','EUR')""",
        (instrument_id, f"P12_{instrument_id.hex[:8].upper()}"),
    )
    connection.execute(
        """INSERT INTO nexora.human_approvals
           (tenant_id,approval_id,nonce_hash,initiator_subject,approver_subject,
            decision_hash,action_scope,authentication_strength,mfa_verified_at,expires_at)
           VALUES (%s,%s,%s,'initiator','risk-officer',%s,'paper_order:create',
                   'mfa',%s,%s)""",
        (tenant_id, approval_id, "a" * 64, "b" * 64,
         now - timedelta(seconds=5), now + timedelta(hours=1)),
    )
    for order_id, key, side, quantity in (
        (buy_order_id, "p12-buy-order-0001", "buy", Decimal("2")),
        (sell_order_id, "p12-sell-order-0001", "sell", Decimal("1")),
    ):
        connection.execute(
            """INSERT INTO nexora.paper_orders
               (tenant_id,order_id,portfolio_id,instrument_id,approval_id,
                idempotency_key,decision_hash,side,quantity,order_status)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,'pending')""",
            (tenant_id, order_id, portfolio_id, instrument_id, approval_id,
             key, "b" * 64, side, quantity),
        )
    connection.execute(
        """INSERT INTO nexora.paper_accounting_accounts
           (tenant_id,portfolio_id,base_currency,cash_base)
           VALUES (%s,%s,'USD',10000)""",
        (tenant_id, portfolio_id),
    )

    _tenant_transaction(connection, tenant_id)
    first = (
        buy_fill_id, buy_order_id, Decimal("100"), Decimal("2"),
        Decimal("2"), "EUR", now + timedelta(seconds=1),
        Decimal("1"), Decimal("1.2"), Decimal("1.2"),
    )
    created = connection.execute(
        """SELECT nexora.record_paper_fill_and_accounting(
             %s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""", first
    ).fetchone()[0]
    retry = connection.execute(
        """SELECT nexora.record_paper_fill_and_accounting(
             %s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""", first
    ).fetchone()[0]
    assert created == buy_fill_id and retry == buy_fill_id

    second = (
        sell_fill_id, sell_order_id, Decimal("130"), Decimal("1"),
        Decimal("1"), "EUR", now + timedelta(seconds=2),
        Decimal("1"), Decimal("1.2"), Decimal("1.2"),
    )
    connection.execute(
        """SELECT nexora.record_paper_fill_and_accounting(
             %s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""", second
    )
    assert connection.execute(
        "SELECT nexora.verify_paper_accounting_audit(%s)", (portfolio_id,)
    ).fetchone()[0] is True

    account = connection.execute(
        """SELECT cash_base,realized_pnl_base,fees_paid_base,audit_head_hash
           FROM nexora.paper_accounting_accounts
           WHERE tenant_id=%s AND portfolio_id=%s""",
        (tenant_id, portfolio_id),
    ).fetchone()
    assert account[0] == Decimal("9912.4000000000")
    assert account[1] == Decimal("36.0000000000")
    assert account[2] == Decimal("3.6000000000")
    assert account[3] != "0" * 64
    position = connection.execute(
        """SELECT quantity,average_cost_base
           FROM nexora.paper_accounting_positions
           WHERE tenant_id=%s AND portfolio_id=%s AND instrument_id=%s""",
        (tenant_id, portfolio_id, instrument_id),
    ).fetchone()
    assert position == (Decimal("1.000000000000"), Decimal("120.0000000000"))
    assert connection.execute(
        "SELECT order_status FROM nexora.paper_orders WHERE tenant_id=%s AND order_id=%s",
        (tenant_id, buy_order_id),
    ).fetchone() == ("filled",)
    assert connection.execute(
        "SELECT count(*) FROM nexora.paper_accounting_audit WHERE tenant_id=%s AND portfolio_id=%s",
        (tenant_id, portfolio_id),
    ).fetchone()[0] == 2

    # A rejected overfill must roll back every affected table and leave the order pending.
    bad_order_id = uuid4()
    bad_fill_id = uuid4()
    connection.execute(
        """INSERT INTO nexora.paper_orders
           (tenant_id,order_id,portfolio_id,instrument_id,approval_id,
            idempotency_key,decision_hash,side,quantity,order_status)
           VALUES (%s,%s,%s,%s,%s,%s,%s,'buy',1,'pending')""",
        (tenant_id, bad_order_id, portfolio_id, instrument_id, approval_id,
         f"p12-overfill-{bad_order_id}", "c" * 64),
    )
    connection.execute("SAVEPOINT phase12_overfill")
    with pytest.raises(Exception, match="overfill"):
        connection.execute(
            """SELECT nexora.record_paper_fill_and_accounting(
                 %s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (bad_fill_id, bad_order_id, Decimal("100"), Decimal("2"),
             Decimal("0"), "EUR", now + timedelta(seconds=3),
             Decimal("1"), Decimal("1.2"), Decimal("1.2")),
        )
    connection.execute("ROLLBACK TO SAVEPOINT phase12_overfill")
    connection.execute("RELEASE SAVEPOINT phase12_overfill")
    assert connection.execute(
        "SELECT order_status FROM nexora.paper_orders WHERE tenant_id=%s AND order_id=%s",
        (tenant_id, bad_order_id),
    ).fetchone() == ("pending",)
    assert connection.execute(
        "SELECT count(*) FROM nexora.paper_fills WHERE tenant_id=%s AND order_id=%s",
        (tenant_id, bad_order_id),
    ).fetchone()[0] == 0
    assert connection.execute(
        "SELECT count(*) FROM nexora.transactional_outbox WHERE tenant_id=%s AND event_id=%s",
        (tenant_id, str(bad_fill_id)),
    ).fetchone()[0] == 0
    connection.execute("COMMIT")


def test_phase12_postgres_accounting_audit_is_append_only_and_detects_tampering(postgres):
    import psycopg

    connection = postgres
    tenant_id, portfolio_id, instrument_id = uuid4(), uuid4(), uuid4()
    approval_id, order_id, fill_id = uuid4(), uuid4(), uuid4()
    now = datetime.now(timezone.utc)
    connection.execute(
        "INSERT INTO nexora.tenants(tenant_id,tenant_key,display_name,territory_code) VALUES (%s,%s,%s,'DE')",
        (tenant_id, f"p12-audit-{tenant_id}", "Phase12 Audit Tenant"),
    )
    connection.execute(
        """INSERT INTO nexora.portfolios(tenant_id,portfolio_id,name,base_currency)
           VALUES (%s,%s,'Phase12 audit portfolio','USD')""",
        (tenant_id, portfolio_id),
    )
    connection.execute(
        """INSERT INTO nexora.instruments(instrument_id,canonical_symbol,asset_class,quote_currency)
           VALUES (%s,%s,'fx','EUR')""",
        (instrument_id, f"P12A_{instrument_id.hex[:8].upper()}"),
    )
    connection.execute(
        """INSERT INTO nexora.human_approvals
           (tenant_id,approval_id,nonce_hash,initiator_subject,approver_subject,
            decision_hash,action_scope,authentication_strength,mfa_verified_at,expires_at)
           VALUES (%s,%s,%s,'initiator','risk-officer',%s,'paper_order:create',
                   'mfa',%s,%s)""",
        (tenant_id, approval_id, "d" * 64, "e" * 64,
         now - timedelta(seconds=5), now + timedelta(hours=1)),
    )
    connection.execute(
        """INSERT INTO nexora.paper_orders
           (tenant_id,order_id,portfolio_id,instrument_id,approval_id,
            idempotency_key,decision_hash,side,quantity,order_status)
           VALUES (%s,%s,%s,%s,%s,%s,%s,'buy',1,'pending')""",
        (tenant_id, order_id, portfolio_id, instrument_id, approval_id,
         f"p12-audit-order-{order_id}", "e" * 64),
    )
    connection.execute(
        """INSERT INTO nexora.paper_accounting_accounts
           (tenant_id,portfolio_id,base_currency,cash_base)
           VALUES (%s,%s,'USD',1000)""",
        (tenant_id, portfolio_id),
    )
    _tenant_transaction(connection, tenant_id)
    connection.execute(
        """SELECT nexora.record_paper_fill_and_accounting(
             %s,%s,100,1,0,'EUR',%s,1,1.2,1.2)""",
        (fill_id, order_id, now + timedelta(seconds=1)),
    )
    assert connection.execute(
        "SELECT nexora.verify_paper_accounting_audit(%s)", (portfolio_id,)
    ).fetchone()[0] is True
    connection.execute("SAVEPOINT phase12_audit_delete")
    with pytest.raises(psycopg.errors.RaiseException):
        connection.execute(
            "DELETE FROM nexora.paper_accounting_audit WHERE tenant_id=%s AND fill_id=%s",
            (tenant_id, fill_id),
        )
    connection.execute("ROLLBACK TO SAVEPOINT phase12_audit_delete")
    connection.execute("RELEASE SAVEPOINT phase12_audit_delete")
    connection.execute("COMMIT")

    # Privileged tampering outside the runtime role must be detected on the next verification.
    connection.execute(
        "DROP TRIGGER paper_accounting_audit_immutable ON nexora.paper_accounting_audit"
    )
    connection.execute(
        "UPDATE nexora.paper_accounting_audit SET payload='{}'::jsonb WHERE tenant_id=%s AND fill_id=%s",
        (tenant_id, fill_id),
    )
    _tenant_transaction(connection, tenant_id)
    assert connection.execute(
        "SELECT nexora.verify_paper_accounting_audit(%s)", (portfolio_id,)
    ).fetchone()[0] is False
    connection.execute("ROLLBACK")


def test_phase12_postgres_concurrent_duplicate_fill_has_one_accounting_effect(postgres):
    from concurrent.futures import ThreadPoolExecutor
    from decimal import Decimal
    import threading
    from psycopg_pool import ConnectionPool

    connection = postgres
    tenant_id, portfolio_id, instrument_id = uuid4(), uuid4(), uuid4()
    approval_id, order_id, fill_id = uuid4(), uuid4(), uuid4()
    now = datetime.now(timezone.utc)
    connection.execute(
        "INSERT INTO nexora.tenants(tenant_id,tenant_key,display_name,territory_code) VALUES (%s,%s,%s,'DE')",
        (tenant_id, f"p12-concurrent-{tenant_id}", "Phase12 Concurrent Tenant"),
    )
    connection.execute(
        """INSERT INTO nexora.portfolios(tenant_id,portfolio_id,name,base_currency)
           VALUES (%s,%s,'Concurrent paper portfolio','USD')""",
        (tenant_id, portfolio_id),
    )
    connection.execute(
        """INSERT INTO nexora.instruments(instrument_id,canonical_symbol,asset_class,quote_currency)
           VALUES (%s,%s,'fx','EUR')""",
        (instrument_id, f"P12C_{instrument_id.hex[:8].upper()}"),
    )
    connection.execute(
        """INSERT INTO nexora.human_approvals
           (tenant_id,approval_id,nonce_hash,initiator_subject,approver_subject,
            decision_hash,action_scope,authentication_strength,mfa_verified_at,expires_at)
           VALUES (%s,%s,%s,'initiator','risk-officer',%s,'paper_order:create',
                   'mfa',%s,%s)""",
        (tenant_id, approval_id, "f" * 64, "a" * 64,
         now - timedelta(seconds=5), now + timedelta(hours=1)),
    )
    connection.execute(
        """INSERT INTO nexora.paper_orders
           (tenant_id,order_id,portfolio_id,instrument_id,approval_id,
            idempotency_key,decision_hash,side,quantity,order_status)
           VALUES (%s,%s,%s,%s,%s,%s,%s,'buy',1,'pending')""",
        (tenant_id, order_id, portfolio_id, instrument_id, approval_id,
         f"p12-concurrent-order-{order_id}", "a" * 64),
    )
    connection.execute(
        """INSERT INTO nexora.paper_accounting_accounts
           (tenant_id,portfolio_id,base_currency,cash_base)
           VALUES (%s,%s,'USD',1000)""",
        (tenant_id, portfolio_id),
    )

    dsn = os.environ["NEXORA_TEST_POSTGRES_DSN"]
    pool = ConnectionPool(conninfo=dsn, min_size=2, max_size=2, open=True)
    barrier = threading.Barrier(2)
    args = (
        fill_id, order_id, Decimal("100"), Decimal("1"), Decimal("1"),
        "EUR", now + timedelta(seconds=1), Decimal("1"),
        Decimal("1.2"), Decimal("1.2"),
    )

    def submit_duplicate():
        barrier.wait(timeout=10)
        with pool.connection() as conn:
            with conn.transaction():
                conn.execute("SET LOCAL ROLE nexora_runtime_test")
                _bind_test_tenant(conn, tenant_id)
                return conn.execute(
                    """SELECT nexora.record_paper_fill_and_accounting(
                         %s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    args,
                ).fetchone()[0]

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(lambda _: submit_duplicate(), range(2)))
    finally:
        pool.close()

    assert results == [fill_id, fill_id]
    assert connection.execute(
        "SELECT count(*) FROM nexora.paper_fills WHERE tenant_id=%s AND order_id=%s",
        (tenant_id, order_id),
    ).fetchone()[0] == 1
    assert connection.execute(
        "SELECT count(*) FROM nexora.paper_accounting_fills WHERE tenant_id=%s AND portfolio_id=%s",
        (tenant_id, portfolio_id),
    ).fetchone()[0] == 1
    assert connection.execute(
        "SELECT cash_base FROM nexora.paper_accounting_accounts WHERE tenant_id=%s AND portfolio_id=%s",
        (tenant_id, portfolio_id),
    ).fetchone()[0] == Decimal("878.8000000000")
    outbox = connection.execute(
        """SELECT topic,state,payload_sha256,
                  encode(public.digest(convert_to(payload::text,'UTF8'),'sha256'),'hex')
           FROM nexora.transactional_outbox
           WHERE tenant_id=%s AND event_id=%s""",
        (tenant_id, str(fill_id)),
    ).fetchone()
    assert outbox is not None
    assert outbox[0:2] == ("paper.fill.recorded","pending")
    assert len(outbox[2].strip()) == 64
    assert outbox[2].strip() == outbox[3]
    assert connection.execute(
        "SELECT count(*) FROM nexora.transactional_outbox WHERE tenant_id=%s AND topic='paper.fill.recorded'",
        (tenant_id,),
    ).fetchone()[0] == 1

    # A conflicting pre-existing outbox identity must abort the fill/accounting transaction.
    bad_order_id, bad_fill_id = uuid4(), uuid4()
    connection.execute(
        """INSERT INTO nexora.paper_orders
           (tenant_id,order_id,portfolio_id,instrument_id,approval_id,
            idempotency_key,decision_hash,side,quantity,order_status)
           VALUES (%s,%s,%s,%s,%s,%s,%s,'buy',1,'pending')""",
        (tenant_id,bad_order_id,portfolio_id,instrument_id,approval_id,
         f"p12-outbox-conflict-{bad_order_id}","a"*64),
    )
    connection.execute(
        """INSERT INTO nexora.transactional_outbox
           (tenant_id,event_id,topic,payload,payload_sha256,occurred_at,state)
           VALUES (%s,%s,'paper.fill.recorded','{"conflict":true}'::jsonb,%s,%s,'pending')""",
        (tenant_id,str(bad_fill_id),"f"*64,now+timedelta(seconds=2)),
    )
    _tenant_transaction(connection,tenant_id)
    connection.execute("SAVEPOINT phase6_outbox_conflict")
    psycopg = pytest.importorskip("psycopg")
    with pytest.raises(psycopg.errors.RaiseException,match="outbox event identity conflicts"):
        connection.execute(
            """SELECT nexora.record_paper_fill_and_accounting(
                 %s,%s,100,1,0,'EUR',%s,1,1.2,1.2)""",
            (bad_fill_id,bad_order_id,now+timedelta(seconds=3)),
        )
    connection.execute("ROLLBACK TO SAVEPOINT phase6_outbox_conflict")
    connection.execute("RELEASE SAVEPOINT phase6_outbox_conflict")
    assert connection.execute(
        "SELECT count(*) FROM nexora.paper_fills WHERE tenant_id=%s AND fill_id=%s",
        (tenant_id,bad_fill_id),
    ).fetchone()[0] == 0
    assert connection.execute(
        "SELECT order_status FROM nexora.paper_orders WHERE tenant_id=%s AND order_id=%s",
        (tenant_id,bad_order_id),
    ).fetchone() == ("pending",)
    connection.execute("COMMIT")


def test_phase9_operational_evidence_is_immutable_and_state_transitions_are_guarded(postgres):
    connection = postgres
    psycopg = pytest.importorskip("psycopg")
    tenant_id = uuid4()
    now = datetime.now(timezone.utc)
    key_id = f"phase9-key-{tenant_id}"
    connection.execute(
        "INSERT INTO nexora.tenants(tenant_id,tenant_key,display_name,territory_code) VALUES (%s,%s,%s,'DE')",
        (tenant_id, f"phase9-{tenant_id}", "Phase 9 Guard Tenant"),
    )
    connection.execute(
        """INSERT INTO nexora.managed_keys
           (tenant_id,key_id,purpose,provider,algorithm,key_version,status)
           VALUES (%s,%s,'backup','test-kms','AES-256-GCM',1,'active')""",
        (tenant_id, key_id),
    )
    evidence_id = uuid4()
    connection.execute(
        """INSERT INTO nexora.backup_restore_evidence
           (tenant_id,evidence_id,operation,provider,immutable_reference,
            manifest_sha256,encryption_key_id,source_watermark,completed_at,
            duration_seconds,integrity_verified,tenant_scope_verified,outcome)
           VALUES (%s,%s,'restore_drill','test-provider','immutable://backup/1',
                   %s,%s,%s,%s,12.5,true,true,'success')""",
        (tenant_id, evidence_id, "a" * 64, key_id, now, now),
    )
    with pytest.raises(psycopg.errors.RaiseException):
        connection.execute(
            "UPDATE nexora.backup_restore_evidence SET outcome='failed' WHERE tenant_id=%s AND evidence_id=%s",
            (tenant_id, evidence_id),
        )
    with pytest.raises(psycopg.errors.RaiseException):
        connection.execute(
            "DELETE FROM nexora.backup_restore_evidence WHERE tenant_id=%s AND evidence_id=%s",
            (tenant_id, evidence_id),
        )

    connection.execute(
        """INSERT INTO nexora.tenant_control_state
           (tenant_id,halted,halt_reason,generation,changed_by)
           VALUES (%s,false,NULL,0,NULL)""",
        (tenant_id,),
    )
    with pytest.raises(psycopg.errors.RaiseException):
        connection.execute(
            """UPDATE nexora.tenant_control_state
               SET halted=false,halt_reason=NULL,generation=1,changed_by='operator'
               WHERE tenant_id=%s""",
            (tenant_id,),
        )
    connection.execute(
        """UPDATE nexora.tenant_control_state
           SET halted=true,halt_reason='independent safety stop',
               generation=1,changed_by='risk-officer'
           WHERE tenant_id=%s""",
        (tenant_id,),
    )
    with pytest.raises(psycopg.errors.RaiseException):
        connection.execute(
            """UPDATE nexora.tenant_control_state
               SET halted=false,halt_reason=NULL,generation=2,changed_by='operator'
               WHERE tenant_id=%s""",
            (tenant_id,),
        )
    connection.execute(
        """UPDATE nexora.tenant_control_state
           SET halted=false,halt_reason=NULL,generation=2,
               changed_by=%s
           WHERE tenant_id=%s""",
        ("operator|clearance:" + "b" * 64, tenant_id),
    )

    with pytest.raises(psycopg.errors.RaiseException):
        connection.execute(
            """UPDATE nexora.managed_keys
               SET status='retired',transition_reason='rotation'
               WHERE tenant_id=%s AND key_id=%s""",
            (tenant_id, key_id),
        )
    connection.execute(
        """UPDATE nexora.managed_keys
           SET status='retired',rotated_at=%s,transition_reason='rotation'
           WHERE tenant_id=%s AND key_id=%s""",
        (now, tenant_id, key_id),
    )

    break_id = uuid4()
    connection.execute(
        """INSERT INTO nexora.reconciliation_breaks
           (tenant_id,break_id,source_system,entity_type,entity_key,
            expected_hash,observed_hash,severity)
           VALUES (%s,%s,'ledger','fill','fill-1',%s,%s,'high')""",
        (tenant_id, break_id, "c" * 64, "d" * 64),
    )
    with pytest.raises(psycopg.errors.RaiseException):
        connection.execute(
            """UPDATE nexora.reconciliation_breaks
               SET status='resolved',resolved_at=%s
               WHERE tenant_id=%s AND break_id=%s""",
            (now, tenant_id, break_id),
        )
    connection.execute(
        """UPDATE nexora.reconciliation_breaks
           SET status='resolved',resolved_at=%s,resolution_evidence_hash=%s
           WHERE tenant_id=%s AND break_id=%s""",
        (now, "e" * 64, tenant_id, break_id),
    )



def test_tenant_rate_limit_rows_are_isolated_by_rls(postgres):
    connection = postgres
    tenant_a, tenant_b = str(uuid4()), str(uuid4())
    _create_test_tenant(connection, tenant_a, label="rate-rls-a")
    _create_test_tenant(connection, tenant_b, label="rate-rls-b")
    now = datetime.now(timezone.utc)
    connection.execute(
        """INSERT INTO nexora.tenant_rate_limits
           (tenant_id, window_started_at, request_count, last_seen_at)
           VALUES (%s,%s,1,%s),(%s,%s,2,%s)""",
        (tenant_a, now, now, tenant_b, now, now),
    )

    connection.execute("BEGIN")
    connection.execute("SET LOCAL ROLE nexora_runtime_test")
    _bind_test_tenant(connection, tenant_a, scopes=("api:rate-limit",))
    visible = connection.execute(
        "SELECT tenant_id, request_count FROM nexora.tenant_rate_limits ORDER BY tenant_id"
    ).fetchall()
    assert visible == [(tenant_a, 1)]

    psycopg = pytest.importorskip("psycopg")
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        connection.execute(
            """INSERT INTO nexora.tenant_rate_limits
               (tenant_id, window_started_at, request_count, last_seen_at)
               VALUES (%s,%s,1,%s)""",
            (tenant_b, now, now),
        )
    connection.execute("ROLLBACK")


class _RiskTestPrincipal:
    subject = "risk-store-integration-test"
    scopes = frozenset({"risk_state:read", "risk_state:write"})

    def __init__(self, tenant_id):
        self.tenant_id = tenant_id


class _RiskTestConnection:
    def __init__(self, connection, *, fail_audit=False):
        self._connection = connection
        self._fail_audit = fail_audit

    def execute(self, query, params=()):
        if self._fail_audit and "INSERT INTO nexora.risk_state_audit" in query:
            raise RuntimeError("injected audit insert failure")
        return self._connection.execute(query, params)


class _RiskTestDatabase:
    def __init__(self, connection, tenant_id, *, fail_audit=False):
        self.connection = connection
        self.tenant_id = tenant_id
        self.fail_audit = fail_audit

    from contextlib import contextmanager as _contextmanager

    @_contextmanager
    def tenant_transaction(self, *, bearer_token, requested_tenant_id, now_ts):
        assert bearer_token == "integration-test-token"
        assert str(requested_tenant_id) == str(self.tenant_id)
        assert isinstance(now_ts, int)
        self.connection.execute("BEGIN")
        try:
            self.connection.execute("SET LOCAL ROLE nexora_runtime_test")
            _bind_test_tenant(
                self.connection, self.tenant_id,
                subject_id=_RiskTestPrincipal.subject,
                scopes=_RiskTestPrincipal.scopes,
            )
            yield _RiskTestConnection(self.connection, fail_audit=self.fail_audit), _RiskTestPrincipal(self.tenant_id)
            self.connection.execute("COMMIT")
        except BaseException:
            self.connection.execute("ROLLBACK")
            raise


def _risk_test_state(as_of_ts=100, **changes):
    from nexora.risk.models import RiskState
    values = dict(
        day_start_equity=100_000.0, peak_equity=105_000.0,
        realized_pnl_today=-25.0, unrealized_pnl=10.0,
        daily_trades=2, open_positions=3, kill_switch_reason=None,
        as_of_ts=as_of_ts,
    )
    values.update(changes)
    return RiskState(**values)


def _risk_test_tenant(connection, label):
    tenant_id = uuid4()
    connection.execute(
        """INSERT INTO nexora.tenants
           (tenant_id,tenant_key,display_name,territory_code)
           VALUES (%s,%s,%s,'DE')""",
        (tenant_id, f"risk-store-{label}-{tenant_id}", f"Risk Store {label}"),
    )
    return tenant_id


def test_postgres_risk_state_store_versions_audit_and_tenant_isolation(postgres):
    from nexora.risk.postgres_state import (
        PostgresRiskStateStore, RiskStateVersionConflict,
    )
    connection = postgres
    tenant_a = _risk_test_tenant(connection, "a")
    tenant_b = _risk_test_tenant(connection, "b")
    store_a = PostgresRiskStateStore(_RiskTestDatabase(connection, tenant_a))
    store_b = PostgresRiskStateStore(_RiskTestDatabase(connection, tenant_b))
    common = dict(
        bearer_token="integration-test-token", tenant_id=str(tenant_a),
        now_ts=1_000, account_id="account-001",
    )

    with pytest.raises(ValueError, match="future"):
        store_a.save(
            **common, state=_risk_test_state(1_001), expected_version=0,
            event="future-dated-state",
        )

    assert store_a.save(
        **common, state=_risk_test_state(990), expected_version=0,
        event="initialize", source_digest_sha256="a" * 64,
    ) == 1
    assert store_a.load(**common) == (_risk_test_state(990), 1)
    assert store_a.audit_count(**common) == 1
    assert store_a.verify_audit_chain(**common) is True

    assert store_a.save(
        **common, state=_risk_test_state(995, realized_pnl_today=-50.0),
        expected_version=1, event="risk-update",
    ) == 2
    assert store_a.audit_count(**common) == 2
    assert store_a.verify_audit_chain(**common) is True
    with pytest.raises(RiskStateVersionConflict, match="version conflict"):
        store_a.save(
            **common, state=_risk_test_state(996), expected_version=1,
            event="stale-writer",
        )
    with pytest.raises(ValueError, match="monotonic"):
        store_a.save(
            **common, state=_risk_test_state(994), expected_version=2,
            event="older-state",
        )

    other_tenant = {**common, "tenant_id": str(tenant_b)}
    assert store_b.load(**other_tenant) is None
    assert store_b.audit_count(**other_tenant) == 0
    assert store_b.verify_audit_chain(**other_tenant) is True


def test_postgres_risk_state_snapshot_and_audit_are_append_only(postgres):
    from nexora.risk.postgres_state import PostgresRiskStateStore
    connection = postgres
    tenant_id = _risk_test_tenant(connection, "immutable")
    store = PostgresRiskStateStore(_RiskTestDatabase(connection, tenant_id))
    args = dict(
        bearer_token="integration-test-token", tenant_id=str(tenant_id),
        now_ts=1_000, account_id="account-immutable",
    )
    store.save(**args, state=_risk_test_state(), expected_version=0, event="initialize")

    import psycopg
    for statement, params in (
        ("UPDATE nexora.risk_snapshots SET state_hash=%s WHERE tenant_id=%s AND account_key=%s",
         ("b" * 64, tenant_id, "account-immutable")),
        ("DELETE FROM nexora.risk_snapshots WHERE tenant_id=%s AND account_key=%s",
         (tenant_id, "account-immutable")),
        ("UPDATE nexora.risk_state_audit SET event=%s WHERE tenant_id=%s AND account_key=%s",
         ("tampered", tenant_id, "account-immutable")),
        ("DELETE FROM nexora.risk_state_audit WHERE tenant_id=%s AND account_key=%s",
         (tenant_id, "account-immutable")),
    ):
        with pytest.raises(psycopg.errors.RaiseException):
            with _RiskTestDatabase(connection, tenant_id).tenant_transaction(
                bearer_token="integration-test-token",
                requested_tenant_id=str(tenant_id), now_ts=1_000,
            ) as (db, _principal):
                db.execute(statement, params)


def test_postgres_risk_state_save_rolls_back_snapshot_head_and_audit_together(postgres):
    from nexora.risk.postgres_state import PostgresRiskStateStore
    connection = postgres
    tenant_id = _risk_test_tenant(connection, "rollback")
    failing = PostgresRiskStateStore(
        _RiskTestDatabase(connection, tenant_id, fail_audit=True)
    )
    args = dict(
        bearer_token="integration-test-token", tenant_id=str(tenant_id),
        now_ts=1_000, account_id="account-rollback",
    )
    with pytest.raises(RuntimeError, match="injected audit insert failure"):
        failing.save(
            **args, state=_risk_test_state(), expected_version=0, event="must-rollback"
        )

    store = PostgresRiskStateStore(_RiskTestDatabase(connection, tenant_id))
    assert store.load(**args) is None
    assert store.audit_count(**args) == 0
    assert store.verify_audit_chain(**args) is True
    assert store.save(
        **args, state=_risk_test_state(), expected_version=0, event="retry-after-rollback"
    ) == 1


def test_postgres_risk_state_store_serializes_concurrent_first_writes(postgres):
    from concurrent.futures import ThreadPoolExecutor
    import os
    import psycopg
    from nexora.risk.postgres_state import (
        PostgresRiskStateStore, RiskStateVersionConflict,
    )
    connection = postgres
    tenant_id = _risk_test_tenant(connection, "concurrent")
    dsn = os.getenv("NEXORA_TEST_POSTGRES_DSN")
    assert dsn
    def attempt(event):
        with psycopg.connect(dsn, autocommit=True) as worker_connection:
            store = PostgresRiskStateStore(_RiskTestDatabase(worker_connection, tenant_id))
            try:
                return store.save(
                    bearer_token="integration-test-token", tenant_id=str(tenant_id),
                    now_ts=1_000, account_id="account-race",
                    state=_risk_test_state(), expected_version=0, event=event,
                )
            except RiskStateVersionConflict:
                return "conflict"
    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(attempt, ("writer-a", "writer-b")))
    assert sorted(map(str, results)) == ["1", "conflict"]



def test_postgres_partial_fill_can_be_cancelled_idempotently_and_is_audited(postgres):
    from decimal import Decimal
    from nexora.execution.postgres_store import PostgresPaperOrderStore

    connection = postgres
    tenant_id, portfolio_id, instrument_id, approval_id, now = _seed_paper_order_case(connection)
    store = _make_real_postgres_order_store(connection, tenant_id)
    order_id = store.create_approved_order(
        bearer_token="integration-token", tenant_id=str(tenant_id),
        now_ts=int(now.timestamp()), approval_id=approval_id,
        portfolio_id=portfolio_id, instrument_id=instrument_id,
        idempotency_key="phase6-cancel-order-1", decision_hash="d" * 64,
        side="buy", quantity=Decimal("2"),
    )
    accepted_event = store.accept_order(
        bearer_token="integration-token", tenant_id=str(tenant_id),
        now_ts=int((now + timedelta(seconds=1)).timestamp()),
        order_id=order_id, idempotency_key="phase6-accept-event-1",
        reason="approved for paper execution",
    )
    assert connection.execute(
        "SELECT order_status FROM nexora.paper_orders WHERE tenant_id=%s AND order_id=%s",
        (tenant_id, order_id),
    ).fetchone() == ("accepted",)
    accepted_outbox = connection.execute(
        "SELECT topic FROM nexora.transactional_outbox WHERE tenant_id=%s AND event_id=%s",
        (tenant_id, str(accepted_event)),
    ).fetchone()
    assert accepted_outbox == ("paper.order.accepted",)
    store.initialize_paper_account(
        bearer_token="integration-token", tenant_id=str(tenant_id),
        now_ts=int((now + timedelta(seconds=2)).timestamp()),
        portfolio_id=portfolio_id, base_currency="EUR",
        initial_cash_base=Decimal("1000"),
    )
    store.record_paper_fill_and_accounting(
        bearer_token="integration-token", tenant_id=str(tenant_id),
        now_ts=int((now + timedelta(seconds=3)).timestamp()),
        fill_id=uuid4(), order_id=order_id, execution_price=Decimal("10"),
        executed_quantity=Decimal("1"), fee_amount=Decimal("0"),
        fee_currency="EUR", executed_at=now + timedelta(seconds=1),
        contract_multiplier=Decimal("1"), price_fx_to_base=Decimal("1"),
        fee_fx_to_base=Decimal("1"),
    )
    with pytest.raises(ValueError, match="only an unfilled pending/accepted"):
        store.reject_order(
            bearer_token="integration-token", tenant_id=str(tenant_id),
            now_ts=int((now + timedelta(seconds=4)).timestamp()),
            order_id=order_id, idempotency_key="phase6-reject-partial",
            reason="reject must not discard an executed partial fill",
        )
    event_id = store.cancel_order(
        bearer_token="integration-token", tenant_id=str(tenant_id),
        now_ts=int((now + timedelta(seconds=4)).timestamp()),
        order_id=order_id, idempotency_key="phase6-cancel-event-1",
        reason="cancel unfilled remainder",
    )
    retry = store.cancel_order(
        bearer_token="integration-token", tenant_id=str(tenant_id),
        now_ts=int((now + timedelta(seconds=5)).timestamp()),
        order_id=order_id, idempotency_key="phase6-cancel-event-1",
        reason="cancel unfilled remainder",
    )
    assert retry == event_id
    stored = connection.execute(
        "SELECT order_status FROM nexora.paper_orders WHERE tenant_id=%s AND order_id=%s",
        (tenant_id, order_id),
    ).fetchone()
    assert stored == ("cancelled",)
    assert connection.execute(
        "SELECT count(*) FROM nexora.paper_order_lifecycle_events WHERE tenant_id=%s AND order_id=%s",
        (tenant_id, order_id),
    ).fetchone()[0] == 2
    outbox = connection.execute(
        "SELECT topic,payload->>'event_type' FROM nexora.transactional_outbox WHERE tenant_id=%s AND event_id=%s",
        (tenant_id, str(event_id)),
    ).fetchone()
    assert outbox == ("paper.order.cancelled", "paper.order.cancelled")
    with pytest.raises(Exception, match="terminal paper order"):
        store.record_paper_fill_and_accounting(
            bearer_token="integration-token", tenant_id=str(tenant_id),
            now_ts=int((now + timedelta(seconds=6)).timestamp()),
            fill_id=uuid4(), order_id=order_id, execution_price=Decimal("11"),
            executed_quantity=Decimal("1"), fee_amount=Decimal("0"),
            fee_currency="EUR", executed_at=now + timedelta(seconds=5),
            contract_multiplier=Decimal("1"), price_fx_to_base=Decimal("1"),
            fee_fx_to_base=Decimal("1"),
        )


def test_postgres_reject_is_only_allowed_before_any_fill(postgres):
    from decimal import Decimal

    connection = postgres
    tenant_id, portfolio_id, instrument_id, approval_id, now = _seed_paper_order_case(connection)
    store = _make_real_postgres_order_store(connection, tenant_id)
    order_id = store.create_approved_order(
        bearer_token="integration-token", tenant_id=str(tenant_id),
        now_ts=int(now.timestamp()), approval_id=approval_id,
        portfolio_id=portfolio_id, instrument_id=instrument_id,
        idempotency_key="phase6-reject-order-1", decision_hash="d" * 64,
        side="buy", quantity=Decimal("1"),
    )
    accepted_event = store.accept_order(
        bearer_token="integration-token", tenant_id=str(tenant_id),
        now_ts=int((now + timedelta(seconds=1)).timestamp()),
        order_id=order_id, idempotency_key="phase6-reject-accept-event",
        reason="accepted before paper validation",
    )
    event_id = store.reject_order(
        bearer_token="integration-token", tenant_id=str(tenant_id),
        now_ts=int((now + timedelta(seconds=2)).timestamp()),
        order_id=order_id, idempotency_key="phase6-reject-event-1",
        reason="paper simulation rejected",
    )
    assert accepted_event is not None
    assert event_id is not None
    assert connection.execute(
        "SELECT order_status FROM nexora.paper_orders WHERE tenant_id=%s AND order_id=%s",
        (tenant_id, order_id),
    ).fetchone() == ("rejected",)


def test_postgres_lifecycle_idempotency_key_conflict_is_rejected(postgres):
    from decimal import Decimal
    from nexora.execution.postgres_store import IdempotencyConflict

    connection = postgres
    tenant_id, portfolio_id, instrument_id, approval_id, now = _seed_paper_order_case(connection)
    store = _make_real_postgres_order_store(connection, tenant_id)
    order_id = store.create_approved_order(
        bearer_token="integration-token", tenant_id=str(tenant_id),
        now_ts=int(now.timestamp()), approval_id=approval_id,
        portfolio_id=portfolio_id, instrument_id=instrument_id,
        idempotency_key="phase6-lifecycle-order", decision_hash="d" * 64,
        side="buy", quantity=Decimal("1"),
    )
    store.cancel_order(
        bearer_token="integration-token", tenant_id=str(tenant_id),
        now_ts=int((now + timedelta(seconds=1)).timestamp()),
        order_id=order_id, idempotency_key="phase6-lifecycle-key",
        reason="operator request",
    )
    with pytest.raises(IdempotencyConflict):
        store.cancel_order(
            bearer_token="integration-token", tenant_id=str(tenant_id),
            now_ts=int((now + timedelta(seconds=2)).timestamp()),
            order_id=order_id, idempotency_key="phase6-lifecycle-key",
            reason="different reason",
        )


def test_postgres_paper_reconciliation_matches_independent_decimal_replay(postgres):
    from decimal import Decimal
    from nexora.execution.postgres_reconciliation import PostgresPaperReconciliation

    connection = postgres
    tenant_id, portfolio_id, instrument_id, approval_id, now = _seed_paper_order_case(connection)
    store = _make_real_postgres_order_store(connection, tenant_id)
    store.initialize_paper_account(
        bearer_token="integration-token", tenant_id=str(tenant_id),
        now_ts=int((now + timedelta(seconds=1)).timestamp()),
        portfolio_id=portfolio_id, base_currency="EUR",
        initial_cash_base=Decimal("1000"),
    )
    order_id = store.create_approved_order(
        bearer_token="integration-token", tenant_id=str(tenant_id),
        now_ts=int((now + timedelta(seconds=2)).timestamp()), approval_id=approval_id,
        portfolio_id=portfolio_id, instrument_id=instrument_id,
        idempotency_key="phase6-reconcile-order", decision_hash="d" * 64,
        side="buy", quantity=Decimal("2"),
    )
    store.record_paper_fill_and_accounting(
        bearer_token="integration-token", tenant_id=str(tenant_id),
        now_ts=int((now + timedelta(seconds=3)).timestamp()),
        fill_id=uuid4(), order_id=order_id, execution_price=Decimal("10"),
        executed_quantity=Decimal("1.5"), fee_amount=Decimal("1"),
        fee_currency="EUR", executed_at=now + timedelta(seconds=1),
        contract_multiplier=Decimal("1"), price_fx_to_base=Decimal("1"),
        fee_fx_to_base=Decimal("1"),
    )
    reconciler = PostgresPaperReconciliation(store._database)
    report = reconciler.reconcile_portfolio(
        bearer_token="integration-token", tenant_id=str(tenant_id),
        now_ts=int((now + timedelta(seconds=5)).timestamp()),
        portfolio_id=portfolio_id,
    )
    assert report.status == "matched"
    assert report.expected_cash_base == Decimal("984.0000000000")
    assert report.expected_positions[instrument_id.__str__()]["quantity"] == "1.500000000000"
    persisted = connection.execute(
        "SELECT status,break_codes FROM nexora.paper_reconciliation_runs WHERE tenant_id=%s AND run_id=%s",
        (tenant_id, report.run_id),
    ).fetchone()
    assert persisted[0] == "matched"
    assert persisted[1] == []


def test_postgres_paper_reconciliation_persists_cash_break(postgres):
    from decimal import Decimal
    from nexora.execution.postgres_reconciliation import PostgresPaperReconciliation

    connection = postgres
    tenant_id, portfolio_id, instrument_id, approval_id, now = _seed_paper_order_case(connection)
    store = _make_real_postgres_order_store(connection, tenant_id)
    store.initialize_paper_account(
        bearer_token="integration-token", tenant_id=str(tenant_id),
        now_ts=int((now + timedelta(seconds=1)).timestamp()),
        portfolio_id=portfolio_id, base_currency="EUR",
        initial_cash_base=Decimal("1000"),
    )
    connection.execute(
        """UPDATE nexora.paper_accounting_accounts
           SET cash_base=cash_base+1
           WHERE tenant_id=%s AND portfolio_id=%s""",
        (tenant_id, portfolio_id),
    )
    reconciler = PostgresPaperReconciliation(store._database)
    report = reconciler.reconcile_portfolio(
        bearer_token="integration-token", tenant_id=str(tenant_id),
        now_ts=int((now + timedelta(seconds=2)).timestamp()),
        portfolio_id=portfolio_id,
    )
    assert report.status == "break"
    assert "cash_mismatch" in report.break_codes
    assert report.cash_delta_base == Decimal("1.0000000000")


def test_postgres_paper_order_lifecycle_evidence_is_append_only(postgres):
    import psycopg

    connection = postgres
    tenant_id, portfolio_id, instrument_id, approval_id, now = _seed_paper_order_case(connection)
    store = _make_real_postgres_order_store(connection, tenant_id)
    order_id = store.create_approved_order(
        bearer_token="integration-token", tenant_id=str(tenant_id),
        now_ts=int(now.timestamp()), approval_id=approval_id,
        portfolio_id=portfolio_id, instrument_id=instrument_id,
        idempotency_key="phase6-immutable-order", decision_hash="d" * 64,
        side="buy", quantity=__import__("decimal").Decimal("1"),
    )
    event_id = store.cancel_order(
        bearer_token="integration-token", tenant_id=str(tenant_id),
        now_ts=int((now + timedelta(seconds=1)).timestamp()),
        order_id=order_id, idempotency_key="phase6-immutable-event",
        reason="immutable event test",
    )
    _tenant_transaction(connection, tenant_id)
    with pytest.raises(psycopg.errors.RaiseException, match="immutable"):
        connection.execute(
            """UPDATE nexora.paper_order_lifecycle_events
               SET reason='tampered' WHERE tenant_id=%s AND lifecycle_event_id=%s""",
            (tenant_id, event_id),
        )
    connection.execute("ROLLBACK")
    tenant_b, _, _, _, _ = _seed_paper_order_case(connection)
    _tenant_transaction(connection, tenant_b)
    visible = connection.execute(
        "SELECT count(*) FROM nexora.paper_order_lifecycle_events WHERE tenant_id=%s AND lifecycle_event_id=%s",
        (tenant_id, event_id),
    ).fetchone()[0]
    connection.execute("ROLLBACK")
    assert visible == 0


def test_postgres_reconciliation_known_answer_multiple_fills_and_realized_pnl(postgres):
    from decimal import Decimal
    import hashlib

    from nexora.execution.postgres_reconciliation import PostgresPaperReconciliation

    connection = postgres
    tenant_id, portfolio_id, instrument_id, approval_id, now = _seed_paper_order_case(connection)
    connection.execute(
        "UPDATE nexora.portfolios SET base_currency='USD' WHERE tenant_id=%s AND portfolio_id=%s",
        (tenant_id, portfolio_id),
    )
    store = _make_real_postgres_order_store(connection, tenant_id)
    store.initialize_paper_account(
        bearer_token="integration-token", tenant_id=str(tenant_id),
        now_ts=int((now + timedelta(seconds=1)).timestamp()),
        portfolio_id=portfolio_id, base_currency="USD",
        initial_cash_base=Decimal("1000"),
    )
    buy_order = store.create_approved_order(
        bearer_token="integration-token", tenant_id=str(tenant_id),
        now_ts=int((now + timedelta(seconds=2)).timestamp()), approval_id=approval_id,
        portfolio_id=portfolio_id, instrument_id=instrument_id,
        idempotency_key="phase6-multi-buy-order", decision_hash="d" * 64,
        side="buy", quantity=Decimal("2"),
    )
    for index, (price, executed_at) in enumerate((
        (Decimal("10"), now + timedelta(seconds=1)),
        (Decimal("12"), now + timedelta(seconds=2)),
    )):
        store.record_paper_fill_and_accounting(
            bearer_token="integration-token", tenant_id=str(tenant_id),
            now_ts=int((now + timedelta(seconds=4 + index)).timestamp()),
            fill_id=uuid4(), order_id=buy_order, execution_price=price,
            executed_quantity=Decimal("1"), fee_amount=Decimal("0.1"),
            fee_currency="EUR", executed_at=executed_at,
            contract_multiplier=Decimal("1"), price_fx_to_base=Decimal("1.2"),
            fee_fx_to_base=Decimal("1.2"),
        )

    sell_approval_id = uuid4()
    nonce_hash = hashlib.sha256(uuid4().bytes).hexdigest()
    connection.execute(
        """INSERT INTO nexora.human_approvals
           (tenant_id,approval_id,nonce_hash,initiator_subject,approver_subject,
            decision_hash,action_scope,authentication_strength,mfa_verified_at,expires_at)
           VALUES (%s,%s,%s,'user-1','independent-approver',%s,'paper_order:create',
                   'mfa',%s,%s)""",
        (
            tenant_id, sell_approval_id, nonce_hash, "e" * 64,
            now - timedelta(seconds=5), now + timedelta(minutes=5),
        ),
    )
    sell_order = store.create_approved_order(
        bearer_token="integration-token", tenant_id=str(tenant_id),
        now_ts=int((now + timedelta(seconds=6)).timestamp()), approval_id=sell_approval_id,
        portfolio_id=portfolio_id, instrument_id=instrument_id,
        idempotency_key="phase6-multi-sell-order", decision_hash="e" * 64,
        side="sell", quantity=Decimal("1"),
    )
    store.record_paper_fill_and_accounting(
        bearer_token="integration-token", tenant_id=str(tenant_id),
        now_ts=int((now + timedelta(seconds=8)).timestamp()),
        fill_id=uuid4(), order_id=sell_order, execution_price=Decimal("15"),
        executed_quantity=Decimal("1"), fee_amount=Decimal("0.1"),
        fee_currency="EUR", executed_at=now + timedelta(seconds=3),
        contract_multiplier=Decimal("1"), price_fx_to_base=Decimal("1.2"),
        fee_fx_to_base=Decimal("1.2"),
    )

    report = PostgresPaperReconciliation(store._database).reconcile_portfolio(
        bearer_token="integration-token", tenant_id=str(tenant_id),
        now_ts=int((now + timedelta(seconds=10)).timestamp()),
        portfolio_id=portfolio_id,
    )
    assert report.status == "matched"
    assert report.expected_cash_base == Decimal("991.2400000000")
    assert report.expected_realized_pnl_base == Decimal("4.8000000000")
    assert report.expected_fees_paid_base == Decimal("0.3600000000")
    position = report.expected_positions[str(instrument_id)]
    assert position == {
        "quantity": "1.000000000000",
        "average_cost_base": "13.2000000000",
    }


def test_postgres_fill_and_cancel_race_serializes_on_order_row(postgres):
    """Two independent PostgreSQL connections cannot create a fill after cancellation."""
    from concurrent.futures import ThreadPoolExecutor
    from contextlib import contextmanager
    from decimal import Decimal
    import os
    import threading

    from psycopg_pool import ConnectionPool

    from nexora.execution.postgres_store import PostgresPaperOrderStore
    from nexora.security.identity import (
        AuthenticationBoundary, TenantMembership, VerifiedTokenClaims,
    )
    from nexora.storage.postgres import PostgresTenantDatabase

    connection = postgres
    tenant_id, portfolio_id, instrument_id, approval_id, now = _seed_paper_order_case(connection)
    raw_pool = ConnectionPool(
        conninfo=os.environ["NEXORA_TEST_POSTGRES_DSN"],
        min_size=1, max_size=4, open=True,
    )

    class Verifier:
        def verify(self, token, *, issuer, audience, now_ts):
            assert token == "integration-token"
            return VerifiedTokenClaims(
                subject="user-1", issuer=issuer, audiences=(audience,),
                issued_at=now_ts - 10, not_before=now_ts - 10,
                expires_at=now_ts + 300, token_id="phase6-race-token",
            )

    class Memberships:
        def get_membership(self, *, subject, tenant_id):
            if subject != "user-1" or tenant_id != str(tenant_expected):
                return None
            return TenantMembership(
                subject, tenant_id, frozenset({"portfolio_manager"}),
                frozenset({
                    "paper_order:create", "paper_order:cancel", "paper_order:fill",
                    "paper_account:initialize",
                }), True,
            )

    class RuntimeConnection:
        def __init__(self, raw):
            self.raw = raw

        @contextmanager
        def transaction(self):
            with self.raw.transaction():
                self.raw.execute("SET LOCAL ROLE nexora_runtime_test")
                yield self

        def execute(self, query, params=()):
            return self.raw.execute(query, params)

    class RuntimePool:
        @contextmanager
        def connection(self):
            with raw_pool.connection() as raw:
                yield RuntimeConnection(raw)

        def close(self):
            raw_pool.close()

    tenant_expected = tenant_id
    database = PostgresTenantDatabase(
        pool=RuntimePool(),
        authentication=AuthenticationBoundary(
            verifier=Verifier(), memberships=Memberships(),
            issuer="https://issuer.example", audience="nexora-api",
            revocations=NeverRevoked(),
        ),
        tenant_context_signing_key=TEST_CONTEXT_KEY,
        tenant_context_key_id=TEST_CONTEXT_KEY_ID,
        statement_timeout_ms=5000, lock_timeout_ms=2000,
        idle_transaction_timeout_ms=5000,
    )
    store = PostgresPaperOrderStore(database, allow_legacy_unsigned_approval_rows=True)
    try:
        store.initialize_paper_account(
            bearer_token="integration-token", tenant_id=str(tenant_id),
            now_ts=int(now.timestamp()), portfolio_id=portfolio_id,
            base_currency="EUR", initial_cash_base=Decimal("1000"),
        )
        order_id = store.create_approved_order(
            bearer_token="integration-token", tenant_id=str(tenant_id),
            now_ts=int(now.timestamp()), approval_id=approval_id,
            portfolio_id=portfolio_id, instrument_id=instrument_id,
            idempotency_key="phase6-race-order", decision_hash="d" * 64,
            side="buy", quantity=Decimal("2"),
        )
        execution_at = datetime.now(timezone.utc) + timedelta(seconds=2)
        trusted_now = int((execution_at + timedelta(seconds=5)).timestamp())
        barrier = threading.Barrier(2)

        def submit_fill():
            barrier.wait(timeout=10)
            try:
                store.record_paper_fill_and_accounting(
                    bearer_token="integration-token", tenant_id=str(tenant_id),
                    now_ts=trusted_now, fill_id=uuid4(), order_id=order_id,
                    execution_price=Decimal("10"), executed_quantity=Decimal("1"),
                    fee_amount=Decimal("0"), fee_currency="EUR",
                    executed_at=execution_at, contract_multiplier=Decimal("1"),
                    price_fx_to_base=Decimal("1"), fee_fx_to_base=Decimal("1"),
                )
                return "fill_recorded"
            except Exception as exc:
                return ("fill_rejected", str(exc))

        def cancel_order():
            barrier.wait(timeout=10)
            try:
                store.cancel_order(
                    bearer_token="integration-token", tenant_id=str(tenant_id),
                    now_ts=trusted_now, order_id=order_id,
                    idempotency_key="phase6-race-cancel",
                    reason="concurrent cancellation test",
                )
                return "cancel_recorded"
            except Exception as exc:
                return ("cancel_rejected", str(exc))

        with ThreadPoolExecutor(max_workers=2) as executor:
            fill_result, cancel_result = list(executor.map(
                lambda fn: fn(), (submit_fill, cancel_order)
            ))
        assert cancel_result == "cancel_recorded"
        assert fill_result == "fill_recorded" or (
            isinstance(fill_result, tuple)
            and fill_result[0] == "fill_rejected"
            and "terminal paper order" in fill_result[1]
        )

        stored_status = connection.execute(
            "SELECT order_status FROM nexora.paper_orders WHERE tenant_id=%s AND order_id=%s",
            (tenant_id, order_id),
        ).fetchone()
        fill_count = connection.execute(
            "SELECT count(*) FROM nexora.paper_fills WHERE tenant_id=%s AND order_id=%s",
            (tenant_id, order_id),
        ).fetchone()[0]
        lifecycle_count = connection.execute(
            "SELECT count(*) FROM nexora.paper_order_lifecycle_events WHERE tenant_id=%s AND order_id=%s",
            (tenant_id, order_id),
        ).fetchone()[0]
        assert stored_status == ("cancelled",)
        assert fill_count in (0, 1)
        assert lifecycle_count == 1
        assert connection.execute(
            """SELECT count(*) FROM nexora.transactional_outbox
               WHERE tenant_id=%s AND topic='paper.order.cancelled'""",
            (tenant_id,),
        ).fetchone()[0] == 1
        assert connection.execute(
            """SELECT count(*) FROM nexora.transactional_outbox
               WHERE tenant_id=%s AND topic='paper.fill.recorded'""",
            (tenant_id,),
        ).fetchone()[0] == fill_count
    finally:
        raw_pool.close()



def test_postgres_reconciliation_detects_fill_without_accounting_record(postgres):
    from decimal import Decimal
    from nexora.execution.postgres_reconciliation import PostgresPaperReconciliation

    connection = postgres
    tenant_id, portfolio_id, instrument_id, approval_id, now = _seed_paper_order_case(connection)
    store = _make_real_postgres_order_store(connection, tenant_id)
    store.initialize_paper_account(
        bearer_token="integration-token", tenant_id=str(tenant_id),
        now_ts=int((now + timedelta(seconds=1)).timestamp()),
        portfolio_id=portfolio_id, base_currency="EUR",
        initial_cash_base=Decimal("1000"),
    )
    order_id = store.create_approved_order(
        bearer_token="integration-token", tenant_id=str(tenant_id),
        now_ts=int((now + timedelta(seconds=2)).timestamp()), approval_id=approval_id,
        portfolio_id=portfolio_id, instrument_id=instrument_id,
        idempotency_key="phase6-unaccounted-order", decision_hash="d" * 64,
        side="buy", quantity=Decimal("1"),
    )
    # Simulate a privileged/manual data defect: a fill exists without the
    # accounting transaction. Runtime roles cannot write this table directly.
    connection.execute("BEGIN")
    _bind_test_tenant(connection, tenant_id)
    connection.execute(
        """INSERT INTO nexora.paper_fills
           (tenant_id,fill_id,order_id,execution_price,executed_quantity,
            fee_amount,fee_currency,executed_at,provider_execution_ref)
           VALUES (%s,%s,%s,10,1,0,'EUR',%s,'manual-unaccounted-fill')""",
        (tenant_id, uuid4(), order_id, now + timedelta(seconds=1)),
    )
    connection.execute("COMMIT")

    report = PostgresPaperReconciliation(store._database).reconcile_portfolio(
        bearer_token="integration-token", tenant_id=str(tenant_id),
        now_ts=int((now + timedelta(seconds=5)).timestamp()),
        portfolio_id=portfolio_id,
    )
    assert report.status == "break"
    assert "unaccounted_fill" in report.break_codes
    assert "missing_accounting_audit_entry" in report.break_codes
    assert "accounting_audit_invalid" in report.break_codes


def test_postgres_reconciliation_runs_are_tenant_isolated(postgres):
    from decimal import Decimal
    from nexora.execution.postgres_reconciliation import PostgresPaperReconciliation

    connection = postgres
    tenant_a, portfolio_id, instrument_id, approval_id, now = _seed_paper_order_case(connection)
    store = _make_real_postgres_order_store(connection, tenant_a)
    store.initialize_paper_account(
        bearer_token="integration-token", tenant_id=str(tenant_a),
        now_ts=int((now + timedelta(seconds=1)).timestamp()),
        portfolio_id=portfolio_id, base_currency="EUR",
        initial_cash_base=Decimal("1000"),
    )
    report = PostgresPaperReconciliation(store._database).reconcile_portfolio(
        bearer_token="integration-token", tenant_id=str(tenant_a),
        now_ts=int((now + timedelta(seconds=2)).timestamp()),
        portfolio_id=portfolio_id,
    )
    tenant_b, _, _, _, _ = _seed_paper_order_case(connection)
    _tenant_transaction(connection, tenant_b)
    visible = connection.execute(
        "SELECT count(*) FROM nexora.paper_reconciliation_runs WHERE tenant_id=%s AND run_id=%s",
        (tenant_a, report.run_id),
    ).fetchone()[0]
    connection.execute("ROLLBACK")
    assert visible == 0



def _make_pooled_postgres_order_store(tenant_id):
    import os
    from contextlib import contextmanager
    from psycopg_pool import ConnectionPool
    from nexora.execution.postgres_store import PostgresPaperOrderStore
    from nexora.security.identity import (
        AuthenticationBoundary, TenantMembership, VerifiedTokenClaims,
    )
    from nexora.storage.postgres import PostgresTenantDatabase

    raw_pool = ConnectionPool(
        conninfo=os.environ["NEXORA_TEST_POSTGRES_DSN"],
        min_size=1, max_size=4, open=True,
    )

    class Verifier:
        def verify(self, token, *, issuer, audience, now_ts):
            assert token == "integration-token"
            return VerifiedTokenClaims(
                subject="user-1", issuer=issuer, audiences=(audience,),
                issued_at=now_ts - 10, not_before=now_ts - 10,
                expires_at=now_ts + 300, token_id="phase6-pooled-token",
            )

    class Memberships:
        def get_membership(self, *, subject, tenant_id):
            if subject != "user-1" or tenant_id != str(expected_tenant):
                return None
            return TenantMembership(
                subject, tenant_id, frozenset({"portfolio_manager"}),
                frozenset({
                    "paper_order:create", "paper_order:accept", "paper_order:cancel",
                    "paper_order:reject", "paper_account:initialize", "paper_order:fill",
                    "paper_accounting:audit:read", "paper_reconciliation:run", "risk:control:read", "risk:control:write", "paper_approval:issue",
                }), True,
            )

    class RuntimeConnection:
        def __init__(self, raw):
            self.raw = raw

        @contextmanager
        def transaction(self):
            with self.raw.transaction():
                self.raw.execute("SET LOCAL ROLE nexora_runtime_test")
                yield self

        def execute(self, query, params=()):
            return self.raw.execute(query, params)

    class RuntimePool:
        @contextmanager
        def connection(self):
            with raw_pool.connection() as raw:
                yield RuntimeConnection(raw)

        def close(self):
            raw_pool.close()

    expected_tenant = tenant_id
    database = PostgresTenantDatabase(
        pool=RuntimePool(),
        authentication=AuthenticationBoundary(
            verifier=Verifier(), memberships=Memberships(),
            issuer="https://issuer.example", audience="nexora-api",
            revocations=NeverRevoked(),
        ),
        tenant_context_signing_key=TEST_CONTEXT_KEY,
        tenant_context_key_id=TEST_CONTEXT_KEY_ID,
        statement_timeout_ms=5000, lock_timeout_ms=2000,
        idle_transaction_timeout_ms=5000,
    )
    return PostgresPaperOrderStore(database, allow_legacy_unsigned_approval_rows=True), raw_pool


def test_postgres_short_to_long_crossing_reconciliation(postgres):
    from decimal import Decimal
    import hashlib
    from nexora.execution.postgres_reconciliation import PostgresPaperReconciliation

    connection = postgres
    tenant_id, portfolio_id, instrument_id, approval_id, now = _seed_paper_order_case(connection)
    store = _make_real_postgres_order_store(connection, tenant_id)
    store.initialize_paper_account(
        bearer_token="integration-token", tenant_id=str(tenant_id),
        now_ts=int(now.timestamp()), portfolio_id=portfolio_id,
        base_currency="EUR", initial_cash_base=Decimal("1000"),
    )
    sell_order = store.create_approved_order(
        bearer_token="integration-token", tenant_id=str(tenant_id),
        now_ts=int(now.timestamp()), approval_id=approval_id,
        portfolio_id=portfolio_id, instrument_id=instrument_id,
        idempotency_key="phase6-short-open-order", decision_hash="d" * 64,
        side="sell", quantity=Decimal("1"),
    )
    first_execution = datetime.now(timezone.utc) + timedelta(seconds=1)
    store.record_paper_fill_and_accounting(
        bearer_token="integration-token", tenant_id=str(tenant_id),
        now_ts=int((first_execution + timedelta(seconds=5)).timestamp()),
        fill_id=uuid4(), order_id=sell_order, execution_price=Decimal("10"),
        executed_quantity=Decimal("1"), fee_amount=Decimal("0.1"),
        fee_currency="EUR", executed_at=first_execution,
        contract_multiplier=Decimal("1"), price_fx_to_base=Decimal("1"),
        fee_fx_to_base=Decimal("1"),
    )

    buy_approval_id = uuid4()
    connection.execute(
        """INSERT INTO nexora.human_approvals
           (tenant_id,approval_id,nonce_hash,initiator_subject,approver_subject,
            decision_hash,action_scope,authentication_strength,mfa_verified_at,expires_at)
           VALUES (%s,%s,%s,'user-1','independent-approver',%s,'paper_order:create',
                   'mfa',%s,%s)""",
        (
            tenant_id, buy_approval_id, hashlib.sha256(uuid4().bytes).hexdigest(),
            "e" * 64, now - timedelta(seconds=5), now + timedelta(minutes=10),
        ),
    )
    buy_order = store.create_approved_order(
        bearer_token="integration-token", tenant_id=str(tenant_id),
        now_ts=int((first_execution + timedelta(seconds=2)).timestamp()),
        approval_id=buy_approval_id, portfolio_id=portfolio_id,
        instrument_id=instrument_id, idempotency_key="phase6-short-cover-order",
        decision_hash="e" * 64, side="buy", quantity=Decimal("2"),
    )
    second_execution = datetime.now(timezone.utc) + timedelta(seconds=1)
    store.record_paper_fill_and_accounting(
        bearer_token="integration-token", tenant_id=str(tenant_id),
        now_ts=int((second_execution + timedelta(seconds=5)).timestamp()),
        fill_id=uuid4(), order_id=buy_order, execution_price=Decimal("8"),
        executed_quantity=Decimal("2"), fee_amount=Decimal("0.2"),
        fee_currency="EUR", executed_at=second_execution,
        contract_multiplier=Decimal("1"), price_fx_to_base=Decimal("1"),
        fee_fx_to_base=Decimal("1"),
    )
    report = PostgresPaperReconciliation(store._database).reconcile_portfolio(
        bearer_token="integration-token", tenant_id=str(tenant_id),
        now_ts=int((second_execution + timedelta(seconds=10)).timestamp()),
        portfolio_id=portfolio_id,
    )
    assert report.status == "matched"
    assert report.expected_cash_base == Decimal("993.7000000000")
    assert report.expected_realized_pnl_base == Decimal("2.0000000000")
    assert report.expected_fees_paid_base == Decimal("0.3000000000")
    assert report.expected_positions[str(instrument_id)] == {
        "quantity": "1.000000000000",
        "average_cost_base": "8.0000000000",
    }


def test_postgres_reconciliation_detects_position_only_break(postgres):
    from decimal import Decimal
    from nexora.execution.postgres_reconciliation import PostgresPaperReconciliation

    connection = postgres
    tenant_id, portfolio_id, instrument_id, approval_id, now = _seed_paper_order_case(connection)
    store = _make_real_postgres_order_store(connection, tenant_id)
    store.initialize_paper_account(
        bearer_token="integration-token", tenant_id=str(tenant_id),
        now_ts=int(now.timestamp()), portfolio_id=portfolio_id,
        base_currency="EUR", initial_cash_base=Decimal("1000"),
    )
    order_id = store.create_approved_order(
        bearer_token="integration-token", tenant_id=str(tenant_id),
        now_ts=int(now.timestamp()), approval_id=approval_id,
        portfolio_id=portfolio_id, instrument_id=instrument_id,
        idempotency_key="phase6-position-break-order", decision_hash="d" * 64,
        side="buy", quantity=Decimal("1"),
    )
    executed_at = datetime.now(timezone.utc) + timedelta(seconds=1)
    store.record_paper_fill_and_accounting(
        bearer_token="integration-token", tenant_id=str(tenant_id),
        now_ts=int((executed_at + timedelta(seconds=5)).timestamp()),
        fill_id=uuid4(), order_id=order_id, execution_price=Decimal("10"),
        executed_quantity=Decimal("1"), fee_amount=Decimal("0"),
        fee_currency="EUR", executed_at=executed_at,
        contract_multiplier=Decimal("1"), price_fx_to_base=Decimal("1"),
        fee_fx_to_base=Decimal("1"),
    )
    connection.execute(
        """UPDATE nexora.paper_accounting_positions
           SET quantity=quantity+0.5
           WHERE tenant_id=%s AND portfolio_id=%s AND instrument_id=%s""",
        (tenant_id, portfolio_id, instrument_id),
    )
    report = PostgresPaperReconciliation(store._database).reconcile_portfolio(
        bearer_token="integration-token", tenant_id=str(tenant_id),
        now_ts=int((executed_at + timedelta(seconds=10)).timestamp()),
        portfolio_id=portfolio_id,
    )
    assert report.status == "break"
    assert "position_mismatch" in report.break_codes


def test_postgres_fill_and_reject_race_is_serialized(postgres):
    from concurrent.futures import ThreadPoolExecutor
    from decimal import Decimal
    import threading

    connection = postgres
    tenant_id, portfolio_id, instrument_id, approval_id, now = _seed_paper_order_case(connection)
    store, pool = _make_pooled_postgres_order_store(tenant_id)
    try:
        store.initialize_paper_account(
            bearer_token="integration-token", tenant_id=str(tenant_id),
            now_ts=int(now.timestamp()), portfolio_id=portfolio_id,
            base_currency="EUR", initial_cash_base=Decimal("1000"),
        )
        order_id = store.create_approved_order(
            bearer_token="integration-token", tenant_id=str(tenant_id),
            now_ts=int(now.timestamp()), approval_id=approval_id,
            portfolio_id=portfolio_id, instrument_id=instrument_id,
            idempotency_key="phase6-reject-race-order", decision_hash="d" * 64,
            side="buy", quantity=Decimal("2"),
        )
        executed_at = datetime.now(timezone.utc) + timedelta(seconds=2)
        trusted_now = int((executed_at + timedelta(seconds=5)).timestamp())
        barrier = threading.Barrier(2)

        def fill():
            barrier.wait(timeout=10)
            try:
                store.record_paper_fill_and_accounting(
                    bearer_token="integration-token", tenant_id=str(tenant_id),
                    now_ts=trusted_now, fill_id=uuid4(), order_id=order_id,
                    execution_price=Decimal("10"), executed_quantity=Decimal("1"),
                    fee_amount=Decimal("0"), fee_currency="EUR",
                    executed_at=executed_at, contract_multiplier=Decimal("1"),
                    price_fx_to_base=Decimal("1"), fee_fx_to_base=Decimal("1"),
                )
                return "filled"
            except Exception as exc:
                return ("fill_rejected", str(exc))

        def reject():
            barrier.wait(timeout=10)
            try:
                store.reject_order(
                    bearer_token="integration-token", tenant_id=str(tenant_id),
                    now_ts=trusted_now, order_id=order_id,
                    idempotency_key="phase6-reject-race-event",
                    reason="concurrent rejection test",
                )
                return "rejected"
            except Exception as exc:
                return ("reject_rejected", str(exc))

        with ThreadPoolExecutor(max_workers=2) as executor:
            fill_result, reject_result = list(executor.map(lambda fn: fn(), (fill, reject)))
        status = connection.execute(
            "SELECT order_status FROM nexora.paper_orders WHERE tenant_id=%s AND order_id=%s",
            (tenant_id, order_id),
        ).fetchone()[0]
        fill_count = connection.execute(
            "SELECT count(*) FROM nexora.paper_fills WHERE tenant_id=%s AND order_id=%s",
            (tenant_id, order_id),
        ).fetchone()[0]
        if status == "rejected":
            assert fill_count == 0
            assert reject_result == "rejected"
            assert isinstance(fill_result, tuple) and "terminal paper order" in fill_result[1]
        else:
            assert status == "partially_filled"
            assert fill_count == 1
            assert fill_result == "filled"
            assert isinstance(reject_result, tuple) and "only an unfilled" in reject_result[1]
    finally:
        pool.close()


def test_postgres_concurrent_same_lifecycle_idempotency_key_creates_one_event(postgres):
    from concurrent.futures import ThreadPoolExecutor
    from decimal import Decimal
    import threading

    connection = postgres
    tenant_id, portfolio_id, instrument_id, approval_id, now = _seed_paper_order_case(connection)
    store, pool = _make_pooled_postgres_order_store(tenant_id)
    try:
        order_id = store.create_approved_order(
            bearer_token="integration-token", tenant_id=str(tenant_id),
            now_ts=int(now.timestamp()), approval_id=approval_id,
            portfolio_id=portfolio_id, instrument_id=instrument_id,
            idempotency_key="phase6-concurrent-idem-order", decision_hash="d" * 64,
            side="buy", quantity=Decimal("1"),
        )
        barrier = threading.Barrier(2)
        def cancel():
            barrier.wait(timeout=10)
            return store.cancel_order(
                bearer_token="integration-token", tenant_id=str(tenant_id),
                now_ts=int((now + timedelta(seconds=5)).timestamp()),
                order_id=order_id, idempotency_key="phase6-concurrent-cancel-key",
                reason="same cancellation payload",
            )
        with ThreadPoolExecutor(max_workers=2) as executor:
            event_ids = list(executor.map(lambda _: cancel(), range(2)))
        assert event_ids[0] == event_ids[1]
        assert connection.execute(
            "SELECT count(*) FROM nexora.paper_order_lifecycle_events WHERE tenant_id=%s AND order_id=%s",
            (tenant_id, order_id),
        ).fetchone()[0] == 1
        assert connection.execute(
            """SELECT count(*) FROM nexora.transactional_outbox
               WHERE tenant_id=%s AND event_id=%s""",
            (tenant_id, str(event_ids[0])),
        ).fetchone()[0] == 1
    finally:
        pool.close()


def test_postgres_concurrent_same_lifecycle_key_different_payload_conflicts(postgres):
    from concurrent.futures import ThreadPoolExecutor
    from decimal import Decimal
    import threading
    from uuid import UUID
    from nexora.execution.postgres_store import IdempotencyConflict

    connection = postgres
    tenant_id, portfolio_id, instrument_id, approval_id, now = _seed_paper_order_case(connection)
    store, pool = _make_pooled_postgres_order_store(tenant_id)
    try:
        order_id = store.create_approved_order(
            bearer_token="integration-token", tenant_id=str(tenant_id),
            now_ts=int(now.timestamp()), approval_id=approval_id,
            portfolio_id=portfolio_id, instrument_id=instrument_id,
            idempotency_key="phase6-concurrent-conflict-order", decision_hash="d" * 64,
            side="buy", quantity=Decimal("1"),
        )
        barrier = threading.Barrier(2)
        def cancel(reason):
            barrier.wait(timeout=10)
            try:
                return store.cancel_order(
                    bearer_token="integration-token", tenant_id=str(tenant_id),
                    now_ts=int((now + timedelta(seconds=5)).timestamp()),
                    order_id=order_id, idempotency_key="phase6-concurrent-conflict-key",
                    reason=reason,
                )
            except IdempotencyConflict:
                return "conflict"
        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(cancel, ("reason A", "reason B")))
        assert results.count("conflict") == 1
        assert sum(isinstance(item, UUID) for item in results) == 1
        assert connection.execute(
            "SELECT count(*) FROM nexora.paper_order_lifecycle_events WHERE tenant_id=%s AND order_id=%s",
            (tenant_id, order_id),
        ).fetchone()[0] == 1
    finally:
        pool.close()



def test_postgres_concurrent_kill_switch_generation_cas_has_one_winner(postgres):
    from concurrent.futures import ThreadPoolExecutor
    import threading

    from nexora.operations.postgres import PostgresOperationsStore

    connection = postgres
    tenant_id, portfolio_id, instrument_id, _, now = _seed_paper_order_case(connection)
    paper_store, pool = _make_pooled_postgres_order_store(tenant_id)
    operations = PostgresOperationsStore(paper_store._database)
    try:
        initial = operations.read(
            bearer_token="integration-token", tenant_id=str(tenant_id),
            now_ts=int(now.timestamp()),
        )
        assert initial.halted is False
        assert initial.generation == 0
        barrier = threading.Barrier(2)

        def halt(reason):
            barrier.wait(timeout=10)
            try:
                return operations.compare_and_set(
                    bearer_token="integration-token", tenant_id=str(tenant_id),
                    now_ts=int(now.timestamp()), expected_generation=initial.generation,
                    halted=True, reason=reason, actor="user-1",
                )
            except RuntimeError as exc:
                return ("generation_conflict", str(exc))

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(halt, ("risk_breach", "security_incident")))
        winners = [item for item in results if not isinstance(item, tuple)]
        conflicts = [item for item in results if isinstance(item, tuple)]
        assert len(winners) == 1
        assert len(conflicts) == 1
        final = operations.read(
            bearer_token="integration-token", tenant_id=str(tenant_id),
            now_ts=int(now.timestamp()),
        )
        assert final.halted is True
        assert final.generation == 1
    finally:
        pool.close()


def test_postgres_concurrent_halt_and_order_admission_is_linearizable(postgres):
    from concurrent.futures import ThreadPoolExecutor
    from decimal import Decimal
    import hashlib
    import threading
    from uuid import UUID

    from nexora.execution.postgres_store import ExecutionHalted
    from nexora.operations.postgres import PostgresOperationsStore

    connection = postgres
    tenant_id, portfolio_id, instrument_id, approval_id, now = _seed_paper_order_case(connection)
    store, pool = _make_pooled_postgres_order_store(tenant_id)
    operations = PostgresOperationsStore(store._database)
    try:
        state = operations.read(
            bearer_token="integration-token", tenant_id=str(tenant_id),
            now_ts=int(now.timestamp()),
        )
        barrier = threading.Barrier(2)

        def create_order():
            barrier.wait(timeout=10)
            try:
                return store.create_approved_order(
                    bearer_token="integration-token", tenant_id=str(tenant_id),
                    now_ts=int(now.timestamp()), approval_id=approval_id,
                    portfolio_id=portfolio_id, instrument_id=instrument_id,
                    idempotency_key="phase7-halt-race-order",
                    decision_hash="d" * 64, side="buy", quantity=Decimal("1"),
                )
            except ExecutionHalted:
                return "blocked_by_halt"

        def activate_halt():
            barrier.wait(timeout=10)
            return operations.compare_and_set(
                bearer_token="integration-token", tenant_id=str(tenant_id),
                now_ts=int(now.timestamp()), expected_generation=state.generation,
                halted=True, reason="risk_breach", actor="user-1",
            )

        with ThreadPoolExecutor(max_workers=2) as executor:
            order_result, halt_result = list(executor.map(
                lambda fn: fn(), (create_order, activate_halt)
            ))
        assert halt_result.halted is True
        assert halt_result.generation == state.generation + 1
        existing_orders = connection.execute(
            "SELECT count(*) FROM nexora.paper_orders WHERE tenant_id=%s",
            (tenant_id,),
        ).fetchone()[0]
        assert existing_orders in (0, 1)
        if order_result == "blocked_by_halt":
            assert existing_orders == 0
            assert connection.execute(
                "SELECT consumed_at FROM nexora.human_approvals WHERE tenant_id=%s AND approval_id=%s",
                (tenant_id, approval_id),
            ).fetchone() == (None,)
        else:
            assert isinstance(order_result, UUID)
            assert existing_orders == 1

        # A fresh approval cannot create a new order after the halt has committed.
        fresh_approval = uuid4()
        connection.execute(
            """INSERT INTO nexora.human_approvals
               (tenant_id,approval_id,nonce_hash,initiator_subject,approver_subject,
                decision_hash,action_scope,authentication_strength,mfa_verified_at,expires_at)
               VALUES (%s,%s,%s,'user-1','independent-approver',%s,'paper_order:create',
                       'mfa',%s,%s)""",
            (
                tenant_id, fresh_approval, hashlib.sha256(uuid4().bytes).hexdigest(),
                "e" * 64, now - timedelta(seconds=5), now + timedelta(minutes=5),
            ),
        )
        with pytest.raises(ExecutionHalted, match="kill switch is active"):
            store.create_approved_order(
                bearer_token="integration-token", tenant_id=str(tenant_id),
                now_ts=int(now.timestamp()), approval_id=fresh_approval,
                portfolio_id=portfolio_id, instrument_id=instrument_id,
                idempotency_key="phase7-after-halt-order",
                decision_hash="e" * 64, side="buy", quantity=Decimal("1"),
            )
        assert connection.execute(
            "SELECT consumed_at FROM nexora.human_approvals WHERE tenant_id=%s AND approval_id=%s",
            (tenant_id, fresh_approval),
        ).fetchone() == (None,)
    finally:
        pool.close()


def test_postgres_concurrent_approval_consumption_allows_only_one_order(postgres):
    from concurrent.futures import ThreadPoolExecutor
    from decimal import Decimal
    import threading
    from uuid import UUID

    from nexora.execution.postgres_store import ApprovalRejected

    connection = postgres
    tenant_id, portfolio_id, instrument_id, approval_id, now = _seed_paper_order_case(connection)
    store, pool = _make_pooled_postgres_order_store(tenant_id)
    try:
        barrier = threading.Barrier(2)

        def create_order(idempotency_key):
            barrier.wait(timeout=10)
            try:
                return store.create_approved_order(
                    bearer_token="integration-token", tenant_id=str(tenant_id),
                    now_ts=int(now.timestamp()), approval_id=approval_id,
                    portfolio_id=portfolio_id, instrument_id=instrument_id,
                    idempotency_key=idempotency_key, decision_hash="d" * 64,
                    side="buy", quantity=Decimal("1"),
                )
            except ApprovalRejected as exc:
                return ("approval_rejected", str(exc))

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(
                create_order, ("phase7-approval-race-a", "phase7-approval-race-b")
            ))
        successes = [item for item in results if isinstance(item, UUID)]
        rejected = [item for item in results if isinstance(item, tuple)]
        assert len(successes) == 1
        assert len(rejected) == 1
        assert connection.execute(
            "SELECT count(*) FROM nexora.paper_orders WHERE tenant_id=%s",
            (tenant_id,),
        ).fetchone()[0] == 1
        assert connection.execute(
            "SELECT consumed_at FROM nexora.human_approvals WHERE tenant_id=%s AND approval_id=%s",
            (tenant_id, approval_id),
        ).fetchone()[0] is not None
    finally:
        pool.close()



def _make_pooled_postgres_approval_store(tenant_id):
    import os
    from contextlib import contextmanager
    from psycopg_pool import ConnectionPool
    from nexora.execution.postgres_approval import PostgresApprovalStore
    from nexora.security.identity import (
        AuthenticationBoundary, TenantMembership, VerifiedTokenClaims,
    )
    from nexora.storage.postgres import PostgresTenantDatabase

    raw_pool = ConnectionPool(
        conninfo=os.environ["NEXORA_TEST_POSTGRES_DSN"],
        min_size=1, max_size=3, open=True,
    )

    class TokenVerifier:
        def verify(self, token, *, issuer, audience, now_ts):
            subject = {"initiator-token": "user-1", "risk-token": "risk-officer", "admin-token": "tenant-admin"}.get(token)
            if subject is None:
                raise PermissionError("unknown integration token")
            return VerifiedTokenClaims(
                subject=subject, issuer=issuer, audiences=(audience,),
                issued_at=now_ts - 10, not_before=now_ts - 10,
                expires_at=now_ts + 300, token_id=f"approval-{subject}",
            )

    class Memberships:
        def get_membership(self, *, subject, tenant_id):
            if tenant_id != str(expected_tenant):
                return None
            if subject == "user-1":
                return TenantMembership(
                    subject, tenant_id, frozenset({"portfolio_manager"}),
                    frozenset({"paper_approval:issue"}), True,
                )
            if subject == "risk-officer":
                return TenantMembership(
                    subject, tenant_id, frozenset({"risk_officer"}),
                    frozenset({"paper_approval:revoke"}), True,
                )
            if subject == "tenant-admin":
                return TenantMembership(
                    subject, tenant_id, frozenset({"tenant_admin"}),
                    frozenset({"paper_approval:revoke"}), True,
                )
            return None

    class RuntimeConnection:
        def __init__(self, raw):
            self.raw = raw

        @contextmanager
        def transaction(self):
            with self.raw.transaction():
                self.raw.execute("SET LOCAL ROLE nexora_runtime_test")
                yield self

        def execute(self, query, params=()):
            return self.raw.execute(query, params)

    class RuntimePool:
        @contextmanager
        def connection(self):
            with raw_pool.connection() as raw:
                yield RuntimeConnection(raw)

        def close(self):
            raw_pool.close()

    expected_tenant = tenant_id
    database = PostgresTenantDatabase(
        pool=RuntimePool(),
        authentication=AuthenticationBoundary(
            verifier=TokenVerifier(), memberships=Memberships(),
            issuer="https://issuer.example", audience="nexora-api",
            revocations=NeverRevoked(),
        ),
        tenant_context_signing_key=TEST_CONTEXT_KEY,
        tenant_context_key_id=TEST_CONTEXT_KEY_ID,
        statement_timeout_ms=5000, lock_timeout_ms=2000,
        idle_transaction_timeout_ms=5000,
    )

    class SignatureVerifier:
        def verify(self, evidence):
            return evidence.signature == b"verified-test-signature"

    return PostgresApprovalStore(database, verifier=SignatureVerifier()), raw_pool


def _signed_approval_fixture(tenant_id, now_ts, *, portfolio_id, instrument_id,
                             approval_id=None, nonce=None, signature=b"verified-test-signature"):
    from uuid import uuid4
    from nexora.execution.postgres_approval import paper_order_subject_digest
    from nexora.security.approval import ApprovalEvidence

    risk_decision_sha256 = "d" * 64
    bound_decision_sha256 = paper_order_subject_digest(
        tenant_id=str(tenant_id), portfolio_id=portfolio_id, instrument_id=instrument_id,
        risk_decision_sha256=risk_decision_sha256,
    )
    return ApprovalEvidence(
        approval_id=str(approval_id or uuid4()),
        tenant_id=str(tenant_id),
        approver_subject="risk-officer",
        initiator_subject="user-1",
        decision_sha256=bound_decision_sha256,
        action_scope="paper_order:create",
        reason="independent risk approval",
        issued_at=now_ts - 10,
        expires_at=now_ts + 300,
        mfa_authenticated_at=now_ts - 20,
        nonce=nonce or f"nonce-{uuid4()}",
        signature=signature,
    )


def test_postgres_approval_store_issues_only_verified_signed_evidence(postgres):
    from uuid import uuid4
    from nexora.security.approval import ApprovalDenied

    connection = postgres
    tenant_id, portfolio_id, instrument_id, _, now = _seed_paper_order_case(connection)
    connection.execute(
        """INSERT INTO nexora.tenant_memberships(tenant_id,subject_id,role_code,status)
           VALUES (%s,'risk-officer','risk_officer','active')""",
        (tenant_id,),
    )
    store, pool = _make_pooled_postgres_approval_store(tenant_id)
    order_store, order_pool = _make_pooled_postgres_order_store(tenant_id)

    class SignatureVerifier:
        def verify(self, evidence):
            return evidence.signature == b"verified-test-signature"

    now_ts = int(now.timestamp())
    evidence = _signed_approval_fixture(tenant_id, now_ts, portfolio_id=portfolio_id, instrument_id=instrument_id)
    try:
        approval_id = store.issue(
            evidence, bearer_token="initiator-token", tenant_id=str(tenant_id),
            initiator_subject="user-1", decision_sha256="d" * 64,
            portfolio_id=portfolio_id, instrument_id=instrument_id,
            action_scope="paper_order:create", now_ts=now_ts,
        )
        row = connection.execute(
            """SELECT initiator_subject, approver_subject, nonce_hash, decision_hash,
                      action_scope, evidence_sha256, revoked_at, portfolio_id, instrument_id
               FROM nexora.human_approvals WHERE tenant_id=%s AND approval_id=%s""",
            (tenant_id, approval_id),
        ).fetchone()
        import hashlib
        assert row == (
            "user-1", "risk-officer",
            hashlib.sha256(evidence.nonce.encode()).hexdigest(),
            evidence.decision_sha256, "paper_order:create",
            __import__("nexora.execution.postgres_approval", fromlist=["_approval_evidence_digest"])._approval_evidence_digest(evidence),
            None, portfolio_id, instrument_id,
        )

        invalid = _signed_approval_fixture(tenant_id, now_ts, portfolio_id=portfolio_id, instrument_id=instrument_id, signature=b"invalid")
        with pytest.raises(ApprovalDenied, match="signature is invalid"):
            store.issue(
                invalid, bearer_token="initiator-token", tenant_id=str(tenant_id),
                initiator_subject="user-1", decision_sha256="d" * 64,
                portfolio_id=portfolio_id, instrument_id=instrument_id,
                action_scope="paper_order:create", now_ts=now_ts,
            )
        assert connection.execute(
            "SELECT count(*) FROM nexora.human_approvals WHERE tenant_id=%s",
            (tenant_id,),
        ).fetchone()[0] == 2  # one legacy fixture plus the one verified issuance

        from dataclasses import replace
        expired = replace(
            evidence, approval_id=str(uuid4()), issued_at=now_ts - 20,
            expires_at=now_ts - 1, mfa_authenticated_at=now_ts - 30,
        )
        with pytest.raises(ApprovalDenied, match="not currently valid"):
            store.issue(
                expired, bearer_token="initiator-token", tenant_id=str(tenant_id),
                initiator_subject="user-1", decision_sha256="d" * 64,
                portfolio_id=portfolio_id, instrument_id=instrument_id,
                action_scope="paper_order:create", now_ts=now_ts,
            )
        unauthorized_approver = replace(
            evidence, approval_id=str(uuid4()), approver_subject="unlisted-risk-approver",
        )
        with pytest.raises(ApprovalDenied, match="lacks an active"):
            store.issue(
                unauthorized_approver, bearer_token="initiator-token", tenant_id=str(tenant_id),
                initiator_subject="user-1", decision_sha256="d" * 64,
                portfolio_id=portfolio_id, instrument_id=instrument_id,
                action_scope="paper_order:create", now_ts=now_ts,
            )
    finally:
        pool.close()


def test_postgres_approval_store_rejects_replay_and_tenant_nonce_collision(postgres):
    connection = postgres
    tenant_id, portfolio_id, instrument_id, _, now = _seed_paper_order_case(connection)
    connection.execute(
        """INSERT INTO nexora.tenant_memberships(tenant_id,subject_id,role_code,status)
           VALUES (%s,'risk-officer','risk_officer','active')""",
        (tenant_id,),
    )
    store, pool = _make_pooled_postgres_approval_store(tenant_id)
    now_ts = int(now.timestamp())
    nonce = "single-use-approval-nonce"
    first = _signed_approval_fixture(tenant_id, now_ts, portfolio_id=portfolio_id, instrument_id=instrument_id, nonce=nonce)
    second = _signed_approval_fixture(tenant_id, now_ts, portfolio_id=portfolio_id, instrument_id=instrument_id, nonce=nonce)
    try:
        store.issue(
            first, bearer_token="initiator-token", tenant_id=str(tenant_id),
            initiator_subject="user-1", decision_sha256="d" * 64,
            portfolio_id=portfolio_id, instrument_id=instrument_id,
            action_scope="paper_order:create", now_ts=now_ts,
        )
        with pytest.raises(Exception):
            store.issue(
                second, bearer_token="initiator-token", tenant_id=str(tenant_id),
                initiator_subject="user-1", decision_sha256="d" * 64,
                portfolio_id=portfolio_id, instrument_id=instrument_id,
                action_scope="paper_order:create", now_ts=now_ts,
            )
        assert connection.execute(
            "SELECT count(*) FROM nexora.human_approvals WHERE tenant_id=%s AND nonce_hash=%s",
            (tenant_id, __import__("hashlib").sha256(nonce.encode()).hexdigest()),
        ).fetchone()[0] == 1
    finally:
        pool.close()


def test_postgres_approval_store_revokes_once_and_writes_immutable_audit(postgres):
    from nexora.execution.postgres_approval import paper_order_subject_digest
    from nexora.security.approval import ApprovalDenied
    from nexora.execution.postgres_store import ApprovalRejected
    import psycopg

    connection = postgres
    tenant_id, portfolio_id, instrument_id, _, now = _seed_paper_order_case(connection)
    connection.execute(
        """INSERT INTO nexora.tenant_memberships(tenant_id,subject_id,role_code,status)
           VALUES (%s,'risk-officer','risk_officer','active')""",
        (tenant_id,),
    )
    store, pool = _make_pooled_postgres_approval_store(tenant_id)
    order_store, order_pool = _make_pooled_postgres_order_store(tenant_id)

    class SignatureVerifier:
        def verify(self, evidence):
            return evidence.signature == b"verified-test-signature"

    now_ts = int(now.timestamp())
    evidence = _signed_approval_fixture(tenant_id, now_ts, portfolio_id=portfolio_id, instrument_id=instrument_id)
    try:
        approval_id = store.issue(
            evidence, bearer_token="initiator-token", tenant_id=str(tenant_id),
            initiator_subject="user-1", decision_sha256="d" * 64,
            portfolio_id=portfolio_id, instrument_id=instrument_id,
            action_scope="paper_order:create", now_ts=now_ts,
        )
        store.revoke(
            bearer_token="risk-token", tenant_id=str(tenant_id),
            approval_id=approval_id, reason="risk policy changed", now_ts=now_ts + 1,
        )
        row = connection.execute(
            "SELECT revoked_by, revocation_reason, revoked_at FROM nexora.human_approvals WHERE tenant_id=%s AND approval_id=%s",
            (tenant_id, approval_id),
        ).fetchone()
        assert row[0:2] == ("risk-officer", "risk policy changed")
        assert row[2] is not None
        with pytest.raises(ApprovalRejected, match="revoked"):
            order_store.create_approved_order(
                bearer_token="integration-token", tenant_id=str(tenant_id),
                now_ts=now_ts + 1, approval_id=approval_id,
                portfolio_id=portfolio_id, instrument_id=instrument_id,
                idempotency_key="revoked-approval-order-1", decision_hash=paper_order_subject_digest(
                    tenant_id=str(tenant_id), portfolio_id=portfolio_id, instrument_id=instrument_id,
                    risk_decision_sha256="d" * 64,
                ), risk_decision_sha256="d" * 64,
                side="buy", quantity=__import__("decimal").Decimal("1"),
                approval_evidence=evidence, approval_verifier=SignatureVerifier(),
            )
        assert connection.execute(
            "SELECT count(*) FROM nexora.audit_events WHERE tenant_id=%s AND event_type='paper_approval.revoked' AND correlation_id=%s",
            (tenant_id, str(approval_id)),
        ).fetchone()[0] == 1
        with pytest.raises(ApprovalDenied, match="already revoked"):
            store.revoke(
                bearer_token="risk-token", tenant_id=str(tenant_id),
                approval_id=approval_id, reason="duplicate revoke", now_ts=now_ts + 2,
            )
        _tenant_transaction(connection, tenant_id)
        with pytest.raises(psycopg.errors.RaiseException, match="immutable"):
            connection.execute(
                "UPDATE nexora.audit_events SET event_type='tampered' WHERE tenant_id=%s AND correlation_id=%s AND event_type='paper_approval.revoked'",
                (tenant_id, str(approval_id)),
            )
        connection.execute("ROLLBACK")
    finally:
        order_pool.close()
        pool.close()


def test_postgres_paper_execution_workflow_uses_signed_evidence_and_atomic_order_store(postgres):
    from uuid import UUID, uuid4
    from nexora.execution.postgres_approval import PostgresApprovalStore
    from nexora.execution.workflow import (
        PostgresPaperExecutionWorkflow, paper_decision_digest,
    )
    from nexora.operations.postgres import PostgresOperationsStore
    from nexora.risk import RiskGate, RiskLimits
    from nexora.risk.models import RiskState
    from nexora.security.approval import ApprovalEvidence

    connection = postgres
    tenant_id, portfolio_id, instrument_id, _legacy_approval, now = _seed_paper_order_case(connection)
    connection.execute(
        """INSERT INTO nexora.tenant_memberships(tenant_id,subject_id,role_code,status)
           VALUES (%s,'risk-officer','risk_officer','active')""",
        (tenant_id,),
    )
    order_store, pool = _make_pooled_postgres_order_store(tenant_id)

    class SignatureVerifier:
        def verify(self, evidence):
            return evidence.signature == b"verified-test-signature"

    approval_store = PostgresApprovalStore(order_store._database, verifier=SignatureVerifier())
    operations = PostgresOperationsStore(order_store._database)
    workflow = PostgresPaperExecutionWorkflow(
        RiskGate(RiskLimits()), order_store=order_store,
        approval_store=approval_store, approval_verifier=SignatureVerifier(),
        kill_switch=operations,
    )
    now_ts = int(now.timestamp())
    symbol = connection.execute(
        "SELECT canonical_symbol FROM nexora.instruments WHERE instrument_id=%s",
        (instrument_id,),
    ).fetchone()[0]
    risk_state = RiskState(
        day_start_equity=100_000, peak_equity=100_000,
        realized_pnl_today=0, unrealized_pnl=0, daily_trades=0,
        open_positions=0, kill_switch_reason=None, as_of_ts=now_ts,
    )
    decision = workflow.risk_gate.evaluate(
        symbol=symbol, side="long", entry=100, stop=95,
        equity=100_000, state=risk_state, now_ts=now_ts,
    )
    order_key = str(uuid4())
    approval_id = uuid4()
    digest = paper_decision_digest(
        order_id=order_key, symbol=symbol, side="long", entry=100, stop=95,
        equity=100_000, now_ts=now_ts, decision_units=decision.units,
        risk_amount=decision.risk_amount, risk_reason=decision.reason,
        state=risk_state,
    )
    from nexora.execution.postgres_approval import paper_order_subject_digest
    bound_digest = paper_order_subject_digest(
        tenant_id=str(tenant_id), portfolio_id=portfolio_id, instrument_id=instrument_id,
        risk_decision_sha256=digest,
    )
    evidence = ApprovalEvidence(
        approval_id=str(approval_id), tenant_id=str(tenant_id),
        approver_subject="risk-officer", initiator_subject="user-1",
        decision_sha256=bound_digest, action_scope="paper_order:create",
        reason="approved after independent risk review",
        issued_at=now_ts - 5, expires_at=now_ts + 300,
        mfa_authenticated_at=now_ts - 10, nonce=f"workflow-{uuid4()}",
        signature=b"verified-test-signature",
    )
    try:
        result = workflow.submit(
            order_id=order_key, symbol=symbol, side="long", entry=100, stop=95,
            equity=100_000, state=risk_state, now_ts=now_ts,
            tenant_id=str(tenant_id), initiator_subject="user-1",
            bearer_token="integration-token", approval_evidence=evidence,
            portfolio_id=portfolio_id,
        )
        assert result.status.value == "accepted_for_paper"
        assert result.order is not None
        assert result.order.order_id == result.order_id
        stored = connection.execute(
            "SELECT order_status, approval_id, decision_hash FROM nexora.paper_orders WHERE tenant_id=%s AND order_id=%s",
            (tenant_id, UUID(result.order_id)),
        ).fetchone()
        assert stored == ("pending", approval_id, bound_digest)
        consumed = connection.execute(
            "SELECT consumed_at FROM nexora.human_approvals WHERE tenant_id=%s AND approval_id=%s",
            (tenant_id, approval_id),
        ).fetchone()
        assert consumed is not None and consumed[0] is not None
    finally:
        pool.close()



def test_postgres_signed_approval_is_bound_to_exact_portfolio_and_instrument(postgres):
    from uuid import uuid4
    from decimal import Decimal
    from nexora.execution.postgres_approval import paper_order_subject_digest
    from nexora.execution.postgres_store import ApprovalRejected

    connection = postgres
    tenant_id, portfolio_a, instrument_id, _, now = _seed_paper_order_case(connection)
    portfolio_b = uuid4()
    connection.execute(
        """INSERT INTO nexora.portfolios(tenant_id,portfolio_id,name,base_currency)
           VALUES (%s,%s,'Second portfolio','EUR')""",
        (tenant_id, portfolio_b),
    )
    connection.execute(
        """INSERT INTO nexora.tenant_memberships(tenant_id,subject_id,role_code,status)
           VALUES (%s,'risk-officer','risk_officer','active')""",
        (tenant_id,),
    )
    approval_store, approval_pool = _make_pooled_postgres_approval_store(tenant_id)
    order_store, order_pool = _make_pooled_postgres_order_store(tenant_id)

    class SignatureVerifier:
        def verify(self, evidence):
            return evidence.signature == b"verified-test-signature"

    now_ts = int(now.timestamp())
    approval_id = uuid4()
    evidence_a = _signed_approval_fixture(
        tenant_id, now_ts, portfolio_id=portfolio_a, instrument_id=instrument_id,
        approval_id=approval_id, nonce=f"portfolio-a-{uuid4()}",
    )
    evidence_b = _signed_approval_fixture(
        tenant_id, now_ts, portfolio_id=portfolio_b, instrument_id=instrument_id,
        approval_id=approval_id, nonce=f"portfolio-b-{uuid4()}",
    )
    risk_hash = "d" * 64
    bound_hash_a = paper_order_subject_digest(
        tenant_id=str(tenant_id), portfolio_id=portfolio_a, instrument_id=instrument_id,
        risk_decision_sha256=risk_hash,
    )
    bound_hash_b = paper_order_subject_digest(
        tenant_id=str(tenant_id), portfolio_id=portfolio_b, instrument_id=instrument_id,
        risk_decision_sha256=risk_hash,
    )
    try:
        approval_store.issue(
            evidence_a, bearer_token="initiator-token", tenant_id=str(tenant_id),
            initiator_subject="user-1", decision_sha256=risk_hash,
            portfolio_id=portfolio_a, instrument_id=instrument_id,
            action_scope="paper_order:create", now_ts=now_ts,
        )

        # A different signed subject cannot substitute another portfolio for
        # an already-issued approval, even within the same tenant.
        with pytest.raises(ApprovalRejected, match="different portfolio or instrument"):
            order_store.create_approved_order(
                bearer_token="integration-token", tenant_id=str(tenant_id),
                now_ts=now_ts, approval_id=approval_id,
                portfolio_id=portfolio_b, instrument_id=instrument_id,
                idempotency_key=f"cross-portfolio-{uuid4()}",
                decision_hash=bound_hash_b, risk_decision_sha256=risk_hash,
                side="buy", quantity=Decimal("1"),
                approval_evidence=evidence_b, approval_verifier=SignatureVerifier(),
            )

        row = connection.execute(
            """SELECT consumed_at, portfolio_id, instrument_id
               FROM nexora.human_approvals WHERE tenant_id=%s AND approval_id=%s""",
            (tenant_id, approval_id),
        ).fetchone()
        assert row == (None, portfolio_a, instrument_id)
        assert connection.execute(
            "SELECT count(*) FROM nexora.paper_orders WHERE tenant_id=%s AND approval_id=%s",
            (tenant_id, approval_id),
        ).fetchone()[0] == 0

        # The exact approved portfolio/instrument pair remains usable once.
        created = order_store.create_approved_order(
            bearer_token="integration-token", tenant_id=str(tenant_id),
            now_ts=now_ts, approval_id=approval_id,
            portfolio_id=portfolio_a, instrument_id=instrument_id,
            idempotency_key=f"same-portfolio-{uuid4()}",
            decision_hash=bound_hash_a, risk_decision_sha256=risk_hash,
            side="buy", quantity=Decimal("1"),
            approval_evidence=evidence_a, approval_verifier=SignatureVerifier(),
        )
        assert created is not None
        consumed = connection.execute(
            "SELECT consumed_at FROM nexora.human_approvals WHERE tenant_id=%s AND approval_id=%s",
            (tenant_id, approval_id),
        ).fetchone()
        assert consumed is not None and consumed[0] is not None
    finally:
        order_pool.close()
        approval_pool.close()

def test_postgres_approval_revocation_races_order_consumption_atomically(postgres):
    from nexora.execution.postgres_approval import paper_order_subject_digest
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from nexora.execution.postgres_store import ApprovalRejected
    from nexora.security.approval import ApprovalDenied

    connection = postgres
    tenant_id, portfolio_id, instrument_id, _, now = _seed_paper_order_case(connection)
    connection.execute(
        """INSERT INTO nexora.tenant_memberships(tenant_id,subject_id,role_code,status)
           VALUES (%s,'risk-officer','risk_officer','active')""",
        (tenant_id,),
    )
    approval_store, approval_pool = _make_pooled_postgres_approval_store(tenant_id)
    order_store, order_pool = _make_pooled_postgres_order_store(tenant_id)

    class SignatureVerifier:
        def verify(self, evidence):
            return evidence.signature == b"verified-test-signature"

    now_ts = int(now.timestamp())
    evidence = _signed_approval_fixture(tenant_id, now_ts, portfolio_id=portfolio_id, instrument_id=instrument_id)
    approval_id = approval_store.issue(
        evidence, bearer_token="initiator-token", tenant_id=str(tenant_id),
        initiator_subject="user-1", decision_sha256="d" * 64,
        portfolio_id=portfolio_id, instrument_id=instrument_id,
        action_scope="paper_order:create", now_ts=now_ts,
    )
    barrier = Barrier(2)

    def revoke():
        barrier.wait()
        try:
            approval_store.revoke(
                bearer_token="risk-token", tenant_id=str(tenant_id),
                approval_id=approval_id, reason="concurrent risk revocation",
                now_ts=now_ts + 1,
            )
            return "revoked"
        except ApprovalDenied:
            return "revoke_rejected"

    def consume():
        barrier.wait()
        try:
            order_store.create_approved_order(
                bearer_token="integration-token", tenant_id=str(tenant_id),
                now_ts=now_ts + 1, approval_id=approval_id,
                portfolio_id=portfolio_id, instrument_id=instrument_id,
                idempotency_key="concurrent-revoke-consume-1",
                decision_hash=paper_order_subject_digest(
                    tenant_id=str(tenant_id), portfolio_id=portfolio_id, instrument_id=instrument_id,
                    risk_decision_sha256="d" * 64,
                ), risk_decision_sha256="d" * 64,
                side="buy", quantity=__import__("decimal").Decimal("1"),
                approval_evidence=evidence, approval_verifier=SignatureVerifier(),
            )
            return "consumed"
        except ApprovalRejected:
            return "order_rejected"

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            revoke_future = executor.submit(revoke)
            consume_future = executor.submit(consume)
            results = {revoke_future.result(), consume_future.result()}
        assert results in (
            {"revoked", "order_rejected"},
            {"consumed", "revoke_rejected"},
        )
        row = connection.execute(
            "SELECT consumed_at, revoked_at FROM nexora.human_approvals WHERE tenant_id=%s AND approval_id=%s",
            (tenant_id, approval_id),
        ).fetchone()
        assert (row[0] is not None) != (row[1] is not None)
    finally:
        order_pool.close()
        approval_pool.close()


def test_approval_target_is_immutable_under_runtime_role(postgres):
    from psycopg import errors

    connection = postgres
    tenant_id, portfolio_id, instrument_id, approval_id, _ = _seed_paper_order_case(connection)
    another_portfolio = uuid4()
    connection.execute(
        """INSERT INTO nexora.portfolios(tenant_id,portfolio_id,name,base_currency)
           VALUES (%s,%s,'Mutation target','EUR')""",
        (tenant_id, another_portfolio),
    )
    _tenant_transaction(connection, tenant_id)
    # The pre-existing approval-evidence trigger is the authoritative guard.
    # It raises PostgreSQL P0001 (psycopg.errors.RaiseException), not SQLSTATE 55000.
    with pytest.raises(errors.RaiseException, match="immutable"):
        connection.execute(
            """UPDATE nexora.human_approvals SET portfolio_id=%s
               WHERE tenant_id=%s AND approval_id=%s""",
            (another_portfolio, tenant_id, approval_id),
        )
    connection.execute("ROLLBACK")
    assert connection.execute(
        """SELECT portfolio_id,instrument_id FROM nexora.human_approvals
           WHERE tenant_id=%s AND approval_id=%s""",
        (tenant_id, approval_id),
    ).fetchone() == (portfolio_id, instrument_id)


def test_approval_rls_hides_other_tenant_approval(postgres):
    connection = postgres
    tenant_a, _, _, approval_a, _ = _seed_paper_order_case(connection)
    tenant_b, _, _, _, _ = _seed_paper_order_case(connection)
    _tenant_transaction(connection, tenant_b)
    visible = connection.execute(
        """SELECT count(*) FROM nexora.human_approvals
           WHERE tenant_id=%s AND approval_id=%s""",
        (tenant_a, approval_a),
    ).fetchone()[0]
    connection.execute("ROLLBACK")
    assert visible == 0


def test_approval_replay_is_idempotent_and_creates_exactly_one_order(postgres):
    from decimal import Decimal
    from nexora.execution.postgres_store import ApprovalRejected

    connection = postgres
    tenant_id, portfolio_id, instrument_id, approval_id, now = _seed_paper_order_case(connection)
    store, pool = _make_pooled_postgres_order_store(tenant_id)
    key = f"approval-replay-{uuid4()}"
    try:
        first = store.create_approved_order(
            bearer_token="integration-token", tenant_id=str(tenant_id),
            now_ts=int(now.timestamp()), approval_id=approval_id,
            portfolio_id=portfolio_id, instrument_id=instrument_id,
            idempotency_key=key, decision_hash="d" * 64,
            side="buy", quantity=Decimal("1"),
        )
        second = store.create_approved_order(
            bearer_token="integration-token", tenant_id=str(tenant_id),
            now_ts=int(now.timestamp()) + 1, approval_id=approval_id,
            portfolio_id=portfolio_id, instrument_id=instrument_id,
            idempotency_key=key, decision_hash="d" * 64,
            side="buy", quantity=Decimal("1"),
        )
        assert first == second
        # A fresh idempotency key must not turn a consumed approval into a second order.
        with pytest.raises(ApprovalRejected, match="already been consumed"):
            store.create_approved_order(
                bearer_token="integration-token", tenant_id=str(tenant_id),
                now_ts=int(now.timestamp()) + 2, approval_id=approval_id,
                portfolio_id=portfolio_id, instrument_id=instrument_id,
                idempotency_key=f"{key}-different", decision_hash="d" * 64,
                side="buy", quantity=Decimal("1"),
            )
        assert connection.execute(
            """SELECT count(*) FROM nexora.paper_orders
               WHERE tenant_id=%s AND approval_id=%s""",
            (tenant_id, approval_id),
        ).fetchone()[0] == 1
        consumed = connection.execute(
            """SELECT consumed_at FROM nexora.human_approvals
               WHERE tenant_id=%s AND approval_id=%s""",
            (tenant_id, approval_id),
        ).fetchone()
        assert consumed is not None and consumed[0] is not None
    finally:
        pool.close()


def test_order_insert_failure_rolls_back_approval_consumption(postgres):
    from decimal import Decimal
    from psycopg import errors

    connection = postgres
    tenant_id, portfolio_id, instrument_id, approval_id, now = _seed_paper_order_case(connection)
    store, pool = _make_pooled_postgres_order_store(tenant_id)
    trigger_name = f"reject_paper_order_{uuid4().hex[:12]}"
    function_name = f"reject_paper_order_fn_{uuid4().hex[:12]}"
    connection.execute(
        f"""CREATE FUNCTION nexora.{function_name}() RETURNS trigger
            LANGUAGE plpgsql AS $$ BEGIN
              RAISE EXCEPTION 'injected order insert failure';
            END $$"""
    )
    connection.execute(
        f"""CREATE TRIGGER {trigger_name} BEFORE INSERT ON nexora.paper_orders
            FOR EACH ROW EXECUTE FUNCTION nexora.{function_name}()"""
    )
    try:
        with pytest.raises(errors.RaiseException, match="injected order insert failure"):
            store.create_approved_order(
                bearer_token="integration-token", tenant_id=str(tenant_id),
                now_ts=int(now.timestamp()), approval_id=approval_id,
                portfolio_id=portfolio_id, instrument_id=instrument_id,
                idempotency_key=f"rollback-{uuid4()}", decision_hash="d" * 64,
                side="buy", quantity=Decimal("1"),
            )
        assert connection.execute(
            """SELECT consumed_at FROM nexora.human_approvals
               WHERE tenant_id=%s AND approval_id=%s""",
            (tenant_id, approval_id),
        ).fetchone() == (None,)
        assert connection.execute(
            """SELECT count(*) FROM nexora.paper_orders
               WHERE tenant_id=%s AND approval_id=%s""",
            (tenant_id, approval_id),
        ).fetchone()[0] == 0
    finally:
        connection.execute(f"DROP TRIGGER IF EXISTS {trigger_name} ON nexora.paper_orders")
        connection.execute(f"DROP FUNCTION IF EXISTS nexora.{function_name}()")
        pool.close()


def test_postgres_tenant_admin_signed_approval_revoke_and_order_consumption_e2e(postgres):
    """Exercise authenticated tenant-admin revocation and signed one-time order consumption."""
    from decimal import Decimal
    from nexora.execution.postgres_approval import paper_order_subject_digest
    from nexora.execution.postgres_store import ApprovalRejected
    from nexora.security.approval import ApprovalDenied

    connection = postgres
    tenant_id, portfolio_id, instrument_id, _legacy_approval, now = _seed_paper_order_case(connection)
    connection.execute(
        """INSERT INTO nexora.tenant_memberships(tenant_id,subject_id,role_code,status)
           VALUES (%s,'risk-officer','risk_officer','active')""",
        (tenant_id,),
    )
    approval_store, approval_pool = _make_pooled_postgres_approval_store(tenant_id)
    order_store, order_pool = _make_pooled_postgres_order_store(tenant_id)
    now_ts = int(now.timestamp())
    risk_hash = "d" * 64
    digest = paper_order_subject_digest(
        tenant_id=str(tenant_id), portfolio_id=portfolio_id,
        instrument_id=instrument_id, risk_decision_sha256=risk_hash,
    )
    revoked_evidence = _signed_approval_fixture(
        tenant_id, now_ts, portfolio_id=portfolio_id, instrument_id=instrument_id,
    )
    consumed_evidence = _signed_approval_fixture(
        tenant_id, now_ts, portfolio_id=portfolio_id, instrument_id=instrument_id,
    )

    class SignatureVerifier:
        # Deterministic test verifier: validates the integration contract only.
        # Production cryptographic key custody/verification is a separate control.
        def verify(self, evidence):
            return evidence.signature == b"verified-test-signature"

    try:
        revoked_id = approval_store.issue(
            revoked_evidence, bearer_token="initiator-token",
            tenant_id=str(tenant_id), initiator_subject="user-1",
            decision_sha256=risk_hash, portfolio_id=portfolio_id,
            instrument_id=instrument_id, action_scope="paper_order:create",
            now_ts=now_ts,
        )
        consumed_id = approval_store.issue(
            consumed_evidence, bearer_token="initiator-token",
            tenant_id=str(tenant_id), initiator_subject="user-1",
            decision_sha256=risk_hash, portfolio_id=portfolio_id,
            instrument_id=instrument_id, action_scope="paper_order:create",
            now_ts=now_ts,
        )

        # A portfolio manager may initiate but cannot revoke without the
        # independent risk/admin role and scope.
        with pytest.raises(PermissionError, match="paper_approval:revoke scope"):
            approval_store.revoke(
                bearer_token="initiator-token", tenant_id=str(tenant_id),
                approval_id=revoked_id, reason="unauthorized attempt",
                now_ts=now_ts + 1,
            )

        # Tenant administrator is authenticated through the same token /
        # membership boundary and can revoke another user's approval.
        approval_store.revoke(
            bearer_token="admin-token", tenant_id=str(tenant_id),
            approval_id=revoked_id, reason="administrator risk hold",
            now_ts=now_ts + 1,
        )
        revoked_row = connection.execute(
            """SELECT revoked_by, revocation_reason, consumed_at, revoked_at
               FROM nexora.human_approvals
               WHERE tenant_id=%s AND approval_id=%s""",
            (tenant_id, revoked_id),
        ).fetchone()
        assert revoked_row[0:3] == ("tenant-admin", "administrator risk hold", None)
        assert revoked_row[3] is not None

        with pytest.raises(ApprovalRejected, match="revoked"):
            order_store.create_approved_order(
                bearer_token="integration-token", tenant_id=str(tenant_id),
                now_ts=now_ts + 2, approval_id=revoked_id,
                portfolio_id=portfolio_id, instrument_id=instrument_id,
                idempotency_key=f"admin-revoked-{uuid4()}",
                decision_hash=digest, risk_decision_sha256=risk_hash,
                side="buy", quantity=Decimal("1"),
                approval_evidence=revoked_evidence,
                approval_verifier=SignatureVerifier(),
            )
        assert connection.execute(
            "SELECT count(*) FROM nexora.paper_orders WHERE tenant_id=%s AND approval_id=%s",
            (tenant_id, revoked_id),
        ).fetchone()[0] == 0

        # A separate, valid signed approval is consumed once and creates
        # the pending paper order in the same PostgreSQL transaction.
        order_id = order_store.create_approved_order(
            bearer_token="integration-token", tenant_id=str(tenant_id),
            now_ts=now_ts + 2, approval_id=consumed_id,
            portfolio_id=portfolio_id, instrument_id=instrument_id,
            idempotency_key=f"admin-approved-order-{uuid4()}",
            decision_hash=digest, risk_decision_sha256=risk_hash,
            side="buy", quantity=Decimal("1.250000000000"),
            approval_evidence=consumed_evidence,
            approval_verifier=SignatureVerifier(),
        )
        order_row = connection.execute(
            """SELECT order_status, approval_id, decision_hash
               FROM nexora.paper_orders
               WHERE tenant_id=%s AND order_id=%s""",
            (tenant_id, order_id),
        ).fetchone()
        assert order_row == ("pending", consumed_id, digest)
        consumed_row = connection.execute(
            """SELECT consumed_at, revoked_at FROM nexora.human_approvals
               WHERE tenant_id=%s AND approval_id=%s""",
            (tenant_id, consumed_id),
        ).fetchone()
        assert consumed_row[0] is not None and consumed_row[1] is None
        assert connection.execute(
            """SELECT count(*) FROM nexora.audit_events
               WHERE tenant_id=%s AND correlation_id=%s
                 AND event_type='paper_approval.revoked'""",
            (tenant_id, str(revoked_id)),
        ).fetchone()[0] == 1
    finally:
        order_pool.close()
        approval_pool.close()


def test_postgres_tenant_context_hmac_canonical_material_matches_python(postgres):
    from nexora.security.tenant_context import current_tenant_id, sign_tenant_context

    connection = postgres
    tenant_id = str(uuid4())
    connection.execute(
        "INSERT INTO nexora.tenants(tenant_id,tenant_key,display_name,territory_code) VALUES (%s,%s,%s,'DE')",
        (tenant_id, f"key-test-{tenant_id}", "Tenant Key Test"),
    )
    connection.execute("BEGIN")
    stored_key = connection.execute(
        "SELECT secret FROM nexora_private.tenant_context_keys WHERE key_id=%s AND tenant_id=%s",
        (TEST_CONTEXT_KEY_ID, tenant_id),
    ).fetchone()[0]
    assert stored_key == _tenant_test_key(tenant_id)
    connection.execute("SET LOCAL ROLE nexora_runtime_test")
    backend_pid, transaction_id = connection.execute(
        "SELECT pg_backend_pid(),pg_current_xact_id()::text"
    ).fetchone()
    issued_at_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    nonce = str(uuid4())
    signature = sign_tenant_context(
        tenant_id=tenant_id,
        subject_id="postgres-integration-test",
        scopes=TEST_CONTEXT_SCOPES,
        backend_pid=backend_pid,
        transaction_id=transaction_id,
        issued_at_ms=issued_at_ms,
        nonce=nonce,
        key_id=TEST_CONTEXT_KEY_ID,
        signing_key=_tenant_test_key(tenant_id),
    )
    material = "\n".join((
        tenant_id,
        "postgres-integration-test",
        ",".join(sorted(TEST_CONTEXT_SCOPES)),
        str(backend_pid),
        str(transaction_id),
        str(issued_at_ms),
        str(nonce),
        TEST_CONTEXT_KEY_ID,
    ))
    sql_signature = connection.execute(
        "SELECT encode(public.hmac(convert_to(%s,'UTF8'),%s,'sha256'::text),'hex')",
        (material, _tenant_test_key(tenant_id)),
    ).fetchone()[0]
    assert sql_signature == signature
    connection.execute(
        """SELECT nexora_private.establish_tenant_context(
               %s,%s,%s::text[],%s,%s::xid8,%s,%s::uuid,%s,%s
           )""",
        (
            tenant_id,"postgres-integration-test",list(sorted(TEST_CONTEXT_SCOPES)),
            backend_pid,transaction_id,issued_at_ms,nonce,TEST_CONTEXT_KEY_ID,signature,
        ),
    )
    assert current_tenant_id(connection) == tenant_id
    connection.execute("ROLLBACK")



def test_egress_audit_is_tenant_isolated_and_append_only(postgres):
    import psycopg

    connection = postgres
    tenant_a, tenant_b = uuid4(), uuid4()
    connection.execute(
        "INSERT INTO nexora.tenants(tenant_id,tenant_key,display_name,territory_code) "
        "VALUES (%s,%s,%s,'DE'),(%s,%s,%s,'DE')",
        (tenant_a, f"egress-a-{tenant_a}", "Egress A",
         tenant_b, f"egress-b-{tenant_b}", "Egress B"),
    )

    _tenant_transaction(connection, tenant_a)
    audit_id = connection.execute(
        """INSERT INTO nexora.egress_audit_events
           (tenant_id,request_id,actor_id,provider_id,classification,
            destination,allowed,reasons,occurred_at)
           VALUES (%s,'req-a','actor-a','provider-a','public',
                   'external_ai',true,'["licensed_public_data"]'::jsonb,
                   clock_timestamp())
           RETURNING audit_id""",
        (tenant_a,),
    ).fetchone()[0]
    assert connection.execute(
        "SELECT audit_id FROM nexora.egress_audit_events"
    ).fetchall() == [(audit_id,)]
    connection.execute("COMMIT")

    _tenant_transaction(connection, tenant_a)
    assert connection.execute(
        "SELECT audit_id FROM nexora.egress_audit_events WHERE tenant_id=%s",
        (tenant_b,),
    ).fetchall() == []
    with pytest.raises(psycopg.Error) as cross_tenant:
        connection.execute(
            """INSERT INTO nexora.egress_audit_events
               (tenant_id,request_id,actor_id,provider_id,classification,
                destination,allowed,reasons,occurred_at)
               VALUES (%s,'req-b','actor-b','provider-b','public',
                       'external_ai',true,'[]'::jsonb,clock_timestamp())""",
            (tenant_b,),
        )
    assert cross_tenant.value.sqlstate == "42501"
    connection.execute("ROLLBACK")

    for statement in (
        "UPDATE nexora.egress_audit_events SET allowed=false WHERE audit_id=%s",
        "DELETE FROM nexora.egress_audit_events WHERE audit_id=%s",
    ):
        _tenant_transaction(connection, tenant_a)
        with pytest.raises(psycopg.Error) as mutation:
            connection.execute(statement, (audit_id,))
        assert mutation.value.sqlstate == "42501"
        connection.execute("ROLLBACK")

    # Grant TRUNCATE only to this disposable integration-test role so the
    # database trigger itself, not merely a missing ACL, is exercised.
    connection.execute("GRANT TRUNCATE ON nexora.egress_audit_events TO nexora_runtime_test")
    _tenant_transaction(connection, tenant_a)
    with pytest.raises(psycopg.Error) as truncate:
        connection.execute("TRUNCATE nexora.egress_audit_events")
    assert truncate.value.sqlstate == "42501"
    connection.execute("ROLLBACK")



def test_postgres_egress_audit_sink_persists_with_verified_tenant_context(postgres):
    from contextlib import contextmanager

    from nexora.security.egress import EgressAuditRecord
    from nexora.security.identity import (
        AuthenticationBoundary, TenantMembership, VerifiedTokenClaims,
    )
    from nexora.security.postgres_egress_audit import PostgresEgressAuditSink
    from nexora.storage.postgres import PostgresTenantDatabase

    connection = postgres
    tenant_id = uuid4()
    connection.execute(
        "INSERT INTO nexora.tenants(tenant_id,tenant_key,display_name,territory_code) "
        "VALUES (%s,%s,%s,'DE')",
        (tenant_id, f"egress-sink-{tenant_id}", "Egress Sink Tenant"),
    )

    class Verifier:
        def verify(self, token, *, issuer, audience, now_ts):
            assert token == "egress-integration-token"
            return VerifiedTokenClaims(
                subject="egress-user", issuer=issuer, audiences=(audience,),
                issued_at=now_ts - 1, not_before=now_ts - 1,
                expires_at=now_ts + 300, token_id="egress-integration-jti",
            )

    class Memberships:
        def get_membership(self, *, subject, tenant_id):
            if subject != "egress-user" or tenant_id != str(expected_tenant):
                return None
            return TenantMembership(
                subject, tenant_id, frozenset({"analyst"}),
                frozenset({"audit:write"}), True,
            )

    class RuntimeConnection:
        def __init__(self, raw):
            self.raw = raw

        @contextmanager
        def transaction(self):
            with self.raw.transaction():
                self.raw.execute("SET LOCAL ROLE nexora_runtime_test")
                yield self

        def execute(self, query, params=()):
            return self.raw.execute(query, params)

    class RuntimePool:
        @contextmanager
        def connection(self):
            yield RuntimeConnection(connection)

        def close(self):
            return None

    expected_tenant = tenant_id
    authentication = AuthenticationBoundary(
        verifier=Verifier(), memberships=Memberships(),
        issuer="https://issuer.example", audience="nexora-api",
        revocations=NeverRevoked(),
    )
    database = PostgresTenantDatabase(
        pool=RuntimePool(), authentication=authentication,
        tenant_context_signing_key=TEST_CONTEXT_KEY,
        tenant_context_key_id=TEST_CONTEXT_KEY_ID,
    )
    sink = PostgresEgressAuditSink(
        database,
        bearer_token="egress-integration-token",
        clock=lambda: 1_800_000_000,
    )
    sink.append(EgressAuditRecord(
        request_id="egress-pg-001",
        tenant_id=str(tenant_id),
        actor_id="egress-user",
        provider_id="approved-public-model",
        classification="public",
        destination="external_ai",
        allowed=True,
        reasons=("public_data_external_use_is_license_permitted",),
        occurred_at=1_800_000_000,
    ))

    stored = connection.execute(
        """SELECT request_id,actor_id,provider_id,classification,destination,
                  allowed,reasons,persisted_at
           FROM nexora.egress_audit_events
           WHERE tenant_id=%s AND request_id='egress-pg-001'""",
        (tenant_id,),
    ).fetchone()
    assert stored is not None
    assert stored[:6] == (
        "egress-pg-001", "egress-user", "approved-public-model",
        "public", "external_ai", True,
    )
    assert stored[6] == ["public_data_external_use_is_license_permitted"]
    assert stored[7] is not None
    database.close()


class NeverRevoked:
    def register_session_and_check(self, *, issuer: str, token_id: str, subject: str, tenant_id: str, expires_at: int) -> bool:
        return False



def test_postgres_identity_stores_enforce_membership_rls_and_token_revocation(postgres):
    from contextlib import contextmanager
    from datetime import datetime, timedelta, timezone

    from nexora.security.postgres_identity import (
        PostgresTenantMembershipStore, PostgresTokenRevocationStore,
    )
    from nexora.security.tenant_context import establish_tenant_context

    connection = postgres
    tenant_id = uuid4()
    connection.execute(
        "INSERT INTO nexora.tenants(tenant_id,tenant_key,display_name,territory_code) "
        "VALUES (%s,%s,%s,'DE')",
        (tenant_id, f"identity-{tenant_id}", "Identity Tenant"),
    )
    connection.execute(
        """INSERT INTO nexora.tenant_memberships
           (tenant_id,subject_id,role_code,status,scopes)
           VALUES (%s,'identity-user','analyst','active',%s)""",
        (tenant_id, ["market_data:read", "portfolio:read"]),
    )

    class RuntimePool:
        @contextmanager
        def connection(self):
            yield connection

        def close(self):
            return None

    pool = RuntimePool()
    membership_store = PostgresTenantMembershipStore(
        pool=pool,
        tenant_context_signing_key=_tenant_test_key(tenant_id),
        tenant_context_key_id=TEST_CONTEXT_KEY_ID,
    )
    membership = membership_store.get_membership(
        subject="identity-user", tenant_id=str(tenant_id)
    )
    assert membership is not None
    assert membership.active is True
    assert membership.roles == frozenset({"analyst"})
    assert membership.scopes == frozenset({"market_data:read", "portfolio:read"})
    assert membership_store.get_membership(
        subject="not-a-member", tenant_id=str(tenant_id)
    ) is None

    token_store = PostgresTokenRevocationStore(
        pool=pool,
        tenant_context_signing_key=_tenant_test_key(tenant_id),
        tenant_context_key_id=TEST_CONTEXT_KEY_ID,
    )

    class IdentityVerifier:
        def verify(self, token, *, issuer, audience, now_ts):
            assert token == "valid-identity-token"
            return VerifiedTokenClaims(
                subject="identity-user", issuer=issuer, audiences=(audience,),
                issued_at=now_ts - 1, not_before=now_ts - 1,
                expires_at=now_ts + 600, token_id="jti-to-register",
            )

    from nexora.security.identity import AuthenticationBoundary, VerifiedTokenClaims
    now_ts = int(datetime.now(timezone.utc).timestamp())
    boundary = AuthenticationBoundary(
        verifier=IdentityVerifier(),
        memberships=membership_store,
        issuer="https://issuer.example",
        audience="nexora-api",
        revocations=token_store,
    )
    principal = boundary.authenticate(
        "valid-identity-token", requested_tenant_id=str(tenant_id), now_ts=now_ts
    )
    assert principal.subject == "identity-user"
    assert token_store.register_session_and_check(
        issuer="https://issuer.example",
        token_id="jti-to-register",
        subject="identity-user",
        tenant_id=str(tenant_id),
        expires_at=now_ts + 600,
    ) is False
    # Tenant-scoped revocation authorization, MFA step-up and immutable audit
    # are exercised in the dedicated PostgreSQL 16 identity integration module.



def test_postgres_risk_state_load_rejects_corrupted_snapshot_payload(postgres):
    from nexora.risk.postgres_state import (
        PostgresRiskStateStore, RiskStateIntegrityError,
    )

    connection = postgres
    tenant_id = _risk_test_tenant(connection, "corrupt-snapshot")
    store = PostgresRiskStateStore(_RiskTestDatabase(connection, tenant_id))
    args = dict(
        bearer_token="integration-test-token",
        tenant_id=str(tenant_id),
        now_ts=1_000,
        account_id="account-corrupt",
    )
    store.save(
        **args, state=_risk_test_state(), expected_version=0, event="initialize"
    )

    # Simulate storage-level corruption beneath application immutability triggers.
    connection.execute("SET session_replication_role = replica")
    try:
        connection.execute(
            """UPDATE nexora.risk_snapshots
               SET state=jsonb_set(state,'{realized_pnl_today}','999'::jsonb)
               WHERE tenant_id=%s AND account_key=%s AND version=1""",
            (tenant_id, "account-corrupt"),
        )
    finally:
        connection.execute("SET session_replication_role = origin")

    with pytest.raises(RiskStateIntegrityError, match="hash"):
        store.load(**args)
    assert store.verify_audit_chain(**args) is False


@pytest.mark.parametrize("method_name", ["load", "audit_count", "verify_audit_chain"])
def test_postgres_risk_state_read_methods_validate_account_key(postgres, method_name):
    from nexora.risk.postgres_state import PostgresRiskStateStore

    tenant_id = _risk_test_tenant(postgres, "invalid-account-" + method_name)
    store = PostgresRiskStateStore(_RiskTestDatabase(postgres, tenant_id))
    method = getattr(store, method_name)
    with pytest.raises(ValueError, match="account_id"):
        method(
            bearer_token="integration-test-token",
            tenant_id=str(tenant_id),
            now_ts=1_000,
            account_id=" ",
        )



def test_phase9_recovery_evidence_requires_independent_provider_verifier(postgres):
    from datetime import datetime, timezone
    from nexora.operations.resilience import RecoveryEvidence

    connection = postgres
    tenant_id = uuid4()
    connection.execute(
        "INSERT INTO nexora.tenants(tenant_id,tenant_key,display_name,territory_code) VALUES (%s,%s,%s,'DE')",
        (tenant_id, f"phase9-recovery-{tenant_id}", "Phase 9 Recovery Tenant"),
    )
    key_id = f"recovery-test-key-{tenant_id}"
    connection.execute(
        """INSERT INTO nexora.managed_keys
           (tenant_id,key_id,purpose,provider,algorithm,key_version,status)
           VALUES (%s,%s,'backup','test-kms','AES-256-GCM',1,'active')""",
        (tenant_id, key_id),
    )
    evidence = RecoveryEvidence(
        tenant_id=str(tenant_id), operation="restore_drill", provider="test-provider",
        immutable_reference="immutable://test/backup", manifest_sha256="a" * 64,
        encryption_key_id=key_id, source_watermark=datetime.now(timezone.utc),
        completed_at=datetime.now(timezone.utc), duration_seconds=2.5,
        integrity_verified=True, tenant_scope_verified=True,
    )
    no_verifier = _make_real_postgres_operations_store(
        connection, tenant_id, {"backup:evidence:write"}
    )
    with pytest.raises(RuntimeError, match="verifier is not configured"):
        no_verifier.record_recovery_evidence(
            bearer_token="phase9-operations-token", tenant_id=str(tenant_id),
            now_ts=int(datetime.now(timezone.utc).timestamp()), evidence=evidence,
        )

    class RejectingVerifier:
        def verify(self, item, *, tenant_id, now_ts):
            return False

    rejecting = _make_real_postgres_operations_store(
        connection, tenant_id, {"backup:evidence:write"},
        recovery_evidence_verifier=RejectingVerifier(),
    )
    with pytest.raises(PermissionError, match="verification failed"):
        rejecting.record_recovery_evidence(
            bearer_token="phase9-operations-token", tenant_id=str(tenant_id),
            now_ts=int(datetime.now(timezone.utc).timestamp()), evidence=evidence,
        )
    assert connection.execute(
        "SELECT count(*) FROM nexora.backup_restore_evidence WHERE tenant_id=%s",
        (tenant_id,),
    ).fetchone()[0] == 0

    class TrustedTestVerifier:
        def verify(self, item, *, tenant_id, now_ts):
            return (
                item.tenant_id == tenant_id
                and item.manifest_sha256 == "a" * 64
                and item.encryption_key_id == key_id
                and now_ts >= int(item.completed_at.timestamp())
            )

    accepted = _make_real_postgres_operations_store(
        connection, tenant_id, {"backup:evidence:write"},
        recovery_evidence_verifier=TrustedTestVerifier(),
    )
    evidence_id = accepted.record_recovery_evidence(
        bearer_token="phase9-operations-token", tenant_id=str(tenant_id),
        now_ts=int(datetime.now(timezone.utc).timestamp()), evidence=evidence,
    )
    row = connection.execute(
        "SELECT integrity_verified,tenant_scope_verified FROM nexora.backup_restore_evidence WHERE tenant_id=%s AND evidence_id=%s",
        (tenant_id, evidence_id),
    ).fetchone()
    assert row == (True, True)



def test_phase9_sensitive_operations_fail_closed_without_signed_approval_verifier(postgres):
    connection = postgres
    tenant_id = uuid4()
    connection.execute(
        "INSERT INTO nexora.tenants(tenant_id,tenant_key,display_name,territory_code) VALUES (%s,%s,%s,'DE')",
        (tenant_id, f"phase9-approval-{tenant_id}", "Phase 9 Approval Tenant"),
    )
    store = _make_real_postgres_operations_store(
        connection, tenant_id,
        {"risk:control:write", "reconciliation:resolve", "outbox:quarantine:release"},
    )
    token = "phase9-operations-token"
    now_ts = int(datetime.now(timezone.utc).timestamp())
    with pytest.raises(RuntimeError, match="approval verifier is not configured"):
        store.compare_and_set(
            bearer_token=token, tenant_id=str(tenant_id), now_ts=now_ts,
            expected_generation=0, halted=False, reason=None, actor="risk-operator",
            clearance_evidence="e" * 64,
        )
    with pytest.raises(RuntimeError, match="approval verifier is not configured"):
        store.resolve_reconciliation_break(
            bearer_token=token, tenant_id=str(tenant_id), now_ts=now_ts,
            break_id=uuid4(), resolution_evidence_hash="f" * 64, accepted_risk=True,
        )
    with pytest.raises(RuntimeError, match="approval verifier is not configured"):
        store.release_quarantined_outbox(
            bearer_token=token, tenant_id=str(tenant_id), now_ts=now_ts,
            quarantine_id=1, release_evidence_sha256="a" * 64,
        )

    class RejectingVerifier:
        def verify(self, *, tenant_id, actor, action, evidence_sha256, now_ts):
            return False

    rejecting = _make_real_postgres_operations_store(
        connection, tenant_id, {"risk:control:write"},
        operational_approval_verifier=RejectingVerifier(),
    )
    with pytest.raises(PermissionError, match="approval verification failed"):
        rejecting.compare_and_set(
            bearer_token=token, tenant_id=str(tenant_id), now_ts=now_ts,
            expected_generation=0, halted=False, reason=None, actor="risk-operator",
            clearance_evidence="e" * 64,
        )



def test_tenant_context_key_is_bound_to_exactly_one_tenant(postgres):
    import psycopg
    from nexora.security.tenant_context import sign_tenant_context

    connection = postgres
    tenant_a, tenant_b = uuid4(), uuid4()
    connection.execute(
        "INSERT INTO nexora.tenants(tenant_id,tenant_key,display_name,territory_code) VALUES (%s,%s,%s,'DE'),(%s,%s,%s,'DE')",
        (tenant_a, f"key-a-{tenant_a}", "Key Tenant A",
         tenant_b, f"key-b-{tenant_b}", "Key Tenant B"),
    )
    key_id = f"tenant-a-{tenant_a.hex[:20]}"
    tenant_a_secret = bytes.fromhex("ab" * 32)
    connection.execute(
        """INSERT INTO nexora_private.tenant_context_keys
           (key_id,tenant_id,secret,active,revoked_at)
           VALUES (%s,%s,%s,true,NULL)""",
        (key_id, tenant_a, tenant_a_secret),
    )

    def establish_for(tenant_id, *, read_only=False):
        connection.execute("BEGIN")
        if read_only:
            connection.execute("SET TRANSACTION READ ONLY")
        backend_pid, transaction_id = connection.execute(
            "SELECT pg_backend_pid(),pg_current_xact_id()::text"
        ).fetchone()
        issued_at_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
        nonce = str(uuid4())
        signature = sign_tenant_context(
            tenant_id=str(tenant_id),
            subject_id="tenant-key-boundary-test",
            scopes=("market_data:read",),
            backend_pid=backend_pid,
            transaction_id=transaction_id,
            issued_at_ms=issued_at_ms,
            nonce=nonce,
            key_id=key_id,
            signing_key=tenant_a_secret,
        )
        connection.execute("SET LOCAL ROLE nexora_runtime_test")
        return connection.execute(
            """SELECT nexora_private.establish_tenant_context(
                   %s,%s,%s::text[],%s,%s::xid8,%s,%s::uuid,%s,%s
               )""",
            (str(tenant_id), "tenant-key-boundary-test", ["market_data:read"],
             backend_pid, transaction_id, issued_at_ms, nonce, key_id, signature),
        )

    establish_for(tenant_a)
    assert connection.execute("SELECT nexora_private.current_tenant_id()").fetchone() == (str(tenant_a),)
    connection.execute("ROLLBACK")

    establish_for(tenant_a, read_only=True)
    assert connection.execute("SELECT nexora_private.current_tenant_id()").fetchone() == (str(tenant_a),)
    connection.execute("ROLLBACK")

    with pytest.raises(psycopg.Error, match="signing key is unavailable"):
        establish_for(tenant_b)
    connection.execute("ROLLBACK")

    with pytest.raises(psycopg.Error, match="signing key is unavailable"):
        establish_for(tenant_b, read_only=True)
    connection.execute("ROLLBACK")

    with pytest.raises(psycopg.Error, match="tenant context key tenant binding is immutable"):
        connection.execute(
            "UPDATE nexora_private.tenant_context_keys SET tenant_id=%s WHERE key_id=%s AND tenant_id=%s",
            (tenant_b, key_id, tenant_a),
        )

    with pytest.raises(psycopg.Error, match="tenant context key tenant binding is immutable"):
        connection.execute(
            "UPDATE nexora_private.tenant_context_keys SET key_id=%s WHERE key_id=%s AND tenant_id=%s",
            ("changed-" + key_id, key_id, tenant_a),
        )

    connection.execute(
        """UPDATE nexora_private.tenant_context_keys
           SET active=false,revoked_at=clock_timestamp()
           WHERE key_id=%s AND tenant_id=%s""",
        (key_id, tenant_a),
    )
    with pytest.raises(psycopg.Error, match="signing key is unavailable"):
        establish_for(tenant_a)
    connection.execute("ROLLBACK")



def test_postgres_market_writer_atomically_enforces_tenant_storage_entitlement(postgres):
    from contextlib import contextmanager
    from decimal import Decimal

    from nexora.data.postgres_store import (
        PostgresMarketObservation,
        PostgresMarketObservationWriter,
    )
    from nexora.security.identity import (
        AuthenticationBoundary, TenantMembership, VerifiedTokenClaims,
    )
    from nexora.storage.postgres import PostgresTenantDatabase

    connection = postgres
    tenant_id = uuid4()
    instrument_id = uuid4()
    observation_id = uuid4()
    now = datetime.now(timezone.utc).replace(microsecond=0)
    now_ts = int(now.timestamp())
    provider_id = "p4-licensed-test-provider"
    symbol = f"P4_TEST_{instrument_id.hex[:10].upper()}"

    _create_test_tenant(connection, tenant_id, label="p4-market-writer")
    connection.execute(
        """INSERT INTO nexora.instruments
           (instrument_id,canonical_symbol,asset_class,quote_currency)
           VALUES (%s,%s,'fx','EUR')""",
        (instrument_id, symbol),
    )
    entitlement_id = uuid4()
    connection.execute(
        """INSERT INTO nexora.data_entitlements
           (tenant_id,entitlement_id,provider_id,instrument_scope,purpose_scope,
            allow_storage,territory_code,valid_from,valid_until,retention_until,
            agreement_hash,status)
           VALUES (%s,%s,%s,ARRAY[%s],ARRAY['research'],true,'DE',
                   %s,%s,%s,%s,'active')""",
        (
            tenant_id, entitlement_id, provider_id, symbol,
            now - timedelta(minutes=5), now + timedelta(hours=2),
            now + timedelta(hours=1), "e" * 64,
        ),
    )

    class Verifier:
        def verify(self, token, *, issuer, audience, now_ts):
            assert token == "p4-market-writer-token"
            return VerifiedTokenClaims(
                subject="p4-market-writer-user", issuer=issuer,
                audiences=(audience,), issued_at=now_ts - 10,
                not_before=now_ts - 10, expires_at=now_ts + 300,
                token_id="p4-market-writer-token-id",
            )

    class Memberships:
        def get_membership(self, *, subject, tenant_id):
            if subject != "p4-market-writer-user" or tenant_id != str(tenant_id_expected):
                return None
            return TenantMembership(
                subject, tenant_id, frozenset({"analyst"}),
                frozenset({"market_data:write"}), True,
            )

    tenant_id_expected = tenant_id

    class NeverRevoked:
        def register_session_and_check(self, *, issuer, token_id, subject, tenant_id, expires_at):
            return False

    class RuntimeRoleConnection:
        def transaction(self):
            @contextmanager
            def manager():
                with connection.transaction():
                    connection.execute("SET LOCAL ROLE nexora_market_data_runtime")
                    yield self
            return manager()

        def execute(self, query, params=()):
            return connection.execute(query, params)

    class DirectPool:
        @contextmanager
        def connection(self):
            yield RuntimeRoleConnection()

        def close(self):
            pass

    authentication = AuthenticationBoundary(
        verifier=Verifier(), memberships=Memberships(),
        issuer="https://issuer.example", audience="nexora-api",
        revocations=NeverRevoked(),
    )
    # Prove the dedicated runtime identity has EXECUTE only and no direct
    # table access; its NOLOGIN role is intentionally not a broad worker role.
    role_state = connection.execute(
        """SELECT rolcanlogin,rolsuper,rolbypassrls,rolinherit
             FROM pg_roles WHERE rolname='nexora_market_data_runtime'"""
    ).fetchone()
    assert role_state == (False, False, False, False)
    assert connection.execute(
        "SELECT has_table_privilege('nexora_market_data_runtime',"
        "'nexora.market_observations','INSERT')"
    ).fetchone()[0] is False
    assert connection.execute(
        "SELECT has_table_privilege('nexora_market_data_runtime',"
        "'nexora.data_entitlements','SELECT')"
    ).fetchone()[0] is False
    assert connection.execute(
        """SELECT has_function_privilege('nexora_market_data_runtime',
           'nexora.ingest_market_observation(timestamptz,uuid,uuid,text,text,timestamptz,numeric,numeric,numeric,numeric,numeric)',
           'EXECUTE')"""
    ).fetchone()[0] is True

    database = PostgresTenantDatabase(
        pool=DirectPool(), authentication=authentication,
        tenant_context_signing_key=TEST_CONTEXT_KEY,
        tenant_context_key_id=TEST_CONTEXT_KEY_ID,
    )
    writer = PostgresMarketObservationWriter(database)
    observation = PostgresMarketObservation(
        observed_at=now - timedelta(seconds=5),
        observation_id=observation_id,
        instrument_id=instrument_id,
        interval_code="1m",
        source_id=provider_id,
        fetched_at=now,
        open=Decimal("1.1000000000"),
        high=Decimal("1.2000000000"),
        low=Decimal("1.0000000000"),
        close=Decimal("1.1500000000"),
        volume=Decimal("100.0000000000"),
        quality_status="accepted",
    )

    inserted = writer.append_batch(
        (observation,),
        bearer_token="p4-market-writer-token",
        tenant_id=str(tenant_id),
        now_ts=now_ts,
    )
    assert inserted == 1

    _tenant_transaction(connection, tenant_id)
    stored = connection.execute(
        """SELECT provenance,quality_status FROM nexora.market_observations
           WHERE observation_id=%s""",
        (observation_id,),
    ).fetchone()
    assert stored is not None
    provenance = stored[0]
    if isinstance(provenance, str):
        import json
        provenance = json.loads(provenance)
    assert provenance["entitlement_id"] == str(entitlement_id)
    assert provenance["agreement_hash"] == "e" * 64
    assert stored[1] == "accepted"
    connection.execute("ROLLBACK")

    denied = PostgresMarketObservation(
        observed_at=now - timedelta(seconds=4),
        observation_id=uuid4(),
        instrument_id=instrument_id,
        interval_code="1m",
        source_id="unlicensed-provider",
        fetched_at=now,
        open=Decimal("1.1000000000"),
        high=Decimal("1.2000000000"),
        low=Decimal("1.0000000000"),
        close=Decimal("1.1500000000"),
        volume=Decimal("100.0000000000"),
        quality_status="accepted",
    )
    with pytest.raises(PermissionError, match="no active storage entitlement"):
        writer.append_batch(
            (denied,), bearer_token="p4-market-writer-token",
            tenant_id=str(tenant_id), now_ts=now_ts,
        )



def test_tenant_context_key_material_cannot_be_reused_across_tenants(postgres):
    """A valid key for tenant A must not authenticate tenant B."""
    connection = postgres
    tenant_a, tenant_b = uuid4(), uuid4()
    _create_test_tenant(connection, tenant_a, label="key-isolation-a")
    _create_test_tenant(connection, tenant_b, label="key-isolation-b")

    key_a = _tenant_test_key(tenant_a)
    key_b = _tenant_test_key(tenant_b)
    assert key_a != key_b

    # A's secret cannot authenticate a signed assertion naming B, even though
    # the test fixture provisions the same key_id for both tenants.
    with pytest.raises(Exception, match="tenant context (signature is invalid|assertion is not bound to this transaction)"):
        establish_tenant_context(
            connection,
            tenant_id=str(tenant_b),
            subject_id="cross-tenant-forgery-test",
            scopes=("portfolio:read",),
            signing_key=key_a,
            key_id=TEST_CONTEXT_KEY_ID,
        )

    # The read-only RLS assertion verifier must enforce the same binding.
    connection.execute("BEGIN")
    try:
        backend_pid, transaction_id = connection.execute(
            "SELECT pg_backend_pid(), pg_current_xact_id()::text"
        ).fetchone()
        issued_at_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
        nonce = str(uuid4())
        material = "\n".join((
            str(tenant_b), "cross-tenant-read-test", "portfolio:read",
            str(backend_pid), str(transaction_id), str(issued_at_ms),
            nonce, TEST_CONTEXT_KEY_ID,
        ))
        signature = sign_tenant_context(
            key_a,
            tenant_id=str(tenant_b),
            subject_id="cross-tenant-read-test",
            scopes=("portfolio:read",),
            backend_pid=int(backend_pid),
            transaction_id=str(transaction_id),
            issued_at_ms=issued_at_ms,
            nonce=nonce,
            key_id=TEST_CONTEXT_KEY_ID,
        )
        connection.execute(
            "SELECT set_config('nexora.tenant_assertion',%s,true), "
            "set_config('nexora.tenant_signature',%s,true)",
            (material.encode("utf-8").hex(), signature),
        )
        assert connection.execute(
            "SELECT * FROM nexora_private.verified_tenant_context()"
        ).fetchall() == []
    finally:
        connection.execute("ROLLBACK")

    # PostgreSQL itself rejects duplicate secret material under another tenant
    # binding; this is the database invariant, not merely an application check.
    with pytest.raises(Exception, match="duplicate key value|unique constraint"):
        connection.execute(
            """INSERT INTO nexora_private.tenant_context_keys
               (key_id,tenant_id,secret,active,revoked_at)
               VALUES (%s,%s,%s,true,NULL)""",
            (f"duplicate-{uuid4().hex[:8]}", tenant_b, key_a),
        )


def test_postgres16_market_data_ingestion_enforces_tenant_scope_and_retention(postgres):
    """Exercise the real PG16 SECURITY DEFINER ingestion path and entitlement gates."""
    import psycopg
    from decimal import Decimal

    connection = postgres
    now = datetime.now(timezone.utc)
    tenant_valid, tenant_expired, tenant_unlicensed = uuid4(), uuid4(), uuid4()
    for tenant_id, label in (
        (tenant_valid, "market-valid"),
        (tenant_expired, "market-expired"),
        (tenant_unlicensed, "market-unlicensed"),
    ):
        _create_test_tenant(connection, tenant_id, label=label)

    instrument_id = uuid4()
    symbol = f"PG16_FX_{instrument_id.hex[:10].upper()}"
    connection.execute(
        """INSERT INTO nexora.instruments
           (instrument_id,canonical_symbol,asset_class,quote_currency)
           VALUES (%s,%s,'fx','USD')""",
        (instrument_id, symbol),
    )

    # Active, valid retention for the accepted tenant.
    connection.execute(
        """INSERT INTO nexora.data_entitlements
           (tenant_id,provider_id,instrument_scope,purpose_scope,allow_storage,
            territory_code,valid_from,valid_until,retention_until,agreement_hash)
           VALUES (%s,'pg16-test-provider',ARRAY[%s],ARRAY['research'],true,
                   'DE',%s,%s,%s,%s)""",
        (tenant_valid, symbol, now - timedelta(hours=1),
         now + timedelta(hours=1), now + timedelta(minutes=30), "a" * 64),
    )
    # The row is valid now but its retention window has already expired.
    connection.execute(
        """INSERT INTO nexora.data_entitlements
           (tenant_id,provider_id,instrument_scope,purpose_scope,allow_storage,
            territory_code,valid_from,valid_until,retention_until,agreement_hash)
           VALUES (%s,'pg16-test-provider',ARRAY[%s],ARRAY['research'],true,
                   'DE',%s,%s,%s,%s)""",
        (tenant_expired, symbol, now - timedelta(days=2),
         now + timedelta(hours=1), now - timedelta(days=1), "b" * 64),
    )

    # PostgreSQL itself rejects unbounded retention after migration 0008.
    with pytest.raises(psycopg.errors.NotNullViolation):
        connection.execute(
            """INSERT INTO nexora.data_entitlements
               (tenant_id,provider_id,instrument_scope,purpose_scope,allow_storage,
                territory_code,valid_from,valid_until,retention_until,agreement_hash)
               VALUES (%s,'pg16-test-provider',ARRAY[%s],ARRAY['research'],true,
                       'DE',%s,%s,NULL,%s)""",
            (tenant_unlicensed, symbol, now - timedelta(minutes=1),
             now + timedelta(hours=1), "c" * 64),
        )

    observed_at = now - timedelta(minutes=2)
    fetched_at = now - timedelta(minutes=1)
    args = (
        observed_at, uuid4(), instrument_id, "1m", "pg16-test-provider",
        fetched_at, Decimal("1.1000000000"), Decimal("1.2000000000"),
        Decimal("1.0000000000"), Decimal("1.1500000000"),
        Decimal("25.0000000000"),
    )

    # Runtime role has EXECUTE on the fixed ingestion function, not direct
    # table access. A signed tenant context and market_data:write are required.
    connection.execute("BEGIN")
    connection.execute("SET LOCAL ROLE nexora_market_data_runtime")
    establish_tenant_context(
        connection, tenant_id=str(tenant_valid),
        subject_id="pg16-market-writer",
        scopes=("market_data:write",),
        signing_key=_tenant_test_key(tenant_valid),
        key_id=TEST_CONTEXT_KEY_ID,
    )
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        connection.execute("SELECT * FROM nexora.data_entitlements").fetchall()
    connection.execute("ROLLBACK")

    # The database function independently enforces the write scope.
    connection.execute("BEGIN")
    connection.execute("SET LOCAL ROLE nexora_market_data_runtime")
    establish_tenant_context(
        connection, tenant_id=str(tenant_valid),
        subject_id="pg16-market-writer",
        scopes=("market_data:read",),
        signing_key=_tenant_test_key(tenant_valid),
        key_id=TEST_CONTEXT_KEY_ID,
    )
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        connection.execute(
            """SELECT nexora.ingest_market_observation(
                 %s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            args,
        ).fetchone()
    connection.execute("ROLLBACK")

    connection.execute("BEGIN")
    connection.execute("SET LOCAL ROLE nexora_market_data_runtime")
    establish_tenant_context(
        connection, tenant_id=str(tenant_valid),
        subject_id="pg16-market-writer",
        scopes=("market_data:write",),
        signing_key=_tenant_test_key(tenant_valid),
        key_id=TEST_CONTEXT_KEY_ID,
    )
    accepted = connection.execute(
        """SELECT nexora.ingest_market_observation(
             %s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
        args,
    ).fetchone()[0]
    assert accepted is True
    connection.execute("COMMIT")

    stored = connection.execute(
        """SELECT tenant_id,open,high,low,close,volume,provenance
           FROM nexora.market_observations
           WHERE tenant_id=%s AND observation_id=%s""",
        (tenant_valid, args[1]),
    ).fetchone()
    assert stored is not None
    assert stored[0] == tenant_valid
    assert stored[1:6] == (
        Decimal("1.1000000000"), Decimal("1.2000000000"),
        Decimal("1.0000000000"), Decimal("1.1500000000"),
        Decimal("25.0000000000"),
    )
    assert stored[6]["agreement_hash"] == "a" * 64
    assert stored[6]["purpose"] == "research"

    # An otherwise valid entitlement with expired retention is fail-closed.
    connection.execute("BEGIN")
    connection.execute("SET LOCAL ROLE nexora_market_data_runtime")
    establish_tenant_context(
        connection, tenant_id=str(tenant_expired),
        subject_id="pg16-market-writer",
        scopes=("market_data:write",),
        signing_key=_tenant_test_key(tenant_expired),
        key_id=TEST_CONTEXT_KEY_ID,
    )
    expired_args = (observed_at, uuid4(), *args[2:])
    rejected = connection.execute(
        """SELECT nexora.ingest_market_observation(
             %s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
        expired_args,
    ).fetchone()[0]
    assert rejected is None
    connection.execute("COMMIT")

    # A tenant with no entitlement cannot borrow the valid tenant's licence.
    connection.execute("BEGIN")
    connection.execute("SET LOCAL ROLE nexora_market_data_runtime")
    establish_tenant_context(
        connection, tenant_id=str(tenant_unlicensed),
        subject_id="pg16-market-writer",
        scopes=("market_data:write",),
        signing_key=_tenant_test_key(tenant_unlicensed),
        key_id=TEST_CONTEXT_KEY_ID,
    )
    unlicensed_args = (observed_at, uuid4(), *args[2:])
    rejected = connection.execute(
        """SELECT nexora.ingest_market_observation(
             %s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
        unlicensed_args,
    ).fetchone()[0]
    assert rejected is None
    connection.execute("COMMIT")

    assert connection.execute(
        "SELECT count(*) FROM nexora.market_observations WHERE observation_id IN (%s,%s)",
        (expired_args[1], unlicensed_args[1]),
    ).fetchone()[0] == 0


def test_postgres16_signed_rights_gate_denies_before_real_storage_write(postgres):
    """Exercise the signed rights wrapper against a real PostgreSQL 16 table."""
    from dataclasses import replace

    from nexora.data.entitlements import (
        DataEntitlement, DataUsePurpose, EntitlementAwareCandleStore, EntitlementStatus,
    )
    from nexora.data.models import Candle
    from nexora.data.public_series_rights import (
        PublicSeriesRightsError, PublicSeriesRightsManifest, RightsDecision,
    )
    from nexora.data.public_series_store import SyntheticPublicSeriesCandleStore as PublicSeriesCandleStore
    from nexora.data.temporal_integrity import TemporalObservation, candle_payload_sha256
    from rights_attestation_support import signed_fixture

    connection = postgres
    connection.execute("DROP TABLE IF EXISTS pg_temp.nexora_rights_gate_probe")
    connection.execute(
        "CREATE TEMP TABLE nexora_rights_gate_probe (payload text NOT NULL)"
    )

    manifest = PublicSeriesRightsManifest(
        provider_id="synthetic-pg-provider",
        dataset_id="SYNTHETIC_PG_DATASET",
        series_key="DE.PG.TEST",
        source_owner="Synthetic Test Owner",
        source_url="https://data.example.test/pg",
        terms_url="https://data.example.test/terms",
        licence_id="SYNTHETIC-PG-TEST",
        licence_version="test-v1",
        terms_sha256="a" * 64,
        metadata_sha256="b" * 64,
        attribution_text="Synthetic PostgreSQL integration fixture only.",
        allowed_territories=frozenset({"DE"}),
        purpose_scope=frozenset({DataUsePurpose.RESEARCH}),
        valid_from_ts=0,
        valid_until_ts=1000,
        revalidate_at_ts=900,
        third_party_rights_verified=True,
        decision=RightsDecision.APPROVED,
        allow_storage=True,
        storage_retention_until_ts=800,
    )
    attestation, registry, _ = signed_fixture(manifest, issued_at_ts=100)

    class Resolver:
        def resolve(self, **_kwargs):
            return DataEntitlement(
                tenant_id="pg-rights-test-tenant",
                provider_id="synthetic-pg-provider",
                territory_code="DE",
                instrument_scope=frozenset({"SYNTH"}),
                purpose_scope=frozenset({DataUsePurpose.RESEARCH}),
                valid_from_ts=0,
                valid_until_ts=1000,
                retention_until_ts=800,
                agreement_hash="c" * 64,
                status=EntitlementStatus.ACTIVE,
                allow_storage=True,
            )

    class PgStore:
        def append(self, *_args, **_kwargs):
            raise AssertionError("provenance-bound storage must use append_with_provenance")

        def append_with_provenance(
            self, instrument, timeframe, candles, *, source, fetched_at,
            tenant_id, temporal_observations,
        ):
            connection.execute(
                "INSERT INTO nexora_rights_gate_probe(payload) VALUES (%s)",
                (f"{tenant_id}:{source}:{instrument}:{timeframe}:{fetched_at}:{len(temporal_observations)}",),
            )
            return len(candles)

    def build_store(signed):
        tenant_store = EntitlementAwareCandleStore(PgStore(), Resolver())
        return PublicSeriesCandleStore(
            tenant_store, manifest, attestation=signed, trust_registry=registry
        )

    candle = Candle(100, 100, 101, 99, 100)
    observation = TemporalObservation(
        source_id="synthetic-pg-provider",
        series_id="SYNTHETIC_PG_DATASET:DE.PG.TEST",
        instrument_id="SYNTH",
        event_ts=100, published_ts=100, revision_ts=100,
        received_ts=251, ingested_ts=252, valuation_ts=100,
        revision_id="synthetic-pg-rights-1",
        payload_sha256=candle_payload_sha256(candle),
    )
    args = dict(
        instrument="SYNTH", timeframe="1d", candles=(candle,),
        dataset_id="SYNTHETIC_PG_DATASET", series_key="DE.PG.TEST",
        territory="DE", source="synthetic-pg-provider", fetched_at=250,
        bearer_token="synthetic-token", tenant_id="pg-rights-test-tenant",
        now_ts=300, temporal_observations=(observation,),
    )

    invalid = replace(attestation, signature=b"z" * 64)
    with pytest.raises(PublicSeriesRightsError, match="rights_signature_invalid"):
        build_store(invalid).append(**args)
    assert connection.execute("SELECT count(*) FROM nexora_rights_gate_probe").fetchone()[0] == 0

    assert build_store(attestation).append(**args) == 1
    assert connection.execute("SELECT count(*) FROM nexora_rights_gate_probe").fetchone()[0] == 1

    registry.revoke_key(attestation.key_id, revoked_at_ts=280)
    with pytest.raises(PublicSeriesRightsError, match="rights_signing_key_revoked"):
        build_store(attestation).append(**args)
    assert connection.execute("SELECT count(*) FROM nexora_rights_gate_probe").fetchone()[0] == 1


def test_postgres16_durable_rights_registry_revocation_and_audit_chain(postgres):
    """Signed-scope writes persist in PG16; revocation and audit share one transaction."""
    connection = postgres
    tenant_id = uuid4()
    _create_test_tenant(connection, tenant_id, label="rights-registry")
    _tenant_transaction(connection, tenant_id)

    key_id = f"synthetic-key-{uuid4().hex}"
    approval_id = f"synthetic-approval-{uuid4().hex}"
    public_key = b"p" * 32
    signing_payload = b'{"synthetic":true,"schema_version":1}'
    signature = b"s" * 64
    manifest_hash = "a" * 64

    connection.execute(
        """SELECT nexora_private.register_rights_trust_key(
            %s,%s,%s,%s,%s,%s,%s,%s
        )""",
        (key_id, public_key, "synthetic-reviewer", "NEXORA test authority",
         ["data_rights", "data_rights:approve"], True, 100, 1000),
    )
    connection.execute(
        """SELECT nexora_private.record_rights_approval(
            %s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s
        )""",
        (approval_id, "synthetic-provider", "synthetic-dataset", "SERIES.DE.TEST",
         "DE", 1, manifest_hash, "synthetic-reviewer", "NEXORA test authority",
         "data_rights", "TEST-REVIEW-001", False, 200, key_id,
         signing_payload, signature),
    )
    active = connection.execute(
        """SELECT approval_id,revision,manifest_sha256
             FROM nexora_private.active_rights_approvals
            WHERE provider_id='synthetic-provider'
              AND dataset_id='synthetic-dataset'
              AND series_key='SERIES.DE.TEST' AND territory_code='DE'"""
    ).fetchone()
    assert active == (approval_id, 1, manifest_hash)
    locked = connection.execute(
        """SELECT approval_id,revision,manifest_sha256,key_id,public_key,
                  signing_payload,signature
             FROM nexora_private.lock_active_rights_approval(
                 %s,%s,%s,%s,%s,%s)""",
        ("synthetic-provider", "synthetic-dataset", "SERIES.DE.TEST",
         "DE", manifest_hash, 300),
    ).fetchone()
    assert locked == (approval_id, 1, manifest_hash, key_id, public_key,
                      signing_payload, signature)

    connection.execute(
        "SELECT nexora_private.revoke_rights_trust_key(%s,%s)",
        (key_id, "synthetic_test_revocation"),
    )
    assert connection.execute(
        "SELECT count(*) FROM nexora_private.active_rights_approvals WHERE approval_id=%s",
        (approval_id,),
    ).fetchone()[0] == 0
    denied_after_revoke = connection.execute(
        """SELECT approval_id FROM nexora_private.lock_active_rights_approval(
            %s,%s,%s,%s,%s,%s)""",
        ("synthetic-provider", "synthetic-dataset", "SERIES.DE.TEST",
         "DE", manifest_hash, 300),
    ).fetchone()
    assert denied_after_revoke is None

    events = connection.execute(
        """SELECT event_id,event_type,actor_subject,object_id,event_payload,
                  previous_event_sha256,event_sha256,
                  encode(public.digest(
                    convert_to(previous_event_sha256::text,'UTF8') ||
                    convert_to(jsonb_build_object(
                        'event_type',event_type,'actor_subject',actor_subject,
                        'object_id',object_id,'event_payload',event_payload,
                        'previous_event_sha256',previous_event_sha256::text
                    )::text,'UTF8'),'sha256'),'hex')
             FROM nexora_private.rights_audit_events ORDER BY event_id"""
    ).fetchall()
    assert [row[1] for row in events[-3:]] == [
        "trust_key_registered", "approval_recorded", "trust_key_revoked"
    ]
    assert all(row[6] == row[7] for row in events)
    assert all(events[i][5] == events[i-1][6] for i in range(1,len(events)))
    connection.execute("COMMIT")

    # The table owner is still blocked by the append-only trigger.
    connection.execute("BEGIN")
    connection.execute("SET LOCAL ROLE nexora_rights_registry_owner")
    with pytest.raises(Exception, match="append-only"):
        connection.execute(
            "UPDATE nexora_private.rights_audit_events SET object_id='tampered' WHERE event_id=%s",
            (events[0][0],),
        )
    connection.execute("ROLLBACK")


def _register_synthetic_postgres_rights(connection, manifest, attestation, public_key, *, key_valid_from_ts=0, key_valid_until_ts=10_000):
    from nexora.data.rights_attestation import rights_manifest_sha256

    connection.execute(
        """SELECT nexora_private.register_rights_trust_key(
            %s,%s,%s,%s,%s,%s,%s,%s)""",
        (
            attestation.key_id, public_key, attestation.reviewer_id,
            attestation.reviewer_organization,
            ["data_rights_reviewer", "data_rights:approve"],
            True, key_valid_from_ts, key_valid_until_ts,
        ),
    )
    connection.execute(
        """SELECT nexora_private.record_rights_approval(
            %s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
        (
            attestation.approval_id, manifest.provider_id, manifest.dataset_id,
            manifest.series_key, next(iter(manifest.allowed_territories)),
            attestation.revision, rights_manifest_sha256(manifest),
            attestation.reviewer_id, attestation.reviewer_organization,
            attestation.reviewer_role, attestation.review_reference,
            attestation.conflict_of_interest_declared, attestation.issued_at_ts,
            attestation.key_id, attestation.signing_payload(), attestation.signature,
        ),
    )


def _synthetic_rights_manifest():
    from nexora.data.entitlements import DataUsePurpose
    from nexora.data.public_series_rights import PublicSeriesRightsManifest, RightsDecision

    return PublicSeriesRightsManifest(
        provider_id="synthetic-pg-provider",
        dataset_id="SYNTHETIC_PG_DATASET",
        series_key=f"DE.PG.ATOMIC.{uuid4().hex}",
        source_owner="Synthetic test owner",
        source_url="https://data.example.test/synthetic",
        terms_url="https://data.example.test/terms",
        licence_id="SYNTHETIC-TEST-ONLY",
        licence_version="test-v1",
        terms_sha256="a" * 64,
        metadata_sha256="b" * 64,
        attribution_text="Synthetic test fixture; not a real licence approval.",
        allowed_territories=frozenset({"DE"}),
        purpose_scope=frozenset({DataUsePurpose.RESEARCH}),
        valid_from_ts=0,
        valid_until_ts=1_000,
        revalidate_at_ts=900,
        third_party_rights_verified=True,
        decision=RightsDecision.APPROVED,
        allow_storage=True,
        storage_retention_until_ts=800,
    )


def test_postgres16_python_rights_adapter_rejects_bad_signature_drift_and_revocation(postgres):
    """Real PG16 rows are locked and cryptographic/policy checks fail closed."""
    from dataclasses import replace
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

    from nexora.data.entitlements import DataUsePurpose
    from nexora.data.public_series_rights import authorize_public_series_use
    from nexora.data.postgres_rights_registry import PostgresRightsTrustRegistry
    from rights_attestation_support import signed_fixture, resign_attestation

    connection = postgres
    tenant_id = uuid4()
    _create_test_tenant(connection, tenant_id, label="rights-python-adapter")
    manifest = _synthetic_rights_manifest()
    valid, _, private_key = signed_fixture(manifest, approval_id=f"synthetic-pg-adapter-{uuid4().hex}", key_id=f"synthetic-pg-adapter-key-{uuid4().hex}", issued_at_ts=200)
    bad = replace(valid, signature=b"z" * 64)

    _tenant_transaction(connection, tenant_id)
    public_key = private_key.public_key().public_bytes(
        encoding=Encoding.Raw, format=PublicFormat.Raw,
    )
    _register_synthetic_postgres_rights(connection, manifest, bad, public_key)
    registry = PostgresRightsTrustRegistry()
    with pytest.raises(PermissionError, match="rights_signature_invalid"):
        registry.authorize(connection, manifest, bad, territory="DE", now_ts=300)

    # A new signed revision supersedes the bad test revision without mutating it.
    valid_v2 = resign_attestation(
        valid, private_key, approval_id="synthetic-pg-valid-revision-2", revision=2
    )
    from nexora.data.rights_attestation import rights_manifest_sha256
    connection.execute(
        """SELECT nexora_private.record_rights_approval(
            %s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
        (
            valid_v2.approval_id, manifest.provider_id, manifest.dataset_id,
            manifest.series_key, "DE", valid_v2.revision,
            rights_manifest_sha256(manifest), valid_v2.reviewer_id,
            valid_v2.reviewer_organization, valid_v2.reviewer_role,
            valid_v2.review_reference, False, valid_v2.issued_at_ts,
            valid_v2.key_id, valid_v2.signing_payload(), valid_v2.signature,
        ),
    )
    registry.authorize(connection, manifest, valid_v2, territory="DE", now_ts=300)

    changed_manifest = replace(manifest, attribution_text="changed after signature")
    with pytest.raises(PermissionError, match="rights_approval_not_active_or_revoked"):
        registry.authorize(connection, changed_manifest, valid_v2, territory="DE", now_ts=300)

    # The cryptographic approval can still be read, but the use-policy gate
    # rejects the expired/revalidation-due manifest.
    registry.authorize(connection, manifest, valid_v2, territory="DE", now_ts=950)
    expired = authorize_public_series_use(
        manifest, provider_id=manifest.provider_id, dataset_id=manifest.dataset_id,
        series_key=manifest.series_key, territory="DE",
        purpose=DataUsePurpose.RESEARCH, will_store=True, now_ts=950,
    )
    assert expired.allowed is False
    assert expired.reason == "rights_revalidation_due"
    outside_window = authorize_public_series_use(
        manifest, provider_id=manifest.provider_id, dataset_id=manifest.dataset_id,
        series_key=manifest.series_key, territory="DE",
        purpose=DataUsePurpose.RESEARCH, will_store=True, now_ts=1_000,
    )
    assert outside_window.allowed is False
    assert outside_window.reason == "rights_outside_validity_window"

    # The database lock function also rejects an expired signing key.
    expired_key_manifest = _synthetic_rights_manifest()
    expired_key_attestation, _, expired_private_key = signed_fixture(
        expired_key_manifest,
        approval_id=f"synthetic-pg-expired-key-{uuid4().hex}",
        key_id=f"synthetic-pg-expired-key-id-{uuid4().hex}",
        issued_at_ts=200,
        key_valid_from_ts=0,
        key_valid_until_ts=250,
    )
    expired_public_key = expired_private_key.public_key().public_bytes(
        encoding=Encoding.Raw, format=PublicFormat.Raw,
    )
    _register_synthetic_postgres_rights(
        connection, expired_key_manifest, expired_key_attestation, expired_public_key,
        key_valid_from_ts=0, key_valid_until_ts=250,
    )
    with pytest.raises(PermissionError, match="rights_approval_not_active_or_revoked"):
        registry.authorize(
            connection, expired_key_manifest, expired_key_attestation,
            territory="DE", now_ts=300,
        )

    connection.execute(
        "SELECT nexora_private.revoke_rights_trust_key(%s,%s)",
        (valid_v2.key_id, "synthetic_test_revocation"),
    )
    with pytest.raises(PermissionError, match="rights_approval_not_active_or_revoked"):
        registry.authorize(connection, manifest, valid_v2, territory="DE", now_ts=300)
    connection.execute("COMMIT")


def test_postgres16_rights_revocation_waits_for_inflight_protected_transaction(postgres):
    """A second PG16 connection cannot revoke a key during a real market-data write."""
    import threading
    import time
    from decimal import Decimal
    from dataclasses import replace

    psycopg = pytest.importorskip("psycopg")
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
    from nexora.data.postgres_rights_registry import PostgresRightsTrustRegistry
    from nexora.security.tenant_context import establish_tenant_context
    from rights_attestation_support import signed_fixture

    dsn = os.environ["NEXORA_TEST_POSTGRES_DSN"]
    connection = postgres
    tenant_id, instrument_id, observation_id = uuid4(), uuid4(), uuid4()
    now = datetime.now(timezone.utc)
    now_ts = int(now.timestamp())
    _create_test_tenant(connection, tenant_id, label="rights-race")
    symbol = f"PG16_RACE_{instrument_id.hex[:10].upper()}"
    connection.execute(
        """INSERT INTO nexora.instruments
           (instrument_id,canonical_symbol,asset_class,quote_currency)
           VALUES (%s,%s,'fx','EUR')""",
        (instrument_id, symbol),
    )
    connection.execute(
        """INSERT INTO nexora.data_entitlements
           (tenant_id,provider_id,instrument_scope,purpose_scope,allow_storage,
            territory_code,valid_from,valid_until,retention_until,agreement_hash)
           VALUES (%s,'synthetic-pg-provider',ARRAY[%s],ARRAY['research'],true,
                   'DE',%s,%s,%s,%s)""",
        (
            tenant_id, symbol, now - timedelta(hours=1), now + timedelta(hours=1),
            now + timedelta(minutes=30), "e" * 64,
        ),
    )

    manifest = replace(
        _synthetic_rights_manifest(),
        valid_from_ts=now_ts - 3600,
        valid_until_ts=now_ts + 3600,
        revalidate_at_ts=now_ts + 1800,
        storage_retention_until_ts=now_ts + 1800,
    )
    attestation, _, private_key = signed_fixture(
        manifest,
        approval_id=f"synthetic-pg-race-{uuid4().hex}",
        key_id=f"synthetic-pg-race-key-{uuid4().hex}",
        issued_at_ts=now_ts - 60,
        key_valid_from_ts=now_ts - 3600,
        key_valid_until_ts=now_ts + 3600,
    )
    public_key = private_key.public_key().public_bytes(
        encoding=Encoding.Raw, format=PublicFormat.Raw,
    )
    _tenant_transaction(connection, tenant_id)
    _register_synthetic_postgres_rights(connection, manifest, attestation, public_key, key_valid_from_ts=now_ts - 3600, key_valid_until_ts=now_ts + 3600)
    connection.execute("COMMIT")

    # Begin the protected write on the actual market-data runtime role.
    connection.execute("BEGIN")
    connection.execute("SET LOCAL ROLE nexora_market_data_runtime")
    establish_tenant_context(
        connection, tenant_id=str(tenant_id), subject_id="pg16-rights-race-writer",
        scopes=("market_data:write",), signing_key=_tenant_test_key(tenant_id),
        key_id=TEST_CONTEXT_KEY_ID,
    )
    registry = PostgresRightsTrustRegistry()
    registry.authorize(connection, manifest, attestation, territory="DE", now_ts=now_ts)
    accepted = connection.execute(
        """SELECT nexora.ingest_market_observation(
             %s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
        (
            now - timedelta(minutes=2), observation_id,
            instrument_id, "1m", manifest.provider_id,
            now - timedelta(minutes=1),
            Decimal("1.1000000000"), Decimal("1.2000000000"),
            Decimal("1.0000000000"), Decimal("1.1500000000"),
            Decimal("25.0000000000"),
        ),
    ).fetchone()[0]
    assert accepted is True

    second = psycopg.connect(dsn, autocommit=True)
    observer = psycopg.connect(dsn, autocommit=True)
    try:
        _tenant_transaction(second, tenant_id)
        backend_pid = second.execute("SELECT pg_backend_pid()").fetchone()[0]
        started = threading.Event()
        finished = threading.Event()
        errors = []

        def revoke():
            started.set()
            try:
                second.execute(
                    "SELECT nexora_private.revoke_rights_trust_key(%s,%s)",
                    (attestation.key_id, "concurrency_test"),
                )
            except Exception as exc:
                errors.append(exc)
            finally:
                finished.set()

        worker = threading.Thread(target=revoke, daemon=True)
        worker.start()
        assert started.wait(timeout=2)
        deadline = time.monotonic() + 5
        observed_lock_wait = False
        while time.monotonic() < deadline:
            state = observer.execute(
                "SELECT wait_event_type FROM pg_stat_activity WHERE pid=%s",
                (backend_pid,),
            ).fetchone()
            if state and state[0] == "Lock":
                observed_lock_wait = True
                break
            if finished.is_set():
                break
            time.sleep(0.02)
        assert observed_lock_wait, f"revocation did not block on the active rights row lock; finished={finished.is_set()} errors={errors}"

        connection.execute("COMMIT")
        worker.join(timeout=5)
        assert not worker.is_alive()
        assert not errors
        second.execute("COMMIT")
        stored = connection.execute(
            "SELECT tenant_id,source_id FROM nexora.market_observations WHERE observation_id=%s",
            (observation_id,),
        ).fetchone()
        assert stored == (tenant_id, manifest.provider_id)

        _tenant_transaction(connection, tenant_id)
        with pytest.raises(PermissionError, match="rights_approval_not_active_or_revoked"):
            registry.authorize(
                connection, manifest, attestation, territory="DE", now_ts=now_ts
            )
        connection.execute("ROLLBACK")
    finally:
        second.close()
        observer.close()
        try:
            connection.execute("ROLLBACK")
        except Exception:
            pass

def test_postgres16_rights_gated_writer_commits_with_same_transaction(postgres):
    """Exercise the Python writer, rights lock and real ingestion function on PG16."""
    from contextlib import contextmanager
    from decimal import Decimal

    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
    from nexora.data.postgres_rights_registry import PostgresRightsTrustRegistry
    from nexora.data.postgres_store import PostgresMarketObservation, PostgresMarketObservationWriter
    from nexora.security.identity import (
        AuthenticationBoundary, TenantMembership, VerifiedTokenClaims,
    )
    from nexora.storage.postgres import PostgresTenantDatabase
    from rights_attestation_support import signed_fixture

    connection = postgres
    tenant_id, instrument_id = uuid4(), uuid4()
    now = datetime.now(timezone.utc)
    now_ts = int(now.timestamp())
    symbol = f"PG16_RIGHTS_{instrument_id.hex[:10].upper()}"
    _create_test_tenant(connection, tenant_id, label="rights-writer")
    connection.execute(
        """INSERT INTO nexora.instruments
           (instrument_id,canonical_symbol,asset_class,quote_currency)
           VALUES (%s,%s,'fx','EUR')""",
        (instrument_id, symbol),
    )
    connection.execute(
        """INSERT INTO nexora.data_entitlements
           (tenant_id,provider_id,instrument_scope,purpose_scope,allow_storage,
            territory_code,valid_from,valid_until,retention_until,agreement_hash)
           VALUES (%s,'synthetic-pg-provider',ARRAY[%s],ARRAY['research'],true,
                   'DE',%s,%s,%s,%s)""",
        (
            tenant_id, symbol, now - timedelta(hours=1),
            now + timedelta(hours=1), now + timedelta(minutes=30), "d" * 64,
        ),
    )

    from dataclasses import replace
    base_manifest = _synthetic_rights_manifest()
    manifest = replace(
        base_manifest,
        valid_from_ts=now_ts - 3600,
        valid_until_ts=now_ts + 3600,
        revalidate_at_ts=now_ts + 1800,
        storage_retention_until_ts=now_ts + 1800,
    )
    attestation, _, private_key = signed_fixture(
        manifest, approval_id=f"synthetic-pg-writer-approval-{uuid4().hex}", key_id=f"synthetic-pg-writer-key-{uuid4().hex}", issued_at_ts=now_ts - 60, key_valid_from_ts=now_ts - 3600, key_valid_until_ts=now_ts + 3600
    )
    public_key = private_key.public_key().public_bytes(
        encoding=Encoding.Raw, format=PublicFormat.Raw,
    )
    _tenant_transaction(connection, tenant_id)
    _register_synthetic_postgres_rights(connection, manifest, attestation, public_key, key_valid_from_ts=now_ts - 3600, key_valid_until_ts=now_ts + 3600)
    connection.execute("COMMIT")

    class Verifier:
        def verify(self, token, *, issuer, audience, now_ts):
            assert token == "rights-writer-token"
            return VerifiedTokenClaims(
                subject="rights-writer-user", issuer=issuer, audiences=(audience,),
                issued_at=now_ts - 10, not_before=now_ts - 10,
                expires_at=now_ts + 300, token_id="rights-writer-token-id",
            )

    class Memberships:
        def get_membership(self, *, subject, tenant_id):
            if subject != "rights-writer-user" or tenant_id != str(tenant_expected):
                return None
            return TenantMembership(
                subject, tenant_id, frozenset({"market_data_writer"}),
                frozenset({"market_data:write"}), True,
            )

    class RuntimeConnection:
        def __init__(self, raw):
            self.raw = raw

        @contextmanager
        def transaction(self):
            with self.raw.transaction():
                self.raw.execute("SET LOCAL ROLE nexora_market_data_runtime")
                yield self

        def execute(self, query, params=()):
            return self.raw.execute(query, params)

    class RuntimePool:
        @contextmanager
        def connection(self):
            yield RuntimeConnection(connection)

        def close(self):
            return None

    tenant_expected = tenant_id
    authentication = AuthenticationBoundary(
        verifier=Verifier(), memberships=Memberships(),
        issuer="https://issuer.example", audience="nexora-api",
        revocations=NeverRevoked(),
    )
    database = PostgresTenantDatabase(
        pool=RuntimePool(), authentication=authentication,
        tenant_context_signing_key=TEST_CONTEXT_KEY,
        tenant_context_key_id=TEST_CONTEXT_KEY_ID,
        statement_timeout_ms=5000, lock_timeout_ms=1000,
        idle_transaction_timeout_ms=5000,
    )
    writer = PostgresMarketObservationWriter(database)
    observed_at = now - timedelta(minutes=2)
    fetched_at = now - timedelta(minutes=1)

    def observation(observation_id):
        return PostgresMarketObservation(
            observed_at=observed_at,
            observation_id=observation_id,
            instrument_id=instrument_id,
            interval_code="1m",
            source_id=manifest.provider_id,
            fetched_at=fetched_at,
            open=Decimal("1.1000000000"),
            high=Decimal("1.2000000000"),
            low=Decimal("1.0000000000"),
            close=Decimal("1.1500000000"),
            volume=Decimal("25.0000000000"),
            quality_status="accepted",
        )

    inserted_id = uuid4()
    inserted = writer.append_batch_with_rights(
        (observation(inserted_id),),
        bearer_token="rights-writer-token",
        tenant_id=str(tenant_id),
        now_ts=now_ts,
        manifest=manifest,
        attestation=attestation,
        territory="DE",
        rights_registry=PostgresRightsTrustRegistry(),
    )
    assert inserted == 1
    stored = connection.execute(
        "SELECT tenant_id,source_id,quality_status FROM nexora.market_observations WHERE observation_id=%s",
        (inserted_id,),
    ).fetchone()
    assert stored == (tenant_id, "synthetic-pg-provider", "accepted")

    # Revocation committed before a new write is observed by the same writer.
    _tenant_transaction(connection, tenant_id)
    connection.execute(
        "SELECT nexora_private.revoke_rights_trust_key(%s,%s)",
        (attestation.key_id, "synthetic_writer_revocation"),
    )
    connection.execute("COMMIT")
    rejected_id = uuid4()
    with pytest.raises(PermissionError, match="rights_approval_not_active_or_revoked"):
        writer.append_batch_with_rights(
            (observation(rejected_id),),
            bearer_token="rights-writer-token",
            tenant_id=str(tenant_id),
            now_ts=now_ts,
            manifest=manifest,
            attestation=attestation,
            territory="DE",
            rights_registry=PostgresRightsTrustRegistry(),
        )
    assert connection.execute(
        "SELECT count(*) FROM nexora.market_observations WHERE observation_id=%s",
        (rejected_id,),
    ).fetchone()[0] == 0


def test_postgres16_public_series_gateway_uses_atomic_rights_writer_end_to_end(postgres):
    """Drive provider output through the rights writer into real PostgreSQL 16."""
    from contextlib import contextmanager
    from datetime import datetime, timezone
    from decimal import Decimal
    from uuid import uuid4
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

    from nexora.data.entitlements import (
        DataEntitlement, DataUsePurpose, EntitlementAwareDataGateway, EntitlementStatus,
    )
    from nexora.data.gateway import DataGateway
    from nexora.data.models import Candle
    from nexora.data.postgres_public_series import PostgresPublicSeriesIngestion
    from nexora.data.public_series_store import PublicSeriesCandleStore
    from nexora.data.postgres_rights_registry import PostgresRightsTrustRegistry
    from nexora.data.postgres_store import PostgresMarketObservation, PostgresMarketObservationWriter
    from nexora.data.public_series_gateway import PublicSeriesDataGateway
    from nexora.data.public_series_rights import PublicSeriesRightsManifest, RightsDecision
    from nexora.data.rights_attestation import (
        ActiveRightsApproval, RightsTrustKey, RightsTrustRegistry, rights_manifest_sha256,
    )
    from nexora.data.temporal_integrity import (
        TemporalCandleRecord, TemporalObservation, candle_payload_sha256,
    )
    from nexora.security.identity import (
        AuthenticationBoundary, TenantMembership, VerifiedTokenClaims,
    )
    from nexora.storage.postgres import PostgresTenantDatabase
    from rights_attestation_support import signed_fixture

    connection = postgres
    now_ts = int(datetime.now(timezone.utc).timestamp()) - 2
    tenant_id = uuid4()
    tenant_uuid_text = str(tenant_id)
    _create_test_tenant(connection, tenant_id, label="atomic-public-series")
    instrument_id, denied_instrument_id = uuid4(), uuid4()
    symbol = f"PG16_ATOMIC_{instrument_id.hex[:10].upper()}"
    denied_symbol = f"PG16_DENIED_{denied_instrument_id.hex[:10].upper()}"
    for item_id, item_symbol in ((instrument_id, symbol), (denied_instrument_id, denied_symbol)):
        connection.execute(
            """INSERT INTO nexora.instruments
               (instrument_id,canonical_symbol,asset_class,quote_currency)
               VALUES (%s,%s,'fx','USD')""",
            (item_id, item_symbol),
        )
    connection.execute(
        """INSERT INTO nexora.data_entitlements
           (tenant_id,provider_id,instrument_scope,purpose_scope,allow_storage,
            territory_code,valid_from,valid_until,retention_until,agreement_hash)
           VALUES (%s,'synthetic-pg-atomic-provider',ARRAY[%s],ARRAY['research'],true,
                   'DE',to_timestamp(%s),to_timestamp(%s),to_timestamp(%s),%s)""",
        (tenant_id, symbol, now_ts - 3600, now_ts + 3600, now_ts + 1800, "d" * 64),
    )

    manifest = PublicSeriesRightsManifest(
        provider_id="synthetic-pg-atomic-provider",
        dataset_id="SYNTHETIC_PG_ATOMIC",
        series_key=f"DE.ATOMIC.{uuid4().hex}",
        source_owner="Synthetic integration fixture only",
        source_url="https://example.invalid/synthetic",
        terms_url="https://example.invalid/terms",
        licence_id="SYNTHETIC-ONLY",
        licence_version="pg16-test-v1",
        terms_sha256="a" * 64,
        metadata_sha256="b" * 64,
        attribution_text="Synthetic PostgreSQL integration fixture; not a real licence.",
        allowed_territories=frozenset({"DE"}),
        purpose_scope=frozenset({DataUsePurpose.RESEARCH}),
        valid_from_ts=now_ts - 3600,
        valid_until_ts=now_ts + 3600,
        revalidate_at_ts=now_ts + 3000,
        third_party_rights_verified=True,
        decision=RightsDecision.APPROVED,
        allow_storage=True,
        storage_retention_until_ts=now_ts + 1800,
    )
    attestation, _, private_key = signed_fixture(
        manifest,
        approval_id=f"pg16-atomic-approval-{uuid4().hex}",
        key_id=f"pg16-atomic-key-{uuid4().hex}",
        issued_at_ts=now_ts - 10,
        key_valid_from_ts=now_ts - 3600,
        key_valid_until_ts=now_ts + 3600,
    )
    public_key = private_key.public_key().public_bytes(
        encoding=Encoding.Raw, format=PublicFormat.Raw,
    )
    _tenant_transaction(connection, tenant_id)
    _register_synthetic_postgres_rights(
        connection, manifest, attestation, public_key,
        key_valid_from_ts=now_ts - 3600,
        key_valid_until_ts=now_ts + 3600,
    )
    connection.execute("COMMIT")

    class Provider:
        def fetch_candles(self, instrument, timeframe, start_ts, end_ts):
            return (
                Candle(now_ts - 120, 1.1000, 1.1010, 1.0990, 1.1005, 10),
                Candle(now_ts - 60, 1.1005, 1.1020, 1.1000, 1.1015, 12),
            )

        def fetch_temporal_candles(self, instrument, timeframe, start_ts, end_ts, *, series_id):
            candles = self.fetch_candles(instrument, timeframe, start_ts, end_ts)
            return tuple(
                TemporalCandleRecord(
                    candle,
                    TemporalObservation(
                        source_id=manifest.provider_id, series_id=series_id,
                        instrument_id=instrument, event_ts=candle.timestamp,
                        published_ts=candle.timestamp, revision_ts=candle.timestamp,
                        received_ts=now_ts - 2, ingested_ts=now_ts - 1,
                        valuation_ts=candle.timestamp,
                        revision_id=f"pg16-atomic-{candle.timestamp}",
                        payload_sha256=candle_payload_sha256(candle),
                    ),
                )
                for candle in candles
            )

    class Resolver:
        def resolve(self, *, bearer_token, tenant_id, provider_id, instrument, purpose, will_store, now_ts):
            if tenant_id != tenant_uuid_text or provider_id != manifest.provider_id or instrument != symbol:
                return None
            return DataEntitlement(
                tenant_id=tenant_uuid_text, provider_id=provider_id, territory_code="DE",
                instrument_scope=frozenset({instrument}),
                purpose_scope=frozenset({DataUsePurpose.RESEARCH}),
                valid_from_ts=now_ts - 3600, valid_until_ts=now_ts + 3600,
                retention_until_ts=now_ts + 1800, agreement_hash="d" * 64,
                status=EntitlementStatus.ACTIVE, allow_storage=True,
            )

    prefetch_registry = RightsTrustRegistry()
    prefetch_registry.add_key(RightsTrustKey(
        key_id=attestation.key_id, public_key=public_key,
        reviewer_id=attestation.reviewer_id,
        organization=attestation.reviewer_organization,
        authorized_roles=frozenset({"data_rights_reviewer", "data_rights:approve"}),
        valid_from_ts=now_ts - 3600, valid_until_ts=now_ts + 3600,
        independent_reviewer=True,
    ))
    prefetch_registry.activate_approval(
        manifest.provider_id, manifest.dataset_id, manifest.series_key,
        ActiveRightsApproval(
            attestation.approval_id, attestation.revision, rights_manifest_sha256(manifest),
        ),
    )
    raw_gateway = DataGateway(Provider(), source=manifest.provider_id, max_age_seconds=3600)
    entitled_gateway = EntitlementAwareDataGateway(raw_gateway, Resolver())
    gateway = PublicSeriesDataGateway(
        entitled_gateway, manifest, attestation=attestation,
        trust_registry=prefetch_registry,
    )

    class Verifier:
        def verify(self, token, *, issuer, audience, now_ts):
            if token != "pg16-atomic-token":
                raise ValueError("unexpected test token")
            return VerifiedTokenClaims(
                subject="pg16-atomic-user", issuer=issuer, audiences=(audience,),
                issued_at=now_ts - 10, not_before=now_ts - 10,
                expires_at=now_ts + 600, token_id="pg16-atomic-token-id",
            )

    class Memberships:
        def get_membership(self, *, subject, tenant_id):
            if subject != "pg16-atomic-user" or tenant_id != tenant_uuid_text:
                return None
            return TenantMembership(
                subject=subject, tenant_id=tenant_id, roles=frozenset({"analyst"}),
                scopes=frozenset({"market_data:write"}), active=True,
            )

    class NeverRevoked:
        def register_session_and_check(self, **_kwargs):
            return False

    class SingleConnectionPool:
        @contextmanager
        def connection(self):
            yield connection
        def close(self):
            return None

    authentication = AuthenticationBoundary(
        verifier=Verifier(), memberships=Memberships(),
        issuer="https://issuer.example", audience="nexora-api",
        revocations=NeverRevoked(),
    )
    database = PostgresTenantDatabase(
        pool=SingleConnectionPool(), authentication=authentication,
        tenant_context_signing_key=TEST_CONTEXT_KEY,
        tenant_context_key_id=TEST_CONTEXT_KEY_ID,
    )
    writer = PostgresMarketObservationWriter(database)
    pg_registry = PostgresRightsTrustRegistry()
    pg_store = PublicSeriesCandleStore(
        writer, instrument_ids={symbol: instrument_id}, rights_registry=pg_registry,
    )
    ingestion = PostgresPublicSeriesIngestion(
        gateway, pg_store, manifest=manifest, attestation=attestation, territory="DE",
    )

    connection.execute("SET ROLE nexora_market_data_runtime")
    try:
        inserted = ingestion.fetch_and_store(
            symbol, "1m", now_ts - 180, now_ts,
            dataset_id=manifest.dataset_id, series_key=manifest.series_key,
            bearer_token="pg16-atomic-token", tenant_id=tenant_uuid_text,
            purpose=DataUsePurpose.RESEARCH, will_store=True, now_ts=now_ts,
            expected_interval_seconds=60,
        )
        assert inserted == 2
        connection.execute("RESET ROLE")
        assert connection.execute(
            """SELECT count(*) FROM nexora.market_observations
               WHERE tenant_id=%s AND instrument_id=%s""",
            (tenant_id, instrument_id),
        ).fetchone()[0] == 2

        # Re-fetching the same event payloads yields the same observation IDs.
        connection.execute("SET ROLE nexora_market_data_runtime")
        replayed = ingestion.fetch_and_store(
            symbol, "1m", now_ts - 180, now_ts,
            dataset_id=manifest.dataset_id, series_key=manifest.series_key,
            bearer_token="pg16-atomic-token", tenant_id=tenant_uuid_text,
            purpose=DataUsePurpose.RESEARCH, will_store=True, now_ts=now_ts,
            expected_interval_seconds=60,
        )
        assert replayed == 0
        connection.execute("RESET ROLE")

        # The first insert of this batch is valid; the second lacks an entitlement.
        # A failure on row two must roll back row one in the same transaction.
        rollback_first_id = uuid4()
        observed_at = datetime.fromtimestamp(now_ts - 120, timezone.utc)
        fetched_at = datetime.fromtimestamp(now_ts - 1, timezone.utc)
        rollback_batch = (
            PostgresMarketObservation(
                observed_at=observed_at, observation_id=rollback_first_id,
                instrument_id=instrument_id, interval_code="1m",
                source_id=manifest.provider_id, fetched_at=fetched_at,
                open=Decimal("1.1000"), high=Decimal("1.1020"),
                low=Decimal("1.0990"), close=Decimal("1.1010"),
                volume=Decimal("10"), quality_status="accepted",
            ),
            PostgresMarketObservation(
                observed_at=observed_at, observation_id=uuid4(),
                instrument_id=denied_instrument_id, interval_code="1m",
                source_id=manifest.provider_id, fetched_at=fetched_at,
                open=Decimal("1.1000"), high=Decimal("1.1020"),
                low=Decimal("1.0990"), close=Decimal("1.1010"),
                volume=Decimal("10"), quality_status="accepted",
            ),
        )
        connection.execute("SET ROLE nexora_market_data_runtime")
        with pytest.raises(PermissionError, match="no active tenant storage entitlement"):
            writer.append_batch_with_rights(
                rollback_batch, bearer_token="pg16-atomic-token",
                tenant_id=tenant_uuid_text, now_ts=now_ts, manifest=manifest,
                attestation=attestation, territory="DE", rights_registry=pg_registry,
            )
        connection.execute("RESET ROLE")
        assert connection.execute(
            "SELECT count(*) FROM nexora.market_observations WHERE observation_id=%s",
            (rollback_first_id,),
        ).fetchone()[0] == 0

        # Revocation must block a subsequent provider-to-database write.
        _tenant_transaction(connection, tenant_id)
        connection.execute(
            "SELECT nexora_private.revoke_rights_approval(%s,%s)",
            (attestation.approval_id, "synthetic_pg16_test"),
        )
        connection.execute("COMMIT")
        connection.execute("SET ROLE nexora_market_data_runtime")
        with pytest.raises(Exception, match="rights_approval_not_active_or_revoked"):
            ingestion.fetch_and_store(
                symbol, "1m", now_ts - 180, now_ts,
                dataset_id=manifest.dataset_id, series_key=manifest.series_key,
                bearer_token="pg16-atomic-token", tenant_id=tenant_uuid_text,
                purpose=DataUsePurpose.RESEARCH, will_store=True, now_ts=now_ts,
                expected_interval_seconds=60,
            )
        connection.execute("RESET ROLE")
        assert connection.execute(
            """SELECT count(*) FROM nexora.market_observations
               WHERE tenant_id=%s AND instrument_id=%s""",
            (tenant_id, instrument_id),
        ).fetchone()[0] == 2
    finally:
        connection.execute("RESET ROLE")
        database.close()
