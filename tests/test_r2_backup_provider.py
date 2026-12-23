from __future__ import annotations
from datetime import datetime, timedelta, timezone
from io import BytesIO
import hashlib
from pathlib import Path
from dataclasses import replace
import pytest

from nexora.storage.backup_provider import BackupStorageError, BackupArtifactManifest
from nexora.storage.backup_receipt_v2 import RetentionEvidenceKind, RetentionEvidenceScope, validate_upload_receipt_v2
from nexora.storage.r2_backup_provider import R2BackupConfig, R2BackupProvider

NOW = datetime(2026, 12, 23, 12, 0, tzinfo=timezone.utc)
TENANT, BACKUP = "tenant-a", "backup-001"
DATA = b"synthetic encrypted backup fixture"
DIGEST = hashlib.sha256(DATA).hexdigest()

class FakeControlPlane:
    bucket = "nexora-test"
    def __init__(self, rules): self.rules, self.calls = rules, 0
    def get_bucket_lock_rules(self): self.calls += 1; return self.rules

class FakeS3:
    def __init__(self): self.objects, self.put_calls = {}, []
    def put_object(self, **kwargs):
        self.put_calls.append(kwargs); key = (kwargs["Bucket"], kwargs["Key"])
        if key in self.objects and kwargs.get("IfNoneMatch") == "*": raise RuntimeError("PreconditionFailed")
        body = kwargs["Body"].read()
        self.objects[key] = {"body": body, "metadata": kwargs["Metadata"]}
        return {"ETag": '"opaque-etag-1"'}
    def head_object(self, *, Bucket, Key):
        item = self.objects[(Bucket, Key)]
        return {"Metadata": item["metadata"], "ContentLength": len(item["body"]), "ETag": '"opaque-etag-1"'}
    def get_object(self, *, Bucket, Key):
        item = self.objects[(Bucket, Key)]
        return {"Body": BytesIO(item["body"]), "Metadata": item["metadata"]}

def build_provider(rules=None):
    control = FakeControlPlane(([{
        "id": "test-age-policy", "enabled": True, "prefix": "nexora/backups/",
        "condition": {"type": "Age", "maxAgeSeconds": 365 * 86400},
    }]) if rules is None else rules)
    from nexora.storage.r2_control_plane import R2BucketLockPolicyVerifier
    verifier = R2BucketLockPolicyVerifier(control, required_prefix="nexora/backups/")
    client = FakeS3()
    config = R2BackupConfig(endpoint_url="http://127.0.0.1:8787/cdn-cgi/local/r2/s3",
                            bucket="nexora-test", allow_insecure_loopback=True)
    return R2BackupProvider(config, policy_verifier=verifier, client=client), client, control

def test_config_requires_https_except_explicit_loopback():
    with pytest.raises(ValueError, match="HTTPS"):
        R2BackupConfig(endpoint_url="http://r2.example", bucket="nexora-test")
    with pytest.raises(ValueError):
        R2BackupConfig(endpoint_url="http://127.0.0.1:8787", bucket="nexora-test")
    R2BackupConfig(endpoint_url="http://127.0.0.1:8787", bucket="nexora-test", allow_insecure_loopback=True)

@pytest.mark.parametrize("endpoint", ["https://user:pass@r2.example", "https://r2.example?token=x",
                                      "https://r2.example/#fragment", "file:///tmp/r2"])
def test_config_rejects_ambiguous_endpoint(endpoint):
    with pytest.raises(ValueError): R2BackupConfig(endpoint_url=endpoint, bucket="nexora-test")

def test_upload_download_roundtrip_and_v2_receipt(tmp_path: Path):
    provider, client, control = build_provider()
    source = tmp_path / "source.enc"; source.write_bytes(DATA)
    receipt = provider.put_immutable(tenant_id=TENANT, backup_id=BACKUP, source_path=source,
        sha256=DIGEST, retention_until=NOW + timedelta(days=30), now=NOW)
    assert receipt.provider_id == "cloudflare-r2" and receipt.provider_version_id is None
    assert receipt.generation_token == "opaque-etag-1"
    assert receipt.retention.kind is RetentionEvidenceKind.PREFIX_POLICY_OBSERVED
    assert receipt.retention.scope is RetentionEvidenceScope.PREFIX
    assert control.calls == 1 and client.put_calls[0]["IfNoneMatch"] == "*"
    assert client.put_calls[0]["Metadata"]["nexora-tenant-id"] == TENANT
    target = tmp_path / "restored.enc"
    assert provider.download(tenant_id=TENANT, receipt=receipt, destination_path=target).object_id == receipt.object_id
    assert target.read_bytes() == DATA

