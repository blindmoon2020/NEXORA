"""Streaming envelope encryption for backup artifacts.

The module encrypts backup bytes with AES-256-GCM and delegates data-key
generation, wrapping, unwrapping, rotation and revocation to an external KMS.
It intentionally contains no local production key store or fallback.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path
import struct
import tempfile
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from nexora.security.storage_contracts import KeyManagementProvider

_MAGIC = b"NEXORA-ENCRYPTED-BACKUP\x00\x02"
_HEADER_LIMIT = 64 * 1024
_NONCE_BYTES = 12
_TAG_BYTES = 16
_CHUNK_BYTES = 1024 * 1024
_ALGORITHM = "AES-256-GCM"


class BackupEncryptionError(RuntimeError):
    """Raised when an encrypted backup cannot be safely created or opened."""


def _new_private_temp(destination: Path) -> tuple[int, Path]:
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=f".{destination.name}.", suffix=".tmp", dir=destination.parent)
    os.chmod(name, 0o600)
    return fd, Path(name)


def _fsync_directory(directory: Path) -> None:
    """Persist directory-entry changes on platforms that expose directory fsync.

    Windows' standard-library file APIs cannot open directory handles for fsync.
    File contents are still flushed before publication; on Windows, durability
    of the directory entry is therefore subject to the filesystem/OS guarantees.
    """
    if os.name == "nt":
        return
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
    directory_fd = os.open(directory, flags)
    try:
        os.fsync(directory_fd)
    finally:
        os.close(directory_fd)


def _publish_no_replace(temp_path: Path, destination: Path) -> None:
    """Atomically publish a same-filesystem temporary file without clobbering a target."""
    os.link(temp_path, destination)
    temp_path.unlink()
    _fsync_directory(destination.parent)


def _validate_paths(source: Path, destination: Path) -> None:
    if not source.is_file():
        raise FileNotFoundError(source)
    if source.resolve() == destination.resolve():
        raise ValueError("source and destination must differ")
    if destination.exists():
        raise FileExistsError(destination)


def encrypt_backup_file(
    source: str | Path,
    destination: str | Path,
    *,
    tenant_id: str,
    backup_id: str,
    kms: KeyManagementProvider,
) -> dict[str, Any]:
    """Encrypt a file without loading it all into memory.

    The KMS returns a fresh 256-bit data-encryption key (DEK) and its wrapped
    representation. Tenant and backup identifiers are authenticated as AAD.
    """
    src, dst = Path(source), Path(destination)
    _validate_paths(src, dst)
    if not tenant_id.strip() or not backup_id.strip():
        raise ValueError("tenant_id and backup_id are required")

    purpose = f"backup:{backup_id}"
    data_key = kms.generate_data_key(
        tenant_id=tenant_id, purpose=purpose, resource_id=backup_id
    )
    if data_key.algorithm != _ALGORITHM or len(data_key.plaintext_key) != 32:
        raise BackupEncryptionError("KMS must return an AES-256-GCM 256-bit data key")
    nonce = os.urandom(_NONCE_BYTES)
    header = {
        "version": 2,
        "tenant_id": tenant_id,
        "backup_id": backup_id,
        "purpose": purpose,
        "resource_id": backup_id,
        "key_id": data_key.key_id,
        "algorithm": _ALGORITHM,
        "nonce": base64.b64encode(nonce).decode("ascii"),
        "wrapped_data_key": base64.b64encode(data_key.wrapped_key).decode("ascii"),
    }
    header_bytes = json.dumps(header, sort_keys=True, separators=(",", ":")).encode("utf-8")
    if len(header_bytes) > _HEADER_LIMIT:
        raise BackupEncryptionError("encrypted backup metadata exceeds the supported limit")
    aad = _MAGIC + header_bytes
    encryptor = Cipher(algorithms.AES(data_key.plaintext_key), modes.GCM(nonce)).encryptor()
    encryptor.authenticate_additional_data(aad)

    fd, temp_path = _new_private_temp(dst)
    try:
        with src.open("rb") as input_file, os.fdopen(fd, "wb") as output_file:
            source_before = os.fstat(input_file.fileno())
            plaintext_digest = hashlib.sha256()
            output_file.write(_MAGIC)
            output_file.write(struct.pack(">I", len(header_bytes)))
            output_file.write(header_bytes)
            while chunk := input_file.read(_CHUNK_BYTES):
                plaintext_digest.update(chunk)
                output_file.write(encryptor.update(chunk))
            source_after = os.fstat(input_file.fileno())
            stable_fields = ("st_dev", "st_ino", "st_size", "st_mtime_ns", "st_ctime_ns")
            if any(getattr(source_before, field) != getattr(source_after, field) for field in stable_fields):
                raise BackupEncryptionError("source backup changed during encryption")
            output_file.write(encryptor.finalize())
            output_file.write(encryptor.tag)
            output_file.flush()
            os.fsync(output_file.fileno())
        _publish_no_replace(temp_path, dst)
    except Exception:
        try:
            os.close(fd)
        except OSError:
            pass
        temp_path.unlink(missing_ok=True)
        raise
    encrypted_digest = hashlib.sha256()
    with dst.open("rb") as encrypted_file:
        while chunk := encrypted_file.read(_CHUNK_BYTES):
            encrypted_digest.update(chunk)
    return {
        "tenant_id": tenant_id,
        "backup_id": backup_id,
        "key_id": data_key.key_id,
        "algorithm": _ALGORITHM,
        "plaintext_bytes": source_before.st_size,
        "plaintext_sha256": plaintext_digest.hexdigest(),
        "encrypted_bytes": dst.stat().st_size,
        "encrypted_sha256": encrypted_digest.hexdigest(),
    }


def decrypt_backup_file(
    source: str | Path,
    destination: str | Path,
    *,
    tenant_id: str,
    backup_id: str,
    expected_plaintext_sha256: str,
    expected_plaintext_bytes: int,
    kms: KeyManagementProvider,
) -> dict[str, Any]:
    """Decrypt only when GCM and the external manifest plaintext digest/size both match."""
    src, dst = Path(source), Path(destination)
    if not src.is_file():
        raise FileNotFoundError(src)
    if src.resolve() == dst.resolve():
        raise ValueError("source and destination must differ")
    if dst.exists():
        raise FileExistsError(dst)
    if (not isinstance(expected_plaintext_sha256, str)
            or len(expected_plaintext_sha256) != 64
            or any(char not in "0123456789abcdef" for char in expected_plaintext_sha256)):
        raise ValueError("expected_plaintext_sha256 must be a lowercase SHA-256 digest")
    if (isinstance(expected_plaintext_bytes, bool)
            or not isinstance(expected_plaintext_bytes, int)
            or expected_plaintext_bytes < 0):
        raise ValueError("expected_plaintext_bytes must be a non-negative integer")

    with src.open("rb") as input_file:
        if input_file.read(len(_MAGIC)) != _MAGIC:
            raise BackupEncryptionError("unknown encrypted backup format")
        raw_length = input_file.read(4)
        if len(raw_length) != 4:
            raise BackupEncryptionError("truncated encrypted backup header")
        header_length = struct.unpack(">I", raw_length)[0]
        if not 1 <= header_length <= _HEADER_LIMIT:
            raise BackupEncryptionError("invalid encrypted backup header length")
        header_bytes = input_file.read(header_length)
        if len(header_bytes) != header_length:
            raise BackupEncryptionError("truncated encrypted backup metadata")
        try:
            header = json.loads(header_bytes)
            if header["version"] != 2 or header["algorithm"] != _ALGORITHM:
                raise BackupEncryptionError("unsupported encrypted backup version or algorithm")
            expected_purpose = f"backup:{backup_id}"
            if (header["tenant_id"] != tenant_id or header["backup_id"] != backup_id
                    or header["purpose"] != expected_purpose
                    or header["resource_id"] != backup_id):
                raise BackupEncryptionError("encrypted backup tenant, purpose or resource binding mismatch")
            key_id = header["key_id"]
            nonce = base64.b64decode(header["nonce"], validate=True)
            wrapped_key = base64.b64decode(header["wrapped_data_key"], validate=True)
        except BackupEncryptionError:
            raise
        except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            raise BackupEncryptionError("invalid encrypted backup metadata") from exc
        if not isinstance(key_id, str) or not key_id.strip() or len(nonce) != _NONCE_BYTES or not wrapped_key:
            raise BackupEncryptionError("invalid key identifier, nonce or wrapped key")
        payload_start = input_file.tell()
        total_size = src.stat().st_size
        ciphertext_length = total_size - payload_start - _TAG_BYTES
        if ciphertext_length < 0:
            raise BackupEncryptionError("encrypted backup is truncated")
        input_file.seek(total_size - _TAG_BYTES)
        tag = input_file.read(_TAG_BYTES)
        input_file.seek(payload_start)

        plaintext_key = kms.decrypt_data_key(
            tenant_id=tenant_id, key_id=key_id, wrapped_key=wrapped_key,
            purpose=expected_purpose, resource_id=backup_id,
        )
        if not isinstance(plaintext_key, bytes) or len(plaintext_key) != 32:
            raise BackupEncryptionError("KMS returned an invalid AES-256 data key")
        decryptor = Cipher(algorithms.AES(plaintext_key), modes.GCM(nonce, tag)).decryptor()
        decryptor.authenticate_additional_data(_MAGIC + header_bytes)

        fd, temp_path = _new_private_temp(dst)
        try:
            remaining = ciphertext_length
            plaintext_digest = hashlib.sha256()
            plaintext_bytes = 0
            with os.fdopen(fd, "wb") as output_file:
                while remaining:
                    chunk = input_file.read(min(_CHUNK_BYTES, remaining))
                    if not chunk:
                        raise BackupEncryptionError("encrypted backup ciphertext is truncated")
                    remaining -= len(chunk)
                    plaintext_chunk = decryptor.update(chunk)
                    plaintext_digest.update(plaintext_chunk)
                    plaintext_bytes += len(plaintext_chunk)
                    output_file.write(plaintext_chunk)
                try:
                    final_chunk = decryptor.finalize()
                except InvalidTag as exc:
                    raise BackupEncryptionError("encrypted backup authentication failed") from exc
                plaintext_digest.update(final_chunk)
                plaintext_bytes += len(final_chunk)
                output_file.write(final_chunk)
                if (plaintext_bytes != expected_plaintext_bytes
                        or plaintext_digest.hexdigest() != expected_plaintext_sha256):
                    raise BackupEncryptionError(
                        "decrypted backup plaintext does not match manifest digest or size"
                    )
                output_file.flush()
                os.fsync(output_file.fileno())
            _publish_no_replace(temp_path, dst)
        except Exception:
            try:
                os.close(fd)
            except OSError:
                pass
            temp_path.unlink(missing_ok=True)
            raise

    return {
        "tenant_id": tenant_id,
        "backup_id": backup_id,
        "key_id": key_id,
        "algorithm": _ALGORITHM,
        "encrypted_bytes": src.stat().st_size,
        "restored_bytes": dst.stat().st_size,
        "plaintext_bytes": plaintext_bytes,
        "plaintext_sha256": plaintext_digest.hexdigest(),
    }
