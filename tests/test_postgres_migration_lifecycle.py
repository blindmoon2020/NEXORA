"""Real PostgreSQL migration lifecycle acceptance tests.

These tests create and destroy a uniquely named disposable database. They require
a test DSN whose role can CREATE/DROP DATABASE (the GitHub Actions service role).
Never point NEXORA_TEST_POSTGRES_DSN at a production or customer database.
"""
from __future__ import annotations

import os
from pathlib import Path
from uuid import uuid4

import pytest


def test_clean_install_and_contract_backfill_upgrade_gates():
    dsn = os.getenv("NEXORA_TEST_POSTGRES_DSN")
    if not dsn:
        pytest.skip("NEXORA_TEST_POSTGRES_DSN is not configured")
    psycopg = pytest.importorskip("psycopg")
    from psycopg.conninfo import make_conninfo
    from psycopg import sql

    database_name = f"nexora_migration_{uuid4().hex[:16]}"
    admin = psycopg.connect(dsn, autocommit=True)
    target = None
    try:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database_name)))
        target = psycopg.connect(make_conninfo(dsn, dbname=database_name), autocommit=True)
        migration_dir = Path("db/postgresql")

        # Build the legacy schema through 0007, then test the two deliberately
        # fail-closed data-contract migrations against legacy rows.
        for number in range(1, 8):
            matches = sorted(migration_dir.glob(f"{number:04d}_*.sql"))
            assert len(matches) == 1, f"expected exactly one migration for {number:04d}"
            with target.transaction():
                target.execute(matches[0].read_text(encoding="utf-8"))

        tenant_id = target.execute(
            """INSERT INTO nexora.tenants(tenant_key, display_name)
               VALUES ('legacy-territory', 'Legacy tenant')
               RETURNING tenant_id"""
        ).fetchone()[0]
        now = target.execute("SELECT clock_timestamp()").fetchone()[0]
        target.execute(
            """INSERT INTO nexora.data_entitlements
               (tenant_id, provider_id, instrument_scope, purpose_scope,
                allow_storage, territory_code, valid_from, valid_until,
                retention_until, agreement_hash)
               VALUES (%s, 'licensed-feed', ARRAY['EURUSD'], ARRAY['research'],
                       true, 'DE', %s, %s, NULL, %s)""",
            (tenant_id, now, now + __import__("datetime").timedelta(days=30), "a" * 64),
        )

        migration_0008 = (migration_dir / "0008_entitlement_territory_retention.sql").read_text(encoding="utf-8")
        with pytest.raises(psycopg.errors.RaiseException, match="retention_until"):
            with target.transaction():
                target.execute(migration_0008)

        # DDL from the failed migration must roll back with the failed upgrade.
        column = target.execute(
            """SELECT 1 FROM information_schema.columns
               WHERE table_schema='nexora' AND table_name='tenants'
                 AND column_name='territory_code'"""
        ).fetchone()
        assert column is None

        # Apply only a contract-backed retention date; no synthetic default is used.
        target.execute(
            """UPDATE nexora.data_entitlements
               SET retention_until=valid_from + interval '10 days'
               WHERE tenant_id=%s""",
            (tenant_id,),
        )
        with target.transaction():
            target.execute(migration_0008)

        # The next migration must still reject an unknown tenant territory.
        for number in (9, 10):
            matches = sorted(migration_dir.glob(f"{number:04d}_*.sql"))
            assert len(matches) == 1
            with target.transaction():
                target.execute(matches[0].read_text(encoding="utf-8"))

        migration_0011 = (migration_dir / "0011_tenant_territory_required.sql").read_text(encoding="utf-8")
        with pytest.raises(psycopg.errors.RaiseException, match="territory_code"):
            with target.transaction():
                target.execute(migration_0011)

        # Backfill only from the explicit approved test contract fixture.
        target.execute(
            "UPDATE nexora.tenants SET territory_code='DE' WHERE tenant_id=%s",
            (tenant_id,),
        )
        with target.transaction():
            target.execute(migration_0011)

        required = target.execute(
            """SELECT a.attnotnull
               FROM pg_attribute a
               JOIN pg_class c ON c.oid=a.attrelid
               JOIN pg_namespace n ON n.oid=c.relnamespace
               WHERE n.nspname='nexora' AND c.relname='tenants'
                 AND a.attname='territory_code' AND NOT a.attisdropped"""
        ).fetchone()
        retention_required = target.execute(
            """SELECT a.attnotnull
               FROM pg_attribute a
               JOIN pg_class c ON c.oid=a.attrelid
               JOIN pg_namespace n ON n.oid=c.relnamespace
               WHERE n.nspname='nexora' AND c.relname='data_entitlements'
                 AND a.attname='retention_until' AND NOT a.attisdropped"""
        ).fetchone()
        assert required == (True,)
        assert retention_required == (True,)

        # Re-running the two contract migrations after successful provisioning
        # must not weaken constraints or fail due to duplicate objects.
        with target.transaction():
            target.execute(migration_0008)
            target.execute(migration_0011)
        assert target.execute(
            "SELECT territory_code FROM nexora.tenants WHERE tenant_id=%s",
            (tenant_id,),
        ).fetchone() == ("DE",)

        # Existing schemas without a reviewed migration ledger are never silently adopted.
        from nexora.storage.migrations import UntrackedSchemaError, apply_migrations
        with pytest.raises(UntrackedSchemaError, match="no migration ledger"):
            apply_migrations(target, migration_dir)
    finally:
        if target is not None:
            target.close()
        admin.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname=%s",
            (database_name,),
        )
        admin.execute(sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(database_name)))
        admin.close()



