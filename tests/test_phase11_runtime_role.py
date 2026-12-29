"""Phase 11 PostgreSQL runtime-role acceptance tests.

The role created here is a disposable test identity, never a production grant.
Tests deliberately verify effective privileges, inherited memberships and
negative SQL paths rather than only inspecting migration text.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
from uuid import UUID, uuid4

import pytest


RUNTIME_ROLE = "nexora_phase11_runtime_test"
TEST_CONTEXT_KEY = bytes.fromhex("44" * 32)
TEST_CONTEXT_KEY_ID = "phase11-test-v1"


def _tenant_test_key(tenant_id):
    """Match the database fixture deterministic tenant-scoped test key."""
    canonical_tenant = str(UUID(str(tenant_id)))
    return hashlib.sha256(TEST_CONTEXT_KEY + canonical_tenant.encode("utf-8")).digest()
APPEND_ONLY_TABLES = (
    "audit_events",
    "model_decisions",
    "paper_fills",
    "paper_accounting_fills",
    "paper_accounting_audit",
    "outbox_audit",
    "backup_restore_evidence",
    "dataset_snapshots",
    "point_in_time_universe",
    "corporate_action_revisions",
    "research_experiment_registrations",
    "research_experiment_evaluations",
)


@pytest.fixture(scope="module")
def runtime_db():
    """Run role-hardening acceptance in a private disposable database.

    The PostgreSQL integration workflow also applies migrations to its shared
    service database. Reapplying non-idempotent migrations there makes this
    fixture order-dependent, so every test module gets an isolated database.
    """
    dsn = os.getenv("NEXORA_TEST_POSTGRES_DSN")
    if not dsn:
        pytest.skip("NEXORA_TEST_POSTGRES_DSN is not configured")
    psycopg = pytest.importorskip("psycopg")
    from psycopg import sql
    from psycopg.conninfo import make_conninfo

    database_name = f"nexora_phase11_{uuid4().hex[:16]}"
    admin = psycopg.connect(dsn, autocommit=True)
    connection = None
    try:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database_name)))
        isolated_dsn = make_conninfo(dsn, dbname=database_name)
        connection = psycopg.connect(isolated_dsn, autocommit=True)
        for migration in sorted(Path("db/postgresql").glob("*.sql")):
            connection.execute(migration.read_text(encoding="utf-8"))
        connection.execute(Path("ops/staging/free/worker-roles.sql").read_text(encoding="utf-8"))
        connection.execute("""
            CREATE OR REPLACE FUNCTION public.nexora_phase11_test_provision_key()
            RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
            SET search_path=pg_catalog,nexora_private
            AS $test$
            BEGIN
              INSERT INTO nexora_private.tenant_context_keys
                  (key_id,tenant_id,secret,active,revoked_at)
              VALUES ('phase11-test-v1',NEW.tenant_id,public.digest(decode(repeat('44',32),'hex') || convert_to(NEW.tenant_id::text,'UTF8'),'sha256'),true,NULL)
              ON CONFLICT (key_id,tenant_id) DO UPDATE
                 SET secret=EXCLUDED.secret,active=true,revoked_at=NULL;
              RETURN NEW;
            END
            $test$;
            DROP TRIGGER IF EXISTS nexora_phase11_test_key ON nexora.tenants;
            CREATE TRIGGER nexora_phase11_test_key AFTER INSERT ON nexora.tenants
            FOR EACH ROW EXECUTE FUNCTION public.nexora_phase11_test_provision_key();
        """)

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
        connection.execute(
            f"GRANT SELECT ON TABLE nexora.portfolios,nexora.tenants TO {RUNTIME_ROLE}"
        )
        connection.execute(f"GRANT USAGE ON SCHEMA nexora_private TO {RUNTIME_ROLE}")
        connection.execute(
            f"GRANT EXECUTE ON FUNCTION nexora_private.current_tenant_id() TO {RUNTIME_ROLE}"
        )
        connection.execute(
            f"""GRANT EXECUTE ON FUNCTION nexora_private.establish_tenant_context(
                text,text,text[],integer,xid8,bigint,uuid,text,text
            ) TO {RUNTIME_ROLE}"""
        )
        yield connection
    finally:
        if connection is not None:
            connection.close()
        admin.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname=%s",
            (database_name,),
        )
        admin.execute(sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(database_name)))
        admin.close()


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
        INSERT INTO nexora.tenants(tenant_id, tenant_key, display_name,territory_code)
        VALUES (%s,%s,'Phase11 A','DE'),(%s,%s,'Phase11 B','DE')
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
        assert runtime_db.execute(
            "SELECT tenant_id FROM nexora.tenants"
        ).fetchall() == []
        from nexora.security.tenant_context import establish_tenant_context
        establish_tenant_context(
            runtime_db,
            tenant_id=str(tenant_a),
            subject_id="phase11-isolation-subject",
            signing_key=_tenant_test_key(tenant_a),
            key_id=TEST_CONTEXT_KEY_ID,
        )
        visible = runtime_db.execute(
            "SELECT tenant_id FROM nexora.portfolios"
        ).fetchall()
        assert visible == [(tenant_a,)]
    finally:
        runtime_db.execute("ROLLBACK")


@pytest.mark.parametrize("role", ["nexora_runtime", "nexora_operations_runtime", "nexora_api_runtime"])
def test_deployed_worker_roles_are_non_login_non_privileged_and_have_no_memberships(runtime_db, role):
    flags = runtime_db.execute(
        "SELECT rolcanlogin,rolsuper,rolbypassrls,rolinherit,rolcreaterole,rolcreatedb,rolreplication "
        "FROM pg_roles WHERE rolname=%s", (role,)
    ).fetchone()
    assert flags == (False, False, False, False, False, False, False)
    assert runtime_db.execute(
        "SELECT count(*) FROM pg_auth_members m JOIN pg_roles r ON r.oid=m.member WHERE r.rolname=%s",
        (role,),
    ).fetchone()[0] == 0
    assert runtime_db.execute(
        "SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace "
        "WHERE n.nspname='nexora' AND c.relowner=(SELECT oid FROM pg_roles WHERE rolname=%s)",
        (role,),
    ).fetchone()[0] == 0


def test_worker_and_operations_roles_have_column_scoped_outbox_updates(runtime_db):
    checks = (
        ("nexora_runtime", "transactional_outbox", "state", True),
        ("nexora_runtime", "transactional_outbox", "payload", False),
        ("nexora_runtime", "transactional_outbox", "payload_sha256", False),
        ("nexora_runtime", "transactional_outbox", "tenant_id", False),
        ("nexora_operations_runtime", "transactional_outbox", "state", False),
        ("nexora_operations_runtime", "transactional_outbox", "payload", False),
        ("nexora_operations_runtime", "transactional_outbox", "event_id", False),
        ("nexora_operations_runtime", "outbox_quarantine", "released_at", True),
        ("nexora_operations_runtime", "outbox_quarantine", "attempts", False),
        ("nexora_operations_runtime", "outbox_quarantine", "payload_sha256", False),
    )
    for role, table, column, expected in checks:
        actual = runtime_db.execute(
            "SELECT has_column_privilege(%s,%s,%s,'UPDATE')",
            (role, f"nexora.{table}", column),
        ).fetchone()[0]
        assert actual is expected, f"{role} UPDATE {table}.{column}: expected {expected}, got {actual}"


def test_worker_cannot_change_outbox_payload_even_for_an_empty_result_set(runtime_db):
    import psycopg

    runtime_db.execute("BEGIN")
    try:
        runtime_db.execute("SET LOCAL ROLE nexora_runtime")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            runtime_db.execute(
                "UPDATE nexora.transactional_outbox SET payload='{}'::jsonb WHERE false"
            )
    finally:
        runtime_db.execute("ROLLBACK")


def test_security_definer_routines_are_not_executable_by_public(runtime_db):
    exposed = runtime_db.execute(
        """
        SELECT p.oid::regprocedure::text
          FROM pg_proc p
          JOIN pg_namespace n ON n.oid=p.pronamespace
          CROSS JOIN LATERAL aclexplode(
              COALESCE(p.proacl,acldefault('f',p.proowner))
          ) acl
         WHERE n.nspname='nexora'
           AND p.prosecdef
           AND acl.grantee=0
           AND acl.privilege_type='EXECUTE'
         ORDER BY 1
        """
    ).fetchall()
    assert exposed == [], f"SECURITY DEFINER routines executable by PUBLIC: {exposed}"


def test_every_tenant_owned_table_has_forced_rls_and_all_permissive_policies_are_tenant_scoped(runtime_db):
    unsafe = runtime_db.execute(
        """
        SELECT c.relname
          FROM pg_class c
          JOIN pg_namespace n ON n.oid=c.relnamespace
         WHERE n.nspname='nexora' AND c.relkind IN ('r','p')
           AND EXISTS (
               SELECT 1 FROM pg_attribute a
                WHERE a.attrelid=c.oid AND a.attname='tenant_id'
                  AND a.attnum>0 AND NOT a.attisdropped
           )
           AND (
               NOT c.relrowsecurity OR NOT c.relforcerowsecurity
               OR NOT EXISTS (
                   SELECT 1 FROM pg_policy pol
                    WHERE pol.polrelid=c.oid AND pol.polpermissive
               )
               OR EXISTS (
                   SELECT 1 FROM pg_policy pol
                    WHERE pol.polrelid=c.oid AND pol.polpermissive
                      AND (
                        (pol.polcmd IN ('*','r','w','d') AND (
                            pol.polqual IS NULL
                            OR pg_get_expr(pol.polqual,pol.polrelid)
                               NOT ILIKE '%nexora_private.current_tenant_id()%'
                        ))
                        OR
                        (pol.polcmd IN ('*','a','w') AND (
                            pol.polwithcheck IS NULL
                            OR pg_get_expr(pol.polwithcheck,pol.polrelid)
                               NOT ILIKE '%nexora_private.current_tenant_id()%'
                        ))
                      )
               )
           )
         ORDER BY c.relname
        """
    ).fetchall()
    assert unsafe == [], f"tenant-owned tables without forced, complete tenant RLS: {unsafe}"


def test_runtime_rls_guc_spoof_does_not_change_authenticated_tenant(runtime_db):
    """The protected transaction context, not a caller GUC, determines RLS scope."""
    tenant_a, tenant_b = uuid4(), uuid4()
    portfolio_a, portfolio_b = uuid4(), uuid4()
    runtime_db.execute(
        "INSERT INTO nexora.tenants(tenant_id,tenant_key,display_name,territory_code) "
        "VALUES (%s,%s,'Context A','DE'),(%s,%s,'Context B','DE')",
        (tenant_a, f"context-{tenant_a}", tenant_b, f"context-{tenant_b}"),
    )
    runtime_db.execute(
        "INSERT INTO nexora.portfolios(tenant_id,portfolio_id,name,base_currency) "
        "VALUES (%s,%s,'Context A portfolio','EUR'),(%s,%s,'Context B portfolio','EUR')",
        (tenant_a, portfolio_a, tenant_b, portfolio_b),
    )
    runtime_db.execute("BEGIN")
    try:
        runtime_db.execute("SET LOCAL ROLE nexora_phase11_runtime_test")
        from nexora.security.tenant_context import establish_tenant_context
        establish_tenant_context(
            runtime_db,
            tenant_id=str(tenant_a),
            subject_id="phase11-test-subject",
            signing_key=_tenant_test_key(tenant_a),
            key_id=TEST_CONTEXT_KEY_ID,
        )
        assert runtime_db.execute(
            "SELECT portfolio_id FROM nexora.portfolios"
        ).fetchall() == [(portfolio_a,)]
        assert runtime_db.execute(
            "SELECT tenant_id FROM nexora.tenants"
        ).fetchall() == [(tenant_a,)]
        runtime_db.execute(
            "SELECT set_config('nexora.tenant_id',%s,true)", (str(tenant_b),)
        )
        assert runtime_db.execute(
            "SELECT portfolio_id FROM nexora.portfolios"
        ).fetchall() == [(portfolio_a,)]
        assert runtime_db.execute(
            "SELECT tenant_id FROM nexora.tenants"
        ).fetchall() == [(tenant_a,)]
        assert runtime_db.execute(
            "SELECT nexora_private.current_tenant_id()"
        ).fetchone() == (str(tenant_a),)
    finally:
        runtime_db.execute("ROLLBACK")


def test_runtime_role_cannot_forge_outbox_audit_insert(runtime_db):
    """Runtime roles must use database-enforced transitions, never direct audit INSERT."""
    import hashlib
    from datetime import datetime, timezone
    from nexora.security.tenant_context import establish_tenant_context

    tenant_id, event_id = uuid4(), "redteam-" + uuid4().hex
    payload_hash = hashlib.sha256(b"legitimate-payload").hexdigest()
    token = uuid4()
    recorded_at = datetime.now(timezone.utc)
    runtime_db.execute(
        "INSERT INTO nexora.tenants(tenant_id,tenant_key,display_name,territory_code) "
        "VALUES (%s,%s,'Audit red-team','DE')",
        (tenant_id, f"audit-redteam-{tenant_id}"),
    )
    runtime_db.execute("BEGIN")
    try:
        runtime_db.execute("SET LOCAL ROLE nexora_runtime")
        establish_tenant_context(
            runtime_db,
            tenant_id=str(tenant_id),
            subject_id="phase11-audit-worker",
            signing_key=_tenant_test_key(tenant_id),
            key_id=TEST_CONTEXT_KEY_ID,
        )
        runtime_db.execute(
            """
            INSERT INTO nexora.transactional_outbox
            (tenant_id,event_id,topic,payload,payload_sha256,occurred_at,state)
            VALUES (%s,%s,'audit.redteam','{}'::jsonb,%s,%s,'pending')
            """,
            (tenant_id, event_id, payload_hash, recorded_at),
        )
        runtime_db.execute("SAVEPOINT forged_audit_append")
        with pytest.raises(Exception) as exc:
            runtime_db.execute(
                """
                INSERT INTO nexora.outbox_audit
                (tenant_id,event_id,action,worker_id,lease_token,payload_sha256,
                 previous_hash,entry_hash,recorded_at)
                VALUES (%s,%s,'delivered','forged-worker',%s,%s,%s,%s,%s)
                """,
                (tenant_id, event_id, token, payload_hash, "0" * 64, "0" * 64, recorded_at),
            )
        assert exc.type.__name__ == "InsufficientPrivilege"
        runtime_db.execute("ROLLBACK TO SAVEPOINT forged_audit_append")
        assert runtime_db.execute(
            "SELECT count(*) FROM nexora.outbox_audit WHERE tenant_id=%s AND event_id=%s",
            (tenant_id, event_id),
        ).fetchone() == (0,)
    finally:
        runtime_db.execute("ROLLBACK")

def test_all_nexora_rls_policies_use_protected_context_not_custom_guc(runtime_db):
    remaining = runtime_db.execute(
        """
        SELECT relation.relname, policy.polname
          FROM pg_policy AS policy
          JOIN pg_class AS relation ON relation.oid=policy.polrelid
          JOIN pg_namespace AS namespace ON namespace.oid=relation.relnamespace
         WHERE namespace.nspname='nexora'
           AND (
             COALESCE(pg_get_expr(policy.polqual,policy.polrelid),'') LIKE '%current_setting%'
             OR COALESCE(pg_get_expr(policy.polwithcheck,policy.polrelid),'') LIKE '%current_setting%'
           )
         ORDER BY relation.relname,policy.polname
        """
    ).fetchall()
    assert remaining == []


@pytest.mark.parametrize(
    "role",
    ["nexora_runtime", "nexora_operations_runtime", "nexora_api_runtime"],
)
def test_all_runtime_roles_cannot_read_or_mutate_private_tenant_context_storage(runtime_db, role):
    runtime_db.execute("BEGIN")
    try:
        runtime_db.execute(f"SET LOCAL ROLE {role}")
        assert runtime_db.execute(
            "SELECT has_table_privilege(current_user,'nexora_private.tenant_context_keys','SELECT'), "
            "has_table_privilege(current_user,'nexora_private.tenant_context_keys','UPDATE'), "
            "has_table_privilege(current_user,'nexora_private.tenant_contexts','SELECT'), "
            "has_table_privilege(current_user,'nexora_private.tenant_contexts','INSERT'), "
            "has_table_privilege(current_user,'nexora_private.tenant_contexts','UPDATE')"
        ).fetchone() == (False, False, False, False, False)
        for index, statement in enumerate((
            "SELECT secret FROM nexora_private.tenant_context_keys",
            "SELECT tenant_id FROM nexora_private.tenant_contexts",
        )):
            savepoint = f"private_context_denial_{index}"
            runtime_db.execute(f"SAVEPOINT {savepoint}")
            with pytest.raises(Exception) as exc:
                runtime_db.execute(statement)
            assert exc.type.__name__ == "InsufficientPrivilege"
            runtime_db.execute(f"ROLLBACK TO SAVEPOINT {savepoint}")
            runtime_db.execute(f"RELEASE SAVEPOINT {savepoint}")
    finally:
        runtime_db.execute("ROLLBACK")


def test_runtime_roles_cannot_mutate_audit_or_advance_audit_sequence(runtime_db):
    import psycopg

    statements = (
        """INSERT INTO nexora.outbox_audit
           (tenant_id,event_id,action,worker_id,lease_token,payload_sha256,
            previous_hash,entry_hash,recorded_at)
           VALUES ('aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa','forged','delivered',
                   'forged-worker','bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb',
                   repeat('0',64),repeat('0',64),repeat('0',64),clock_timestamp())""",
        "UPDATE nexora.outbox_audit SET action='dead' WHERE false",
        "DELETE FROM nexora.outbox_audit WHERE false",
        "TRUNCATE nexora.outbox_audit",
        "SELECT nextval('nexora.outbox_audit_audit_id_seq')",
        "SELECT setval('nexora.outbox_audit_audit_id_seq',1,true)",
    )
    for role in ("nexora_runtime", "nexora_operations_runtime", "nexora_api_runtime"):
        assert runtime_db.execute(
            """SELECT has_table_privilege(%s,'nexora.outbox_audit','INSERT'),
                      has_table_privilege(%s,'nexora.outbox_audit','UPDATE'),
                      has_table_privilege(%s,'nexora.outbox_audit','DELETE'),
                      has_table_privilege(%s,'nexora.outbox_audit','TRUNCATE'),
                      has_sequence_privilege(%s,'nexora.outbox_audit_audit_id_seq','USAGE'),
                      has_sequence_privilege(%s,'nexora.outbox_audit_audit_id_seq','UPDATE')""",
            (role,role,role,role,role,role),
        ).fetchone() == (False,False,False,False,False,False)

        runtime_db.execute("BEGIN")
        try:
            runtime_db.execute(f"SET LOCAL ROLE {role}")
            for index, statement in enumerate(statements):
                savepoint = f"audit_denial_{index}"
                runtime_db.execute(f"SAVEPOINT {savepoint}")
                with pytest.raises(psycopg.errors.InsufficientPrivilege):
                    runtime_db.execute(statement)
                runtime_db.execute(f"ROLLBACK TO SAVEPOINT {savepoint}")
                runtime_db.execute(f"RELEASE SAVEPOINT {savepoint}")
        finally:
            runtime_db.execute("ROLLBACK")


def test_all_runtime_roles_are_denied_mutation_of_every_append_only_evidence_table(runtime_db):
    import psycopg

    roles = ("nexora_runtime", "nexora_operations_runtime", "nexora_api_runtime")
    for role in roles:
        for table in APPEND_ONLY_TABLES:
            assert runtime_db.execute(
                """SELECT has_table_privilege(%s,%s,'INSERT'),
                          has_table_privilege(%s,%s,'UPDATE'),
                          has_table_privilege(%s,%s,'DELETE'),
                          has_table_privilege(%s,%s,'TRUNCATE')""",
                (role, f"nexora.{table}", role, f"nexora.{table}",
                 role, f"nexora.{table}", role, f"nexora.{table}"),
            ).fetchone() == (False, False, False, False), f"{role} has direct write rights on {table}"

            runtime_db.execute("BEGIN")
            try:
                runtime_db.execute(f"SET LOCAL ROLE {role}")
                for index, statement in enumerate((
                    f"INSERT INTO nexora.{table} DEFAULT VALUES",
                    f"UPDATE nexora.{table} SET tenant_id=tenant_id WHERE false",
                    f"DELETE FROM nexora.{table} WHERE false",
                    f"TRUNCATE nexora.{table}",
                )):
                    savepoint = f"append_only_{index}"
                    runtime_db.execute(f"SAVEPOINT {savepoint}")
                    with pytest.raises(psycopg.errors.InsufficientPrivilege):
                        runtime_db.execute(statement)
                    runtime_db.execute(f"ROLLBACK TO SAVEPOINT {savepoint}")
                    runtime_db.execute(f"RELEASE SAVEPOINT {savepoint}")
            finally:
                runtime_db.execute("ROLLBACK")

    sequences = runtime_db.execute(
        """SELECT seq.oid::regclass::text
             FROM pg_class AS seq
             JOIN pg_namespace AS sequence_ns ON sequence_ns.oid=seq.relnamespace
             JOIN pg_depend AS dependency
               ON dependency.classid='pg_class'::regclass
              AND dependency.objid=seq.oid
              AND dependency.refclassid='pg_class'::regclass
              AND dependency.deptype IN ('a','i')
             JOIN pg_class AS table_class ON table_class.oid=dependency.refobjid
             JOIN pg_namespace AS table_ns ON table_ns.oid=table_class.relnamespace
            WHERE sequence_ns.nspname='nexora'
              AND table_ns.nspname='nexora'
              AND seq.relkind='S'
              AND table_class.relname = ANY(%s)
            ORDER BY seq.oid::regclass::text""",
        (list(APPEND_ONLY_TABLES),),
    ).fetchall()
    for (sequence_name,) in sequences:
        for role in roles:
            assert runtime_db.execute(
                "SELECT has_sequence_privilege(%s,%s,'USAGE'),"
                "has_sequence_privilege(%s,%s,'UPDATE')",
                (role, sequence_name, role, sequence_name),
            ).fetchone() == (False, False), f"{role} can advance {sequence_name}"
            runtime_db.execute("BEGIN")
            try:
                runtime_db.execute(f"SET LOCAL ROLE {role}")
                for index, statement in enumerate((
                    f"SELECT nextval('{sequence_name}')",
                    f"SELECT setval('{sequence_name}',1,true)",
                )):
                    savepoint = f"append_only_sequence_{index}"
                    runtime_db.execute(f"SAVEPOINT {savepoint}")
                    with pytest.raises(psycopg.errors.InsufficientPrivilege):
                        runtime_db.execute(statement)
                    runtime_db.execute(f"ROLLBACK TO SAVEPOINT {savepoint}")
                    runtime_db.execute(f"RELEASE SAVEPOINT {savepoint}")
            finally:
                runtime_db.execute("ROLLBACK")


def test_read_only_runtime_security_audit_script_passes_and_detects_acl_drift(runtime_db):
    import os
    import psycopg
    from psycopg.conninfo import make_conninfo

    audit_sql = Path("ops/staging/free/audit-runtime-security.sql").read_text(
        encoding="utf-8"
    )
    audit_login = "nexora_security_audit_ci"
    audit_password = "nexora-security-audit-ci-only"
    dsn = os.environ["NEXORA_TEST_POSTGRES_DSN"]
    runtime_db.execute(
        """DO $audit_login$
        BEGIN
            IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='nexora_security_audit_ci') THEN
                CREATE ROLE nexora_security_audit_ci LOGIN PASSWORD 'nexora-security-audit-ci-only'
                    NOSUPERUSER NOBYPASSRLS NOINHERIT NOCREATEROLE NOCREATEDB NOREPLICATION;
            ELSE
                ALTER ROLE nexora_security_audit_ci LOGIN PASSWORD 'nexora-security-audit-ci-only'
                    NOSUPERUSER NOBYPASSRLS NOINHERIT NOCREATEROLE NOCREATEDB NOREPLICATION;
            END IF;
        END
        $audit_login$"""
    )
    audit_dsn = make_conninfo(dsn, user=audit_login, password=audit_password)

    # Assert the effective ACL and owner before the independent audit executes;
    # this gives a precise regression location if a stale table/column grant remains.
    ledger_acl = runtime_db.execute(
        """SELECT pg_get_userbyid(relation.relowner),relation.relacl::text,
                  has_table_privilege('nexora_api_runtime',relation.oid,'INSERT'),
                  has_table_privilege('nexora_api_runtime',relation.oid,'UPDATE'),
                  has_table_privilege('nexora_api_runtime',relation.oid,'DELETE'),
                  has_sequence_privilege('nexora_api_runtime',
                      'nexora.outbox_audit_audit_id_seq','USAGE'),
                  has_sequence_privilege('nexora_api_runtime',
                      'nexora.outbox_audit_audit_id_seq','UPDATE')
             FROM pg_class relation
             JOIN pg_namespace namespace ON namespace.oid=relation.relnamespace
            WHERE namespace.nspname='nexora' AND relation.relname='outbox_audit'"""
    ).fetchone()
    assert ledger_acl is not None and ledger_acl[2:] == (False,False,False,False,False), (
        f"outbox audit effective ownership/ACL is unsafe: {ledger_acl}"
    )

    try:
        # Run the audit using a real non-superuser LOGIN with no application
        # memberships or table grants.
        with psycopg.connect(audit_dsn, autocommit=True) as audit_connection:
            audit_connection.execute("BEGIN")
            audit_connection.execute("SET TRANSACTION READ ONLY")
            audit_connection.execute(audit_sql)
            audit_connection.execute("ROLLBACK")

        # Prove the same low-privilege auditor detects ACL drift.
        runtime_db.execute(
            "GRANT UPDATE ON nexora.outbox_audit TO nexora_api_runtime"
        )
        try:
            with psycopg.connect(audit_dsn, autocommit=True) as audit_connection:
                audit_connection.execute("BEGIN")
                audit_connection.execute("SET TRANSACTION READ ONLY")
                with pytest.raises(psycopg.Error, match="can mutate or advance the outbox audit ledger"):
                    audit_connection.execute(audit_sql)
                audit_connection.execute("ROLLBACK")
        finally:
            runtime_db.execute(
                "REVOKE UPDATE ON nexora.outbox_audit FROM nexora_api_runtime"
            )
    finally:
        runtime_db.execute("DROP ROLE IF EXISTS nexora_security_audit_ci")


def test_worker_cannot_attest_quarantine_release(runtime_db):
    assert runtime_db.execute(
        "SELECT has_column_privilege('nexora_runtime',"
        "'nexora.outbox_quarantine','released_at','UPDATE'), "
        "has_column_privilege('nexora_runtime',"
        "'nexora.outbox_quarantine','release_evidence_sha256','UPDATE')"
    ).fetchone() == (False, False)


@pytest.mark.parametrize("role", ["nexora_security_owner", "nexora_market_data_owner"])
def test_security_function_owner_is_non_login_non_superuser_and_does_not_bypass_rls(runtime_db, role):
    flags = runtime_db.execute(
        "SELECT rolcanlogin,rolsuper,rolbypassrls,rolinherit,rolcreaterole,rolcreatedb,rolreplication "
        "FROM pg_roles WHERE rolname=%s",
        (role,),
    ).fetchone()
    assert flags == (False, False, False, False, False, False, False)


def test_security_definer_functions_do_not_trust_mutable_tenant_guc(runtime_db):
    matches = runtime_db.execute(
        """
        SELECT namespace.nspname,procedure.proname
          FROM pg_proc AS procedure
          JOIN pg_namespace AS namespace ON namespace.oid=procedure.pronamespace
         WHERE namespace.nspname='nexora'
           AND procedure.prosecdef
           AND procedure.prosrc LIKE '%current_setting(''nexora.tenant_id''%'
         ORDER BY procedure.proname
        """
    ).fetchall()
    assert matches == []


def test_all_nexora_security_definer_routines_pin_search_path_and_revoke_public_execute(runtime_db):
    unsafe_search_path = runtime_db.execute(
        """
        SELECT namespace.nspname, procedure.proname, procedure.proconfig
          FROM pg_proc AS procedure
          JOIN pg_namespace AS namespace ON namespace.oid=procedure.pronamespace
         WHERE namespace.nspname IN ('nexora','nexora_private')
           AND procedure.prosecdef
           AND NOT EXISTS (
               SELECT 1
                 FROM unnest(COALESCE(procedure.proconfig,ARRAY[]::text[])) AS setting(value)
                WHERE setting.value LIKE 'search_path=pg_catalog%'
           )
         ORDER BY namespace.nspname,procedure.proname
        """
    ).fetchall()
    assert unsafe_search_path == []

    public_execute = runtime_db.execute(
        """
        SELECT namespace.nspname, procedure.oid::regprocedure::text
          FROM pg_proc AS procedure
          JOIN pg_namespace AS namespace ON namespace.oid=procedure.pronamespace
          CROSS JOIN LATERAL aclexplode(
              COALESCE(procedure.proacl,acldefault('f',procedure.proowner))
          ) AS privilege
         WHERE namespace.nspname IN ('nexora','nexora_private')
           AND procedure.prosecdef
           AND privilege.grantee=0
           AND privilege.privilege_type='EXECUTE'
         ORDER BY namespace.nspname,procedure.proname
        """
    ).fetchall()
    assert public_execute == []


def test_runtime_and_security_owner_roles_have_no_membership_edges(runtime_db):
    roles = (
        "nexora_runtime",
        "nexora_operations_runtime",
        "nexora_api_runtime",
        "nexora_market_data_runtime",
        "nexora_security_owner",
        "nexora_market_data_owner",
        "nexora_paper_execution_owner",
    )
    for role in roles:
        inherited_edges = runtime_db.execute(
            """SELECT count(*)
                 FROM pg_auth_members membership
                 JOIN pg_roles member_role ON member_role.oid=membership.member
                WHERE member_role.rolname=%s""",
            (role,),
        ).fetchone()[0]
        assert inherited_edges == 0, f"{role} must not inherit privileges from another role"


def test_no_database_routine_uses_mutable_tenant_guc_as_identity(runtime_db):
    matches = runtime_db.execute(
        """
        SELECT namespace.nspname, procedure.proname
          FROM pg_proc AS procedure
          JOIN pg_namespace AS namespace ON namespace.oid=procedure.pronamespace
         WHERE namespace.nspname IN ('nexora','nexora_private')
           AND procedure.prosrc ILIKE '%current_setting(%nexora.tenant_id%'
         ORDER BY namespace.nspname,procedure.proname
        """
    ).fetchall()
    assert matches == []


def test_security_definer_owners_are_nonlogin_nonprivileged_roles(runtime_db):
    unsafe = runtime_db.execute(
        """
        SELECT namespace.nspname,procedure.proname,owner.rolname,
               owner.rolcanlogin,owner.rolsuper,owner.rolbypassrls
          FROM pg_proc AS procedure
          JOIN pg_namespace AS namespace ON namespace.oid=procedure.pronamespace
          JOIN pg_roles AS owner ON owner.oid=procedure.proowner
         WHERE namespace.nspname IN ('nexora','nexora_private')
           AND procedure.prosecdef
           AND (owner.rolcanlogin OR owner.rolsuper OR owner.rolbypassrls)
         ORDER BY namespace.nspname,procedure.proname
        """
    ).fetchall()
    assert unsafe == []


def test_views_over_tenant_tables_are_security_invoker_and_materialized_views_are_not_runtime_readable(runtime_db):
    unsafe_views = runtime_db.execute(
        """
        SELECT DISTINCT view_class.relname
          FROM pg_class AS view_class
          JOIN pg_namespace AS view_ns ON view_ns.oid=view_class.relnamespace
          JOIN pg_rewrite AS rewrite ON rewrite.ev_class=view_class.oid
          JOIN pg_depend AS dependency ON dependency.objid=rewrite.oid
          JOIN pg_class AS base_class ON base_class.oid=dependency.refobjid
          JOIN pg_namespace AS base_ns ON base_ns.oid=base_class.relnamespace
         WHERE view_ns.nspname='nexora' AND view_class.relkind='v'
           AND base_ns.nspname='nexora'
           AND EXISTS (
               SELECT 1 FROM pg_attribute attribute
                WHERE attribute.attrelid=base_class.oid
                  AND attribute.attname='tenant_id'
                  AND attribute.attnum>0 AND NOT attribute.attisdropped
           )
           AND NOT COALESCE(view_class.reloptions,ARRAY[]::text[])
                   @> ARRAY['security_invoker=true']
         ORDER BY view_class.relname
        """
    ).fetchall()
    assert unsafe_views == []

    readable_materialized_views = runtime_db.execute(
        """
        SELECT relation.relname
          FROM pg_class AS relation
          JOIN pg_namespace AS namespace ON namespace.oid=relation.relnamespace
         WHERE namespace.nspname='nexora' AND relation.relkind='m'
           AND (
               has_table_privilege('nexora_runtime',relation.oid,'SELECT')
               OR has_table_privilege('nexora_operations_runtime',relation.oid,'SELECT')
               OR has_table_privilege('nexora_api_runtime',relation.oid,'SELECT')
           )
         ORDER BY relation.relname
        """
    ).fetchall()
    assert readable_materialized_views == []


def test_runtime_roles_cannot_create_objects_in_trusted_schemas(runtime_db):
    roles = (
        "nexora_runtime",
        "nexora_operations_runtime",
        "nexora_api_runtime",
        "nexora_market_data_runtime",
        "nexora_market_data_owner",
        "nexora_paper_execution_owner",
    )
    for role in roles:
        for schema in ("nexora", "nexora_private", "public"):
            can_create = runtime_db.execute(
                "SELECT has_schema_privilege(%s,%s,'CREATE')",
                (role,schema),
            ).fetchone()[0]
            assert can_create is False, f"{role} must not CREATE in trusted schema {schema}"


def test_pgcrypto_is_installed_in_expected_schema_with_required_primitives(runtime_db):
    extension_schema = runtime_db.execute(
        """SELECT namespace.nspname
             FROM pg_extension extension
             JOIN pg_namespace namespace ON namespace.oid=extension.extnamespace
            WHERE extension.extname='pgcrypto'"""
    ).fetchone()
    assert extension_schema == ("public",)
    assert runtime_db.execute(
        "SELECT to_regprocedure('public.hmac(bytea,bytea,text)') IS NOT NULL, "
        "to_regprocedure('public.digest(bytea,text)') IS NOT NULL"
    ).fetchone() == (True,True)


def test_api_runtime_cannot_mutate_or_advance_append_only_outbox_audit(runtime_db):
    """The API may write its dedicated egress audit, never the outbox audit ledger."""
    for privilege in ("INSERT", "UPDATE", "DELETE", "TRUNCATE"):
        allowed = runtime_db.execute(
            "SELECT has_table_privilege('nexora_api_runtime','nexora.outbox_audit',%s)",
            (privilege,),
        ).fetchone()[0]
        assert allowed is False, f"API runtime must not have {privilege} on outbox_audit"
    sequence_usage = runtime_db.execute(
        "SELECT has_sequence_privilege('nexora_api_runtime',"
        "'nexora.outbox_audit_audit_id_seq','USAGE')"
    ).fetchone()[0]
    assert sequence_usage is False

    runtime_db.execute("BEGIN")
    try:
        runtime_db.execute("SET LOCAL ROLE nexora_api_runtime")
        with pytest.raises(Exception) as exc:
            runtime_db.execute(
                "INSERT INTO nexora.outbox_audit "
                "(tenant_id,event_id,action,worker_id,lease_token,payload_sha256,"
                "previous_hash,entry_hash,recorded_at) "
                "VALUES (NULL,'api-forgery','forged','api',NULL,'"
                + "0" * 64
                + "',NULL,'"
                + "0" * 64
                + "',clock_timestamp())"
            )
        assert exc.type.__name__ == "InsufficientPrivilege"
    finally:
        runtime_db.execute("ROLLBACK")



def test_market_data_roles_have_only_the_reviewed_function_and_read_privileges(runtime_db):
    writer_function = (
        "nexora.ingest_market_observation(timestamptz,uuid,uuid,text,text,"
        "timestamptz,numeric,numeric,numeric,numeric,numeric)"
    )
    assert runtime_db.execute(
        "SELECT has_function_privilege('nexora_market_data_runtime',%s,'EXECUTE')",
        (writer_function,),
    ).fetchone()[0] is True

    for table in ("market_observations", "data_entitlements"):
        for privilege in ("SELECT", "INSERT", "UPDATE", "DELETE"):
            allowed = runtime_db.execute(
                "SELECT has_table_privilege('nexora_market_data_runtime',%s,%s)",
                (f"nexora.{table}", privilege),
            ).fetchone()[0]
            assert allowed is False, (
                f"market-data runtime must not have direct {privilege} on {table}"
            )

    for table in ("market_observations", "data_entitlements", "tenants", "instruments"):
        assert runtime_db.execute(
            "SELECT has_table_privilege('nexora_api_runtime',%s,'SELECT')",
            (f"nexora.{table}",),
        ).fetchone()[0] is True
        for privilege in ("INSERT", "UPDATE", "DELETE"):
            assert runtime_db.execute(
                "SELECT has_table_privilege('nexora_api_runtime',%s,%s)",
                (f"nexora.{table}", privilege),
            ).fetchone()[0] is False

    assert runtime_db.execute(
        "SELECT has_column_privilege('nexora_market_data_owner',"
        "'nexora.data_entitlements','created_at','UPDATE')"
    ).fetchone()[0] is True
    assert runtime_db.execute(
        "SELECT has_column_privilege('nexora_market_data_owner',"
        "'nexora.data_entitlements','status','UPDATE')"
    ).fetchone()[0] is False
