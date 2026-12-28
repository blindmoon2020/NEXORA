from __future__ import annotations

import os
from pathlib import Path
import hashlib

import pytest
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from nexora.security.backup_encryption import (
    BackupEncryptionError,
    decrypt_backup_file,
    encrypt_backup_file,
)
from nexora.security.storage_contracts import DataKey


class FakeKMS:
    """Test-only KMS simulator; never use as a production key provider."""

    def __init__(self) -> None:
        self._master_keys = {"tenant-a-key-v1": AESGCM.generate_key(bit_length=256)}
        self._active_key = {"tenant-a": "tenant-a-key-v1"}
        self._revoked: set[str] = set()

    def generate_data_key(
        self, *, tenant_id: str, purpose: str, resource_id: str
    ) -> DataKey:
        if not tenant_id.strip() or not purpose.strip() or not resource_id.strip():
            raise ValueError("tenant, purpose and resource context are required")
        key_id = self._active_key[tenant_id]
        plaintext = AESGCM.generate_key(bit_length=256)
        nonce = os.urandom(12)
        aad = f"{tenant_id}:{key_id}:{purpose}:{resource_id}".encode()
        wrapped = nonce + AESGCM(self._master_keys[key_id]).encrypt(nonce, plaintext, aad)
        return DataKey(key_id, plaintext, wrapped, "AES-256-GCM")

    def decrypt_data_key(
        self, *, tenant_id: str, key_id: str, wrapped_key: bytes,
        purpose: str, resource_id: str,
    ) -> bytes:
        if not tenant_id.strip() or not purpose.strip() or not resource_id.strip():
            raise PermissionError("tenant, purpose and resource context are required")
        if key_id in self._revoked:
            raise PermissionError("KMS key is revoked")
        if key_id not in self._master_keys or self._active_key.get(tenant_id) is None:
            raise PermissionError("KMS key is not authorized for tenant")
        nonce, ciphertext = wrapped_key[:12], wrapped_key[12:]
        aad = f"{tenant_id}:{key_id}:{purpose}:{resource_id}".encode()
        return AESGCM(self._master_keys[key_id]).decrypt(nonce, ciphertext, aad)

    def rotate_key(self, *, tenant_id: str, key_id: str) -> str:
        if self._active_key.get(tenant_id) != key_id:
            raise ValueError("key is not the active tenant key")
        new_id = f"{tenant_id}-key-v{len(self._master_keys) + 1}"
        self._master_keys[new_id] = AESGCM.generate_key(bit_length=256)
        self._active_key[tenant_id] = new_id
        return new_id

    def revoke_key(self, *, tenant_id: str, key_id: str) -> None:
        if key_id not in self._master_keys:
            raise KeyError(key_id)
        self._revoked.add(key_id)


def test_streaming_encrypted_backup_round_trip_and_tenant_binding(tmp_path: Path):
    kms = FakeKMS()
    original = os.urandom(2 * 1024 * 1024 + 37)
    source = tmp_path / "source.dump"
    encrypted = tmp_path / "source.dump.nxenc"
    restored = tmp_path / "restored.dump"
    source.write_bytes(original)

    metrics = encrypt_backup_file(source, encrypted, tenant_id="tenant-a", backup_id="backup-001", kms=kms)
    assert metrics["algorithm"] == "AES-256-GCM"
    assert metrics["plaintext_bytes"] == len(original)
    import hashlib
    assert metrics["plaintext_sha256"] == hashlib.sha256(original).hexdigest()
    assert metrics["encrypted_sha256"] == hashlib.sha256(encrypted.read_bytes()).hexdigest()
    assert encrypted.read_bytes() != original
    assert encrypted.stat().st_mode & 0o777 == 0o600

    with pytest.raises(BackupEncryptionError, match="tenant, purpose or resource"):
        decrypt_backup_file(
            encrypted, restored, tenant_id="tenant-b", backup_id="backup-001",
            expected_plaintext_sha256=hashlib.sha256(original).hexdigest(),
            expected_plaintext_bytes=len(original), kms=kms,
        )
    assert not restored.exists()

    result = decrypt_backup_file(
        encrypted, restored, tenant_id="tenant-a", backup_id="backup-001",
        expected_plaintext_sha256=hashlib.sha256(original).hexdigest(),
        expected_plaintext_bytes=len(original), kms=kms,
    )
    assert result["restored_bytes"] == len(original)
    assert restored.read_bytes() == original
    assert restored.stat().st_mode & 0o777 == 0o600


