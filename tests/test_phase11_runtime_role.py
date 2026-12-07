"""Phase 11 PostgreSQL runtime-role acceptance tests.

These tests use an isolated non-login role. They do not provision production
credentials or claim that a deployed runtime role has been reviewed.
"""
from __future__ import annotations

import os
from pathlib import Path
from uuid import uuid4

import pytest


@pytest.fixture(scope="module")
def runtime_db():
    dsn = os.getenv("NEXORA_TEST_POSTGRES_DSN")
    if not dsn:
        pytest.skip("NEXORA_TEST_POSTGRES_DSN is not configured")
    psycopg = pytest.importorskip("psycopg")
    connection = psycopg.connect(dsn, autocommit=True)
    for migration in sorted(Path("db/postgresql").glob("*.sql")):
        connection.execute(migration.read_text(encoding="utf-8"))

    connection.execute("""
        DO $$
        BEGIN
          IF NOT EXISTS (
            SELECT 1 FROM pg_roles WHERE rolname = 'nexora_phase11_runtime_test'
          ) THEN
            CREATE ROLE nexora_phase11_runtime_test
              NOLOGIN NOSUPERUSER NOBYPASSRLS;
          END IF;
        END $$;
    """)
    connection.execute(
        "REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA nexora "
        "FROM nexora_phase11_runtime_test"
    )
    connection.execute(
        "GRANT USAGE ON SCHEMA nexora TO nexora_phase11_runtime_test"
    )
    # Deliberately omit DELETE, TRUNCATE, REFERENCES and TRIGGER privileges.
    connection.execute(
        "GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA nexora "
        "TO nexora_phase11_runtime_test"
    )
    # Position rows are mutable state and may be deleted only when a position is flattened.
    connection.execute(
        "GRANT DELETE ON TABLE nexora.paper_accounting_positions "
        "TO nexora_phase11_runtime_test"
    )
    yield connection
    connection.close()


def test_runtime_role_is_not_privileged_or_table_owner(runtime_db):
    role = runtime_db.execute(
        "SELECT rolsuper, rolbypassrls FROM pg_roles "
        "WHERE rolname='nexora_phase11_runtime_test'"
    ).fetchone()
    assert role == (False, False)

    owned = runtime_db.execute(
        """
        SELECT count(*)
        FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='nexora'
          AND pg_get_userbyid(c.relowner)='nexora_phase11_runtime_test'
        """
    ).fetchone()[0]
    assert owned == 0


def test_all_tenant_owned_tables_force_row_level_security(runtime_db):
    rows = runtime_db.execute(
        """
        SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity
        FROM pg_class c
        JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='nexora' AND c.relkind IN ('r','p')
          AND c.relname <> 'tenants'
          AND EXISTS (
              SELECT 1 FROM pg_attribute a
              WHERE a.attrelid=c.oid AND a.attname='tenant_id'
                AND a.attnum > 0 AND NOT a.attisdropped
          )
        ORDER BY c.relname
        """
    ).fetchall()
    assert rows, "expected tenant-owned relations"
    missing = [name for name, enabled, forced in rows if not enabled or not forced]
    assert not missing, f"tenant-owned tables without forced RLS: {missing}"


@pytest.mark.parametrize("table", [
    "audit_events", "model_decisions", "paper_fills",
    "paper_accounting_fills", "paper_accounting_audit",
    "dataset_snapshots", "research_experiment_registrations",
    "research_experiment_evaluations",
])
def test_runtime_role_cannot_delete_append_only_evidence(runtime_db, table):
    allowed = runtime_db.execute(
        "SELECT has_table_privilege(%s, %s, 'DELETE')",
        ("nexora_phase11_runtime_test", f"nexora.{table}"),
    ).fetchone()[0]
    assert allowed is False, f"DELETE must not be granted on {table}"


def test_runtime_role_cannot_read_other_tenants_without_context(runtime_db):
    tenant_a, tenant_b = uuid4(), uuid4()
    runtime_db.execute(
        """
        INSERT INTO nexora.tenants(tenant_id, tenant_key, display_name)
        VALUES (%s,%s,'Phase11 A'),(%s,%s,'Phase11 B')
        """,
        (tenant_a, f"phase11-{tenant_a}", tenant_b, f"phase11-{tenant_b}"),
    )
    runtime_db.execute(
        """
        INSERT INTO nexora.portfolios(tenant_id, portfolio_id, name, base_currency)
        VALUES (%s,%s,'A portfolio','EUR'),(%s,%s,'B portfolio','EUR')
        """,
        (tenant_a, uuid4(), tenant_b, uuid4()),
    )
    runtime_db.execute("BEGIN")
    runtime_db.execute("SET LOCAL ROLE nexora_phase11_runtime_test")
    assert runtime_db.execute(
        "SELECT tenant_id FROM nexora.portfolios"
    ).fetchall() == []
    runtime_db.execute(
        "SELECT set_config('nexora.tenant_id', %s, true)", (str(tenant_a),)
    )
    visible = runtime_db.execute(
        "SELECT tenant_id FROM nexora.portfolios"
    ).fetchall()
    assert visible == [(tenant_a,)]
    runtime_db.execute("ROLLBACK")
