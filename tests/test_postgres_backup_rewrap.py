"""PostgreSQL 16 acceptance tests for the durable legacy-backup rewrap ledger.

All tests use a disposable database and synthetic identities/receipts. The DSN
must be an isolated CI/test administrator able to CREATE and DROP DATABASE.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
from uuid import uuid4

import pytest


def test_postgres16_rewrap_ledger_idempotency_replay_and_privilege_boundaries():
    dsn = os.getenv("NEXORA_TEST_POSTGRES_DSN")
    if not dsn:
        pytest.skip("NEXORA_TEST_POSTGRES_DSN is not configured")
    psycopg = pytest.importorskip("psycopg")
    from psycopg import sql
    from psycopg.conninfo import make_conninfo

    from nexora.security.tenant_context import establish_tenant_context
    from nexora.storage.migrations import apply_migrations

    database_name = f"nexora_rewrap_{uuid4().hex[:16]}"
    admin = psycopg.connect(dsn, autocommit=True)
    target = None
    try:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database_name)))
        target = psycopg.connect(make_conninfo(dsn, dbname=database_name), autocommit=True)
        apply_migrations(target, Path("db/postgresql"))
        target.execute(Path("ops/staging/free/worker-roles.sql").read_text(encoding="utf-8"))

        tenant_id = uuid4()
        key_id = f"rewrap-test-{tenant_id.hex[:16]}"
        signing_key = hashlib.sha256(b"NEXORA PG16 backup rewrap test:" + tenant_id.bytes).digest()
        target.execute(
            """INSERT INTO nexora.tenants
               (tenant_id,tenant_key,display_name,territory_code)
               VALUES (%s,%s,'Backup rewrap integration tenant','DE')""",
            (tenant_id, f"rewrap-{tenant_id.hex}"),
        )
        target.execute(
            """INSERT INTO nexora_private.tenant_context_keys
               (key_id,tenant_id,secret,active,revoked_at)
               VALUES (%s,%s,%s,true,NULL)""",
            (key_id, tenant_id, signing_key),
        )

        def runtime_call(statement: str, params: tuple = ()):
            with target.transaction():
                target.execute("SET LOCAL ROLE nexora_runtime")
                establish_tenant_context(
                    target,
                    tenant_id=str(tenant_id),
                    subject_id="rewrap-integration-worker",
                    signing_key=signing_key,
                    key_id=key_id,
                    scopes=("backup:rewrap",),
                )
                return target.execute(statement, params).fetchone()

        idempotency_key = "rewrap-integration-" + uuid4().hex
        backup_id = "legacy-backup-001"
        source_locator = f"vault/{tenant_id}/legacy-backup-001"
        source_version = "provider-version-immutable-001"
        source_digest = hashlib.sha256(b"synthetic legacy ciphertext").hexdigest()
        source_bytes = 4096
        lease_token = uuid4()
        begin_sql = (
            "SELECT operation_id,state,lease_token,lease_expires_at,receipt "
            "FROM nexora.begin_backup_rewrap(%s,%s,%s,%s,%s,%s,%s,%s)"
        )
        args = (
            idempotency_key, backup_id, source_locator, source_version,
            source_digest, source_bytes, lease_token, 300,
        )

        reserved = runtime_call(begin_sql, args)
        assert reserved[1] == "RESERVED"
        operation_id = reserved[0]
        assert reserved[2] == lease_token

        # A concurrent/retried request with the same identity cannot start a
        # second operation while the first lease is live.
        duplicate = runtime_call(begin_sql, (*args[:6], uuid4(), 300))
        assert duplicate[0] == operation_id
        assert duplicate[1] == "IN_PROGRESS"
        assert duplicate[2] is None

        # An immutable provider object version cannot be replayed under a
        # different ciphertext digest or a new idempotency key.
        with pytest.raises(psycopg.errors.UniqueViolation, match="source version"):
            runtime_call(begin_sql, (
                "rewrap-replay-" + uuid4().hex, backup_id, source_locator,
                source_version, hashlib.sha256(b"changed bytes").hexdigest(),
                source_bytes, uuid4(), 300,
            ))

        # The runtime identity receives EXECUTE-only access to the ledger.
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            runtime_call("SELECT count(*) FROM nexora.backup_rewrap_operations")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            runtime_call("SELECT count(*) FROM nexora.backup_rewrap_events")

        receipt = {
            "tenant_id": str(tenant_id),
            "backup_id": backup_id,
            "source_locator": source_locator,
            "source_version": source_version,
            "source_sha256": source_digest,
            "source_bytes": source_bytes,
            "destination_backup_id": "rewrap-" + operation_id.hex,
            "destination_object_ref": f"nexora/backups/{tenant_id}/rewrap-{operation_id.hex}#version=v2",
            "destination_version_id": "provider-version-v2",
            "destination_sha256": hashlib.sha256(b"synthetic v2 ciphertext").hexdigest(),
            "destination_bytes": 4200,
            "destination_etag": "synthetic-etag-v2",
            "destination_retention_until": (datetime.now(timezone.utc) + timedelta(days=90)).isoformat(),
            "destination_immutable": True,
            "destination_legal_hold": False,
            "manifest_id": "trusted-manifest-001",
            "source_key_id": "legacy-key-001",
            "destination_key_id": "purpose-bound-key-002",
            "plaintext_bytes": 128,
            "plaintext_sha256": hashlib.sha256(b"synthetic plaintext").hexdigest(),
            "approval_ids": ["reviewer-approval-1", "reviewer-approval-2"],
            "completed_at": datetime.now(timezone.utc).isoformat(),
        }
        completed = runtime_call(
            "SELECT nexora.complete_backup_rewrap(%s,%s,%s::jsonb)",
            (operation_id, lease_token, json.dumps(receipt, sort_keys=True)),
        )
        assert completed == (True,)

        replay = runtime_call(begin_sql, (*args[:6], uuid4(), 300))
        assert replay[0] == operation_id
        assert replay[1] == "COMPLETED"
        assert replay[2] is None
        assert replay[4] == receipt

        # Database owner can independently verify the append-only event trail.
        events = target.execute(
            """SELECT event_type FROM nexora.backup_rewrap_events
               WHERE tenant_id=%s AND operation_id=%s ORDER BY event_id""",
            (tenant_id, operation_id),
        ).fetchall()
        assert [row[0] for row in events] == ["RESERVED", "COMPLETED"]

        # A terminal receipt cannot be changed through the function or table.
        with pytest.raises(psycopg.errors.SerializationFailure):
            runtime_call(
                "SELECT nexora.complete_backup_rewrap(%s,%s,%s::jsonb)",
                (operation_id, lease_token, json.dumps(receipt, sort_keys=True)),
            )
    finally:
        if target is not None:
            target.close()
        admin.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname=%s",
            (database_name,),
        )
        admin.execute(sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(database_name)))
        admin.close()
