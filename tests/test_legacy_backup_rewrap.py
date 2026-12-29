from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path
import struct

import pytest
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from nexora.security.legacy_backup_inventory import (
    TrustedBackupManifest,
    V1_MAGIC,
)
from nexora.security.legacy_backup_rewrap import (
    RecoveryApproval,
    V2_MAGIC,
    LegacyBackupDestinationIntegrityError,
    rewrap_legacy_v1_backup_file,
    verify_v2_backup_file,
)
from nexora.security.storage_contracts import DataKey


class LegacyKMS:
    def __init__(self, key: bytes):
        self.key = key
        self.calls = []

    def decrypt_data_key(self, *, tenant_id: str, key_id: str, wrapped_key: bytes) -> bytes:
        self.calls.append((tenant_id, key_id, wrapped_key))
        if (tenant_id, key_id, wrapped_key) != ("tenant-a", "legacy-key-1", b"wrapped-v1"):
            raise PermissionError("legacy key context denied")
        return self.key


class PurposeBoundKMS:
    def __init__(self):
        self.keys: dict[str, bytes] = {}
        self.calls = []
        self.unwrap_contexts = []

    def generate_data_key(self, *, tenant_id: str, purpose: str, resource_id: str) -> DataKey:
        self.calls.append((tenant_id, purpose, resource_id))
        if (tenant_id, purpose, resource_id) != ("tenant-a", "backup:backup-1", "backup-1"):
            raise PermissionError("purpose/resource binding denied")
        key = hashlib.sha256(b"v2 test key").digest()
        assert len(key) == 32
        self.keys["kms-v2-key-1"] = key
        return DataKey("kms-v2-key-1", key, b"wrapped-v2", "AES-256-GCM")

    def decrypt_data_key(
        self, *, tenant_id: str, key_id: str, wrapped_key: bytes,
        purpose: str, resource_id: str,
    ) -> bytes:
        self.unwrap_contexts.append((tenant_id, purpose, resource_id))
        if (tenant_id, key_id, wrapped_key, purpose, resource_id) != (
            "tenant-a", "kms-v2-key-1", b"wrapped-v2", "backup:backup-1", "backup-1"
        ):
            raise PermissionError("purpose/resource unwrap binding denied")
        return self.keys[key_id]


class InventoryEvidenceVerifier:
    def __init__(self, allowed: bool = True):
        self.allowed = allowed
        self.calls = 0

    def verify(self, *, manifest, source_locator, object_version, encrypted_bytes, encrypted_sha256):
        self.calls += 1
        return self.allowed and bool(manifest.manifest_id) and bool(source_locator) and bool(object_version) and encrypted_bytes > 0 and len(encrypted_sha256) == 64


class ApprovalVerifier:
    def __init__(self, allowed: bool = True):
        self.allowed = allowed
        self.calls = 0

    def verify(
        self, *, tenant_id, backup_id, source_locator, object_version, approvals
    ) -> bool:
        self.calls += 1
        return self.allowed and len({a.approver_id for a in approvals}) == 2


def _approvals():
    return (
        RecoveryApproval("approval-1", "operator-a", "legacy-backup-rewrap", "evidence/a"),
        RecoveryApproval("approval-2", "operator-b", "legacy-backup-rewrap", "evidence/b"),
    )


def _candidate(path: Path, plaintext: bytes = b"backup payload"):
    legacy_key = hashlib.sha256(b"legacy test key").digest()
    assert len(legacy_key) == 32
    nonce = b"n" * 12
    header = {
        "version": 1,
        "tenant_id": "tenant-a",
        "backup_id": "backup-1",
        "key_id": "legacy-key-1",
        "algorithm": "AES-256-GCM",
        "nonce": base64.b64encode(nonce).decode("ascii"),
        "wrapped_data_key": base64.b64encode(b"wrapped-v1").decode("ascii"),
    }
    encoded = json.dumps(header, sort_keys=True, separators=(",", ":")).encode()
    encrypted = AESGCM(legacy_key).encrypt(nonce, plaintext, V1_MAGIC + encoded)
    path.write_bytes(V1_MAGIC + struct.pack(">I", len(encoded)) + encoded + encrypted)
    manifest = TrustedBackupManifest(
        "tenant-a",
        "backup-1",
        len(plaintext),
        hashlib.sha256(plaintext).hexdigest(),
        "trusted-manifest-1",
    )
    return legacy_key, plaintext, manifest


