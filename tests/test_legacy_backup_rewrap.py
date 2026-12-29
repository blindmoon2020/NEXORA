from __future__ import annotations

import base64
import hashlib
import json
from pathlib import Path
import struct

import pytest
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from nexora.security.legacy_backup_inventory import (
    TrustedBackupManifest as InventoryManifest,
    inventory_legacy_v1_backup,
)
from nexora.security.legacy_backup_rewrap import (
    LegacyRewrapError,
    TrustedLegacyManifest,
    V1_MAGIC,
    V2_MAGIC,
    rewrap_legacy_backup_file,
)
from nexora.security.storage_contracts import DataKey


TENANT = "tenant-a"
BACKUP = "backup-legacy-1"
OLD_KEY = b"o" * 32
NEW_KEY = b"n" * 32
OLD_WRAPPED = b"wrapped-old-dek"
NEW_WRAPPED = b"wrapped-new-dek"


class FakeLegacyKMS:
    def __init__(self):
        self.calls = []

    def decrypt_data_key(self, *, tenant_id, key_id, wrapped_key):
        self.calls.append((tenant_id, key_id, wrapped_key))
        if tenant_id != TENANT or key_id != "legacy-key-1" or wrapped_key != OLD_WRAPPED:
            raise PermissionError("legacy unwrap denied")
        return OLD_KEY


class FakeV2KMS:
    def __init__(self):
        self.calls = []

    def generate_data_key(self, *, tenant_id, purpose, resource_id):
        self.calls.append((tenant_id, purpose, resource_id))
        if (tenant_id, purpose, resource_id) != (TENANT, f"backup:{BACKUP}", BACKUP):
            raise PermissionError("v2 context denied")
        return DataKey(
            key_id="kms-v2-key-1",
            plaintext_key=NEW_KEY,
            wrapped_key=NEW_WRAPPED,
            algorithm="AES-256-GCM",
        )


def _legacy_file(path: Path, plaintext: bytes, *, bad_tag: bool = False) -> bytes:
    nonce = b"v" * 12
    header = {
        "version": 1,
        "tenant_id": TENANT,
        "backup_id": BACKUP,
        "key_id": "legacy-key-1",
        "algorithm": "AES-256-GCM",
        "nonce": base64.b64encode(nonce).decode("ascii"),
        "wrapped_data_key": base64.b64encode(OLD_WRAPPED).decode("ascii"),
    }
    encoded = json.dumps(header, sort_keys=True, separators=(",", ":")).encode()
    encryptor = Cipher(algorithms.AES(OLD_KEY), modes.GCM(nonce)).encryptor()
    encryptor.authenticate_additional_data(V1_MAGIC + encoded)
    ciphertext = encryptor.update(plaintext) + encryptor.finalize()
    tag = bytes([encryptor.tag[0] ^ 1]) + encryptor.tag[1:] if bad_tag else encryptor.tag
    payload = V1_MAGIC + struct.pack(">I", len(encoded)) + encoded + ciphertext + tag
    path.write_bytes(payload)
    return payload


def _manifest(plaintext: bytes) -> TrustedLegacyManifest:
    return TrustedLegacyManifest(
        tenant_id=TENANT,
        backup_id=BACKUP,
        plaintext_bytes=len(plaintext),
        plaintext_sha256=hashlib.sha256(plaintext).hexdigest(),
        manifest_id="trusted-receipt-1",
    )


def _inventory(source: Path, manifest: TrustedLegacyManifest):
    return inventory_legacy_v1_backup(
        source,
        source_locator="synthetic://legacy-backup",
        object_version="version-1",
        trusted_manifest=InventoryManifest(
            tenant_id=manifest.tenant_id,
            backup_id=manifest.backup_id,
            plaintext_bytes=manifest.plaintext_bytes,
            plaintext_sha256=manifest.plaintext_sha256,
            manifest_id=manifest.manifest_id,
        ),
    )


