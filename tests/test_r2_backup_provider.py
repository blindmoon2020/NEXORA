from __future__ import annotations

from datetime import datetime, timedelta, timezone
from io import BytesIO
import hashlib
from pathlib import Path

import pytest

from nexora.storage.backup_provider import BackupStorageError
from nexora.storage.backup_receipt_v2 import (
    LegalHoldState,
    RetentionEvidenceKind,
    new_object_id,
    validate_upload_receipt_v2,
)
from nexora.storage.r2_backup_provider import (
    CloudflareR2BackupProvider,
    R2BackupConfig,
)

ACCOUNT = "0123456789abcdef0123456789abcdef"
BUCKET = "nexora-test"
ENDPOINT = "http://127.0.0.1:8787/cdn-cgi/local/r2/s3"
NOW = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class FakeR2:
    def __init__(self):
        self.objects = {}

    def put_object(self, *, Bucket, Key, Body, ContentLength, Metadata, IfNoneMatch):
        assert IfNoneMatch == "*"
        identity = (Bucket, Key)
        if identity in self.objects:
            raise RuntimeError("PreconditionFailed")
        data = Body.read()
        assert len(data) == ContentLength
        self.objects[identity] = {
            "body": data,
            "metadata": dict(Metadata),
            "length": ContentLength,
            "etag": '"r2-generation-1"',
            "created": NOW,
        }
        return {"ETag": '"r2-generation-1"'}

    def head_object(self, *, Bucket, Key):
        item = self.objects[(Bucket, Key)]
        return {
            "Metadata": dict(item["metadata"]),
            "ContentLength": item["length"],
            "ETag": item["etag"],
            "LastModified": item["created"],
        }

    def get_object(self, *, Bucket, Key, IfMatch):
        item = self.objects[(Bucket, Key)]
        if IfMatch != item["etag"]:
            raise RuntimeError("PreconditionFailed")
        return {"Body": BytesIO(item["body"])}


def provider(client=None, **kwargs):
    config = R2BackupConfig(
        account_id=ACCOUNT,
        bucket=BUCKET,
        endpoint_url=ENDPOINT,
        allow_local_http=True,
        **kwargs,
    )
    return CloudflareR2BackupProvider(config, client=client or FakeR2())


def test_r2_create_only_upload_and_download_roundtrip(tmp_path: Path):
    data = b"encrypted backup fixture"
    source = tmp_path / "source.enc"
    source.write_bytes(data)
    client = FakeR2()
    adapter = provider(client)

    uploaded = adapter.put_backup(
        tenant_id="tenant-a", backup_id="backup-001",
        source_path=source, sha256=digest(data),
        retention_seconds=30 * 86400, now=NOW,
    )
    assert uploaded.provider_id == "cloudflare-r2"
    assert uploaded.provider_version_id is None
    assert uploaded.generation_token.startswith('r2-etag:"r2-generation-1";object-id:')
    assert uploaded.generation_token.endswith(uploaded.object_id)
    assert uploaded.retention.kind is RetentionEvidenceKind.UNKNOWN
    assert uploaded.retention.legal_hold is LegalHoldState.UNSUPPORTED

    destination = tmp_path / "restored.enc"
    downloaded = adapter.download(
        tenant_id="tenant-a", receipt=uploaded, destination_path=destination
    )
    assert downloaded.object_id == uploaded.object_id
    assert destination.read_bytes() == data


def test_r2_prefix_policy_is_not_accepted_as_object_level_worm(tmp_path: Path):
    data = b"encrypted backup fixture"
    source = tmp_path / "source.enc"
    source.write_bytes(data)
    item = provider().put_backup(
        tenant_id="tenant-a", backup_id="backup-001",
        source_path=source, sha256=digest(data),
        retention_seconds=30 * 86400, now=NOW,
    )
    from nexora.storage.backup_provider import BackupArtifactManifest

    manifest = BackupArtifactManifest(
        tenant_id="tenant-a", backup_id="backup-001", created_at=NOW,
        artifact_format="pg_dump-custom", encryption_algorithm="AES-256-GCM",
        key_id="test-key", plaintext_sha256=digest(b"plain"), plaintext_bytes=5,
        encrypted_sha256=digest(data), encrypted_bytes=len(data), schema_version=1,
    )
    with pytest.raises(BackupStorageError, match="object-level"):
        validate_upload_receipt_v2(
            manifest, item, now=NOW,
            requested_retention_until=NOW + timedelta(days=30),
        )



