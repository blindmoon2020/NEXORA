from __future__ import annotations

import base64
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import struct
import time
from urllib.parse import unquote
from uuid import uuid4

import pytest

psycopg = pytest.importorskip("psycopg", reason="PostgreSQL integration dependency is required")
pool_module = pytest.importorskip("psycopg_pool", reason="PostgreSQL pool dependency is required")
boto3 = pytest.importorskip("boto3", reason="S3 integration dependency is required")

from botocore.config import Config
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from nexora.security.identity import (
    AuthenticationBoundary, TenantMembership, VerifiedTokenClaims,
)
from nexora.security.legacy_backup_inventory import (
    InventoryStatus, LegacyBackupInventoryRecord, TrustedBackupManifest, V1_MAGIC,
)
from nexora.security.legacy_backup_rewrap import RecoveryApproval
from nexora.security.legacy_backup_rewrap_service import LegacyBackupRewrapCoordinator
from nexora.security.legacy_backup_rewrap_store import PostgresBackupRewrapReceiptStore
from nexora.security.storage_contracts import DataKey
from nexora.storage.postgres import PostgresTenantDatabase
from nexora.storage.s3_backup_provider import S3BackupConfig, S3BackupProvider
from nexora.storage.migrations import apply_migrations


CONTEXT_MASTER = bytes.fromhex("73" * 32)
CONTEXT_KEY_ID = "rewrap-e2e-v1"
ISSUER = "https://issuer.example"
AUDIENCE = "nexora-api"
SUBJECT = "rewrap-e2e-operator"
BEARER = "synthetic-ci-only-token"


class _Verifier:
    def verify(self, token, *, issuer, audience, now_ts):
        assert token == BEARER
        return VerifiedTokenClaims(
            subject=SUBJECT,
            issuer=issuer,
            audiences=(audience,),
            issued_at=now_ts - 1,
            not_before=now_ts - 1,
            expires_at=now_ts + 3600,
            token_id="rewrap-e2e-session",
        )


class _Memberships:
    def __init__(self, tenant_id):
        self.tenant_id = str(tenant_id)

    def get_membership(self, *, subject, tenant_id):
        if subject != SUBJECT or tenant_id != self.tenant_id:
            return None
        return TenantMembership(
            subject=subject,
            tenant_id=tenant_id,
            roles=frozenset({"backup_operator"}),
            scopes=frozenset({"backup:rewrap"}),
            active=True,
        )


class _NeverRevoked:
    def register_session_and_check(self, **kwargs):
        return False


class _LegacyKMS:
    def __init__(self, key):
        self.key = key

    def decrypt_data_key(self, *, tenant_id, key_id, wrapped_key):
        if (tenant_id, key_id, wrapped_key) != ("tenant-placeholder", "legacy-key-1", b"wrapped-v1"):
            # Tenant IDs are generated per test; validate the stable key metadata here.
            if key_id != "legacy-key-1" or wrapped_key != b"wrapped-v1":
                raise PermissionError("legacy key identity mismatch")
        return self.key


class _PurposeBoundKMS:
    def __init__(self):
        self.keys = {}
        self.generate_calls = 0
        self.unwrap_calls = 0

    def generate_data_key(self, *, tenant_id, purpose, resource_id):
        if purpose != f"backup:{resource_id}" or not tenant_id:
            raise PermissionError("invalid purpose/resource binding")
        self.generate_calls += 1
        key = AESGCM.generate_key(bit_length=256)
        wrapped = f"wrapped-v2-{self.generate_calls}".encode()
        key_id = f"e2e-key-{self.generate_calls}"
        self.keys[(tenant_id, key_id, wrapped, purpose, resource_id)] = key
        return DataKey(key_id, key, wrapped, "AES-256-GCM")

    def decrypt_data_key(self, *, tenant_id, key_id, wrapped_key, purpose, resource_id):
        self.unwrap_calls += 1
        key = self.keys.get((tenant_id, key_id, wrapped_key, purpose, resource_id))
        if key is None:
            raise PermissionError("purpose/resource unwrap binding denied")
        return key


class _InventoryVerifier:
    def verify(self, *, manifest, source_locator, object_version, encrypted_bytes, encrypted_sha256):
        return bool(source_locator and object_version and encrypted_bytes > 0 and len(encrypted_sha256) == 64)


