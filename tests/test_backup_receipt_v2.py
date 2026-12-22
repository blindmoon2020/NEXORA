from __future__ import annotations

from datetime import datetime, timedelta, timezone
from dataclasses import replace
import hashlib
from pathlib import Path
from io import BytesIO

import pytest

from nexora.storage.backup_provider import BackupArtifactManifest, BackupStorageError
from nexora.storage.backup_receipt_v2 import (
    BackupObjectReceiptV2,
    BackupRetentionEvidence,
    LegalHoldState,
    RetentionEvidenceKind,
    RetentionEvidenceScope,
    S3BackupReceiptCompatibilityAdapter,
    new_object_id,
    validate_download_receipt_v2,
    validate_upload_receipt_v2,
)


NOW = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def manifest(data: bytes) -> BackupArtifactManifest:
    return BackupArtifactManifest(
        tenant_id="tenant-a", backup_id="backup-001", created_at=NOW,
        artifact_format="pg_dump-custom", encryption_algorithm="AES-256-GCM",
        key_id="test-key-ref", plaintext_sha256=digest(b"plain"),
        plaintext_bytes=5, encrypted_sha256=digest(data), encrypted_bytes=len(data),
        schema_version=1,
    )


def evidence(*, kind=RetentionEvidenceKind.OBJECT_ENFORCED, scope=RetentionEvidenceScope.OBJECT):
    return BackupRetentionEvidence(
        kind=kind, scope=scope, observed_at=NOW,
        retention_until=NOW + timedelta(days=90),
        policy_sha256=(digest(b"policy") if kind is RetentionEvidenceKind.PREFIX_POLICY_OBSERVED else None),
        enforcement_mode=("object-lock" if kind is RetentionEvidenceKind.OBJECT_ENFORCED else None),
        legal_hold=LegalHoldState.ENABLED,
    )


def receipt(data: bytes, **overrides) -> BackupObjectReceiptV2:
    values = dict(
        tenant_id="tenant-a", backup_id="backup-001", object_id=new_object_id(),
        object_locator="opaque/provider/object", provider_id="future-s3-compatible",
        provider_version_id=None, generation_token=None,
        content_sha256=digest(data), size_bytes=len(data), retention=evidence(),
    )
    values.update(overrides)
    return BackupObjectReceiptV2(**values)


def test_v2_receipt_accepts_provider_without_version_ids():
    item = receipt(b"encrypted")
    assert item.contract_version == 2
    assert item.provider_version_id is None
    assert item.generation_token is None


def test_v2_receipt_rejects_empty_or_non_normalized_optional_version_ids():
    for value in ("", " v1", "v1 "):
        with pytest.raises(ValueError):
            receipt(b"encrypted", provider_version_id=value)


def test_v2_receipt_requires_canonical_object_uuid():
    with pytest.raises(ValueError, match="object_id"):
        receipt(b"encrypted", object_id="not-a-uuid")


def test_v2_receipt_rejects_boolean_or_invalid_size():
    for size in (True, 0, -1, 1.5, "12", None):
        with pytest.raises(ValueError, match="size_bytes"):
            receipt(b"encrypted", size_bytes=size)


def test_v2_upload_accepts_exact_object_retention_without_provider_version():
    data = b"encrypted"
    item = receipt(data)
    validate_upload_receipt_v2(
        manifest(data), item, now=NOW,
        requested_retention_until=NOW + timedelta(days=30),
    )


def test_prefix_policy_observation_is_not_object_level_worm_evidence():
    data = b"encrypted"
    prefix_evidence = BackupRetentionEvidence(
        kind=RetentionEvidenceKind.PREFIX_POLICY_OBSERVED,
        scope=RetentionEvidenceScope.PREFIX, observed_at=NOW,
        retention_until=NOW + timedelta(days=90), policy_sha256=digest(b"policy"),
    )
    with pytest.raises(BackupStorageError, match="object-level"):
        validate_upload_receipt_v2(
            manifest(data), receipt(data, retention=prefix_evidence), now=NOW,
            requested_retention_until=NOW + timedelta(days=30),
        )


