"""Isolated, streaming legacy-v1 to purpose-bound-v2 backup rewrap.

This recovery-only utility never writes plaintext to disk. It requires two
independent approvals verified by an injected verifier, independently trusted
manifest metadata, a legacy unwrap provider, and a purpose-bound v2 KMS.
It is not registered in the normal backup decryptor/runtime.
"""
from __future__ import annotations

import base64
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import struct
import tempfile
from typing import Protocol

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from nexora.security.legacy_backup_inventory import (
    ALGORITHM,
    NONCE_BYTES,
    TAG_BYTES,
    V1_MAGIC,
    HEADER_LIMIT,
    TrustedBackupManifest,
    _read_v1_header,
)
from nexora.security.storage_contracts import DataKey

V2_MAGIC = b"NEXORA-ENCRYPTED-BACKUP\x00\x02"
CHUNK_BYTES = 1024 * 1024


class LegacyBackupSourceIntegrityError(ValueError):
    """The downloaded legacy object cannot be trusted as the inventoried source."""


class LegacyKeyUnwrapper(Protocol):
    def decrypt_data_key(self, *, tenant_id: str, key_id: str, wrapped_key: bytes) -> bytes:
        """Unwrap only a historical v1 DEK under the legacy tenant/key policy."""


class PurposeBoundKeyProvider(Protocol):
    def generate_data_key(self, *, tenant_id: str, purpose: str, resource_id: str) -> DataKey:
        """Create a fresh DEK bound to tenant, purpose and resource."""

    def decrypt_data_key(
        self, *, tenant_id: str, key_id: str, wrapped_key: bytes,
        purpose: str, resource_id: str,
    ) -> bytes:
        """Unwrap only when tenant, purpose and resource match the original KMS wrap context."""


@dataclass(frozen=True, slots=True)
class RecoveryApproval:
    approval_id: str
    approver_id: str
    scope: str
    evidence_ref: str

    def __post_init__(self) -> None:
        for name, value in (
            ("approval_id", self.approval_id),
            ("approver_id", self.approver_id),
            ("scope", self.scope),
            ("evidence_ref", self.evidence_ref),
        ):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} is required")


class TrustedInventoryEvidenceVerifier(Protocol):
    def verify(
        self,
        *,
        manifest: TrustedBackupManifest,
        source_locator: str,
        object_version: str,
        encrypted_bytes: int,
        encrypted_sha256: str,
    ) -> bool:
        """Verify the manifest and inventory record against trusted provenance."""


class RecoveryApprovalVerifier(Protocol):
    def verify(
        self,
        *,
        tenant_id: str,
        backup_id: str,
        source_locator: str,
        object_version: str,
        approvals: tuple[RecoveryApproval, RecoveryApproval],
    ) -> bool:
        """Verify signatures, identities, scope, expiry and separation of duties."""


@dataclass(frozen=True, slots=True)
class LegacyBackupRewrapReceipt:
    status: str
    tenant_id: str
    backup_id: str
    source_locator: str
    source_object_version: str
    source_encrypted_bytes: int
    source_encrypted_sha256: str
    destination_locator: str
    destination_encrypted_bytes: int
    destination_encrypted_sha256: str
    source_key_id: str
    destination_key_id: str
    manifest_id: str
    plaintext_bytes: int
    plaintext_sha256: str
    approval_ids: tuple[str, str]


def _hash_file(path: Path) -> tuple[int, str]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as stream:
        while chunk := stream.read(CHUNK_BYTES):
            digest.update(chunk)
            size += len(chunk)
    return size, digest.hexdigest()


class LegacyBackupDestinationIntegrityError(ValueError):
    """An existing immutable v2 destination fails envelope or manifest verification."""


@dataclass(frozen=True, slots=True)
class VerifiedV2Backup:
    key_id: str
    encrypted_bytes: int
    encrypted_sha256: str
    plaintext_bytes: int
    plaintext_sha256: str


