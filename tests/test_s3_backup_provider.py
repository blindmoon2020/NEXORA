from __future__ import annotations

from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
import os

import pytest

from nexora.storage.s3_backup_provider import S3BackupConfig, S3BackupProvider
from nexora.storage.backup_provider import BackupStorageError, validate_download_receipt


class FakeNotFound(Exception):
    response = {"Error": {"Code": "NoSuchKey"}, "ResponseMetadata": {"HTTPStatusCode": 404}}


class FakeS3:
    def __init__(self):
        self.objects = {}

    def put_object(self, *, Bucket, Key, Body, Metadata, ContentLength,
                   ObjectLockMode, ObjectLockRetainUntilDate, IfNoneMatch):
        if IfNoneMatch == "*" and any(b == Bucket and k == Key for b, k, _ in self.objects):
            raise RuntimeError("PreconditionFailed")
        version = "v-001"
        self.objects[(Bucket, Key, version)] = {
            "body": Body.read(), "metadata": Metadata, "length": ContentLength,
            "mode": ObjectLockMode, "retain": ObjectLockRetainUntilDate,
            "etag": '"fake-etag"',
        }
        return {"VersionId": version}

    def head_object(self, *, Bucket, Key, VersionId=None):
        if VersionId is None:
            matches = [v for (b, k, v) in self.objects if b == Bucket and k == Key]
            if not matches:
                raise FakeNotFound((Bucket, Key))
            VersionId = matches[-1]
        item = self.objects[(Bucket, Key, VersionId)]
        return {
            "VersionId": VersionId, "ETag": item["etag"],
            "ContentLength": item["length"], "Metadata": item["metadata"],
            "ObjectLockMode": item["mode"],
            "ObjectLockRetainUntilDate": item["retain"],
        }

    def get_object(self, *, Bucket, Key, VersionId):
        return {"Body": BytesIO(self.objects[(Bucket, Key, VersionId)]["body"])}

    def put_object_legal_hold(self, **kwargs):
        return {}

    def get_object_legal_hold(self, **kwargs):
        return {"LegalHold": {"Status": "ON"}}


def test_s3_provider_upload_download_and_receipt_verification(tmp_path: Path):
    payload = b"encrypted synthetic database backup"
    source = tmp_path / "source.nxenc"
    source.write_bytes(payload)
    client = FakeS3()
    provider = S3BackupProvider(S3BackupConfig(bucket="nexora-test"), client=client)
    import hashlib
    digest = hashlib.sha256(payload).hexdigest()
    retention = datetime.now(timezone.utc) + timedelta(days=30)

    uploaded = provider.put_immutable(
        tenant_id="tenant-a", backup_id="backup-001", source_path=source,
        sha256=digest, retention_until=retention, legal_hold=True,
    )
    assert uploaded.tenant_id == "tenant-a"
    assert uploaded.backup_id == "backup-001"
    assert uploaded.immutable is True
    assert uploaded.legal_hold is True

    restored = tmp_path / "restored.nxenc"
    downloaded = provider.download(
        tenant_id="tenant-a", object_ref=uploaded.object_ref, destination_path=restored
    )
    validate_download_receipt(
        tenant_id="tenant-a", object_ref=uploaded.object_ref,
        expected_sha256=digest, expected_size_bytes=len(payload),
        receipt=downloaded, destination_path=restored,
    )
    assert restored.read_bytes() == payload
    # POSIX permission bits are meaningful on Unix. On Windows, mkstemp files
    # inherit the ACL of the destination directory and chmod does not provide
    # equivalent per-user ACL enforcement.
    if os.name != "nt":
        assert restored.stat().st_mode & 0o777 == 0o600


def test_s3_provider_rejects_cross_tenant_object_reference(tmp_path: Path):
    provider = S3BackupProvider(S3BackupConfig(bucket="nexora-test"), client=FakeS3())
    with pytest.raises(BackupStorageError, match="outside the authorized tenant"):
        provider.download(
            tenant_id="tenant-b",
            object_ref="nexora/backups/tenant-a/backup-001.nxenc#version=v-001",
            destination_path=tmp_path / "cross-tenant.nxenc",
        )


