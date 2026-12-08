"""Phase 11 PostgreSQL runtime-role acceptance tests.

The role created here is a disposable test identity, never a production grant.
Tests deliberately verify effective privileges, inherited memberships and
negative SQL paths rather than only inspecting migration text.
"""
from __future__ import annotations

import os
from pathlib import Path
from uuid import uuid4

import pytest


RUNTIME_ROLE = "nexora_phase11_runtime_test"
APPEND_ONLY_TABLES = (
    "audit_events",
    "model_decisions",
    "paper_fills",
    "paper_accounting_fills",
    "paper_accounting_audit",
    "dataset_snapshots",
    "point_in_time_universe",
    "corporate_action_revisions",
    "research_experiment_registrations",
    "research_experiment_evaluations",
)


@pytest.fixture(scope="module")
def runtime_db():
    dsn = os.getenv("NEXORA_TEST_POSTGRES_DSN")
    if not dsn:
        pytest.skip("NEXORA_TEST_POSTGRES_DSN is not configured")
    psycopg = pytest.importorskip("psycopg")
    connection = psycopg.connect(dsn, autocommit=True)
    for migration in sorted(Path("db/postgresql").glob("*.sql")):
        connection.execute(migration.read_text(encoding="utf-8"))

    connection.execute(f"""
        DO $$
        BEGIN
          IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{RUNTIME_ROLE}') THEN
            CREATE ROLE {RUNTIME_ROLE}
              NOLOGIN NOSUPERUSER NOBYPASSRLS NOINHERIT;
          ELSE
            ALTER ROLE {RUNTIME_ROLE}
              NOLOGIN NOSUPERUSER NOBYPASSRLS NOINHERIT;
          END IF;
        END $$;
    """)
    connection.execute(
        f"REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA nexora FROM {RUNTIME_ROLE}"
    )
    connection.execute(
        f"REVOKE ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA nexora FROM {RUNTIME_ROLE}"
    )
    connection.execute(f"GRANT USAGE ON SCHEMA nexora TO {RUNTIME_ROLE}")
    # The only table grant needed by the RLS behavior test is SELECT on portfolios.
    connection.execute(
        f"GRANT SELECT ON TABLE nexora.portfolios TO {RUNTIME_ROLE}"
    )
    yield connection
    connection.close()


def test_runtime_role_is_non_login_non_privileged_non_owner_and_non_member(runtime_db):
    role = runtime_db.execute(
        """
        SELECT rolcanlogin, rolsuper, rolbypassrls, rolinherit
        FROM pg_roles WHERE rolname=%s
        """,
        (RUNTIME_ROLE,),
    ).fetchone()
    assert role == (False, False, False, False)

    owned = runtime_db.execute(
        """
        SELECT count(*)
        FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='nexora'
          AND pg_get_userbyid(c.relowner)=%s
        """,
        (RUNTIME_ROLE,),
    ).fetchone()[0]
    assert owned == 0

    memberships = runtime_db.execute(
        """
        SELECT count(*)
        FROM pg_auth_members m
        JOIN pg_roles r ON r.oid=m.member
        WHERE r.rolname=%s
        """,
        (RUNTIME_ROLE,),
    ).fetchone()[0]
    assert memberships == 0, "runtime role must not inherit privileges through role membership"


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


@pytest.mark.parametrize("table", APPEND_ONLY_TABLES)
def test_runtime_role_cannot_delete_append_only_evidence(runtime_db, table):
    exists = runtime_db.execute(
        "SELECT to_regclass(%s)", (f"nexora.{table}",)
    ).fetchone()[0]
    assert exists is not None, f"append-only evidence table missing: {table}"

    allowed = runtime_db.execute(
        "SELECT has_table_privilege(%s, %s, 'DELETE')",
        (RUNTIME_ROLE, f"nexora.{table}"),
    ).fetchone()[0]
    assert allowed is False, f"DELETE must not be granted on {table}"

    # Exercise PostgreSQL's actual privilege enforcement, not only ACL metadata.
    runtime_db.execute("BEGIN")
    try:
        runtime_db.execute(f"SET LOCAL ROLE {RUNTIME_ROLE}")
        with pytest.raises(Exception) as exc:
            runtime_db.execute(f"DELETE FROM nexora.{table} WHERE false")
        assert exc.type.__name__ == "InsufficientPrivilege"
    finally:
        runtime_db.execute("ROLLBACK")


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
    try:
        runtime_db.execute(f"SET LOCAL ROLE {RUNTIME_ROLE}")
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
    finally:
        runtime_db.execute("ROLLBACK")


def test_paper_execution_function_owner_is_non_login_non_inheriting_and_not_table_owner(runtime_db):
    role = runtime_db.execute(
        """SELECT rolcanlogin, rolsuper, rolbypassrls, rolinherit
           FROM pg_roles WHERE rolname='nexora_paper_execution_owner'"""
    ).fetchone()
    assert role == (False, False, False, False)
    owned_tables = runtime_db.execute(
        """SELECT count(*) FROM pg_class c
           JOIN pg_namespace n ON n.oid=c.relnamespace
           WHERE n.nspname='nexora'
             AND pg_get_userbyid(c.relowner)='nexora_paper_execution_owner'"""
    ).fetchone()[0]
    assert owned_tables == 0
    memberships = runtime_db.execute(
        """SELECT count(*) FROM pg_auth_members m
           JOIN pg_roles r ON r.oid=m.member
           WHERE r.rolname='nexora_paper_execution_owner'"""
    ).fetchone()[0]
    assert memberships == 0
    assert runtime_db.execute(
        "SELECT has_schema_privilege('nexora_paper_execution_owner','nexora','CREATE')"
    ).fetchone()[0] is False


def test_paper_accounting_functions_are_definer_owned_and_not_publicly_executable(runtime_db):
    rows = runtime_db.execute(
        """SELECT p.proname, r.rolname, p.prosecdef, p.proconfig,
                  EXISTS (
                    SELECT 1 FROM aclexplode(COALESCE(p.proacl, acldefault('f', p.proowner))) a
                    WHERE a.grantee=0 AND a.privilege_type='EXECUTE'
                  ) AS public_execute
           FROM pg_proc p
           JOIN pg_namespace n ON n.oid=p.pronamespace
           JOIN pg_roles r ON r.oid=p.proowner
           WHERE n.nspname='nexora'
             AND p.proname IN (
               'initialize_paper_account',
               'verify_paper_accounting_audit',
               'record_paper_fill_and_accounting'
             )
           ORDER BY p.proname"""
    ).fetchall()
    assert len(rows) == 3
    for _name, owner, security_definer, config, public_execute in rows:
        assert owner == "nexora_paper_execution_owner"
        assert security_definer is True
        assert any("search_path=pg_catalog, nexora" in item for item in config)
        assert public_execute is False