def test_r2_control_plane_observation_remains_prefix_scoped(tmp_path: Path):
    from types import SimpleNamespace

    data = b"encrypted backup fixture"
    source = tmp_path / "source.enc"
    source.write_bytes(data)

    class PrefixVerifier:
        account_id = ACCOUNT
        bucket = BUCKET

        def verify_object_retention(self, *, object_key, retention_seconds, now, object_created_at):
            assert object_key == "nexora/backups/tenant-a/backup-001.nxenc"
            assert retention_seconds == 86400
            assert object_created_at == NOW
            return SimpleNamespace(
                observed_at=now,
                conservative_retention_until=NOW + timedelta(days=30),
                policy_sha256=digest(b"policy"),
                matched_rule_ids=("tenant-a-retention",),
            )

    item = CloudflareR2BackupProvider(
        R2BackupConfig(
            account_id=ACCOUNT, bucket=BUCKET, endpoint_url=ENDPOINT,
            allow_local_http=True,
        ),
        client=FakeR2(),
        lock_verifier=PrefixVerifier(),
    ).put_backup(
        tenant_id="tenant-a", backup_id="backup-001",
        source_path=source, sha256=digest(data),
        retention_seconds=86400, now=NOW,
    )
    assert item.retention.kind is RetentionEvidenceKind.PREFIX_POLICY_OBSERVED
    assert item.retention.scope.value == "PREFIX"
    assert item.retention.retention_until == NOW + timedelta(days=30)
    assert item.retention.legal_hold is LegalHoldState.UNSUPPORTED


def test_r2_lock_verifier_must_match_data_plane_account_and_bucket():
    from types import SimpleNamespace

    config = R2BackupConfig(
        account_id=ACCOUNT, bucket=BUCKET, endpoint_url=ENDPOINT,
        allow_local_http=True,
    )
    wrong_bucket_verifier = SimpleNamespace(account_id=ACCOUNT, bucket="other-bucket")
    with pytest.raises(ValueError, match="account and bucket"):
        CloudflareR2BackupProvider(
            config, client=FakeR2(), lock_verifier=wrong_bucket_verifier
        )


def test_r2_duplicate_upload_is_create_only(tmp_path: Path):
    data = b"encrypted backup fixture"
    source = tmp_path / "source.enc"
    source.write_bytes(data)
    adapter = provider()
    kwargs = dict(
        tenant_id="tenant-a", backup_id="backup-001",
        source_path=source, sha256=digest(data),
        retention_seconds=3600, now=NOW,
    )
    adapter.put_backup(**kwargs)
    with pytest.raises(BackupStorageError, match="upload"):
        adapter.put_backup(**kwargs)



def test_r2_recreated_key_receives_a_new_nexora_object_identity(tmp_path: Path):
    data = b"encrypted backup fixture"
    source = tmp_path / "source.enc"
    source.write_bytes(data)
    client = FakeR2()
    adapter = provider(client)
    kwargs = dict(
        tenant_id="tenant-a", backup_id="backup-001",
        source_path=source, sha256=digest(data),
        retention_seconds=3600, now=NOW,
    )
    first = adapter.put_backup(**kwargs)
    del client.objects[(BUCKET, first.object_locator)]
    second = adapter.put_backup(**kwargs)
    assert first.object_locator == second.object_locator
    assert first.object_id != second.object_id
    assert first.generation_token != second.generation_token


def test_r2_rejects_cross_tenant_and_tampered_receipt_before_download(tmp_path: Path):
    data = b"encrypted backup fixture"
    source = tmp_path / "source.enc"
    source.write_bytes(data)
    adapter = provider()
    item = adapter.put_backup(
        tenant_id="tenant-a", backup_id="backup-001",
        source_path=source, sha256=digest(data),
        retention_seconds=3600, now=NOW,
    )
    with pytest.raises(BackupStorageError, match="tenant"):
        adapter.download(
            tenant_id="tenant-b", receipt=item,
            destination_path=tmp_path / "cross-tenant.enc",
        )
    from dataclasses import replace
    tampered = replace(item, object_locator="nexora/backups/tenant-a/other.nxenc")
    with pytest.raises(BackupStorageError, match="locator"):
        adapter.download(
            tenant_id="tenant-a", receipt=tampered,
            destination_path=tmp_path / "tampered.enc",
        )



