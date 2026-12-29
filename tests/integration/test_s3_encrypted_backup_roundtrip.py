from __future__ import annotations

import hashlib
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

pytest.importorskip("boto3", reason="install the optional backup-s3 extra")
pytest.importorskip("cryptography", reason="install the optional security extra")

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from nexora.security.backup_encryption import decrypt_backup_file, encrypt_backup_file
from nexora.security.storage_contracts import DataKey
from nexora.storage.s3_backup_provider import S3BackupConfig, S3BackupProvider


class RoundTripKMS:
    def __init__(self):
        self.master = AESGCM.generate_key(bit_length=256)
        self.context: dict[bytes, bytes] = {}

    def generate_data_key(
        self, *, tenant_id: str, purpose: str, resource_id: str
    ) -> DataKey:
        if not tenant_id or not purpose or not resource_id:
            raise ValueError("tenant, purpose and resource context are required")
        key = AESGCM.generate_key(bit_length=256)
        nonce = os.urandom(12)
        aad = f"{tenant_id}:{purpose}:{resource_id}".encode()
        wrapped = nonce + AESGCM(self.master).encrypt(nonce, key, aad)
        self.context[wrapped] = aad
        return DataKey("test-kms-key", key, wrapped, "AES-256-GCM")

    def decrypt_data_key(
        self, *, tenant_id: str, key_id: str, wrapped_key: bytes,
        purpose: str, resource_id: str,
    ) -> bytes:
        if key_id != "test-kms-key" or wrapped_key not in self.context:
            raise PermissionError("unknown test key")
        if not tenant_id or not purpose or not resource_id:
            raise PermissionError("tenant, purpose and resource context are required")
        aad = f"{tenant_id}:{purpose}:{resource_id}".encode()
        if self.context[wrapped_key] != aad:
            raise PermissionError("tenant, purpose or resource context mismatch")
        return AESGCM(self.master).decrypt(wrapped_key[:12], wrapped_key[12:], aad)


def test_encrypted_backup_upload_download_and_decrypt_against_live_s3(tmp_path: Path):
    endpoint = os.getenv("NEXORA_S3_ENDPOINT")
    if not endpoint:
        pytest.skip("NEXORA_S3_ENDPOINT is not configured")
    import boto3
    from botocore.config import Config

    client = boto3.client(
        "s3", endpoint_url=endpoint,
        region_name=os.getenv("NEXORA_S3_REGION", "us-east-1"),
        aws_access_key_id=os.environ["NEXORA_S3_ACCESS_KEY_ID"],
        aws_secret_access_key=os.environ["NEXORA_S3_SECRET_ACCESS_KEY"],
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
    )
    kms = RoundTripKMS()
    plaintext = os.urandom(2 * 1024 * 1024 + 137)
    source = tmp_path / "postgres.dump"
    encrypted = tmp_path / "postgres.dump.nxenc"
    downloaded = tmp_path / "downloaded.nxenc"
    restored = tmp_path / "restored.dump"
    source.write_bytes(plaintext)

    metrics = encrypt_backup_file(
        source, encrypted, tenant_id="tenant-a", backup_id="s3-roundtrip-001", kms=kms
    )
    provider = S3BackupProvider(
        S3BackupConfig(bucket=f"nexora-lock-{os.urandom(8).hex()}"), client=client
    )
    # Bucket creation is intentionally explicit in this disposable CI fixture.
    bucket = provider.config.bucket
    client.create_bucket(Bucket=bucket, ObjectLockEnabledForBucket=True)
    receipt = provider.put_immutable(
        tenant_id="tenant-a", backup_id="s3-roundtrip-001", source_path=encrypted,
        sha256=metrics["encrypted_sha256"],
        retention_until=datetime.now(timezone.utc) + timedelta(days=1),
    )
    fetched = provider.download(
        tenant_id="tenant-a", object_ref=receipt.object_ref, destination_path=downloaded
    )
    assert fetched.sha256 == metrics["encrypted_sha256"]
    assert downloaded.read_bytes() == encrypted.read_bytes()

    result = decrypt_backup_file(
        downloaded, restored, tenant_id="tenant-a", backup_id="s3-roundtrip-001",
        expected_plaintext_sha256=metrics["plaintext_sha256"],
        expected_plaintext_bytes=metrics["plaintext_bytes"], kms=kms,
    )
    assert result["restored_bytes"] == len(plaintext)
    assert hashlib.sha256(restored.read_bytes()).hexdigest() == metrics["plaintext_sha256"]
    assert restored.read_bytes() == plaintext