class _ApprovalVerifier:
    def verify(self, *, tenant_id, backup_id, source_locator, object_version, approvals):
        return (
            len(approvals) == 2
            and approvals[0].approver_id != approvals[1].approver_id
            and all(item.scope == "legacy-backup-rewrap" for item in approvals)
            and all(item.approval_id and item.evidence_ref for item in approvals)
        )


class _SimulatedProcessLoss(RuntimeError):
    pass


class _CrashAfterPublishStore:
    """Use the real PostgreSQL ledger but simulate process loss before receipt commit."""

    def __init__(self, delegate):
        self.delegate = delegate

    def begin(self, **kwargs):
        return self.delegate.begin(**kwargs)

    def quarantine(self, **kwargs):
        return self.delegate.quarantine(**kwargs)

    def complete(self, **kwargs):
        raise _SimulatedProcessLoss("worker terminated after object publish, before receipt commit")


def _make_legacy_v1(tenant_id: str, backup_id: str, plaintext: bytes, key: bytes) -> bytes:
    nonce = os.urandom(12)
    header = {
        "version": 1,
        "tenant_id": tenant_id,
        "backup_id": backup_id,
        "key_id": "legacy-key-1",
        "algorithm": "AES-256-GCM",
        "nonce": base64.b64encode(nonce).decode("ascii"),
        "wrapped_data_key": base64.b64encode(b"wrapped-v1").decode("ascii"),
    }
    encoded = json.dumps(header, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ciphertext_and_tag = AESGCM(key).encrypt(nonce, plaintext, V1_MAGIC + encoded)
    return V1_MAGIC + struct.pack(">I", len(encoded)) + encoded + ciphertext_and_tag


@pytest.fixture
def postgres_rewrap_store():
    dsn = os.getenv("NEXORA_TEST_POSTGRES_DSN")
    if not dsn:
        pytest.skip("NEXORA_TEST_POSTGRES_DSN is not configured")

    from psycopg import sql
    from psycopg.conninfo import make_conninfo

    database_name = f"nexora_rewrap_e2e_{uuid4().hex[:12]}"
    login_role = f"nexora_rewrap_ci_{uuid4().hex[:10]}"
    admin = psycopg.connect(dsn, autocommit=True)
    target = None
    pool = None
    database = None
    tenant_id = uuid4()
    tenant_text = str(tenant_id)
    signing_key = hashlib.sha256(CONTEXT_MASTER + tenant_text.encode("utf-8")).digest()

    try:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database_name)))
        isolated_dsn = make_conninfo(dsn, dbname=database_name)
        target = psycopg.connect(isolated_dsn, autocommit=True)
        apply_migrations(target, Path("db/postgresql"))
        target.execute(Path("ops/staging/free/worker-roles.sql").read_text(encoding="utf-8"))
        target.execute(
            sql.SQL("CREATE ROLE {} LOGIN PASSWORD {} NOSUPERUSER NOBYPASSRLS NOINHERIT NOCREATEDB NOCREATEROLE NOREPLICATION")
            .format(sql.Identifier(login_role), sql.Literal("nexora-rewrap-ci-only"))
        )
        target.execute(
            sql.SQL("GRANT nexora_runtime TO {}").format(sql.Identifier(login_role))
        )
        target.execute(
            """INSERT INTO nexora.tenants
               (tenant_id,tenant_key,display_name,territory_code)
               VALUES (%s,%s,'Rewrap end-to-end tenant','DE')""",
            (tenant_id, f"rewrap-e2e-{tenant_id.hex}"),
        )
        target.execute(
            """INSERT INTO nexora_private.tenant_context_keys
               (key_id,tenant_id,secret,active,revoked_at)
               VALUES (%s,%s,%s,true,NULL)""",
            (CONTEXT_KEY_ID, tenant_id, signing_key),
        )

        login_dsn = make_conninfo(
            isolated_dsn, user=login_role, password="nexora-rewrap-ci-only"
        )

        def configure(connection):
            connection.execute("SET ROLE nexora_runtime")
            connection.commit()

        pool = pool_module.ConnectionPool(
            conninfo=login_dsn, min_size=1, max_size=3, timeout=10,
            configure=configure, open=True,
        )
        pool.wait(timeout=15)
        authentication = AuthenticationBoundary(
            verifier=_Verifier(),
            memberships=_Memberships(tenant_id),
            issuer=ISSUER,
            audience=AUDIENCE,
            revocations=_NeverRevoked(),
        )
        database = PostgresTenantDatabase(
            pool=pool,
            authentication=authentication,
            tenant_context_signing_key=CONTEXT_MASTER,
            tenant_context_key_id=CONTEXT_KEY_ID,
        )
        store = PostgresBackupRewrapReceiptStore(database)
        yield {
            "store": store,
            "tenant_id": tenant_text,
            "tenant_uuid": tenant_id,
            "target": target,
        }
    finally:
        if database is not None:
            database.close()
        elif pool is not None:
            pool.close()
        if target is not None:
            target.close()
        admin.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname=%s",
            (database_name,),
        )
        admin.execute(sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(database_name)))
        admin.execute(sql.SQL("REVOKE nexora_runtime FROM {}").format(sql.Identifier(login_role)))
        admin.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(login_role)))
        admin.close()