def test_unknown_or_client_declared_retention_fails_closed():
    data = b"encrypted"
    for kind, scope in (
        (RetentionEvidenceKind.CLIENT_DECLARED, RetentionEvidenceScope.NONE),
        (RetentionEvidenceKind.UNKNOWN, RetentionEvidenceScope.NONE),
        (RetentionEvidenceKind.UNSUPPORTED, RetentionEvidenceScope.NONE),
    ):
        unknown = BackupRetentionEvidence(kind=kind, scope=scope, observed_at=NOW)
        with pytest.raises(BackupStorageError):
            validate_upload_receipt_v2(
                manifest(data), receipt(data, retention=unknown), now=NOW,
                requested_retention_until=NOW + timedelta(days=30),
            )


def test_v2_upload_rejects_wrong_tenant_backup_digest_and_size():
    data = b"encrypted"
    expected = manifest(data)
    cases = (
        receipt(data, tenant_id="tenant-b"),
        receipt(data, backup_id="other-backup"),
        receipt(data, content_sha256="0" * 64),
        receipt(data, size_bytes=len(data) + 1),
    )
    for item in cases:
        with pytest.raises(BackupStorageError):
            validate_upload_receipt_v2(
                expected, item, now=NOW,
                requested_retention_until=NOW + timedelta(days=30),
            )


def test_v2_upload_requires_legal_hold_when_requested():
    data = b"encrypted"
    item = receipt(data, retention=BackupRetentionEvidence(
        kind=RetentionEvidenceKind.OBJECT_ENFORCED, scope=RetentionEvidenceScope.OBJECT,
        observed_at=NOW, retention_until=NOW + timedelta(days=90),
        enforcement_mode="object-lock", legal_hold=LegalHoldState.UNSUPPORTED,
    ))
    with pytest.raises(BackupStorageError, match="legal hold"):
        validate_upload_receipt_v2(
            manifest(data), item, now=NOW,
            requested_retention_until=NOW + timedelta(days=30), require_legal_hold=True,
        )


def test_v2_download_checks_tenant_object_and_actual_bytes(tmp_path: Path):
    data = b"encrypted"
    item = receipt(data)
    target = tmp_path / "restore.enc"
    target.write_bytes(data)
    validate_download_receipt_v2(
        tenant_id=item.tenant_id, object_id=item.object_id,
        expected_sha256=digest(data), expected_size_bytes=len(data),
        receipt=item, destination_path=target,
    )


def test_v2_download_rejects_tampered_bytes_even_if_receipt_matches(tmp_path: Path):
    data = b"encrypted"
    item = receipt(data)
    target = tmp_path / "restore.enc"
    target.write_bytes(data + b"tampered")
    with pytest.raises(BackupStorageError, match="downloaded bytes"):
        validate_download_receipt_v2(
            tenant_id=item.tenant_id, object_id=item.object_id,
            expected_sha256=digest(data), expected_size_bytes=len(data),
            receipt=item, destination_path=target,
        )


class FakeS3:
    def __init__(self):
        self.objects = {}

    def put_object(self, *, Bucket, Key, Body, Metadata, ContentLength,
                   ObjectLockMode, ObjectLockRetainUntilDate, IfNoneMatch):
        if IfNoneMatch == "*" and (Bucket, Key) in self.objects:
            raise RuntimeError("PreconditionFailed")
        version = "s3-version-1"
        self.objects[(Bucket, Key)] = {
            "body": Body.read(), "metadata": Metadata, "length": ContentLength,
            "mode": ObjectLockMode, "retain": ObjectLockRetainUntilDate,
        }
        return {"VersionId": version}

    def head_object(self, *, Bucket, Key, VersionId):
        item = self.objects[(Bucket, Key)]
        return {
            "VersionId": VersionId, "ETag": '"etag-v1"',
            "ContentLength": item["length"], "Metadata": item["metadata"],
            "ObjectLockMode": item["mode"],
            "ObjectLockRetainUntilDate": item["retain"],
        }

    def get_object(self, *, Bucket, Key, VersionId):
        return {"Body": BytesIO(self.objects[(Bucket, Key)]["body"])}

    def put_object_legal_hold(self, **kwargs):
        return {}

    def get_object_legal_hold(self, **kwargs):
        return {"LegalHold": {"Status": "ON"}}