def test_s3_provider_rejects_source_digest_mismatch(tmp_path: Path):
    source = tmp_path / "source.nxenc"
    source.write_bytes(b"payload")
    provider = S3BackupProvider(S3BackupConfig(bucket="nexora-test"), client=FakeS3())
    with pytest.raises(BackupStorageError, match="do not match"):
        provider.put_immutable(
            tenant_id="tenant-a", backup_id="backup-001", source_path=source,
            sha256="0" * 64, retention_until=datetime.now(timezone.utc) + timedelta(days=1),
        )


def test_s3_provider_rejects_unsafe_tenant_and_backup_ids(tmp_path: Path):
    source = tmp_path / "source.nxenc"
    source.write_bytes(b"payload")
    provider = S3BackupProvider(S3BackupConfig(bucket="nexora-test"), client=FakeS3())
    with pytest.raises(ValueError, match="safe"):
        provider.put_immutable(
            tenant_id="../tenant-b", backup_id="backup-001", source_path=source,
            sha256="0" * 64, retention_until=datetime.now(timezone.utc) + timedelta(days=1),
        )


def test_s3_provider_uses_conditional_create_to_prevent_backup_overwrite(tmp_path: Path):
    payload = b"encrypted synthetic database backup"
    source = tmp_path / "source.nxenc"
    source.write_bytes(payload)
    client = FakeS3()
    provider = S3BackupProvider(S3BackupConfig(bucket="nexora-test"), client=client)
    import hashlib
    kwargs = dict(
        tenant_id="tenant-a", backup_id="backup-once", source_path=source,
        sha256=hashlib.sha256(payload).hexdigest(),
        retention_until=datetime.now(timezone.utc) + timedelta(days=30),
    )
    provider.put_immutable(**kwargs)
    with pytest.raises(BackupStorageError, match="upload or evidence verification failed"):
        provider.put_immutable(**kwargs)
    assert len(client.objects) == 1


@pytest.mark.parametrize("endpoint", [
    "http://object-store.example",
    "https://user:password@object-store.example",
    "https://object-store.example/path?token=secret",
    "https://object-store.example/#fragment",
])
def test_s3_endpoint_rejects_insecure_or_ambiguous_urls(endpoint: str):
    from nexora.storage.s3_backup_provider import _validate_endpoint

    with pytest.raises(ValueError):
        _validate_endpoint(endpoint)


def test_s3_endpoint_requires_explicit_opt_in_for_local_http():
    from nexora.storage.s3_backup_provider import _validate_endpoint

    with pytest.raises(ValueError, match="HTTPS"):
        _validate_endpoint("http://127.0.0.1:8333")
    assert _validate_endpoint("http://127.0.0.1:8333", allow_insecure=True) == "http://127.0.0.1:8333"
    with pytest.raises(ValueError, match="loopback"):
        _validate_endpoint("http://object-store.example", allow_insecure=True)


def test_s3_endpoint_accepts_https_and_normalizes_trailing_slash():
    from nexora.storage.s3_backup_provider import _validate_endpoint

    assert _validate_endpoint("https://objects.example/") == "https://objects.example"