def _decrypt_v2(path: Path) -> bytes:
    raw = path.read_bytes()
    assert raw.startswith(V2_MAGIC)
    offset = len(V2_MAGIC)
    header_length = struct.unpack(">I", raw[offset:offset + 4])[0]
    offset += 4
    encoded = raw[offset:offset + header_length]
    header = json.loads(encoded)
    assert header["version"] == 2
    assert header["tenant_id"] == TENANT
    assert header["backup_id"] == BACKUP
    assert header["purpose"] == f"backup:{BACKUP}"
    assert header["resource_id"] == BACKUP
    nonce = base64.b64decode(header["nonce"])
    ciphertext = raw[offset + header_length:-16]
    tag = raw[-16:]
    decryptor = Cipher(algorithms.AES(NEW_KEY), modes.GCM(nonce, tag)).decryptor()
    decryptor.authenticate_additional_data(V2_MAGIC + encoded)
    return decryptor.update(ciphertext) + decryptor.finalize()


def test_rewrap_streams_v1_to_v2_and_never_publishes_plaintext(tmp_path: Path):
    plaintext = (b"synthetic backup contents\x00" * 150_000) + b"end"
    source = tmp_path / "legacy.nxenc"
    destination = tmp_path / "migrated-v2.nxenc"
    source_bytes = _legacy_file(source, plaintext)
    legacy_kms, v2_kms = FakeLegacyKMS(), FakeV2KMS()

    result = rewrap_legacy_backup_file(
        source,
        destination,
        inventory=_inventory(source, _manifest(plaintext)),
        manifest=_manifest(plaintext),
        legacy_kms=legacy_kms,
        kms_v2=v2_kms,
    )

    assert result["source_envelope_version"] == 1
    assert result["destination_envelope_version"] == 2
    assert result["plaintext_bytes_verified"] == len(plaintext)
    assert result["plaintext_sha256_verified"] == hashlib.sha256(plaintext).hexdigest()
    assert result["source_sha256"] == hashlib.sha256(source_bytes).hexdigest()
    assert _decrypt_v2(destination) == plaintext
    assert source.read_bytes() == source_bytes
    assert plaintext not in destination.read_bytes()
    assert len(legacy_kms.calls) == 1
    assert v2_kms.calls == [(TENANT, f"backup:{BACKUP}", BACKUP)]


def test_rewrap_rejects_manifest_mismatch_before_legacy_unwrap(tmp_path: Path):
    source = tmp_path / "legacy.nxenc"
    destination = tmp_path / "migrated.nxenc"
    _legacy_file(source, b"synthetic")
    legacy_kms, v2_kms = FakeLegacyKMS(), FakeV2KMS()
    wrong = TrustedLegacyManifest(
        tenant_id=TENANT,
        backup_id=BACKUP,
        plaintext_bytes=9,
        plaintext_sha256=hashlib.sha256(b"different").hexdigest(),
        manifest_id="wrong",
    )
    with pytest.raises(LegacyRewrapError, match="plaintext does not match"):
        rewrap_legacy_backup_file(
            source, destination, inventory=_inventory(source, wrong), manifest=wrong, legacy_kms=legacy_kms, kms_v2=v2_kms
        )
    assert not destination.exists()
    assert len(legacy_kms.calls) == 1
    assert v2_kms.calls == [(TENANT, f"backup:{BACKUP}", BACKUP)]


def test_rewrap_rejects_bad_gcm_tag_without_publishing(tmp_path: Path):
    source = tmp_path / "legacy.nxenc"
    destination = tmp_path / "migrated.nxenc"
    _legacy_file(source, b"synthetic", bad_tag=True)
    legacy_kms, v2_kms = FakeLegacyKMS(), FakeV2KMS()
    with pytest.raises(LegacyRewrapError, match="authentication failed"):
        rewrap_legacy_backup_file(
            source,
            destination,
            inventory=_inventory(source, _manifest(b"synthetic")),
            manifest=_manifest(b"synthetic"),
            legacy_kms=legacy_kms,
            kms_v2=v2_kms,
        )
    assert not destination.exists()
    assert not list(tmp_path.glob("*.rewrap-tmp"))
    assert not list(tmp_path.glob(".*.rewrap-tmp"))