def test_checksum_migration_runner_clean_install_repeat_and_drift_detection(tmp_path):
    dsn = os.getenv("NEXORA_TEST_POSTGRES_DSN")
    if not dsn:
        pytest.skip("NEXORA_TEST_POSTGRES_DSN is not configured")
    psycopg = pytest.importorskip("psycopg")
    from psycopg.conninfo import make_conninfo
    from psycopg import sql
    import shutil

    from nexora.storage.migrations import (
        MigrationDriftError,
        apply_migrations,
    )

    database_name = f"nexora_runner_{uuid4().hex[:16]}"
    admin = psycopg.connect(dsn, autocommit=True)
    target = None
    try:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database_name)))
        target = psycopg.connect(make_conninfo(dsn, dbname=database_name), autocommit=True)
        migration_dir = Path("db/postgresql")
        first = apply_migrations(target, migration_dir)
        expected = tuple(f"{number:04d}" for number in range(1, 34))
        assert first.applied_versions == expected
        assert first.already_applied_versions == ()

        # Exercise the free local role-provisioning script against a clean PG16 database.
        role_script = Path("ops/staging/free/worker-roles.sql").read_text(encoding="utf-8")
        target.execute(role_script)
        role_rows = target.execute(
            """SELECT rolname,rolcanlogin,rolsuper,rolbypassrls,rolinherit,
                      rolcreaterole,rolcreatedb,rolreplication
               FROM pg_roles
               WHERE rolname IN ('nexora_runtime','nexora_operations_runtime')
               ORDER BY rolname"""
        ).fetchall()
        assert role_rows == [
            ("nexora_operations_runtime", False, False, False, False, False, False, False),
            ("nexora_runtime", False, False, False, False, False, False, False),
        ]
        assert target.execute(
            """SELECT
                 has_table_privilege('nexora_runtime','nexora.outbox_quarantine','INSERT'),
                 has_table_privilege('nexora_runtime','nexora.outbox_quarantine','UPDATE'),
                 has_column_privilege('nexora_operations_runtime','nexora.outbox_quarantine','released_at','UPDATE'),
                 has_table_privilege('nexora_operations_runtime','nexora.outbox_quarantine','INSERT')"""
        ).fetchone() == (True, False, True, False)

        assert target.execute(
            """SELECT
                 has_table_privilege('nexora_api_runtime','nexora.investor_consent_events','SELECT'),
                 has_table_privilege('nexora_api_runtime','nexora.investor_consent_events','INSERT'),
                 has_table_privilege('nexora_api_runtime','nexora.investor_consent_events','UPDATE'),
                 has_table_privilege('nexora_api_runtime','nexora.investor_consent_events','DELETE'),
                 has_table_privilege('nexora_api_runtime','nexora.audit_events','INSERT'),
                 has_table_privilege('nexora_api_runtime','nexora.audit_events','UPDATE'),
                 has_table_privilege('nexora_api_runtime','nexora.audit_events','DELETE'),
                 has_sequence_privilege(
                     'nexora_api_runtime',
                     'nexora.investor_consent_events_event_seq_seq',
                     'USAGE'
                 )"""
        ).fetchone() == (True, True, False, False, True, False, False, True)

        second = apply_migrations(target, migration_dir)
        assert second.applied_versions == ()
        assert second.already_applied_versions == expected

        drift_dir = tmp_path / "drifted-migrations"
        shutil.copytree(migration_dir, drift_dir)
        first_migration = drift_dir / "0001_core.sql"
        first_migration.write_text(
            first_migration.read_text(encoding="utf-8") + "\n-- unreviewed drift\n",
            encoding="utf-8",
        )
        with pytest.raises(MigrationDriftError, match="differs"):
            apply_migrations(target, drift_dir)
    finally:
        if target is not None:
            target.close()
        admin.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname=%s",
            (database_name,),
        )
        admin.execute(sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(database_name)))
        admin.close()