def test_encrypted_backup_authentication_failure_never_publishes_plaintext(tmp_path: Path):
    kms = FakeKMS()
    source = tmp_path / "source.dump"
    encrypted = tmp_path / "source.enc"
    restored = tmp_path / "restored.dump"
    source.write_bytes(b"synthetic database backup" * 100)
    encrypt_backup_file(source, encrypted, tenant_id="tenant-a", backup_id="backup-002", kms=kms)

    damaged = bytearray(encrypted.read_bytes())
    damaged[-17] ^= 0x01
    encrypted.write_bytes(damaged)
    with pytest.raises(BackupEncryptionError, match="authentication failed"):
        decrypt_backup_file(
            encrypted, restored, tenant_id="tenant-a", backup_id="backup-002",
            expected_plaintext_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
            expected_plaintext_bytes=source.stat().st_size, kms=kms,
        )
    assert not restored.exists()
    assert not list(tmp_path.glob(".restored.dump.*.tmp"))


def test_key_rotation_keeps_old_backup_decryptable_until_revocation(tmp_path: Path):
    kms = FakeKMS()
    source = tmp_path / "source.dump"
    old_encrypted = tmp_path / "old.enc"
    new_encrypted = tmp_path / "new.enc"
    old_restored = tmp_path / "old-restored.dump"
    source.write_bytes(b"rotation-test-backup")

    old = encrypt_backup_file(source, old_encrypted, tenant_id="tenant-a", backup_id="backup-old", kms=kms)
    new_key_id = kms.rotate_key(tenant_id="tenant-a", key_id=old["key_id"])
    new = encrypt_backup_file(source, new_encrypted, tenant_id="tenant-a", backup_id="backup-new", kms=kms)
    assert new["key_id"] == new_key_id
    assert new["key_id"] != old["key_id"]

    decrypt_backup_file(
        old_encrypted, old_restored, tenant_id="tenant-a", backup_id="backup-old",
        expected_plaintext_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
        expected_plaintext_bytes=source.stat().st_size, kms=kms,
    )
    assert old_restored.read_bytes() == source.read_bytes()

    kms.revoke_key(tenant_id="tenant-a", key_id=old["key_id"])
    denied = tmp_path / "denied.dump"
    with pytest.raises(PermissionError, match="revoked"):
        decrypt_backup_file(
                old_encrypted, denied, tenant_id="tenant-a", backup_id="backup-old",
                expected_plaintext_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
                expected_plaintext_bytes=source.stat().st_size, kms=kms,
            )
    assert not denied.exists()


def test_encryption_rejects_source_destination_alias_and_existing_destination(tmp_path: Path):
    kms = FakeKMS()
    source = tmp_path / "source.dump"
    source.write_bytes(b"data")
    with pytest.raises(ValueError, match="must differ"):
        encrypt_backup_file(source, source, tenant_id="tenant-a", backup_id="x", kms=kms)
    target = tmp_path / "target.enc"
    target.write_bytes(b"already exists")
    with pytest.raises(FileExistsError):
        encrypt_backup_file(source, target, tenant_id="tenant-a", backup_id="x", kms=kms)