def test_rewrap_rejects_identity_mismatch_before_unwrap(tmp_path: Path):
    source = tmp_path / "legacy.nxenc"
    destination = tmp_path / "migrated.nxenc"
    _legacy_file(source, b"synthetic")
    legacy_kms, v2_kms = FakeLegacyKMS(), FakeV2KMS()
    wrong = TrustedLegacyManifest(
        tenant_id="tenant-other",
        backup_id=BACKUP,
        plaintext_bytes=9,
        plaintext_sha256=hashlib.sha256(b"synthetic").hexdigest(),
        manifest_id="wrong-tenant",
    )
    with pytest.raises(LegacyRewrapError, match="not eligible"):
        rewrap_legacy_backup_file(
            source, destination, inventory=_inventory(source, wrong), manifest=wrong,
            legacy_kms=legacy_kms, kms_v2=v2_kms
        )
    assert legacy_kms.calls == []
    assert v2_kms.calls == []
    assert not destination.exists()


def test_rewrap_refuses_existing_destination_and_preserves_source(tmp_path: Path):
    source = tmp_path / "legacy.nxenc"
    destination = tmp_path / "existing.nxenc"
    original = _legacy_file(source, b"synthetic")
    destination.write_bytes(b"do-not-overwrite")
    with pytest.raises(FileExistsError):
        rewrap_legacy_backup_file(
            source,
            destination,
            inventory=_inventory(source, _manifest(b"synthetic")),
            manifest=_manifest(b"synthetic"),
            legacy_kms=FakeLegacyKMS(),
            kms_v2=FakeV2KMS(),
        )
    assert source.read_bytes() == original
    assert destination.read_bytes() == b"do-not-overwrite"


def test_rewrap_requires_trusted_manifest_and_non_symlink_source(tmp_path: Path):
    source = tmp_path / "legacy.nxenc"
    _legacy_file(source, b"synthetic")
    destination = tmp_path / "migrated.nxenc"
    with pytest.raises(TypeError, match="TrustedLegacyManifest"):
        rewrap_legacy_backup_file(
            source, destination, inventory=_inventory(source, _manifest(b"synthetic")),
            manifest=None, legacy_kms=FakeLegacyKMS(), kms_v2=FakeV2KMS()
        )
    link = tmp_path / "linked.nxenc"
    link.symlink_to(source)
    with pytest.raises(FileNotFoundError):
        rewrap_legacy_backup_file(
            link,
            destination,
            inventory=_inventory(source, _manifest(b"synthetic")),
            manifest=_manifest(b"synthetic"),
            legacy_kms=FakeLegacyKMS(),
            kms_v2=FakeV2KMS(),
        )


def test_rewrap_requires_manifest_digest_to_match_inventory_evidence(tmp_path: Path):
    source = tmp_path / "legacy.nxenc"
    destination = tmp_path / "migrated.nxenc"
    _legacy_file(source, b"synthetic")
    trusted = _manifest(b"synthetic")
    conflicting_inventory_manifest = TrustedLegacyManifest(
        tenant_id=TENANT,
        backup_id=BACKUP,
        plaintext_bytes=len(b"synthetic"),
        plaintext_sha256=hashlib.sha256(b"different").hexdigest(),
        manifest_id=trusted.manifest_id,
    )
    legacy_kms, v2_kms = FakeLegacyKMS(), FakeV2KMS()

    with pytest.raises(LegacyRewrapError, match="evidence mismatch"):
        rewrap_legacy_backup_file(
            source,
            destination,
            inventory=_inventory(source, conflicting_inventory_manifest),
            manifest=trusted,
            legacy_kms=legacy_kms,
            kms_v2=v2_kms,
        )

    assert legacy_kms.calls == []
    assert v2_kms.calls == []
    assert not destination.exists()