def verify_v2_backup_file(
    source: str | Path,
    *,
    tenant_id: str,
    backup_id: str,
    expected_plaintext_sha256: str,
    expected_plaintext_bytes: int,
    kms: PurposeBoundKeyProvider,
) -> VerifiedV2Backup:
    """Authenticate an existing v2 object and hash plaintext without writing plaintext."""
    src = Path(source)
    if not src.is_file():
        raise FileNotFoundError(src)
    if (not isinstance(expected_plaintext_sha256, str)
            or len(expected_plaintext_sha256) != 64
            or any(ch not in "0123456789abcdef" for ch in expected_plaintext_sha256)):
        raise ValueError("expected_plaintext_sha256 must be a lowercase SHA-256 digest")
    if (isinstance(expected_plaintext_bytes, bool)
            or not isinstance(expected_plaintext_bytes, int)
            or expected_plaintext_bytes < 0):
        raise ValueError("expected_plaintext_bytes must be a non-negative integer")
    before = src.stat()
    encrypted_bytes, encrypted_sha256 = _hash_file(src)
    if encrypted_bytes != before.st_size:
        raise LegacyBackupDestinationIntegrityError("existing v2 object changed while hashing")
    with src.open("rb") as stream:
        if stream.read(len(V2_MAGIC)) != V2_MAGIC:
            raise LegacyBackupDestinationIntegrityError("existing object is not a v2 encrypted backup")
        raw_length = stream.read(4)
        if len(raw_length) != 4:
            raise LegacyBackupDestinationIntegrityError("existing v2 header length is truncated")
        header_length = struct.unpack(">I", raw_length)[0]
        if not 1 <= header_length <= HEADER_LIMIT:
            raise LegacyBackupDestinationIntegrityError("existing v2 header length is invalid")
        header_bytes = stream.read(header_length)
        if len(header_bytes) != header_length:
            raise LegacyBackupDestinationIntegrityError("existing v2 header is truncated")
        def _unique_pairs(pairs):
            result = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError("duplicate v2 header key")
                result[key] = value
            return result
        try:
            header = json.loads(header_bytes, object_pairs_hook=_unique_pairs)
        except (ValueError, TypeError, json.JSONDecodeError) as exc:
            raise LegacyBackupDestinationIntegrityError("existing v2 header is malformed") from exc
        allowed = {"version","tenant_id","backup_id","purpose","resource_id","key_id","algorithm","nonce","wrapped_data_key"}
        if not isinstance(header, dict) or set(header) != allowed:
            raise LegacyBackupDestinationIntegrityError("existing v2 header fields are invalid")
        purpose = f"backup:{backup_id}"
        if (header["version"] != 2 or header["tenant_id"] != tenant_id
                or header["backup_id"] != backup_id or header["purpose"] != purpose
                or header["resource_id"] != backup_id or header["algorithm"] != ALGORITHM):
            raise LegacyBackupDestinationIntegrityError("existing v2 tenant, backup, purpose or resource binding mismatch")
        key_id = header["key_id"]
        if not isinstance(key_id, str) or not key_id.strip():
            raise LegacyBackupDestinationIntegrityError("existing v2 key identifier is invalid")
        try:
            nonce = base64.b64decode(header["nonce"], validate=True)
            wrapped_key = base64.b64decode(header["wrapped_data_key"], validate=True)
        except (ValueError, TypeError) as exc:
            raise LegacyBackupDestinationIntegrityError("existing v2 key metadata encoding is invalid") from exc
        if len(nonce) != NONCE_BYTES or not wrapped_key:
            raise LegacyBackupDestinationIntegrityError("existing v2 nonce or wrapped key is invalid")
        payload_start = stream.tell()
        ciphertext_length = before.st_size - payload_start - TAG_BYTES
        if ciphertext_length < 0:
            raise LegacyBackupDestinationIntegrityError("existing v2 ciphertext is truncated")
        stream.seek(before.st_size - TAG_BYTES)
        tag = stream.read(TAG_BYTES)
        if len(tag) != TAG_BYTES:
            raise LegacyBackupDestinationIntegrityError("existing v2 authentication tag is truncated")
        stream.seek(payload_start)
        plaintext_key = kms.decrypt_data_key(
            tenant_id=tenant_id, key_id=key_id, wrapped_key=wrapped_key,
            purpose=purpose, resource_id=backup_id,
        )
        if not isinstance(plaintext_key, bytes) or len(plaintext_key) != 32:
            raise PermissionError("purpose-bound KMS returned an invalid AES-256 data key")
        decryptor = Cipher(algorithms.AES(plaintext_key), modes.GCM(nonce, tag)).decryptor()
        decryptor.authenticate_additional_data(V2_MAGIC + header_bytes)
        digest = hashlib.sha256()
        plaintext_bytes = 0
        remaining = ciphertext_length
        while remaining:
            chunk = stream.read(min(CHUNK_BYTES, remaining))
            if not chunk:
                raise LegacyBackupDestinationIntegrityError("existing v2 ciphertext ended unexpectedly")
            remaining -= len(chunk)
            plaintext = decryptor.update(chunk)
            digest.update(plaintext)
            plaintext_bytes += len(plaintext)
        try:
            final = decryptor.finalize()
        except InvalidTag as exc:
            raise LegacyBackupDestinationIntegrityError("existing v2 GCM authentication failed") from exc
        digest.update(final)
        plaintext_bytes += len(final)
    after = src.stat()
    stable = ("st_dev","st_ino","st_size","st_mtime_ns","st_ctime_ns")
    if any(getattr(before, field) != getattr(after, field) for field in stable):
        raise LegacyBackupDestinationIntegrityError("existing v2 object changed during verification")
    plaintext_sha256 = digest.hexdigest()
    if plaintext_bytes != expected_plaintext_bytes or plaintext_sha256 != expected_plaintext_sha256:
        raise LegacyBackupDestinationIntegrityError("existing v2 plaintext does not match trusted manifest")
    return VerifiedV2Backup(key_id, encrypted_bytes, encrypted_sha256, plaintext_bytes, plaintext_sha256)