def test_encryption_failure_after_first_chunk_removes_partial_artifact_and_temp(tmp_path: Path, monkeypatch):
    import nexora.security.backup_encryption as encryption

    kms = FakeKMS()
    source = tmp_path / "large-source.dump"
    encrypted = tmp_path / "partial.enc"
    source.write_bytes(os.urandom(encryption._CHUNK_BYTES + 19))

    real_cipher = encryption.Cipher

    class FailingEncryptor:
        def __init__(self, delegate):
            self._delegate = delegate
            self._updates = 0

        def authenticate_additional_data(self, data):
            self._delegate.authenticate_additional_data(data)

        def update(self, data):
            self._updates += 1
            if self._updates == 2:
                raise OSError("injected write-path failure")
            return self._delegate.update(data)

        def finalize(self):
            return self._delegate.finalize()

        @property
        def tag(self):
            return self._delegate.tag

    class FailingCipher:
        def __init__(self, *args, **kwargs):
            self._delegate = real_cipher(*args, **kwargs)

        def encryptor(self):
            return FailingEncryptor(self._delegate.encryptor())

    monkeypatch.setattr(encryption, "Cipher", FailingCipher)

    with pytest.raises(OSError, match="injected write-path failure"):
        encrypt_backup_file(
            source, encrypted, tenant_id="tenant-a", backup_id="backup-fault", kms=kms
        )

    assert not encrypted.exists()
    assert not list(tmp_path.glob(".partial.enc.*.tmp"))


def test_encryption_rejects_invalid_kms_data_key_before_creating_artifact(tmp_path: Path):
    class InvalidKMS(FakeKMS):
        def generate_data_key(self, *, tenant_id: str, purpose: str, resource_id: str):
            from nexora.security.storage_contracts import DataKey
            return DataKey("bad-key", b"short", b"wrapped", "AES-256-GCM")

    source = tmp_path / "source.dump"
    encrypted = tmp_path / "invalid.enc"
    source.write_bytes(b"synthetic backup")
    with pytest.raises(ValueError, match="exactly 256 bits"):
        encrypt_backup_file(
            source, encrypted, tenant_id="tenant-a", backup_id="backup-invalid", kms=InvalidKMS()
        )
    assert not encrypted.exists()
    assert not list(tmp_path.glob(".invalid.enc.*.tmp"))


def test_source_mutation_during_encryption_fails_closed_and_cleans_temp(tmp_path: Path, monkeypatch):
    import nexora.security.backup_encryption as encryption

    kms = FakeKMS()
    source = tmp_path / "changing-source.dump"
    encrypted = tmp_path / "changing.enc"
    source.write_bytes(os.urandom(encryption._CHUNK_BYTES * 2))
    real_cipher = encryption.Cipher

    class MutatingEncryptor:
        def __init__(self, delegate):
            self._delegate = delegate
            self._mutated = False

        def authenticate_additional_data(self, data):
            self._delegate.authenticate_additional_data(data)

        def update(self, data):
            result = self._delegate.update(data)
            if not self._mutated:
                self._mutated = True
                with source.open("r+b") as stream:
                    stream.seek(0)
                    stream.write(b"X")
                    stream.flush()
                    os.fsync(stream.fileno())
            return result

        def finalize(self):
            return self._delegate.finalize()

        @property
        def tag(self):
            return self._delegate.tag

    class MutatingCipher:
        def __init__(self, *args, **kwargs):
            self._delegate = real_cipher(*args, **kwargs)

        def encryptor(self):
            return MutatingEncryptor(self._delegate.encryptor())

    monkeypatch.setattr(encryption, "Cipher", MutatingCipher)
    with pytest.raises(BackupEncryptionError, match="changed during encryption"):
        encrypt_backup_file(
            source, encrypted, tenant_id="tenant-a", backup_id="backup-mutating", kms=kms
        )
    assert not encrypted.exists()
    assert not list(tmp_path.glob(".changing.enc.*.tmp"))


def test_atomic_publish_never_overwrites_destination_created_after_preflight(tmp_path: Path, monkeypatch):
    import nexora.security.backup_encryption as encryption

    kms = FakeKMS()
    source = tmp_path / "source.dump"
    destination = tmp_path / "raced.enc"
    source.write_bytes(b"backup payload")
    original_publish = encryption._publish_no_replace

    def create_racing_destination(temp_path, target_path):
        target_path.write_bytes(b"pre-existing concurrent artifact")
        return original_publish(temp_path, target_path)

    monkeypatch.setattr(encryption, "_publish_no_replace", create_racing_destination)
    with pytest.raises(FileExistsError):
        encrypt_backup_file(
            source, destination, tenant_id="tenant-a", backup_id="backup-race", kms=kms
        )
    assert destination.read_bytes() == b"pre-existing concurrent artifact"
    assert not list(tmp_path.glob(".raced.enc.*.tmp"))