def test_s3_v1_provider_remains_compatible_through_v2_facade(tmp_path: Path):
    from nexora.storage.s3_backup_provider import S3BackupConfig, S3BackupProvider

    data = b"encrypted s3 backup"
    source = tmp_path / "source.enc"
    source.write_bytes(data)
    provider = S3BackupProvider(S3BackupConfig(bucket="nexora-test"), client=FakeS3())
    facade = S3BackupReceiptCompatibilityAdapter(provider)
    uploaded = facade.put_immutable(
        tenant_id="tenant-a", backup_id="backup-001", source_path=source,
        sha256=digest(data), retention_until=NOW + timedelta(days=30), legal_hold=True,
    )
    assert uploaded.contract_version == 2
    assert uploaded.provider_id == "s3"
    assert uploaded.provider_version_id == "s3-version-1"
    assert uploaded.object_id

    restored = tmp_path / "restored.enc"
    downloaded = facade.download(
        tenant_id="tenant-a", receipt=uploaded, destination_path=restored
    )
    assert downloaded.object_id == uploaded.object_id
    assert downloaded.provider_version_id == uploaded.provider_version_id
    assert restored.read_bytes() == data


def test_s3_compatibility_rejects_cross_tenant_v2_receipt(tmp_path: Path):
    from nexora.storage.s3_backup_provider import S3BackupConfig, S3BackupProvider

    provider = S3BackupProvider(S3BackupConfig(bucket="nexora-test"), client=FakeS3())
    facade = S3BackupReceiptCompatibilityAdapter(provider)
    item = receipt(b"encrypted", provider_id="s3", provider_version_id="v1")
    with pytest.raises(BackupStorageError, match="tenant"):
        facade.download(
            tenant_id="tenant-b", receipt=item,
            destination_path=tmp_path / "cross-tenant.enc",
        )



def test_v2_contract_version_must_be_an_integer_two():
    for value in (True, 2.0, "2", 3):
        with pytest.raises(ValueError, match="contract_version"):
            receipt(b"encrypted", contract_version=value)


def test_s3_compatibility_rejects_locator_tampering_before_download(tmp_path: Path):
    from nexora.storage.s3_backup_provider import S3BackupConfig, S3BackupProvider

    data = b"encrypted s3 backup"
    source = tmp_path / "source.enc"
    source.write_bytes(data)
    provider = S3BackupProvider(S3BackupConfig(bucket="nexora-test"), client=FakeS3())
    facade = S3BackupReceiptCompatibilityAdapter(provider)
    uploaded = facade.put_immutable(
        tenant_id="tenant-a", backup_id="backup-001", source_path=source,
        sha256=digest(data), retention_until=NOW + timedelta(days=30),
    )
    tampered = replace(uploaded, object_locator="nexora/backups/tenant-a/other-backup.nxenc")
    with pytest.raises(BackupStorageError, match="identity does not match"):
        facade.download(
            tenant_id="tenant-a", receipt=tampered,
            destination_path=tmp_path / "tampered.enc",
        )


def test_generation_token_is_not_treated_as_a_provider_version():
    item = receipt(
        b"encrypted", provider_version_id=None, generation_token="opaque-etag-token"
    )
    assert item.provider_version_id is None
    assert item.generation_token == "opaque-etag-token"


def test_legacy_false_legal_hold_is_not_promoted_to_disabled_evidence():
    from nexora.storage.backup_provider import BackupObjectReceipt
    from nexora.storage.backup_receipt_v2 import from_legacy_s3_receipt

    legacy = BackupObjectReceipt(
        tenant_id="tenant-a", backup_id="backup-001",
        object_ref="nexora/backups/tenant-a/backup-001.nxenc#version=v1",
        version_id="v1", etag="opaque-etag", sha256=digest(b"encrypted"),
        size_bytes=len(b"encrypted"), retention_until=NOW + timedelta(days=30),
        immutable=True, legal_hold=False,
    )
    converted = from_legacy_s3_receipt(legacy, observed_at=NOW)
    assert converted.retention.legal_hold is LegalHoldState.UNKNOWN