def _new_private_temp(destination: Path) -> tuple[int, Path]:
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(
        prefix=f".{destination.name}.", suffix=".rewrap.tmp", dir=destination.parent
    )
    os.chmod(name, 0o600)
    return fd, Path(name)


def _fsync_directory(directory: Path) -> None:
    if os.name == "nt":
        return
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
    directory_fd = os.open(directory, flags)
    try:
        os.fsync(directory_fd)
    finally:
        os.close(directory_fd)


def _publish_no_replace(temp_path: Path, destination: Path) -> None:
    os.link(temp_path, destination)
    try:
        temp_path.unlink()
        _fsync_directory(destination.parent)
    except Exception:
        destination.unlink(missing_ok=True)
        try:
            _fsync_directory(destination.parent)
        except OSError:
            pass
        raise


def rewrap_legacy_v1_backup_file(
    source: str | Path,
    destination: str | Path,
    *,
    tenant_id: str,
    backup_id: str,
    source_locator: str,
    object_version: str,
    expected_source_encrypted_bytes: int,
    expected_source_encrypted_sha256: str,
    trusted_manifest: TrustedBackupManifest,
    inventory_verifier: TrustedInventoryEvidenceVerifier,
    approvals: tuple[RecoveryApproval, RecoveryApproval],
    approval_verifier: RecoveryApprovalVerifier,
    legacy_kms: LegacyKeyUnwrapper,
    v2_kms: PurposeBoundKeyProvider,
) -> LegacyBackupRewrapReceipt:
    """Stream authenticated v1 plaintext directly into a v2 ciphertext temp file.

    Plaintext exists only in bounded process memory. Publication occurs only
    after v1 GCM authentication and the trusted plaintext digest/size both pass.
    The destination is created atomically without replacement.
    """
    src, dst = Path(source), Path(destination)
    if not isinstance(trusted_manifest, TrustedBackupManifest):
        raise TypeError("trusted_manifest must be independently verified manifest metadata")
    if src.is_symlink() or not src.is_file():
        raise ValueError("source must be a regular, non-symlink file")
    if src.resolve() == dst.resolve():
        raise ValueError("source and destination must differ")
    if dst.exists() or dst.is_symlink():
        raise FileExistsError(dst)
    for name, value in (
        ("tenant_id", tenant_id),
        ("backup_id", backup_id),
        ("source_locator", source_locator),
        ("object_version", object_version),
    ):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{name} is required")
    if trusted_manifest.tenant_id != tenant_id or trusted_manifest.backup_id != backup_id:
        raise PermissionError("trusted manifest identity does not match the requested backup")
    if len(approvals) != 2 or approvals[0].approver_id == approvals[1].approver_id:
        raise PermissionError("two distinct human approvers are required")
    if any(item.scope != "legacy-backup-rewrap" for item in approvals):
        raise PermissionError("approval scope is not authorized for legacy backup rewrap")
    if approvals[0].approval_id == approvals[1].approval_id:
        raise PermissionError("approval records must be distinct")
    if not approval_verifier.verify(
        tenant_id=tenant_id,
        backup_id=backup_id,
        source_locator=source_locator,
        object_version=object_version,
        approvals=approvals,
    ):
        raise PermissionError("independent recovery approval verification failed")

    if (
        isinstance(expected_source_encrypted_bytes, bool)
        or not isinstance(expected_source_encrypted_bytes, int)
        or expected_source_encrypted_bytes < 0
    ):
        raise ValueError("expected_source_encrypted_bytes must be a non-negative integer")
    if (
        not isinstance(expected_source_encrypted_sha256, str)
        or len(expected_source_encrypted_sha256) != 64
        or any(ch not in "0123456789abcdef" for ch in expected_source_encrypted_sha256)
    ):
        raise ValueError("expected_source_encrypted_sha256 must be a lowercase SHA-256 digest")

    source_before = src.stat()
    source_bytes, source_digest = _hash_file(src)
    if source_bytes != source_before.st_size:
        raise RuntimeError("source backup changed while hashing")
    if (
        source_bytes != expected_source_encrypted_bytes
        or source_digest != expected_source_encrypted_sha256
    ):
        raise LegacyBackupSourceIntegrityError("source encrypted bytes or digest do not match trusted inventory")
    if not inventory_verifier.verify(
        manifest=trusted_manifest,
        source_locator=source_locator,
        object_version=object_version,
        encrypted_bytes=source_bytes,
        encrypted_sha256=source_digest,
    ):
        raise PermissionError("independent inventory/manifest provenance verification failed")

    header, reason = _read_v1_header(src)
    if header is None:
        raise LegacyBackupSourceIntegrityError(f"legacy v1 envelope rejected: {reason}")
    if header["tenant_id"] != tenant_id or header["backup_id"] != backup_id:
        raise LegacyBackupSourceIntegrityError("legacy envelope tenant or backup identity mismatch")

    with src.open("rb") as input_file:
        if input_file.read(len(V1_MAGIC)) != V1_MAGIC:
            raise LegacyBackupSourceIntegrityError("unknown legacy envelope")
        raw_length = input_file.read(4)
        if len(raw_length) != 4:
            raise LegacyBackupSourceIntegrityError("truncated legacy header length")
        header_length = struct.unpack(">I", raw_length)[0]
        if not 1 <= header_length <= HEADER_LIMIT:
            raise LegacyBackupSourceIntegrityError("invalid legacy header length")
        header_bytes = input_file.read(header_length)
        if len(header_bytes) != header_length:
            raise LegacyBackupSourceIntegrityError("truncated legacy header")
        payload_start = input_file.tell()
        total_size = source_before.st_size
        ciphertext_length = total_size - payload_start - TAG_BYTES
        if ciphertext_length < 0:
            raise LegacyBackupSourceIntegrityError("legacy ciphertext is truncated")
        input_file.seek(total_size - TAG_BYTES)
        tag = input_file.read(TAG_BYTES)
        if len(tag) != TAG_BYTES:
            raise LegacyBackupSourceIntegrityError("legacy authentication tag is truncated")
        input_file.seek(payload_start)

        try:
            nonce = base64.b64decode(header["nonce"], validate=True)
            wrapped_key = base64.b64decode(header["wrapped_data_key"], validate=True)
        except (ValueError, TypeError) as exc:
            raise LegacyBackupSourceIntegrityError("legacy key metadata encoding is invalid") from exc
        if len(nonce) != NONCE_BYTES or not wrapped_key:
            raise LegacyBackupSourceIntegrityError("legacy nonce or wrapped key is invalid")

        legacy_key = legacy_kms.decrypt_data_key(
            tenant_id=tenant_id,
            key_id=header["key_id"],
            wrapped_key=wrapped_key,
        )
        if not isinstance(legacy_key, bytes) or len(legacy_key) != 32:
            raise PermissionError("legacy KMS returned an invalid AES-256 data key")

        purpose = f"backup:{backup_id}"
        data_key = v2_kms.generate_data_key(
            tenant_id=tenant_id, purpose=purpose, resource_id=backup_id
        )
        if (
            not isinstance(data_key, DataKey)
            or data_key.algorithm != ALGORITHM
            or len(data_key.plaintext_key) != 32
        ):
            raise ValueError("v2 KMS must return an AES-256-GCM 256-bit data key")

        v2_nonce = os.urandom(NONCE_BYTES)
        v2_header = {
            "version": 2,
            "tenant_id": tenant_id,
            "backup_id": backup_id,
            "purpose": purpose,
            "resource_id": backup_id,
            "key_id": data_key.key_id,
            "algorithm": ALGORITHM,
            "nonce": base64.b64encode(v2_nonce).decode("ascii"),
            "wrapped_data_key": base64.b64encode(data_key.wrapped_key).decode("ascii"),
        }
        v2_header_bytes = json.dumps(
            v2_header, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
        if len(v2_header_bytes) > HEADER_LIMIT:
            raise ValueError("v2 encrypted backup metadata exceeds the supported limit")

        legacy_decryptor = Cipher(
            algorithms.AES(legacy_key), modes.GCM(nonce, tag)
        ).decryptor()
        legacy_decryptor.authenticate_additional_data(V1_MAGIC + header_bytes)
        v2_encryptor = Cipher(
            algorithms.AES(data_key.plaintext_key), modes.GCM(v2_nonce)
        ).encryptor()
        v2_encryptor.authenticate_additional_data(V2_MAGIC + v2_header_bytes)

        fd, temp_path = _new_private_temp(dst)
        try:
            plaintext_digest = hashlib.sha256()
            plaintext_bytes = 0
            with os.fdopen(fd, "wb") as output_file:
                output_file.write(V2_MAGIC)
                output_file.write(struct.pack(">I", len(v2_header_bytes)))
                output_file.write(v2_header_bytes)
                remaining = ciphertext_length
                while remaining:
                    chunk = input_file.read(min(CHUNK_BYTES, remaining))
                    if not chunk:
                        raise ValueError("legacy ciphertext ended unexpectedly")
                    remaining -= len(chunk)
                    plaintext_chunk = legacy_decryptor.update(chunk)
                    plaintext_digest.update(plaintext_chunk)
                    plaintext_bytes += len(plaintext_chunk)
                    output_file.write(v2_encryptor.update(plaintext_chunk))
                try:
                    final_plaintext = legacy_decryptor.finalize()
                except InvalidTag as exc:
                    raise LegacyBackupSourceIntegrityError("legacy backup authentication failed") from exc
                plaintext_digest.update(final_plaintext)
                plaintext_bytes += len(final_plaintext)
                if (
                    plaintext_bytes != trusted_manifest.plaintext_bytes
                    or plaintext_digest.hexdigest() != trusted_manifest.plaintext_sha256
                ):
                    raise LegacyBackupSourceIntegrityError("legacy plaintext does not match trusted manifest")
                output_file.write(v2_encryptor.update(final_plaintext))
                output_file.write(v2_encryptor.finalize())
                output_file.write(v2_encryptor.tag)
                output_file.flush()
                os.fsync(output_file.fileno())

            source_after = src.stat()
            stable_fields = ("st_dev", "st_ino", "st_size", "st_mtime_ns", "st_ctime_ns")
            if any(
                getattr(source_before, field) != getattr(source_after, field)
                for field in stable_fields
            ):
                raise LegacyBackupSourceIntegrityError("source backup changed during rewrap")
            destination_bytes, destination_digest = _hash_file(temp_path)
            _publish_no_replace(temp_path, dst)
        except Exception:
            try:
                os.close(fd)
            except OSError:
                pass
            temp_path.unlink(missing_ok=True)
            raise

    return LegacyBackupRewrapReceipt(
        status="REWRAPPED_VERIFIED",
        tenant_id=tenant_id,
        backup_id=backup_id,
        source_locator=source_locator,
        source_object_version=object_version,
        source_encrypted_bytes=source_bytes,
        source_encrypted_sha256=source_digest,
        destination_locator=str(dst),
        destination_encrypted_bytes=destination_bytes,
        destination_encrypted_sha256=destination_digest,
        source_key_id=header["key_id"],
        destination_key_id=data_key.key_id,
        manifest_id=trusted_manifest.manifest_id,
        plaintext_bytes=plaintext_bytes,
        plaintext_sha256=plaintext_digest.hexdigest(),
        approval_ids=(approvals[0].approval_id, approvals[1].approval_id),
    )