def test_decryption_rejects_manifest_plaintext_mismatch_without_publishing(tmp_path: Path):
    kms = FakeKMS()
    source = tmp_path / "source.dump"
    encrypted = tmp_path / "source.enc"
    restored = tmp_path / "restored.dump"
    source.write_bytes(b"manifest-bound plaintext")
    encrypt_backup_file(source, encrypted, tenant_id="tenant-a", backup_id="backup-003", kms=kms)

    with pytest.raises(BackupEncryptionError, match="does not match manifest"):
        decrypt_backup_file(
            encrypted, restored, tenant_id="tenant-a", backup_id="backup-003",
            expected_plaintext_sha256=hashlib.sha256(b"wrong plaintext").hexdigest(),
            expected_plaintext_bytes=len(b"manifest-bound plaintext"), kms=kms,
        )
    assert not restored.exists()
    assert not list(tmp_path.glob(".restored.dump.*.tmp"))


def test_kms_generate_data_key_failure_fails_closed_without_artifact_or_temp(tmp_path: Path):
    class UnavailableKMS(FakeKMS):
        def generate_data_key(self, *, tenant_id: str, purpose: str, resource_id: str):
            raise ConnectionError("KMS unavailable")

    source = tmp_path / "source.dump"
    encrypted = tmp_path / "kms-unavailable.enc"
    source.write_bytes(b"synthetic backup")

    with pytest.raises(ConnectionError, match="KMS unavailable"):
        encrypt_backup_file(
            source, encrypted, tenant_id="tenant-a",
            backup_id="backup-kms-unavailable", kms=UnavailableKMS(),
        )

    assert not encrypted.exists()
    assert not list(tmp_path.glob(".kms-unavailable.enc.*.tmp"))


def test_kms_unwrap_failure_fails_closed_without_publishing_plaintext(tmp_path: Path):
    source = tmp_path / "source.dump"
    encrypted = tmp_path / "source.enc"
    restored = tmp_path / "restored.dump"
    source.write_bytes(b"synthetic backup protected by KMS")
    encrypt_backup_file(
        source, encrypted, tenant_id="tenant-a", backup_id="backup-kms-outage",
        kms=FakeKMS(),
    )

    class UnavailableUnwrapKMS(FakeKMS):
        def decrypt_data_key(
            self, *, tenant_id: str, key_id: str, wrapped_key: bytes,
            purpose: str, resource_id: str,
        ) -> bytes:
            raise ConnectionError("KMS unwrap unavailable")

    with pytest.raises(ConnectionError, match="KMS unwrap unavailable"):
        decrypt_backup_file(
            encrypted, restored, tenant_id="tenant-a", backup_id="backup-kms-outage",
            expected_plaintext_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
            expected_plaintext_bytes=source.stat().st_size, kms=UnavailableUnwrapKMS(),
        )

    assert not restored.exists()
    assert not list(tmp_path.glob(".restored.dump.*.tmp"))


def test_backup_encryption_requests_tenant_and_backup_purpose_scoped_dek(tmp_path: Path):
    class RecordingKMS(FakeKMS):
        def __init__(self):
            super().__init__()
            self.requests = []

        def generate_data_key(self, *, tenant_id: str, purpose: str, resource_id: str):
            self.requests.append((tenant_id, purpose, resource_id))
            return super().generate_data_key(
                tenant_id=tenant_id, purpose=purpose, resource_id=resource_id
            )

    kms = RecordingKMS()
    source = tmp_path / "source.dump"
    encrypted = tmp_path / "purpose-bound.enc"
    source.write_bytes(b"synthetic backup")
    encrypt_backup_file(
        source, encrypted, tenant_id="tenant-a",
        backup_id="backup-purpose-bound", kms=kms,
    )

    assert kms.requests == [("tenant-a", "backup:backup-purpose-bound", "backup-purpose-bound")]
    assert encrypted.is_file()