def test_r2_rejects_non_datetime_now_instead_of_silently_using_current_time(tmp_path: Path):
    data = b"encrypted backup fixture"
    source = tmp_path / "source.enc"
    source.write_bytes(data)
    with pytest.raises(ValueError, match="timezone-aware"):
        provider().put_backup(
            tenant_id="tenant-a", backup_id="backup-001",
            source_path=source, sha256=digest(data),
            retention_seconds=3600, now=0,
        )


def test_r2_download_requires_a_v2_receipt_instance(tmp_path: Path):
    with pytest.raises(TypeError, match="BackupObjectReceiptV2"):
        provider().download(
            tenant_id="tenant-a", receipt=object(),
            destination_path=tmp_path / "invalid-receipt.enc",
        )


def test_r2_rejects_source_digest_mismatch_before_remote_write(tmp_path: Path):
    data = b"encrypted backup fixture"
    source = tmp_path / "source.enc"
    source.write_bytes(data)
    client = FakeR2()
    with pytest.raises(BackupStorageError, match="snapshot"):
        provider(client).put_backup(
            tenant_id="tenant-a", backup_id="backup-001",
            source_path=source, sha256="0" * 64,
            retention_seconds=3600, now=NOW,
        )
    assert client.objects == {}


@pytest.mark.parametrize("endpoint,allow_local", [
    ("http://127.0.0.1:8787/cdn-cgi/local/r2/s3", False),
    ("http://evil.example/cdn-cgi/local/r2/s3", True),
    ("https://evil.example", False),
    ("https://user:pass@0123456789abcdef0123456789abcdef.r2.cloudflarestorage.com", False),
])
def test_r2_rejects_unapproved_endpoint(endpoint, allow_local):
    with pytest.raises(ValueError):
        R2BackupConfig(
            account_id=ACCOUNT, bucket=BUCKET,
            endpoint_url=endpoint, allow_local_http=allow_local,
        )


def test_r2_production_endpoint_requires_account_host():
    config = R2BackupConfig(
        account_id=ACCOUNT, bucket=BUCKET,
        endpoint_url=f"https://{ACCOUNT}.r2.cloudflarestorage.com",
    )
    assert config.validated_endpoint() == f"https://{ACCOUNT}.r2.cloudflarestorage.com"



def test_r2_restore_does_not_delete_a_destination_created_by_a_racing_writer(tmp_path: Path, monkeypatch):
    import nexora.storage.r2_backup_provider as module

    data = b"encrypted backup fixture"
    source = tmp_path / "source.enc"
    source.write_bytes(data)
    adapter = provider()
    item = adapter.put_backup(
        tenant_id="tenant-a", backup_id="backup-001",
        source_path=source, sha256=digest(data),
        retention_seconds=3600, now=NOW,
    )
    destination = tmp_path / "racing-destination.enc"

    def racing_link(_source, target):
        Path(target).write_bytes(b"another writer's file")
        raise FileExistsError(target)

    monkeypatch.setattr(module.os, "link", racing_link)
    with pytest.raises(BackupStorageError):
        adapter.download(
            tenant_id="tenant-a", receipt=item, destination_path=destination
        )
    assert destination.read_bytes() == b"another writer's file"



def test_r2_generation_token_must_be_bound_to_receipt_object_id(tmp_path: Path):
    from dataclasses import replace

    data = b"encrypted backup fixture"
    source = tmp_path / "source.enc"
    source.write_bytes(data)
    adapter = provider()
    item = adapter.put_backup(
        tenant_id="tenant-a", backup_id="backup-001",
        source_path=source, sha256=digest(data),
        retention_seconds=3600, now=NOW,
    )
    tampered = replace(
        item,
        generation_token=f'r2-etag:"r2-generation-1";object-id:{new_object_id()}',
    )
    with pytest.raises(BackupStorageError, match="bound"):
        adapter.download(
            tenant_id="tenant-a", receipt=tampered,
            destination_path=tmp_path / "tampered-generation.enc",
        )


def test_r2_download_rejects_changed_generation_token(tmp_path: Path):
    data = b"encrypted backup fixture"
    source = tmp_path / "source.enc"
    source.write_bytes(data)
    client = FakeR2()
    adapter = provider(client)
    item = adapter.put_backup(
        tenant_id="tenant-a", backup_id="backup-001",
        source_path=source, sha256=digest(data),
        retention_seconds=3600, now=NOW,
    )
    client.objects[(BUCKET, item.object_locator)]["etag"] = '"different-generation"'
    with pytest.raises(BackupStorageError):
        adapter.download(
            tenant_id="tenant-a", receipt=item,
            destination_path=tmp_path / "changed.enc",
        )