def test_prefix_policy_is_not_object_immutability_evidence(tmp_path: Path):
    provider, _, _ = build_provider()
    source = tmp_path / "source.enc"; source.write_bytes(DATA)
    receipt = provider.put_immutable(tenant_id=TENANT, backup_id=BACKUP, source_path=source,
        sha256=DIGEST, retention_until=NOW + timedelta(days=30), now=NOW)
    manifest = BackupArtifactManifest(tenant_id=TENANT, backup_id=BACKUP, created_at=NOW,
        artifact_format="pg_dump-custom", encryption_algorithm="AES-256-GCM", key_id="test-key",
        plaintext_sha256=hashlib.sha256(b"plain").hexdigest(), plaintext_bytes=5,
        encrypted_sha256=DIGEST, encrypted_bytes=len(DATA), schema_version=1)
    with pytest.raises(BackupStorageError, match="object-level"):
        validate_upload_receipt_v2(manifest, receipt, now=NOW,
                                   requested_retention_until=NOW + timedelta(days=30))

def test_missing_or_insufficient_policy_fails_before_upload(tmp_path: Path):
    provider, client, _ = build_provider(rules=[])
    source = tmp_path / "source.enc"; source.write_bytes(DATA)
    with pytest.raises(BackupStorageError, match="no enabled"):
        provider.put_immutable(tenant_id=TENANT, backup_id=BACKUP, source_path=source,
            sha256=DIGEST, retention_until=NOW + timedelta(days=30), now=NOW)
    assert client.put_calls == []

def test_digest_mismatch_fails_before_write(tmp_path: Path):
    provider, client, _ = build_provider()
    source = tmp_path / "source.enc"; source.write_bytes(DATA)
    with pytest.raises(BackupStorageError, match="snapshot"):
        provider.put_immutable(tenant_id=TENANT, backup_id=BACKUP, source_path=source,
            sha256="0" * 64, retention_until=NOW + timedelta(days=30), now=NOW)
    assert client.put_calls == []

def test_cross_tenant_and_tampered_receipts_are_rejected(tmp_path: Path):
    provider, _, _ = build_provider()
    source = tmp_path / "source.enc"; source.write_bytes(DATA)
    receipt = provider.put_immutable(tenant_id=TENANT, backup_id=BACKUP, source_path=source,
        sha256=DIGEST, retention_until=NOW + timedelta(days=30), now=NOW)
    with pytest.raises(BackupStorageError, match="tenant"):
        provider.download(tenant_id="tenant-b", receipt=receipt, destination_path=tmp_path / "x")
    with pytest.raises(BackupStorageError, match="SHA-256"):
        provider.download(tenant_id=TENANT, receipt=replace(receipt, content_sha256="0" * 64),
                          destination_path=tmp_path / "bad")

def test_create_only_write_prevents_overwrite(tmp_path: Path):
    provider, _, _ = build_provider()
    source = tmp_path / "source.enc"; source.write_bytes(DATA)
    args = dict(tenant_id=TENANT, backup_id=BACKUP, source_path=source, sha256=DIGEST,
                retention_until=NOW + timedelta(days=30), now=NOW)
    provider.put_immutable(**args)
    with pytest.raises(BackupStorageError, match="upload"): provider.put_immutable(**args)

def test_adapter_rejects_forged_provider_version_id(tmp_path: Path):
    provider, _, _ = build_provider()
    source = tmp_path / "source.enc"; source.write_bytes(DATA)
    receipt = provider.put_immutable(tenant_id=TENANT, backup_id=BACKUP, source_path=source,
        sha256=DIGEST, retention_until=NOW + timedelta(days=30), now=NOW)
    with pytest.raises(BackupStorageError, match="version"):
        provider.download(tenant_id=TENANT, receipt=replace(receipt, provider_version_id="etag-is-not-version"),
                          destination_path=tmp_path / "x")
