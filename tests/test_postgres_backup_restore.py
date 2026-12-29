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
PG_CONTAINER_USER = os.getenv("NEXORA_PG_CONTAINER_USER", "postgres")
pytestmark = pytest.mark.skipif(not DSN, reason="NEXORA_TEST_POSTGRES_DSN is not configured")


def _write_recovery_metrics(drill: str, metrics: dict[str, object]) -> None:
    """Append non-secret drill metrics to the CI artifact when configured."""
    destination = os.getenv("NEXORA_RECOVERY_METRICS_PATH")
    if not destination:
        return
    path = Path(destination)
    path.parent.mkdir(parents=True, exist_ok=True)
    records = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    if not isinstance(records, list):
        raise AssertionError("recovery metrics artifact must contain a JSON list")
    records.append({"drill": drill, "metrics": metrics})
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(records, sort_keys=True, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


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
                     "--no-owner", "--no-acl", "-U", PG_CONTAINER_USER, "-d", source_db],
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
                     "--single-transaction", "-U", PG_CONTAINER_USER, "--dbname", target_db],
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
            "backup_window_proxy_seconds": round(rpo_seconds, 6),
            "rpo_measurement_status": "not_measured_by_logical_backup_window_test",
            "restore_validation": "passed",
            "restored_rows": len(rows),
            "post_backup_commit_excluded": True,
            "scope": "ephemeral CI synthetic database; not a production SLA",
        }
        print("NEXORA_BACKUP_RESTORE_METRICS=" + json.dumps(metrics, sort_keys=True))
        _write_recovery_metrics("logical_custom_archive_restore", metrics)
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
                     "--no-owner", "--no-acl", "-U", PG_CONTAINER_USER, "-d", source_db],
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
                     "-U", PG_CONTAINER_USER, "--dbname", target_db],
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