def _rewrap(source: Path, destination: Path, *, manifest=None, verifier=None):
    plaintext = b"backup payload"
    legacy_key = hashlib.sha256(b"legacy test key").digest()
    trusted = TrustedBackupManifest(
        "tenant-a", "backup-1", len(plaintext), hashlib.sha256(plaintext).hexdigest(),
        "trusted-manifest-1"
    )
    if not source.exists():
        _candidate(source, plaintext)
    receipt = rewrap_legacy_v1_backup_file(
        source,
        destination,
        tenant_id="tenant-a",
        backup_id="backup-1",
        source_locator="backup-store/object-1",
        object_version="version-7",
        expected_source_encrypted_bytes=source.stat().st_size,
        expected_source_encrypted_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
        trusted_manifest=manifest or trusted,
        inventory_verifier=InventoryEvidenceVerifier(),
        approvals=_approvals(),
        approval_verifier=verifier or ApprovalVerifier(),
        legacy_kms=LegacyKMS(legacy_key),
        v2_kms=PurposeBoundKMS(),
    )
    return receipt, plaintext


def test_rewrap_streams_v1_to_v2_and_returns_nonsecret_receipt(tmp_path: Path):
    source = tmp_path / "legacy.nxenc"
    destination = tmp_path / "rewrapped.nxenc"
    legacy_key, plaintext, manifest = _candidate(source)
    v2_kms = PurposeBoundKMS()
    receipt = rewrap_legacy_v1_backup_file(
        source,
        destination,
        tenant_id="tenant-a",
        backup_id="backup-1",
        source_locator="backup-store/object-1",
        object_version="version-7",
        expected_source_encrypted_bytes=source.stat().st_size,
        expected_source_encrypted_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
        trusted_manifest=manifest,
        inventory_verifier=InventoryEvidenceVerifier(),
        approvals=_approvals(),
        approval_verifier=ApprovalVerifier(),
        legacy_kms=LegacyKMS(legacy_key),
        v2_kms=v2_kms,
    )

    raw = destination.read_bytes()
    assert raw.startswith(V2_MAGIC)
    offset = len(V2_MAGIC)
    header_length = struct.unpack(">I", raw[offset : offset + 4])[0]
    offset += 4
    header_bytes = raw[offset : offset + header_length]
    header = json.loads(header_bytes)
    offset += header_length
    nonce = base64.b64decode(header["nonce"], validate=True)
    ciphertext_and_tag = raw[offset:]
    restored = AESGCM(v2_kms.keys["kms-v2-key-1"]).decrypt(
        nonce, ciphertext_and_tag, V2_MAGIC + header_bytes
    )

    assert restored == plaintext
    assert header["version"] == 2
    assert header["tenant_id"] == "tenant-a"
    assert header["backup_id"] == "backup-1"
    assert header["purpose"] == "backup:backup-1"
    assert header["resource_id"] == "backup-1"
    assert receipt.status == "REWRAPPED_VERIFIED"
    assert receipt.plaintext_sha256 == hashlib.sha256(plaintext).hexdigest()
    assert receipt.plaintext_bytes == len(plaintext)
    assert receipt.manifest_id == "trusted-manifest-1"
    assert receipt.approval_ids == ("approval-1", "approval-2")
    assert not hasattr(receipt, "plaintext")
    assert not hasattr(receipt, "wrapped_data_key")
    assert v2_kms.calls == [("tenant-a", "backup:backup-1", "backup-1")]
    assert sorted(p.name for p in tmp_path.iterdir()) == ["legacy.nxenc", "rewrapped.nxenc"]


def test_rewrap_rejects_bad_legacy_authentication_without_publishing(tmp_path: Path):
    source = tmp_path / "legacy.nxenc"
    destination = tmp_path / "rewrapped.nxenc"
    _candidate(source)
    raw = bytearray(source.read_bytes())
    raw[-1] ^= 0x01
    source.write_bytes(raw)

    with pytest.raises(ValueError, match="authentication failed"):
        _rewrap(source, destination)
    assert not destination.exists()
    assert sorted(p.name for p in tmp_path.iterdir()) == ["legacy.nxenc"]


def test_rewrap_requires_trusted_plaintext_digest_and_size(tmp_path: Path):
    source = tmp_path / "legacy.nxenc"
    destination = tmp_path / "rewrapped.nxenc"
    _, plaintext, manifest = _candidate(source)
    wrong = TrustedBackupManifest(
        manifest.tenant_id,
        manifest.backup_id,
        len(plaintext) + 1,
        manifest.plaintext_sha256,
        manifest.manifest_id,
    )
    with pytest.raises(ValueError, match="trusted manifest"):
        _rewrap(source, destination, manifest=wrong)
    assert not destination.exists()


def test_rewrap_requires_independent_verified_approvals(tmp_path: Path):
    source = tmp_path / "legacy.nxenc"
    destination = tmp_path / "rewrapped.nxenc"
    _candidate(source)
    verifier = ApprovalVerifier(allowed=False)
    with pytest.raises(PermissionError, match="approval verification"):
        _rewrap(source, destination, verifier=verifier)
    assert verifier.calls == 1
    assert not destination.exists()


