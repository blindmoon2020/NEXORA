from __future__ import annotations

import hashlib
import os
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

boto3 = pytest.importorskip("boto3", reason="install the optional backup-s3 extra for S3 integration tests")
from botocore.config import Config
from botocore.exceptions import ClientError


def _client():
    endpoint = os.getenv("NEXORA_S3_ENDPOINT")
    if not endpoint:
        pytest.skip("NEXORA_S3_ENDPOINT is not configured")
    return boto3.client(
        "s3",
        endpoint_url=endpoint,
        region_name=os.getenv("NEXORA_S3_REGION", "us-east-1"),
        aws_access_key_id=os.environ["NEXORA_S3_ACCESS_KEY_ID"],
        aws_secret_access_key=os.environ["NEXORA_S3_SECRET_ACCESS_KEY"],
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
    )


def test_s3_object_lock_retains_version_and_verifies_download():
    """Exercise real S3 API calls against an isolated disposable object store."""
    client = _client()
    bucket = f"nexora-lock-{uuid4().hex[:16]}"
    key = f"tenants/tenant-a/backups/{uuid4().hex}.nxenc"
    payload = os.urandom(256 * 1024 + 17)
    digest = hashlib.sha256(payload).hexdigest()
    retain_until = datetime.now(timezone.utc).replace(microsecond=0) + timedelta(days=1)

    client.create_bucket(Bucket=bucket, ObjectLockEnabledForBucket=True)
    try:
        lock_config = client.get_object_lock_configuration(Bucket=bucket)
        assert lock_config["ObjectLockConfiguration"]["ObjectLockEnabled"] == "Enabled"

        uploaded = client.put_object(
            Bucket=bucket,
            Key=key,
            Body=payload,
            Metadata={"nexora-sha256": digest, "nexora-tenant-id": "tenant-a"},
            ObjectLockMode="COMPLIANCE",
            ObjectLockRetainUntilDate=retain_until,
        )
        version_id = uploaded.get("VersionId")
        assert version_id and version_id != "null"

        head = client.head_object(Bucket=bucket, Key=key, VersionId=version_id)
        assert head["VersionId"] == version_id
        assert head["ObjectLockMode"] == "COMPLIANCE"
        assert head["ObjectLockRetainUntilDate"] >= retain_until
        assert head["ContentLength"] == len(payload)
        assert head["Metadata"]["nexora-sha256"] == digest
        assert head["Metadata"]["nexora-tenant-id"] == "tenant-a"

        downloaded = client.get_object(Bucket=bucket, Key=key, VersionId=version_id)["Body"].read()
        assert len(downloaded) == len(payload)
        assert hashlib.sha256(downloaded).hexdigest() == digest

        with pytest.raises(ClientError) as denied:
            client.delete_object(Bucket=bucket, Key=key, VersionId=version_id)
        assert denied.value.response["Error"]["Code"] in {"AccessDenied", "InvalidRequest"}

        versions = client.list_object_versions(Bucket=bucket, Prefix=key)
        assert any(item.get("VersionId") == version_id for item in versions.get("Versions", []))
    finally:
        # The test bucket is disposable. Retained object versions are intentionally
        # not force-deleted; the CI container is destroyed after the job.
        pass