def test_kms_unwrap_rejects_wrong_purpose_and_resource_context():
    kms = FakeKMS()
    generated = kms.generate_data_key(
        tenant_id="tenant-a", purpose="backup:backup-bound", resource_id="backup-bound"
    )
    for purpose, resource_id in (
        ("backup:another-backup", "backup-bound"),
        ("backup:backup-bound", "another-backup"),
        ("session:backup-bound", "backup-bound"),
    ):
        with pytest.raises(InvalidTag):
            kms.decrypt_data_key(
                tenant_id="tenant-a", key_id=generated.key_id,
                wrapped_key=generated.wrapped_key, purpose=purpose, resource_id=resource_id,
            )
    with pytest.raises(PermissionError, match="not authorized for tenant"):
        kms.decrypt_data_key(
            tenant_id="tenant-b", key_id=generated.key_id,
            wrapped_key=generated.wrapped_key, purpose="backup:backup-bound",
            resource_id="backup-bound",
        )


def test_kms_unwrap_requires_nonempty_context():
    kms = FakeKMS()
    generated = kms.generate_data_key(
        tenant_id="tenant-a", purpose="backup:backup-bound", resource_id="backup-bound"
    )
    with pytest.raises(ValueError, match="required"):
        kms.generate_data_key(tenant_id="tenant-a", purpose="", resource_id="backup-bound")
    for purpose, resource_id in (("", "backup-bound"), ("backup:backup-bound", "")):
        with pytest.raises(PermissionError, match="required"):
            kms.decrypt_data_key(
                tenant_id="tenant-a", key_id=generated.key_id,
                wrapped_key=generated.wrapped_key, purpose=purpose, resource_id=resource_id,
            )


def test_legacy_unbound_backup_envelope_is_rejected(tmp_path: Path):
    source = tmp_path / "legacy-v1.nxenc"
    restored = tmp_path / "legacy-restored.dump"
    # Legacy v1 marker is deliberately not accepted by the v2 purpose-bound reader.
    source.write_bytes(b"NEXORA-ENCRYPTED-BACKUP\x00\x01" + b"\x00\x00\x00\x01" + b"{}")
    with pytest.raises(BackupEncryptionError, match="unknown encrypted backup format"):
        decrypt_backup_file(
            source, restored, tenant_id="tenant-a", backup_id="legacy",
            expected_plaintext_sha256=hashlib.sha256(b"").hexdigest(),
            expected_plaintext_bytes=0, kms=FakeKMS(),
        )
    assert not restored.exists()


def test_envelope_header_binds_expected_purpose_and_resource(tmp_path: Path):
    import json
    import struct
    import nexora.security.backup_encryption as encryption

    kms = FakeKMS()
    source = tmp_path / "source.dump"
    encrypted = tmp_path / "bound.enc"
    restored = tmp_path / "restored.dump"
    source.write_bytes(b"purpose and resource binding")
    encrypt_backup_file(
        source, encrypted, tenant_id="tenant-a", backup_id="backup-bound", kms=kms
    )

    raw = encrypted.read_bytes()
    offset = len(encryption._MAGIC)
    header_length = struct.unpack(">I", raw[offset:offset + 4])[0]
    header = json.loads(raw[offset + 4:offset + 4 + header_length])
    assert header["version"] == 2
    assert header["purpose"] == "backup:backup-bound"
    assert header["resource_id"] == "backup-bound"

    header["purpose"] = "backup:other"
    changed = json.dumps(header, sort_keys=True, separators=(",", ":")).encode()
    tampered = tmp_path / "tampered.enc"
    tampered.write_bytes(
        encryption._MAGIC + struct.pack(">I", len(changed)) + changed
        + raw[offset + 4 + header_length:]
    )
    with pytest.raises(BackupEncryptionError, match="purpose or resource"):
        decrypt_backup_file(
            tampered, restored, tenant_id="tenant-a", backup_id="backup-bound",
            expected_plaintext_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
            expected_plaintext_bytes=source.stat().st_size, kms=kms,
        )
    assert not restored.exists()
