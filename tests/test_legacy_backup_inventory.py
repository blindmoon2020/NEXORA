from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path
import struct

import pytest

from nexora.security.legacy_backup_inventory import (
    InventoryStatus,
    TrustedBackupManifest,
    V1_MAGIC,
    inventory_legacy_v1_backup,
)


def _write_candidate(path: Path, *, tenant: str = "tenant-a", backup: str = "backup-1") -> bytes:
    header = {
        "version": 1,
        "tenant_id": tenant,
        "backup_id": backup,
        "key_id": "legacy-key-7",
        "algorithm": "AES-256-GCM",
        "nonce": base64.b64encode(b"n" * 12).decode("ascii"),
        "wrapped_data_key": base64.b64encode(b"wrapped-key-material").decode("ascii"),
    }
    encoded = json.dumps(header, sort_keys=True, separators=(",", ":")).encode()
    payload = V1_MAGIC + struct.pack(">I", len(encoded)) + encoded + b"ciphertext" + b"t" * 16
    path.write_bytes(payload)
    return payload


def _manifest() -> TrustedBackupManifest:
    return TrustedBackupManifest(
        tenant_id="tenant-a",
        backup_id="backup-1",
        plaintext_bytes=123,
        plaintext_sha256=hashlib.sha256(b"trusted original").hexdigest(),
        manifest_id="receipt-42",
    )


def test_inventory_is_metadata_only_and_matches_trusted_manifest(tmp_path: Path):
    candidate = tmp_path / "legacy.nxenc"
    raw = _write_candidate(candidate)
    record = inventory_legacy_v1_backup(
        candidate,
        source_locator="backup-store/object-1",
        object_version="version-9",
        trusted_manifest=_manifest(),
    )

    assert record.status is InventoryStatus.ELIGIBLE_FOR_REVIEW
    assert record.reason_code == "METADATA_MATCH_REQUIRES_AUTHORIZED_RECOVERY_REVIEW"
    assert record.tenant_id == "tenant-a"
    assert record.backup_id == "backup-1"
    assert record.key_id == "legacy-key-7"
    assert record.encrypted_bytes == len(raw)
    assert record.encrypted_sha256 == hashlib.sha256(raw).hexdigest()
    assert record.expected_plaintext_bytes == 123
    assert record.expected_plaintext_sha256 == _manifest().plaintext_sha256
    assert not hasattr(record, "wrapped_data_key")
    assert not hasattr(record, "plaintext")


def test_missing_manifest_is_quarantined(tmp_path: Path):
    candidate = tmp_path / "legacy.nxenc"
    _write_candidate(candidate)
    record = inventory_legacy_v1_backup(
        candidate, source_locator="object-1", object_version="v1", trusted_manifest=None
    )
    assert record.status is InventoryStatus.QUARANTINED
    assert record.reason_code == "MISSING_TRUSTED_MANIFEST"


def test_manifest_tenant_or_backup_mismatch_is_quarantined(tmp_path: Path):
    candidate = tmp_path / "legacy.nxenc"
    _write_candidate(candidate)
    manifest = TrustedBackupManifest(
        tenant_id="tenant-b",
        backup_id="backup-1",
        plaintext_bytes=1,
        plaintext_sha256=hashlib.sha256(b"x").hexdigest(),
        manifest_id="receipt-wrong-tenant",
    )
    record = inventory_legacy_v1_backup(
        candidate, source_locator="object-1", object_version="v1", trusted_manifest=manifest
    )
    assert record.status is InventoryStatus.QUARANTINED
    assert record.reason_code == "MANIFEST_IDENTITY_MISMATCH"


@pytest.mark.parametrize(
    ("payload", "reason"),
    [
        (b"not-an-envelope", "UNKNOWN_ENVELOPE"),
        (V1_MAGIC + b"\x00", "TRUNCATED_HEADER_LENGTH"),
        (V1_MAGIC + struct.pack(">I", 0), "INVALID_HEADER_LENGTH"),
        (V1_MAGIC + struct.pack(">I", 100) + b"{}", "TRUNCATED_HEADER"),
    ],
)
def test_malformed_envelopes_are_quarantined(tmp_path: Path, payload: bytes, reason: str):
    candidate = tmp_path / "bad.nxenc"
    candidate.write_bytes(payload)
    record = inventory_legacy_v1_backup(
        candidate, source_locator="object-bad", object_version="v1", trusted_manifest=_manifest()
    )
    assert record.status is InventoryStatus.QUARANTINED
    assert record.reason_code == reason


