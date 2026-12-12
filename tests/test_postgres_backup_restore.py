from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
import shutil
import subprocess
import time
from uuid import uuid4

import pytest

DSN = os.getenv("NEXORA_TEST_POSTGRES_DSN")
pytestmark = pytest.mark.skipif(not DSN, reason="NEXORA_TEST_POSTGRES_DSN is not configured")


def _tool_environment(dsn: str) -> tuple[str, dict[str, str]]:
    psycopg = pytest.importorskip("psycopg")
    params = psycopg.conninfo.conninfo_to_dict(dsn)
    password = params.pop("password", None)
    # Never put the password in the pg_dump/pg_restore process arguments.
    safe_dsn = psycopg.conninfo.make_conninfo(**params)
    env = os.environ.copy()
    if password is not None:
        env["PGPASSWORD"] = password
    return safe_dsn, env


def test_postgres16_custom_backup_restore_and_measured_recovery_window(tmp_path):
    psycopg = pytest.importorskip("psycopg")
    container_id = os.getenv("NEXORA_PG16_CONTAINER_ID")
    pg_dump = os.getenv("NEXORA_PG_DUMP_BIN") or shutil.which("pg_dump")
    pg_restore = os.getenv("NEXORA_PG_RESTORE_BIN") or shutil.which("pg_restore")
    env = os.environ.copy()
    suffix = uuid4().hex[:12]
    if not container_id:
        assert pg_dump and pg_restore, "PostgreSQL 16 client tools or service container are required"
        dump_version = subprocess.run(
            [pg_dump, "--version"], check=True, capture_output=True, text=True,
        ).stdout
        restore_version = subprocess.run(
            [pg_restore, "--version"], check=True, capture_output=True, text=True,
        ).stdout
        assert " 16." in dump_version, dump_version
        assert " 16." in restore_version, restore_version
    source_db = f"nexora_backup_src_{suffix}"
    target_db = f"nexora_backup_dst_{suffix}"
    backup_path = tmp_path / f"{source_db}.dump"
    # psycopg uses the original DSN (password is not logged); CLI tools use
    # a password-free DSN plus PGPASSWORD only when running on the host.
    source_dsn = psycopg.conninfo.make_conninfo(DSN, dbname=source_db)
    target_dsn = psycopg.conninfo.make_conninfo(DSN, dbname=target_db)
    env = os.environ.copy()
    if not container_id:
        safe_admin_dsn, env = _tool_environment(DSN)
        source_cli_dsn = psycopg.conninfo.make_conninfo(safe_admin_dsn, dbname=source_db)
        target_cli_dsn = psycopg.conninfo.make_conninfo(safe_admin_dsn, dbname=target_db)

    with psycopg.connect(DSN, autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{source_db}"')
        admin.execute(f'CREATE DATABASE "{target_db}"')

    try:
        with psycopg.connect(source_dsn) as source:
            source.execute(
                """CREATE TABLE recovery_probe (
                    event_id text PRIMARY KEY,
                    committed_at timestamptz NOT NULL
                )"""
            )
            before_backup = datetime.now(timezone.utc)
            source.execute(
                "INSERT INTO recovery_probe(event_id, committed_at) VALUES (%s,%s)",
                ("committed-before-backup", before_backup),
            )
            source.commit()

        backup_started = time.monotonic()
        if container_id:
            with backup_path.open("wb") as backup_file:
                subprocess.run(
                    ["docker", "exec", container_id, "pg_dump", "--format=custom",
                     "--no-owner", "--no-acl", "-U", "postgres", "-d", source_db],
                    check=True, stdout=backup_file, stderr=subprocess.PIPE, timeout=120,
                )
        else:
            subprocess.run(
                [pg_dump, "--format=custom", "--no-owner", "--no-acl",
                 "--file", str(backup_path), source_cli_dsn],
                check=True, capture_output=True, text=True, env=env, timeout=120,
            )
        backup_seconds = time.monotonic() - backup_started
        assert backup_path.is_file() and backup_path.stat().st_size > 0

        if container_id:
            with backup_path.open("rb") as backup_file:
                subprocess.run(
                    ["docker", "exec", "-i", container_id, "pg_restore", "--list"],
                    check=True, stdin=backup_file, capture_output=True, timeout=30,
                )
        else:
            subprocess.run(
                [pg_restore, "--list", str(backup_path)],
                check=True, capture_output=True, text=True, env=env, timeout=30,
            )
        digest = hashlib.sha256(backup_path.read_bytes()).hexdigest()

        after_backup = datetime.now(timezone.utc)
        with psycopg.connect(source_dsn) as source:
            source.execute(
                "INSERT INTO recovery_probe(event_id, committed_at) VALUES (%s,%s)",
                ("committed-after-backup", after_backup),
            )
            source.commit()

        restore_started_at = time.monotonic()
        if container_id:
            with backup_path.open("rb") as backup_file:
                subprocess.run(
                    ["docker", "exec", "-i", container_id, "pg_restore",
                     "--no-owner", "--no-acl", "--exit-on-error",
                     "--single-transaction", "-U", "postgres", "--dbname", target_db],
                    check=True, stdin=backup_file, capture_output=True, timeout=120,
                )
        else:
            subprocess.run(
                [pg_restore, "--no-owner", "--no-acl", "--exit-on-error",
                 "--single-transaction", "--dbname", target_cli_dsn, str(backup_path)],
                check=True, capture_output=True, text=True, env=env, timeout=120,
            )
        with psycopg.connect(target_dsn) as restored:
            rows = restored.execute(
                "SELECT event_id FROM recovery_probe ORDER BY event_id"
            ).fetchall()
        restore_seconds = time.monotonic() - restore_started_at

        assert rows == [("committed-before-backup",)]
        rpo_seconds = (after_backup - before_backup).total_seconds()
        assert backup_seconds > 0
        assert restore_seconds > 0
        assert rpo_seconds >= 0

        with psycopg.connect(DSN) as version_connection:
            server_version = version_connection.execute("SHOW server_version").fetchone()[0]
        assert server_version.startswith("16."), server_version
        metrics = {
            "server_version": server_version,
            "backup_format": "pg_dump custom archive",
            "backup_bytes": backup_path.stat().st_size,
            "backup_sha256": digest,
            "backup_duration_seconds": round(backup_seconds, 6),
            "restore_duration_seconds": round(restore_seconds, 6),
            "simulated_rpo_seconds": round(rpo_seconds, 6),
            "restore_validation": "passed",
            "restored_rows": len(rows),
            "post_backup_commit_excluded": True,
            "scope": "ephemeral CI synthetic database; not a production SLA",
        }
        print("NEXORA_BACKUP_RESTORE_METRICS=" + json.dumps(metrics, sort_keys=True))
    finally:
        with psycopg.connect(DSN, autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{target_db}" WITH (FORCE)')
            admin.execute(f'DROP DATABASE IF EXISTS "{source_db}" WITH (FORCE)')



def test_postgres16_restore_failure_rolls_back_all_prior_objects(tmp_path):
    """A late restore conflict must roll back earlier objects under --single-transaction."""
    psycopg = pytest.importorskip("psycopg")
    container_id = os.getenv("NEXORA_PG16_CONTAINER_ID")
    pg_dump = os.getenv("NEXORA_PG_DUMP_BIN") or shutil.which("pg_dump")
    pg_restore = os.getenv("NEXORA_PG_RESTORE_BIN") or shutil.which("pg_restore")
    suffix = uuid4().hex[:12]
    source_db = f"nexora_restore_fault_src_{suffix}"
    target_db = f"nexora_restore_fault_dst_{suffix}"
    archive = tmp_path / f"{source_db}.dump"

    if not container_id:
        assert pg_dump and pg_restore, "PostgreSQL 16 client tools or service container are required"
        dump_version = subprocess.run(
            [pg_dump, "--version"], check=True, capture_output=True, text=True,
        ).stdout
        restore_version = subprocess.run(
            [pg_restore, "--version"], check=True, capture_output=True, text=True,
        ).stdout
        assert " 16." in dump_version, dump_version
        assert " 16." in restore_version, restore_version
        safe_admin_dsn, env = _tool_environment(DSN)
        source_cli_dsn = psycopg.conninfo.make_conninfo(safe_admin_dsn, dbname=source_db)
        target_cli_dsn = psycopg.conninfo.make_conninfo(safe_admin_dsn, dbname=target_db)

    with psycopg.connect(DSN, autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{source_db}"')
        admin.execute(f'CREATE DATABASE "{target_db}"')

    try:
        with psycopg.connect(DSN, autocommit=True) as version_connection:
            server_version = version_connection.execute("SHOW server_version").fetchone()[0]
        assert server_version.startswith("16."), server_version

        with psycopg.connect(psycopg.conninfo.make_conninfo(DSN, dbname=source_db)) as source:
            source.execute("CREATE TABLE a_restore_probe (id integer PRIMARY KEY)")
            source.execute("INSERT INTO a_restore_probe VALUES (1)")
            source.execute("CREATE TABLE z_conflict_probe (id integer PRIMARY KEY)")
            source.execute("INSERT INTO z_conflict_probe VALUES (2)")
            source.commit()

        with psycopg.connect(psycopg.conninfo.make_conninfo(DSN, dbname=target_db)) as target:
            target.execute("CREATE TABLE z_conflict_probe (id integer PRIMARY KEY)")
            target.commit()

        if container_id:
            with archive.open("wb") as stream:
                subprocess.run(
                    ["docker", "exec", container_id, "pg_dump", "--format=custom",
                     "--no-owner", "--no-acl", "-U", "postgres", "-d", source_db],
                    check=True, stdout=stream, stderr=subprocess.PIPE, timeout=120,
                )
            with archive.open("rb") as stream:
                listing = subprocess.run(
                    ["docker", "exec", "-i", container_id, "pg_restore", "--list"],
                    check=True, stdin=stream, capture_output=True, timeout=30,
                ).stdout.decode("utf-8", errors="strict")
            ordered = [line for line in listing.splitlines()
                       if "TABLE public a_restore_probe" in line or "TABLE public z_conflict_probe" in line]
            assert len(ordered) == 2 and "a_restore_probe" in ordered[0] and "z_conflict_probe" in ordered[1]
            with archive.open("rb") as stream:
                failed = subprocess.run(
                    ["docker", "exec", "-i", container_id, "pg_restore",
                     "--no-owner", "--no-acl", "--exit-on-error", "--single-transaction",
                     "-U", "postgres", "--dbname", target_db],
                    stdin=stream, capture_output=True, timeout=120,
                )
        else:
            subprocess.run(
                [pg_dump, "--format=custom", "--no-owner", "--no-acl",
                 "--file", str(archive), source_cli_dsn],
                check=True, capture_output=True, text=True, env=env, timeout=120,
            )
            listing = subprocess.run(
                [pg_restore, "--list", str(archive)],
                check=True, capture_output=True, text=True, env=env, timeout=30,
            ).stdout
            ordered = [line for line in listing.splitlines()
                       if "TABLE public a_restore_probe" in line or "TABLE public z_conflict_probe" in line]
            assert len(ordered) == 2 and "a_restore_probe" in ordered[0] and "z_conflict_probe" in ordered[1]
            failed = subprocess.run(
                [pg_restore, "--no-owner", "--no-acl", "--exit-on-error",
                 "--single-transaction", "--dbname", target_cli_dsn, str(archive)],
                capture_output=True, text=True, env=env, timeout=120,
            )

        assert failed.returncode != 0, "restore should fail on the pre-existing z_conflict_probe"
        with psycopg.connect(psycopg.conninfo.make_conninfo(DSN, dbname=target_db)) as target:
            assert target.execute("SELECT to_regclass('public.a_restore_probe')").fetchone() == (None,)
            assert target.execute("SELECT to_regclass('public.z_conflict_probe')").fetchone()[0] is not None
            assert target.execute("SELECT count(*) FROM z_conflict_probe").fetchone() == (0,)
    finally:
        with psycopg.connect(DSN, autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{target_db}" WITH (FORCE)')
            admin.execute(f'DROP DATABASE IF EXISTS "{source_db}" WITH (FORCE)')