def test_rewrap_rejects_duplicate_approver_identity(tmp_path: Path):
    source = tmp_path / "legacy.nxenc"
    destination = tmp_path / "rewrapped.nxenc"
    legacy_key, _, manifest = _candidate(source)
    approvals = (
        RecoveryApproval("approval-1", "same-operator", "legacy-backup-rewrap", "evidence/a"),
        RecoveryApproval("approval-2", "same-operator", "legacy-backup-rewrap", "evidence/b"),
    )
    with pytest.raises(PermissionError, match="two distinct"):
        rewrap_legacy_v1_backup_file(
            source,
            destination,
            tenant_id="tenant-a",
            backup_id="backup-1",
            source_locator="backup-store/object-1",
            object_version="version-7",
            expected_source_encrypted_bytes=source.stat().st_size,
            expected_source_encrypted_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
            trusted_manifest=manifest,
            inventory_verifier=InventoryEvidenceVerifier(),
            approvals=approvals,
            approval_verifier=ApprovalVerifier(),
            legacy_kms=LegacyKMS(legacy_key),
            v2_kms=PurposeBoundKMS(),
        )
    assert not destination.exists()


def test_rewrap_refuses_to_overwrite_destination(tmp_path: Path):
    source = tmp_path / "legacy.nxenc"
    destination = tmp_path / "rewrapped.nxenc"
    _candidate(source)
    destination.write_bytes(b"existing")
    with pytest.raises(FileExistsError):
        _rewrap(source, destination)
    assert destination.read_bytes() == b"existing"


def test_rewrap_rejects_manifest_tenant_mismatch(tmp_path: Path):
    source = tmp_path / "legacy.nxenc"
    destination = tmp_path / "rewrapped.nxenc"
    _, _, manifest = _candidate(source)
    wrong = TrustedBackupManifest(
        "tenant-b",
        manifest.backup_id,
        manifest.plaintext_bytes,
        manifest.plaintext_sha256,
        "wrong-tenant-manifest",
    )
    with pytest.raises(PermissionError, match="manifest identity"):
        _rewrap(source, destination, manifest=wrong)
    assert not destination.exists()



def test_rewrap_requires_source_digest_from_independent_inventory(tmp_path: Path):
    source = tmp_path / "legacy.nxenc"
    destination = tmp_path / "rewrapped.nxenc"
    legacy_key, _, manifest = _candidate(source)
    with pytest.raises(ValueError, match="source encrypted bytes or digest"):
        rewrap_legacy_v1_backup_file(
            source,
            destination,
            tenant_id="tenant-a",
            backup_id="backup-1",
            source_locator="backup-store/object-1",
            object_version="version-7",
            expected_source_encrypted_bytes=source.stat().st_size,
            expected_source_encrypted_sha256="0" * 64,
            trusted_manifest=manifest,
            inventory_verifier=InventoryEvidenceVerifier(),
            approvals=_approvals(),
            approval_verifier=ApprovalVerifier(),
            legacy_kms=LegacyKMS(legacy_key),
            v2_kms=PurposeBoundKMS(),
        )
    assert not destination.exists()



def test_rewrap_requires_independent_inventory_provenance_verification(tmp_path: Path):
    source = tmp_path / "legacy.nxenc"
    destination = tmp_path / "rewrapped.nxenc"
    legacy_key, _, manifest = _candidate(source)
    with pytest.raises(PermissionError, match="inventory/manifest provenance"):
        rewrap_legacy_v1_backup_file(
            source,
            destination,
            tenant_id="tenant-a",
            backup_id="backup-1",
            source_locator="backup-store/object-1",
            object_version="version-7",
            expected_source_encrypted_bytes=source.stat().st_size,
            expected_source_encrypted_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
            trusted_manifest=manifest,
            inventory_verifier=InventoryEvidenceVerifier(allowed=False),
            approvals=_approvals(),
            approval_verifier=ApprovalVerifier(),
            legacy_kms=LegacyKMS(legacy_key),
            v2_kms=PurposeBoundKMS(),
        )
    assert not destination.exists()


def test_purpose_bound_kms_rejects_wrong_purpose_and_resource_context():
    kms = PurposeBoundKMS()
    generated = kms.generate_data_key(
        tenant_id="tenant-a", purpose="backup:backup-1", resource_id="backup-1"
    )
    with pytest.raises(PermissionError, match="purpose/resource"):
        kms.decrypt_data_key(
            tenant_id="tenant-a", key_id=generated.key_id,
            wrapped_key=generated.wrapped_key, purpose="backup:backup-other",
            resource_id="backup-1",
        )
    with pytest.raises(PermissionError, match="purpose/resource"):
        kms.decrypt_data_key(
            tenant_id="tenant-a", key_id=generated.key_id,
            wrapped_key=generated.wrapped_key, purpose="backup:backup-1",
            resource_id="backup-other",
        )