def test_duplicate_json_keys_are_rejected(tmp_path: Path):
    candidate = tmp_path / "duplicate.nxenc"
    header = (
        b'{"version":1,"version":1,"tenant_id":"tenant-a","backup_id":"backup-1",'
        b'"key_id":"k","algorithm":"AES-256-GCM","nonce":"bm5ubm5ubm5ubm5u",'
        b'"wrapped_data_key":"d3JhcHBlZA=="}'
    )
    candidate.write_bytes(V1_MAGIC + struct.pack(">I", len(header)) + header + b"x" * 16)
    record = inventory_legacy_v1_backup(
        candidate, source_locator="object-duplicate", object_version="v1", trusted_manifest=_manifest()
    )
    assert record.status is InventoryStatus.QUARANTINED
    assert record.reason_code == "INVALID_HEADER_JSON"


def test_invalid_manifest_digest_is_rejected():
    with pytest.raises(ValueError, match="lowercase SHA-256"):
        TrustedBackupManifest(
            tenant_id="tenant-a",
            backup_id="backup-1",
            plaintext_bytes=0,
            plaintext_sha256="not-a-digest",
            manifest_id="receipt-1",
        )


def test_inventory_requires_stable_source_identity(tmp_path: Path):
    candidate = tmp_path / "legacy.nxenc"
    _write_candidate(candidate)
    with pytest.raises(ValueError, match="source_locator"):
        inventory_legacy_v1_backup(
            candidate, source_locator=" ", object_version="v1", trusted_manifest=_manifest()
        )


@pytest.mark.parametrize(
    ("header", "reason"),
    [
        (
            {
                "version": True,
                "tenant_id": "tenant-a",
                "backup_id": "backup-1",
                "key_id": "legacy-key-7",
                "algorithm": "AES-256-GCM",
                "nonce": base64.b64encode(b"n" * 12).decode("ascii"),
                "wrapped_data_key": base64.b64encode(b"wrapped").decode("ascii"),
            },
            "UNSUPPORTED_VERSION_OR_ALGORITHM",
        ),
        (
            {
                "version": 1,
                "tenant_id": "tenant-a",
                "backup_id": "backup-1",
                "key_id": "legacy-key-7",
                "algorithm": "AES-256-GCM",
                "nonce": base64.b64encode(b"n" * 12).decode("ascii"),
                "wrapped_data_key": base64.b64encode(b"wrapped").decode("ascii"),
                "unexpected": "must-not-be-ignored",
            },
            "UNSUPPORTED_HEADER_FIELDS",
        ),
    ],
)
def test_noncanonical_v1_header_fields_are_rejected(
    tmp_path: Path, header: dict[str, object], reason: str
):
    candidate = tmp_path / "noncanonical.nxenc"
    encoded = json.dumps(header, sort_keys=True, separators=(",", ":")).encode("utf-8")
    candidate.write_bytes(
        V1_MAGIC + struct.pack(">I", len(encoded)) + encoded + b"ciphertext" + b"t" * 16
    )
    record = inventory_legacy_v1_backup(
        candidate,
        source_locator="object-noncanonical",
        object_version="v1",
        trusted_manifest=_manifest(),
    )
    assert record.status is InventoryStatus.QUARANTINED
    assert record.reason_code == reason


def test_non_utf8_header_is_quarantined(tmp_path: Path):
    candidate = tmp_path / "invalid-utf8.nxenc"
    raw_header = bytes([0xFF])
    candidate.write_bytes(
        V1_MAGIC + struct.pack(">I", len(raw_header)) + raw_header + b"ciphertext" + b"t" * 16
    )
    record = inventory_legacy_v1_backup(
        candidate,
        source_locator="object-invalid-utf8",
        object_version="v1",
        trusted_manifest=_manifest(),
    )
    assert record.status is InventoryStatus.QUARANTINED
    assert record.reason_code == "INVALID_HEADER_JSON"
