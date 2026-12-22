from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
from pathlib import Path

import pytest

from nexora.storage.backup_provider import (
    BackupArtifactManifest,
    BackupObjectReceipt,
    BackupStorageError,
    validate_download_receipt,
    validate_upload_receipt,
)


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def manifest(data: bytes) -> BackupArtifactManifest:
    return BackupArtifactManifest(
        tenant_id="tenant-a",
        backup_id="backup-001",
        created_at=datetime.now(timezone.utc),
        artifact_format="pg_dump-custom",
        encryption_algorithm="AES-256-GCM",
        key_id="kms-key-ref",
        plaintext_sha256=digest(b"synthetic plaintext"),
        plaintext_bytes=len(b"synthetic plaintext"),
        encrypted_sha256=digest(data),
        encrypted_bytes=len(data),
        schema_version=1,
    )


def receipt(data: bytes, **overrides) -> BackupObjectReceipt:
    values = dict(
        tenant_id="tenant-a",
        backup_id="backup-001",
        object_ref="opaque/object/ref",
        version_id="version-1",
        etag="provider-etag",
        sha256=digest(data),
        size_bytes=len(data),
        retention_until=datetime.now(timezone.utc) + timedelta(days=30),
        immutable=True,
        legal_hold=False,
    )
    values.update(overrides)
    return BackupObjectReceipt(**values)


def test_upload_receipt_accepts_matching_immutable_retained_object():
    data = b"synthetic encrypted backup"
    now = datetime.now(timezone.utc)
    retention = now + timedelta(days=30)
    validate_upload_receipt(
        manifest(data), receipt(data, retention_until=retention), now=now,
        requested_retention_until=retention,
    )


@pytest.mark.parametrize(
    "overrides, message",
    [
        ({"tenant_id": "tenant-b"}, "identity mismatch"),
        ({"backup_id": "backup-other"}, "identity mismatch"),
        ({"sha256": "0" * 64}, "digest or size"),
        ({"size_bytes": 1}, "digest or size"),
        ({"immutable": False}, "immutable retention"),
        ({"retention_until": datetime.now(timezone.utc) - timedelta(seconds=1)}, "expired"),
    ],
)
def test_upload_receipt_rejects_untrusted_provider_evidence(overrides, message):
    data = b"synthetic encrypted backup"
    with pytest.raises(BackupStorageError, match=message):
        validate_upload_receipt(
            manifest(data), receipt(data, **overrides), now=datetime.now(timezone.utc),
            requested_retention_until=datetime.now(timezone.utc) + timedelta(days=30),
        )


def test_download_receipt_verifies_identity_digest_size_and_actual_bytes(tmp_path: Path):
    data = b"synthetic encrypted backup"
    target = tmp_path / "download.enc"
    target.write_bytes(data)
    validate_download_receipt(
        tenant_id="tenant-a",
        object_ref="opaque/object/ref",
        expected_sha256=digest(data),
        expected_size_bytes=len(data),
        receipt=receipt(data),
        destination_path=target,
    )


@pytest.mark.parametrize(
    "tenant_id, object_ref, message",
    [
        ("tenant-b", "opaque/object/ref", "identity mismatch"),
        ("tenant-a", "other/ref", "identity mismatch"),
    ],
)
def test_download_rejects_cross_tenant_or_wrong_object(tenant_id, object_ref, message, tmp_path):
    data = b"synthetic encrypted backup"
    target = tmp_path / "download.enc"
    target.write_bytes(data)
    with pytest.raises(BackupStorageError, match=message):
        validate_download_receipt(
            tenant_id=tenant_id,
            object_ref=object_ref,
            expected_sha256=digest(data),
            expected_size_bytes=len(data),
            receipt=receipt(data),
            destination_path=target,
        )


def test_download_rejects_modified_bytes_even_if_provider_receipt_claims_expected_digest(tmp_path):
    data = b"synthetic encrypted backup"
    target = tmp_path / "download.enc"
    target.write_bytes(data + b"tampered")
    with pytest.raises(BackupStorageError, match="downloaded bytes failed"):
        validate_download_receipt(
            tenant_id="tenant-a",
            object_ref="opaque/object/ref",
            expected_sha256=digest(data),
            expected_size_bytes=len(data),
            receipt=receipt(data),
            destination_path=target,
        )


def test_download_rejects_missing_artifact(tmp_path):
    data = b"synthetic encrypted backup"
    with pytest.raises(BackupStorageError, match="did not create"):
        validate_download_receipt(
            tenant_id="tenant-a",
            object_ref="opaque/object/ref",
            expected_sha256=digest(data),
            expected_size_bytes=len(data),
            receipt=receipt(data),
            destination_path=tmp_path / "missing.enc",
        )


def test_upload_receipt_rejects_retention_shorter_than_requested():
    data = b"synthetic encrypted backup"
    now = datetime.now(timezone.utc)
    requested = now + timedelta(days=365)
    provider_receipt = receipt(data, retention_until=now + timedelta(days=30))
    with pytest.raises(BackupStorageError, match="shorter than requested"):
        validate_upload_receipt(
            manifest(data), provider_receipt, now=now,
            requested_retention_until=requested,
        )


def test_upload_receipt_requires_legal_hold_when_policy_requests_it():
    data = b"synthetic encrypted backup"
    now = datetime.now(timezone.utc)
    retention = now + timedelta(days=365)
    provider_receipt = receipt(data, retention_until=retention, legal_hold=False)
    with pytest.raises(BackupStorageError, match="required legal hold"):
        validate_upload_receipt(
            manifest(data), provider_receipt, now=now,
            requested_retention_until=retention, require_legal_hold=True,
        )


def test_backup_manifest_rejects_unsupported_or_unencrypted_algorithm():
    data = b"synthetic encrypted backup"
    item = manifest(data)
    with pytest.raises(ValueError, match="AES-256-GCM"):
        BackupArtifactManifest(
            tenant_id=item.tenant_id, backup_id=item.backup_id, created_at=item.created_at,
            artifact_format=item.artifact_format, encryption_algorithm="none",
            key_id=item.key_id, plaintext_sha256=item.plaintext_sha256,
            plaintext_bytes=item.plaintext_bytes,
            encrypted_sha256=item.encrypted_sha256, encrypted_bytes=item.encrypted_bytes,
            schema_version=item.schema_version,
        )


@pytest.mark.parametrize("plaintext_bytes", [0, -1, True, False, 1.5, "12", None])
def test_backup_manifest_rejects_invalid_plaintext_size(plaintext_bytes):
    item = manifest(b"synthetic encrypted backup")
    with pytest.raises(ValueError, match="plaintext_bytes must be a positive integer"):
        BackupArtifactManifest(
            tenant_id=item.tenant_id,
            backup_id=item.backup_id,
            created_at=item.created_at,
            artifact_format=item.artifact_format,
            encryption_algorithm=item.encryption_algorithm,
            key_id=item.key_id,
            plaintext_sha256=item.plaintext_sha256,
            plaintext_bytes=plaintext_bytes,
            encrypted_sha256=item.encrypted_sha256,
            encrypted_bytes=item.encrypted_bytes,
            schema_version=item.schema_version,
        )