def test_existing_v2_backup_verification_streams_without_plaintext_file(tmp_path):
    source, destination = tmp_path / "legacy.nxenc", tmp_path / "existing-v2.nxenc"
    legacy_key, plaintext, manifest = _candidate(source)
    v2_kms = PurposeBoundKMS()
    receipt = rewrap_legacy_v1_backup_file(
        source, destination, tenant_id="tenant-a", backup_id="backup-1",
        source_locator="vault/tenant-a/backup-1", object_version="version-7",
        expected_source_encrypted_bytes=source.stat().st_size,
        expected_source_encrypted_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
        trusted_manifest=manifest, inventory_verifier=InventoryEvidenceVerifier(),
        approvals=_approvals(), approval_verifier=ApprovalVerifier(),
        legacy_kms=LegacyKMS(legacy_key), v2_kms=v2_kms,
    )
    verified = verify_v2_backup_file(
        destination, tenant_id="tenant-a", backup_id="backup-1",
        expected_plaintext_sha256=hashlib.sha256(plaintext).hexdigest(),
        expected_plaintext_bytes=len(plaintext), kms=v2_kms,
    )
    assert verified.key_id == receipt.destination_key_id
    assert verified.encrypted_sha256 == receipt.destination_encrypted_sha256
    assert verified.plaintext_sha256 == manifest.plaintext_sha256
    assert verified.plaintext_bytes == manifest.plaintext_bytes
    assert v2_kms.unwrap_contexts == [("tenant-a", "backup:backup-1", "backup-1")]
    assert {item.name for item in tmp_path.iterdir()} == {"legacy.nxenc", "existing-v2.nxenc"}


def test_existing_v2_backup_verification_rejects_tampered_tag(tmp_path):
    source, destination = tmp_path / "legacy.nxenc", tmp_path / "existing-v2.nxenc"
    legacy_key, plaintext, manifest = _candidate(source)
    v2_kms = PurposeBoundKMS()
    rewrap_legacy_v1_backup_file(
        source, destination, tenant_id="tenant-a", backup_id="backup-1",
        source_locator="vault/tenant-a/backup-1", object_version="version-7",
        expected_source_encrypted_bytes=source.stat().st_size,
        expected_source_encrypted_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
        trusted_manifest=manifest, inventory_verifier=InventoryEvidenceVerifier(),
        approvals=_approvals(), approval_verifier=ApprovalVerifier(),
        legacy_kms=LegacyKMS(legacy_key), v2_kms=v2_kms,
    )
    raw = bytearray(destination.read_bytes())
    raw[-1] ^= 0x01
    destination.write_bytes(raw)
    with pytest.raises(LegacyBackupDestinationIntegrityError, match="authentication"):
        verify_v2_backup_file(
            destination, tenant_id="tenant-a", backup_id="backup-1",
            expected_plaintext_sha256=hashlib.sha256(plaintext).hexdigest(),
            expected_plaintext_bytes=len(plaintext), kms=v2_kms,
        )


def test_existing_v2_backup_verification_rejects_wrong_resource_before_kms_unwrap(tmp_path):
    source, destination = tmp_path / "legacy.nxenc", tmp_path / "existing-v2.nxenc"
    legacy_key, plaintext, manifest = _candidate(source)
    v2_kms = PurposeBoundKMS()
    rewrap_legacy_v1_backup_file(
        source, destination, tenant_id="tenant-a", backup_id="backup-1",
        source_locator="vault/tenant-a/backup-1", object_version="version-7",
        expected_source_encrypted_bytes=source.stat().st_size,
        expected_source_encrypted_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
        trusted_manifest=manifest, inventory_verifier=InventoryEvidenceVerifier(),
        approvals=_approvals(), approval_verifier=ApprovalVerifier(),
        legacy_kms=LegacyKMS(legacy_key), v2_kms=v2_kms,
    )
    v2_kms.unwrap_calls = 0
    with pytest.raises(LegacyBackupDestinationIntegrityError, match="binding mismatch"):
        verify_v2_backup_file(
            destination, tenant_id="tenant-a", backup_id="backup-other",
            expected_plaintext_sha256=hashlib.sha256(plaintext).hexdigest(),
            expected_plaintext_bytes=len(plaintext), kms=v2_kms,
        )
    assert v2_kms.unwrap_calls == 0
