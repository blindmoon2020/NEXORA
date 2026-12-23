from __future__ import annotations
from datetime import datetime, timedelta, timezone
import hashlib, os, uuid
from pathlib import Path
import pytest
from nexora.storage.backup_provider import BackupStorageError
from nexora.storage.r2_backup_provider import R2BackupConfig, R2BackupProvider
from nexora.storage.r2_control_plane import R2BucketLockPolicyVerifier

pytestmark = pytest.mark.skipif(not os.getenv("NEXORA_R2_LOCAL_ENDPOINT"),
    reason="Wrangler Local R2 endpoint is not configured")

class _LocalPolicyClient:
    bucket = "nexora-local-backups"
    def get_bucket_lock_rules(self):
        # Local R2 does not emulate production Bucket Lock control-plane behavior.
        return [{"id": "local-contract-only", "enabled": True,
                 "prefix": "nexora/backups/",
                 "condition": {"type": "Age", "maxAgeSeconds": 365 * 86400}}]

def test_local_r2_s3_data_plane_roundtrip_and_create_only(tmp_path: Path):
    import boto3
    from botocore.config import Config
    endpoint = os.environ["NEXORA_R2_LOCAL_ENDPOINT"]
    client = boto3.client("s3", endpoint_url=endpoint, region_name="auto",
        aws_access_key_id=os.environ["NEXORA_R2_ACCESS_KEY_ID"],
        aws_secret_access_key=os.environ["NEXORA_R2_SECRET_ACCESS_KEY"],
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}))
    bucket = os.environ.get("NEXORA_R2_BUCKET", "nexora-local-backups")
    provider = R2BackupProvider(
        R2BackupConfig(endpoint_url=endpoint, bucket=bucket, allow_insecure_loopback=True),
        policy_verifier=R2BucketLockPolicyVerifier(_LocalPolicyClient(),
            required_prefix="nexora/backups/"), client=client)
    payload = b"synthetic local R2 encrypted backup " + uuid.uuid4().bytes
    source = tmp_path / "source.enc"; source.write_bytes(payload)
    digest = hashlib.sha256(payload).hexdigest()
    now = datetime.now(timezone.utc)
    receipt = provider.put_immutable(tenant_id="local-tenant",
        backup_id="local-" + uuid.uuid4().hex, source_path=source, sha256=digest,
        retention_until=now + timedelta(days=30), now=now)
    restored = tmp_path / "restored.enc"
    provider.download(tenant_id="local-tenant", receipt=receipt, destination_path=restored)
    assert restored.read_bytes() == payload
    assert receipt.provider_version_id is None
    with pytest.raises(BackupStorageError, match="upload"):
        provider.put_immutable(tenant_id="local-tenant", backup_id=receipt.backup_id,
            source_path=source, sha256=digest,
            retention_until=now + timedelta(days=30), now=now)