def test_pg16_and_versioned_s3_recover_publish_before_receipt_crash(postgres_rewrap_store, tmp_path):
    endpoint = os.getenv("NEXORA_S3_ENDPOINT")
    if not endpoint:
        pytest.skip("NEXORA_S3_ENDPOINT is not configured")

    client = boto3.client(
        "s3",
        endpoint_url=endpoint,
        region_name=os.getenv("NEXORA_S3_REGION", "us-east-1"),
        aws_access_key_id=os.environ["NEXORA_S3_ACCESS_KEY_ID"],
        aws_secret_access_key=os.environ["NEXORA_S3_SECRET_ACCESS_KEY"],
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
    )
    bucket = f"nexora-rewrap-e2e-{uuid4().hex[:12]}"
    client.create_bucket(Bucket=bucket, ObjectLockEnabledForBucket=True)
    provider = S3BackupProvider(S3BackupConfig(bucket=bucket), client=client)

    tenant_id = postgres_rewrap_store["tenant_id"]
    backup_id = "legacy-source-001"
    plaintext = b"NEXORA PG16 plus versioned S3 crash-recovery acceptance payload\n" * 64
    legacy_key = AESGCM.generate_key(bit_length=256)
    legacy_bytes = _make_legacy_v1(tenant_id, backup_id, plaintext, legacy_key)
    source_path = tmp_path / "legacy-v1.nxenc"
    source_path.write_bytes(legacy_bytes)
    source_digest = hashlib.sha256(legacy_bytes).hexdigest()
    source_receipt = provider.put_immutable(
        tenant_id=tenant_id,
        backup_id=backup_id,
        source_path=source_path,
        sha256=source_digest,
        retention_until=datetime.now(timezone.utc) + timedelta(days=90),
    )

    manifest = TrustedBackupManifest(
        tenant_id, backup_id, len(plaintext), hashlib.sha256(plaintext).hexdigest(),
        "trusted-e2e-manifest-001",
    )
    inventory = LegacyBackupInventoryRecord(
        source_locator=source_receipt.object_ref,
        object_version=source_receipt.version_id,
        encrypted_bytes=len(legacy_bytes),
        encrypted_sha256=source_digest,
        envelope_version=1,
        tenant_id=tenant_id,
        backup_id=backup_id,
        key_id="legacy-key-1",
        manifest_id=manifest.manifest_id,
        expected_plaintext_bytes=len(plaintext),
        expected_plaintext_sha256=manifest.plaintext_sha256,
        status=InventoryStatus.ELIGIBLE_FOR_REVIEW,
        reason_code="OK",
    )
    approvals = (
        RecoveryApproval("approval-e2e-a", "operator-a", "legacy-backup-rewrap", "evidence-a"),
        RecoveryApproval("approval-e2e-b", "operator-b", "legacy-backup-rewrap", "evidence-b"),
    )
    v2_kms = _PurposeBoundKMS()
    coordinator = LegacyBackupRewrapCoordinator(
        source_storage=provider,
        destination_storage=provider,
        receipt_store=_CrashAfterPublishStore(postgres_rewrap_store["store"]),
        legacy_kms=_LegacyKMS(legacy_key),
        v2_kms=v2_kms,
        inventory_verifier=_InventoryVerifier(),
        approval_verifier=_ApprovalVerifier(),
    )
    idempotency_key = f"rewrap-e2e-{uuid4().hex}"
    first_now = int(time.time())

    with pytest.raises(_SimulatedProcessLoss, match="before receipt commit"):
        coordinator.rewrap(
            tenant_id=tenant_id,
            bearer_token=BEARER,
            now_ts=first_now,
            idempotency_key=idempotency_key,
            source_object_ref=source_receipt.object_ref,
            inventory=inventory,
            trusted_manifest=manifest,
            approvals=approvals,
            retention_until=datetime.now(timezone.utc) + timedelta(days=90),
            lease_seconds=30,
        )

    target = postgres_rewrap_store["target"]
    operation = target.execute(
        """SELECT operation_id,state FROM nexora.backup_rewrap_operations
           WHERE tenant_id=%s AND idempotency_key=%s""",
        (postgres_rewrap_store["tenant_uuid"], idempotency_key),
    ).fetchone()
    assert operation is not None and operation[1] == "RESERVED"
    operation_id = operation[0]
    destination_backup_id = f"rewrap-{operation_id.hex}"
    published = provider.lookup_existing(
        tenant_id=tenant_id, backup_id=destination_backup_id
    )
    assert published is not None

    # Deterministically model lease expiry without sleeping for 30 seconds.
    target.execute(
        """UPDATE nexora.backup_rewrap_operations
              SET lease_expires_at=clock_timestamp()-interval '1 second'
            WHERE tenant_id=%s AND operation_id=%s AND state='RESERVED'""",
        (postgres_rewrap_store["tenant_uuid"], operation_id),
    )

    real_store = postgres_rewrap_store["store"]
    retry = LegacyBackupRewrapCoordinator(
        source_storage=provider,
        destination_storage=provider,
        receipt_store=real_store,
        legacy_kms=_LegacyKMS(legacy_key),
        v2_kms=v2_kms,
        inventory_verifier=_InventoryVerifier(),
        approval_verifier=_ApprovalVerifier(),
    )
    second_now = int(time.time())
    result = retry.rewrap(
        tenant_id=tenant_id,
        bearer_token=BEARER,
        now_ts=second_now,
        idempotency_key=idempotency_key,
        source_object_ref=source_receipt.object_ref,
        inventory=inventory,
        trusted_manifest=manifest,
        approvals=approvals,
        retention_until=datetime.now(timezone.utc) + timedelta(days=90),
        lease_seconds=30,
    )

    assert result["destination_version_id"] == published.version_id
    assert result["destination_sha256"] == published.sha256
    assert result["destination_immutable"] is True
    assert v2_kms.generate_calls == 1
    assert v2_kms.unwrap_calls == 1

    completed = real_store.begin(
        tenant_id=tenant_id,
        bearer_token=BEARER,
        now_ts=int(time.time()),
        idempotency_key=idempotency_key,
        backup_id=backup_id,
        source_locator=source_receipt.object_ref,
        source_version=source_receipt.version_id,
        source_sha256=source_digest,
        source_bytes=len(legacy_bytes),
        lease_seconds=30,
    )
    assert completed.state == "COMPLETED"
    assert completed.receipt == result

    rows = target.execute(
        """SELECT count(*) FROM nexora.backup_rewrap_operations
           WHERE tenant_id=%s AND operation_id=%s AND state='COMPLETED' AND receipt IS NOT NULL""",
        (postgres_rewrap_store["tenant_uuid"], operation_id),
    ).fetchone()[0]
    assert rows == 1
    events = target.execute(
        """SELECT event_type FROM nexora.backup_rewrap_events
           WHERE tenant_id=%s AND operation_id=%s ORDER BY event_id""",
        (postgres_rewrap_store["tenant_uuid"], operation_id),
    ).fetchall()
    assert [row[0] for row in events] == ["RESERVED", "LEASE_TAKEOVER", "COMPLETED"]

    destination_key = unquote(published.object_ref.rsplit("#version=", 1)[0])
    versions = client.list_object_versions(Bucket=bucket, Prefix=destination_key)
    matching_versions = [
        item for item in versions.get("Versions", [])
        if item.get("Key") == destination_key
    ]
    assert len(matching_versions) == 1
    assert matching_versions[0]["VersionId"] == published.version_id