def test_s3_upload_uses_hashed_snapshot_when_source_mutates_before_upload(tmp_path: Path):
    import hashlib

    original = b"immutable snapshot payload"
    source = tmp_path / "source.nxenc"
    source.write_bytes(original)

    class MutatingFakeS3(FakeS3):
        def put_object(self, **kwargs):
            # Simulate a concurrent writer after the provider has snapshotted
            # and hashed the source, but before the SDK consumes the body.
            source.write_bytes(b"attacker changed source after hash")
            return super().put_object(**kwargs)

    client = MutatingFakeS3()
    provider = S3BackupProvider(S3BackupConfig(bucket="nexora-test"), client=client)
    digest = hashlib.sha256(original).hexdigest()
    receipt = provider.put_immutable(
        tenant_id="tenant-a", backup_id="snapshot-race",
        source_path=source, sha256=digest,
        retention_until=datetime.now(timezone.utc) + timedelta(days=30),
    )

    stored = client.objects[("nexora-test", "nexora/backups/tenant-a/snapshot-race.nxenc", "v-001")]
    assert stored["body"] == original
    assert stored["metadata"]["nexora-sha256"] == digest
    assert receipt.sha256 == hashlib.sha256(stored["body"]).hexdigest()
    assert source.read_bytes() != stored["body"]


def test_s3_provider_reconciles_previously_published_deterministic_object(tmp_path: Path):
    import hashlib

    payload = b"encrypted rewrap output"
    source = tmp_path / "source.nxenc"
    source.write_bytes(payload)
    client = FakeS3()
    provider = S3BackupProvider(S3BackupConfig(bucket="nexora-test"), client=client)
    digest = hashlib.sha256(payload).hexdigest()
    retention = datetime.now(timezone.utc) + timedelta(days=30)
    first = provider.put_immutable(
        tenant_id="tenant-a", backup_id="rewrap-operation-001",
        source_path=source, sha256=digest, retention_until=retention,
    )
    recovered = provider.get_existing(
        tenant_id="tenant-a", backup_id="rewrap-operation-001",
        expected_sha256=digest, expected_size_bytes=len(payload),
    )
    assert recovered.object_ref == first.object_ref
    assert recovered.version_id == first.version_id
    assert recovered.sha256 == digest
    assert recovered.immutable is True
    assert len(client.objects) == 1


def test_s3_provider_reconciliation_rejects_digest_or_identity_mismatch(tmp_path: Path):
    import hashlib

    payload = b"encrypted rewrap output"
    source = tmp_path / "source.nxenc"
    source.write_bytes(payload)
    client = FakeS3()
    provider = S3BackupProvider(S3BackupConfig(bucket="nexora-test"), client=client)
    provider.put_immutable(
        tenant_id="tenant-a", backup_id="rewrap-operation-002",
        source_path=source, sha256=hashlib.sha256(payload).hexdigest(),
        retention_until=datetime.now(timezone.utc) + timedelta(days=30),
    )
    with pytest.raises(BackupStorageError, match="does not match"):
        provider.get_existing(
            tenant_id="tenant-a", backup_id="rewrap-operation-002",
            expected_sha256="0" * 64, expected_size_bytes=len(payload),
        )


def test_s3_provider_lookup_existing_returns_none_for_missing_deterministic_object():
    provider = S3BackupProvider(S3BackupConfig(bucket="nexora-test"), client=FakeS3())
    assert provider.lookup_existing(
        tenant_id="tenant-a", backup_id="rewrap-not-yet-published"
    ) is None


def test_s3_provider_lookup_existing_returns_immutable_versioned_receipt(tmp_path: Path):
    import hashlib

    payload = b"existing encrypted v2 backup"
    source = tmp_path / "source.nxenc"
    source.write_bytes(payload)
    client = FakeS3()
    provider = S3BackupProvider(S3BackupConfig(bucket="nexora-test"), client=client)
    digest = hashlib.sha256(payload).hexdigest()
    published = provider.put_immutable(
        tenant_id="tenant-a", backup_id="rewrap-existing",
        source_path=source, sha256=digest,
        retention_until=datetime.now(timezone.utc) + timedelta(days=30),
    )
    recovered = provider.lookup_existing(
        tenant_id="tenant-a", backup_id="rewrap-existing"
    )
    assert recovered is not None
    assert recovered.object_ref == published.object_ref
    assert recovered.version_id == published.version_id
    assert recovered.sha256 == digest
    assert recovered.immutable is True
    assert len(client.objects) == 1