def test_tenant_context_key_migration_refuses_unbound_legacy_keys():
    dsn = os.getenv("NEXORA_TEST_POSTGRES_DSN")
    if not dsn:
        pytest.skip("NEXORA_TEST_POSTGRES_DSN is not configured")
    psycopg = pytest.importorskip("psycopg")
    from psycopg.conninfo import make_conninfo
    from psycopg import sql

    database_name = f"nexora_key_upgrade_{uuid4().hex[:16]}"
    admin = psycopg.connect(dsn, autocommit=True)
    target = None
    try:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database_name)))
        target = psycopg.connect(make_conninfo(dsn, dbname=database_name), autocommit=True)
        migration_dir = Path("db/postgresql")
        for number in range(1, 28):
            matches = sorted(migration_dir.glob(f"{number:04d}_*.sql"))
            assert len(matches) == 1
            with target.transaction():
                target.execute(matches[0].read_text(encoding="utf-8"))

        tenant_id = target.execute(
            """INSERT INTO nexora.tenants
               (tenant_key,display_name,territory_code)
               VALUES ('legacy-key-tenant','Legacy key tenant','DE')
               RETURNING tenant_id"""
        ).fetchone()[0]
        target.execute(
            """INSERT INTO nexora_private.tenant_context_keys
               (key_id,secret,active,revoked_at)
               VALUES ('legacy-unbound-key',decode(repeat('ee',32),'hex'),true,NULL)"""
        )
        migration_0028 = (migration_dir / "0028_tenant_bound_context_keys.sql").read_text(encoding="utf-8")
        with pytest.raises(psycopg.errors.RaiseException, match="active or unrevoked legacy keys exist"):
            with target.transaction():
                target.execute(migration_0028)

        column = target.execute(
            """SELECT 1 FROM information_schema.columns
               WHERE table_schema='nexora_private'
                 AND table_name='tenant_context_keys' AND column_name='tenant_id'"""
        ).fetchone()
        assert column is None
        assert target.execute(
            "SELECT count(*) FROM nexora_private.tenant_context_keys WHERE key_id='legacy-unbound-key'"
        ).fetchone() == (1,)
        assert tenant_id is not None
    finally:
        if target is not None:
            target.close()
        admin.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname=%s",
            (database_name,),
        )
        admin.execute(sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(database_name)))
        admin.close()



def test_tenant_context_key_migration_archives_and_retires_revoked_legacy_key():
    import hashlib

    dsn = os.getenv("NEXORA_TEST_POSTGRES_DSN")
    if not dsn:
        pytest.skip("NEXORA_TEST_POSTGRES_DSN is not configured")
    psycopg = pytest.importorskip("psycopg")
    from psycopg.conninfo import make_conninfo
    from psycopg import sql

    database_name = f"nexora_key_retire_{uuid4().hex[:16]}"
    admin = psycopg.connect(dsn, autocommit=True)
    target = None
    try:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database_name)))
        target = psycopg.connect(make_conninfo(dsn, dbname=database_name), autocommit=True)
        migration_dir = Path("db/postgresql")
        for number in range(1, 28):
            matches = sorted(migration_dir.glob(f"{number:04d}_*.sql"))
            assert len(matches) == 1
            with target.transaction():
                target.execute(matches[0].read_text(encoding="utf-8"))

        tenant_id = target.execute(
            """INSERT INTO nexora.tenants
               (tenant_key,display_name,territory_code)
               VALUES ('retired-key-tenant','Retired key tenant','DE')
               RETURNING tenant_id"""
        ).fetchone()[0]
        legacy_secret = bytes.fromhex("ef" * 32)
        target.execute(
            """INSERT INTO nexora_private.tenant_context_keys
               (key_id,secret,active,revoked_at)
               VALUES ('revoked-legacy-key',%s,false,clock_timestamp())""",
            (legacy_secret,),
        )
        migration_0028 = (migration_dir / "0028_tenant_bound_context_keys.sql").read_text(encoding="utf-8")
        with target.transaction():
            target.execute(migration_0028)

        assert target.execute(
            "SELECT count(*) FROM nexora_private.tenant_context_keys WHERE key_id='revoked-legacy-key'"
        ).fetchone() == (0,)
        retirement = target.execute(
            """SELECT secret_sha256,prior_active,retirement_reason
               FROM nexora_private.tenant_context_key_retirements
               WHERE key_id='revoked-legacy-key'"""
        ).fetchone()
        assert retirement == (
            hashlib.sha256(legacy_secret).hexdigest(),
            False,
            "TENANT-KEY-001 tenant-bound key migration",
        )
        assert target.execute(
            """SELECT a.attnotnull FROM pg_attribute a
               JOIN pg_class c ON c.oid=a.attrelid
               JOIN pg_namespace n ON n.oid=c.relnamespace
               WHERE n.nspname='nexora_private' AND c.relname='tenant_context_keys'
                 AND a.attname='tenant_id' AND NOT a.attisdropped"""
        ).fetchone() == (True,)
        assert tenant_id is not None
    finally:
        if target is not None:
            target.close()
        admin.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname=%s",
            (database_name,),
        )
        admin.execute(sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(database_name)))
        admin.close()