def test_postgres16_encrypted_backup_restore_matches_signed_tenant_evidence(tmp_path):
    """Dump, encrypt, restore into a separate DB, then verify signed source evidence."""
    psycopg = pytest.importorskip("psycopg")
    from nexora.security.backup_encryption import decrypt_backup_file, encrypt_backup_file
    from nexora.security.restore_evidence import (
        capture_restore_snapshot, sign_restore_snapshot_capture,
        verify_restore_from_evidence,
    )
    from nexora.security.restore_evidence import RestoreEvidenceError
    from nexora.security.restore_report import (
        RestorePromotionBlocked, create_restore_verification_artifact,
        require_restore_promotion_allowed, write_restore_verification_artifact,
    )
    from nexora.security.storage_contracts import DataKey

    class TestKMS:
        def __init__(self):
            self.keys = {}

        def generate_data_key(self, *, tenant_id, purpose, resource_id):
            if not tenant_id or not purpose or not resource_id:
                raise ValueError("tenant, purpose and resource context are required")
            key = os.urandom(32)
            key_id = "ephemeral-test-key"
            self.keys[(tenant_id, key_id, purpose, resource_id)] = key
            return DataKey(
                key_id=key_id, plaintext_key=key, wrapped_key=b"test-wrapped-key",
                algorithm="AES-256-GCM",
            )

        def decrypt_data_key(self, *, tenant_id, key_id, wrapped_key, purpose, resource_id):
            if not tenant_id or not purpose or not resource_id:
                raise PermissionError("tenant, purpose and resource context are required")
            assert wrapped_key == b"test-wrapped-key"
            return self.keys[(tenant_id, key_id, purpose, resource_id)]

        def rotate_key(self, *, tenant_id, key_id):
            raise NotImplementedError("test KMS does not rotate keys")

        def revoke_key(self, *, tenant_id, key_id):
            raise NotImplementedError("test KMS does not revoke keys")

    class TestSignatureProvider:
        def __init__(self):
            self.key = b"ephemeral-restore-evidence-test-key"

        def sign(self, *, key_id, algorithm, payload):
            return hmac.new(self.key, payload, hashlib.sha256).digest()

        def verify(self, *, key_id, algorithm, payload, signature):
            return hmac.compare_digest(
                hmac.new(self.key, payload, hashlib.sha256).digest(), signature
            )

    import hmac

    container_id = os.getenv("NEXORA_PG16_CONTAINER_ID")
    pg_dump = os.getenv("NEXORA_PG_DUMP_BIN") or shutil.which("pg_dump")
    pg_restore = os.getenv("NEXORA_PG_RESTORE_BIN") or shutil.which("pg_restore")
    suffix = uuid4().hex[:12]
    source_db = f"nexora_evidence_src_{suffix}"
    target_db = f"nexora_evidence_dst_{suffix}"
    tenant_id = str(uuid4())
    backup_id = "backup-" + suffix
    dump_path = tmp_path / f"{source_db}.dump"
    encrypted_path = tmp_path / f"{source_db}.dump.enc"
    restored_dump_path = tmp_path / f"{source_db}.restored.dump"
    kms = TestKMS()
    signature_provider = TestSignatureProvider()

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
    else:
        env = os.environ.copy()

    with psycopg.connect(DSN, autocommit=True) as admin:
        admin.execute(
            """DO $$ BEGIN
                CREATE ROLE nexora_runtime NOLOGIN NOSUPERUSER NOBYPASSRLS NOINHERIT
                    NOCREATEROLE NOCREATEDB NOREPLICATION;
            EXCEPTION WHEN duplicate_object THEN NULL;
            END $$"""
        )
        admin.execute(
            """ALTER ROLE nexora_runtime NOLOGIN NOSUPERUSER NOBYPASSRLS NOINHERIT
               NOCREATEROLE NOCREATEDB NOREPLICATION"""
        )
        admin.execute(f'CREATE DATABASE "{source_db}"')
        admin.execute(f'CREATE DATABASE "{target_db}"')

    try:
        source_dsn = psycopg.conninfo.make_conninfo(DSN, dbname=source_db)
        target_dsn = psycopg.conninfo.make_conninfo(DSN, dbname=target_db)
        from nexora.security.tenant_context import establish_tenant_context

        with psycopg.connect(source_dsn, autocommit=True) as source_admin:
            for migration_file in sorted(Path("db/postgresql").glob("*.sql")):
                # The isolated synthetic restore database has no legal/contract records.
                # Seed explicit test-only retention and territory values before the
                # migrations that intentionally refuse to infer these production facts.
                if migration_file.name.startswith("0008_"):
                    source_admin.execute(
                        """UPDATE nexora.data_entitlements
                           SET retention_until=valid_until
                           WHERE retention_until IS NULL"""
                    )
                if migration_file.name.startswith("0011_"):
                    source_admin.execute(
                        """UPDATE nexora.tenants SET territory_code='DE'
                           WHERE territory_code IS NULL"""
                    )
                source_admin.execute(migration_file.read_text(encoding="utf-8"))
            source_admin.execute(
                Path("ops/staging/free/worker-roles.sql").read_text(encoding="utf-8")
            )
            source_admin.execute(
                """INSERT INTO nexora.tenants
                   (tenant_id,tenant_key,display_name,territory_code)
                   VALUES (%s,%s,'Restore Evidence Tenant','DE')""",
                (tenant_id, f"restore-{tenant_id}"),
            )
            tenant_context_key = bytes.fromhex("44" * 32)
            source_admin.execute(
                """INSERT INTO nexora_private.tenant_context_keys
                   (key_id,tenant_id,secret,active,revoked_at)
                   VALUES ('restore-evidence-test-v1',%s,%s,true,NULL)""",
                (tenant_id, tenant_context_key),
            )
            source_admin.execute(
                """CREATE TABLE nexora.restore_probe (
                    tenant_id uuid NOT NULL,
                    record_id text NOT NULL,
                    payload jsonb NOT NULL,
                    PRIMARY KEY (tenant_id,record_id)
                )"""
            )
            source_admin.execute("ALTER TABLE nexora.restore_probe ENABLE ROW LEVEL SECURITY")
            source_admin.execute("ALTER TABLE nexora.restore_probe FORCE ROW LEVEL SECURITY")
            source_admin.execute(
                """CREATE POLICY tenant_scope ON nexora.restore_probe
                   USING (tenant_id::text=nexora_private.current_tenant_id())
                   WITH CHECK (tenant_id::text=nexora_private.current_tenant_id())"""
            )
            source_admin.execute("GRANT SELECT ON TABLE nexora.restore_probe TO nexora_runtime")
            source_admin.execute(
                """INSERT INTO nexora.restore_probe(tenant_id,record_id,payload)
                   VALUES (%s,%s,%s::jsonb)""",
                (tenant_id, "before-backup", json.dumps({"balance": 17, "status": "active"})),
            )

        tenant_context_key = bytes.fromhex("44" * 32)

        with pytest.raises(RestoreEvidenceError, match="sequence writes must be quiesced"):
            capture_restore_snapshot(
                None, tenant_id=tenant_id, backup_id=backup_id,
                tenant_tables=("restore_probe",), writes_quiesced=True,
                sequence_quiesced=False,
            )
        with pytest.raises(RestoreEvidenceError, match="application writes must remain quiesced"):
            capture_restore_snapshot(
                None, tenant_id=tenant_id, backup_id=backup_id,
                tenant_tables=("restore_probe",), writes_quiesced=False,
                sequence_quiesced=True,
            )
        with psycopg.connect(source_dsn) as invalid_source:
            with invalid_source.transaction():
                invalid_source.execute("SET TRANSACTION ISOLATION LEVEL READ COMMITTED READ ONLY")
                invalid_source.execute("SET LOCAL ROLE nexora_runtime")
                establish_tenant_context(
                    invalid_source, tenant_id=tenant_id,
                    subject_id="restore-verifier", signing_key=tenant_context_key,
                    key_id="restore-evidence-test-v1",
                )
                with pytest.raises(RestoreEvidenceError, match="REPEATABLE READ"):
                    capture_restore_snapshot(
                        invalid_source, tenant_id=tenant_id, backup_id=backup_id,
                        tenant_tables=("restore_probe",), writes_quiesced=True, sequence_quiesced=True,
                    )

        # Capture source expectations in one validated repeatable-read, read-only snapshot.
        with psycopg.connect(source_dsn) as source:
            with source.transaction():
                source.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
                source.execute("SET LOCAL ROLE nexora_runtime")
                establish_tenant_context(
                    source, tenant_id=tenant_id,
                    subject_id="restore-verifier", signing_key=tenant_context_key,
                    key_id="restore-evidence-test-v1",
                )
                snapshot_capture = capture_restore_snapshot(
                    source,
                    tenant_id=tenant_id,
                    backup_id=backup_id,
                    tenant_tables=("restore_probe",),
                    schema="nexora",
                    runtime_role_name="nexora_runtime",
                    writes_quiesced=True,
                    sequence_quiesced=True,
                    captured_at=datetime.now(timezone.utc),
                )

        # Create a real PostgreSQL custom archive, then encrypt it with the existing envelope layer.
        if container_id:
            with dump_path.open("wb") as stream:
                subprocess.run(
                    ["docker", "exec", container_id, "pg_dump", "--format=custom",
                     "-U", PG_CONTAINER_USER, "-d", source_db],
                    check=True, stdout=stream, stderr=subprocess.PIPE, timeout=120,
                )
        else:
            subprocess.run(
                [pg_dump, "--format=custom", "--file", str(dump_path), source_cli_dsn],
                check=True, capture_output=True, text=True, env=env, timeout=120,
            )
        encrypted_metadata = encrypt_backup_file(
            dump_path, encrypted_path, tenant_id=tenant_id, backup_id=backup_id, kms=kms
        )
        decrypted_metadata = decrypt_backup_file(
            encrypted_path, restored_dump_path, tenant_id=tenant_id, backup_id=backup_id,
            expected_plaintext_sha256=encrypted_metadata["plaintext_sha256"],
            expected_plaintext_bytes=encrypted_metadata["plaintext_bytes"], kms=kms
        )
        assert decrypted_metadata["restored_bytes"] == encrypted_metadata["plaintext_bytes"]
        restored_digest = hashlib.sha256()
        with restored_dump_path.open("rb") as restored_file:
            while chunk := restored_file.read(1024 * 1024):
                restored_digest.update(chunk)
        assert restored_digest.hexdigest() == encrypted_metadata["plaintext_sha256"]

        evidence = sign_restore_snapshot_capture(
            snapshot_capture,
            encrypted_sha256=encrypted_metadata["encrypted_sha256"],
            encrypted_bytes=encrypted_metadata["encrypted_bytes"],
            signature_algorithm="HMAC-SHA256-TEST",
            signer_key_id="ephemeral-test-key",
            signature_provider=signature_provider,
        )

        # Restore the decrypted custom archive into a separate database.
        if container_id:
            with restored_dump_path.open("rb") as stream:
                subprocess.run(
                    ["docker", "exec", "-i", container_id, "pg_restore",
                     "--exit-on-error", "--single-transaction", "-U", PG_CONTAINER_USER,
                     "--dbname", target_db],
                    check=True, stdin=stream, capture_output=True, timeout=120,
                )
        else:
            subprocess.run(
                [pg_restore, "--exit-on-error", "--single-transaction",
                 "--dbname", target_cli_dsn, str(restored_dump_path)],
                check=True, capture_output=True, text=True, env=env, timeout=120,
            )

        with psycopg.connect(target_dsn) as restored:
            with restored.transaction():
                restored.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
                restored.execute("SET LOCAL ROLE nexora_runtime")
                establish_tenant_context(
                    restored, tenant_id=tenant_id,
                    subject_id="restore-verifier", signing_key=tenant_context_key,
                    key_id="restore-evidence-test-v1",
                )
                result = verify_restore_from_evidence(
                    restored,
                    evidence,
                    signature_provider=signature_provider,
                    expected_tenant_id=tenant_id,
                    expected_backup_id=backup_id,
                    expected_encrypted_sha256=encrypted_metadata["encrypted_sha256"],
                    expected_encrypted_bytes=encrypted_metadata["encrypted_bytes"],
                    now=datetime.now(timezone.utc),
                    expected_tenant_tables=("restore_probe",),
                )
        assert result.evidence_verified is True
        assert result.verified is True
        assert result.restore_report.table_row_counts == {"restore_probe": 1}
        expected_probe_digest = next(
            item for item in snapshot_capture.table_digests
            if item.table_name == "restore_probe"
        )
        assert result.restore_report.table_sha256["restore_probe"] == expected_probe_digest.sha256
        assert result.restore_report.audit_entries == 0
        assert result.restore_report.audit_head_sha256 == snapshot_capture.audit_head_sha256

        successful_artifact = create_restore_verification_artifact(
            result, decided_at=datetime.now(timezone.utc),
            signature_provider=signature_provider,
            signature_algorithm="HMAC-SHA256-TEST",
            signer_key_id="restore-report-test-key",
        )
        successful_decision = require_restore_promotion_allowed(
            successful_artifact, signature_provider=signature_provider,
            trusted_signer_key_ids=frozenset({"restore-report-test-key"}),
            trusted_signature_algorithms=frozenset({"HMAC-SHA256-TEST"}),
        )
        success_path = write_restore_verification_artifact(
            tmp_path / "restore-verification-success.json", successful_artifact,
            signature_provider=signature_provider,
            trusted_signer_key_ids=frozenset({"restore-report-test-key"}),
            trusted_signature_algorithms=frozenset({"HMAC-SHA256-TEST"}),
        )
        assert successful_decision.allowed is True
        assert success_path.is_file()

        # Tamper with restored tenant data after verification: same row count,
        # different row digest. The second verification must block promotion.
        with psycopg.connect(target_dsn) as tamper:
            tamper.execute(
                """UPDATE nexora.restore_probe SET payload=%s::jsonb
                   WHERE tenant_id=%s AND record_id='before-backup'""",
                (json.dumps({"balance": 18, "status": "active"}), tenant_id),
            )
            tamper.commit()

        with psycopg.connect(target_dsn) as restored:
            with restored.transaction():
                restored.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
                restored.execute("SET LOCAL ROLE nexora_runtime")
                establish_tenant_context(
                    restored, tenant_id=tenant_id,
                    subject_id="restore-verifier", signing_key=tenant_context_key,
                    key_id="restore-evidence-test-v1",
                )
                tampered_result = verify_restore_from_evidence(
                    restored,
                    evidence,
                    signature_provider=signature_provider,
                    expected_tenant_id=tenant_id,
                    expected_backup_id=backup_id,
                    expected_encrypted_sha256=encrypted_metadata["encrypted_sha256"],
                    expected_encrypted_bytes=encrypted_metadata["encrypted_bytes"],
                    now=datetime.now(timezone.utc),
                    expected_tenant_tables=("restore_probe",),
                )
        assert tampered_result.verified is False
        assert any(
            "tenant row digest mismatch" in issue
            for issue in tampered_result.restore_report.issues
        )
        blocked_artifact = create_restore_verification_artifact(
            tampered_result, decided_at=datetime.now(timezone.utc),
            signature_provider=signature_provider,
            signature_algorithm="HMAC-SHA256-TEST",
            signer_key_id="restore-report-test-key",
        )
        assert blocked_artifact.decision.allowed is False
        with pytest.raises(RestorePromotionBlocked, match="restore promotion blocked"):
            require_restore_promotion_allowed(
                blocked_artifact, signature_provider=signature_provider,
                trusted_signer_key_ids=frozenset({"restore-report-test-key"}),
                trusted_signature_algorithms=frozenset({"HMAC-SHA256-TEST"}),
            )
        failed_path = write_restore_verification_artifact(
            tmp_path / "restore-verification-blocked.json", blocked_artifact,
            signature_provider=signature_provider,
            trusted_signer_key_ids=frozenset({"restore-report-test-key"}),
            trusted_signature_algorithms=frozenset({"HMAC-SHA256-TEST"}),
        )
        assert failed_path.is_file()
    finally:
        with psycopg.connect(DSN, autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{target_db}" WITH (FORCE)')
            admin.execute(f'DROP DATABASE IF EXISTS "{source_db}" WITH (FORCE)')
