from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import os
from pathlib import Path
import uuid

import pytest

from nexora.storage.backup_provider import BackupStorageError
from nexora.storage.backup_receipt_v2 import RetentionEvidenceKind
from nexora.storage.r2_backup_provider import CloudflareR2BackupProvider, R2BackupConfig

ENDPOINT = os.getenv("NEXORA_R2_LOCAL_ENDPOINT")
pytestmark = pytest.mark.skipif(not ENDPOINT, reason="Local R2 integration endpoint is not configured")


def _provider():
    return CloudflareR2BackupProvider(
        R2BackupConfig(
            account_id="0123456789abcdef0123456789abcdef",
            bucket="nexora-test",
            endpoint_url=ENDPOINT,
            allow_local_http=True,
        )
    )


def test_local_r2_data_plane_roundtrip_and_receipt_truthfulness(tmp_path: Path):
    payload = b"NEXORA local R2 encrypted-backup fixture"
    source = tmp_path / "source.nxenc"
    source.write_bytes(payload)
    backup_id = "local-" + uuid.uuid4().hex
    receipt = _provider().put_backup(
        tenant_id="tenant-local",
        backup_id=backup_id,
        source_path=source,
        sha256=hashlib.sha256(payload).hexdigest(),
        retention_seconds=86400,
        now=datetime.now(timezone.utc),
    )

    assert receipt.provider_id == "cloudflare-r2"
    assert receipt.provider_version_id is None
    assert receipt.generation_token
    assert receipt.retention.kind in {
        RetentionEvidenceKind.UNKNOWN,
        RetentionEvidenceKind.PREFIX_POLICY_OBSERVED,
    }

    restored = tmp_path / "restored.nxenc"
    _provider().download(
        tenant_id="tenant-local", receipt=receipt, destination_path=restored
    )
    assert restored.read_bytes() == payload


def test_local_r2_create_only_prevents_duplicate_backup_key(tmp_path: Path):
    payload = b"NEXORA create-only fixture"
    source = tmp_path / "source.nxenc"
    source.write_bytes(payload)
    backup_id = "duplicate-" + uuid.uuid4().hex
    kwargs = dict(
        tenant_id="tenant-local",
        backup_id=backup_id,
        source_path=source,
        sha256=hashlib.sha256(payload).hexdigest(),
        retention_seconds=3600,
        now=datetime.now(timezone.utc),
    )
    adapter = _provider()
    adapter.put_backup(**kwargs)
    with pytest.raises(BackupStorageError):
        adapter.put_backup(**kwargs)
