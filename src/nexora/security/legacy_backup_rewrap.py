"""Isolated, ciphertext-only migration of legacy v1 backups to v2.

This module is deliberately not imported by the normal backup decryptor.
It unwraps a v1 DEK through an explicitly supplied legacy-only adapter,
streams authenticated plaintext directly into a v2 AES-GCM encryptor, and
publishes only after BOTH GCM authentication and the trusted plaintext
manifest checks succeed. Plaintext is never written to a file.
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
from typing import Any, Protocol

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

from nexora.security.legacy_backup_inventory import InventoryStatus, LegacyBackupInventoryRecord
from nexora.security.storage_contracts import KeyManagementProvider

V1_MAGIC = b"NEXORA-ENCRYPTED-BACKUP\x00\x01"
V2_MAGIC = b"NEXORA-ENCRYPTED-BACKUP\x00\x02"
_HEADER_LIMIT = 64 * 1024
_NONCE_BYTES = 12
_TAG_BYTES = 16
_CHUNK_BYTES = 1024 * 1024
_ALGORITHM = "AES-256-GCM"


class LegacyRewrapError(RuntimeError):
    """Raised when a legacy backup cannot be safely migrated."""


class LegacyKeyUnwrapper(Protocol):
    """Narrow adapter for the historical v1 KMS contract only.

    Historical v1 unwrap accepted tenant/key/wrapped DEK and did not enforce
    purpose/resource context. Implementations must be isolated, read-only,
    explicitly authorized and independently audited. Never use this protocol
    for new encryption or normal application decrypt operations.
    """

    def decrypt_data_key(
        self, *, tenant_id: str, key_id: str, wrapped_key: bytes
    ) -> bytes:
        """Return the legacy 256-bit DEK or fail closed."""


@dataclass(frozen=True, slots=True)
class TrustedLegacyManifest:
    tenant_id: str
    backup_id: str
    plaintext_bytes: int
    plaintext_sha256: str
    manifest_id: str

    def __post_init__(self) -> None:
        for field in ("tenant_id", "backup_id", "manifest_id"):
            value = getattr(self, field)
            if not isinstance(value, str) or not value.strip() or value != value.strip():
                raise ValueError(f"{field} must be a non-empty normalized string")
        if (isinstance(self.plaintext_bytes, bool)
                or not isinstance(self.plaintext_bytes, int)
                or self.plaintext_bytes < 0):
            raise ValueError("plaintext_bytes must be a non-negative integer")
        if (not isinstance(self.plaintext_sha256, str)
                or len(self.plaintext_sha256) != 64
                or any(c not in "0123456789abcdef" for c in self.plaintext_sha256)):
            raise ValueError("plaintext_sha256 must be a lowercase SHA-256 digest")


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate header key")
        result[key] = value
    return result


def _read_v1_header(stream: Any) -> tuple[dict[str, Any], bytes, bytes, bytes, int]:
    if stream.read(len(V1_MAGIC)) != V1_MAGIC:
        raise LegacyRewrapError("source is not a v1 encrypted backup")
    raw_length = stream.read(4)
    if len(raw_length) != 4:
        raise LegacyRewrapError("truncated v1 header length")
    header_length = struct.unpack(">I", raw_length)[0]
    if not 1 <= header_length <= _HEADER_LIMIT:
        raise LegacyRewrapError("invalid v1 header length")
    header_bytes = stream.read(header_length)
    if len(header_bytes) != header_length:
        raise LegacyRewrapError("truncated v1 header")
    try:
        header = json.loads(header_bytes, object_pairs_hook=_unique_object)
        if not isinstance(header, dict):
            raise ValueError("header must be an object")
        if header.get("version") != 1 or header.get("algorithm") != _ALGORITHM:
            raise ValueError("unsupported v1 envelope")
        tenant_id = header["tenant_id"]
        backup_id = header["backup_id"]
        key_id = header["key_id"]
        nonce = base64.b64decode(header["nonce"], validate=True)
        wrapped_key = base64.b64decode(header["wrapped_data_key"], validate=True)
    except (KeyError, TypeError, ValueError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise LegacyRewrapError("invalid v1 header metadata") from exc
    if any(not isinstance(v, str) or not v.strip() for v in (tenant_id, backup_id, key_id)):
        raise LegacyRewrapError("invalid v1 identity fields")
    if len(nonce) != _NONCE_BYTES or not wrapped_key:
        raise LegacyRewrapError("invalid v1 nonce or wrapped key")
    return header, header_bytes, nonce, wrapped_key, stream.tell()


def _new_private_temp(destination: Path) -> tuple[int, Path]:
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(
        prefix=f".{destination.name}.", suffix=".rewrap-tmp", dir=destination.parent
    )
    os.chmod(name, 0o600)
    return fd, Path(name)


def _publish_no_replace(temp_path: Path, destination: Path) -> None:
    os.link(temp_path, destination)
    temp_path.unlink()
    if os.name != "nt":
        flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
        directory_fd = os.open(destination.parent, flags)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)


def rewrap_legacy_backup_file(
    source: str | Path,
    destination: str | Path,
    *,
    inventory: LegacyBackupInventoryRecord,
    manifest: TrustedLegacyManifest,
    legacy_kms: LegacyKeyUnwrapper,
    kms_v2: KeyManagementProvider,
) -> dict[str, Any]:
    """Rewrap one v1 backup without writing plaintext to disk.

    The output path must not exist. Source bytes remain untouched. No object
    storage publication, source deletion, key revocation or batch operation is
    performed by this function.
    """
    src, dst = Path(source), Path(destination)
    if src.is_symlink() or not src.is_file():
        raise FileNotFoundError(src)
    if src.resolve() == dst.resolve():
        raise ValueError("source and destination must differ")
    if dst.exists():
        raise FileExistsError(dst)
    if not isinstance(inventory, LegacyBackupInventoryRecord):
        raise TypeError("an independently verified legacy inventory record is required")
    if inventory.status is not InventoryStatus.ELIGIBLE_FOR_REVIEW or inventory.envelope_version != 1:
        raise LegacyRewrapError("inventory record is not eligible for authorized review")
    if not isinstance(manifest, TrustedLegacyManifest):
        raise TypeError("an independently verified TrustedLegacyManifest is required")
    if (inventory.tenant_id != manifest.tenant_id or inventory.backup_id != manifest.backup_id
            or inventory.manifest_id != manifest.manifest_id
            or inventory.expected_plaintext_bytes != manifest.plaintext_bytes
            or inventory.expected_plaintext_sha256 != manifest.plaintext_sha256):
        raise LegacyRewrapError("inventory and trusted manifest evidence mismatch")
    if not callable(getattr(legacy_kms, "decrypt_data_key", None)):
        raise TypeError("legacy_kms must implement decrypt_data_key")
    if not callable(getattr(kms_v2, "generate_data_key", None)):
        raise TypeError("kms_v2 must implement generate_data_key")

    before = src.stat()
    source_digest = _sha256_file(src)
    if inventory.encrypted_bytes != before.st_size or inventory.encrypted_sha256 != source_digest:
        raise LegacyRewrapError("source ciphertext does not match the approved inventory record")
    fd = -1
    temp_path: Path | None = None
    try:
        with src.open("rb") as input_file:
            source_stat = os.fstat(input_file.fileno())
            stable_fields = ("st_dev", "st_ino", "st_size", "st_mtime_ns", "st_ctime_ns")
            if any(getattr(before, field) != getattr(source_stat, field) for field in stable_fields):
                raise LegacyRewrapError("source changed between inventory verification and rewrap")
            header, header_bytes, nonce, wrapped_key, payload_start = _read_v1_header(input_file)
            tenant_id = header["tenant_id"]
            backup_id = header["backup_id"]
            if tenant_id != manifest.tenant_id or backup_id != manifest.backup_id:
                raise LegacyRewrapError("trusted manifest identity mismatch")

            total_size = source_stat.st_size
            ciphertext_length = total_size - payload_start - _TAG_BYTES
            if ciphertext_length < 0:
                raise LegacyRewrapError("truncated v1 ciphertext or authentication tag")
            input_file.seek(total_size - _TAG_BYTES)
            tag = input_file.read(_TAG_BYTES)
            if len(tag) != _TAG_BYTES:
                raise LegacyRewrapError("truncated v1 authentication tag")
            input_file.seek(payload_start)

            # Legacy unwrap is intentionally called only after independent identity checks.
            legacy_key = legacy_kms.decrypt_data_key(
                tenant_id=tenant_id, key_id=header["key_id"], wrapped_key=wrapped_key
            )
            if not isinstance(legacy_key, bytes) or len(legacy_key) != 32:
                raise LegacyRewrapError("legacy KMS returned an invalid AES-256 key")

            purpose = f"backup:{backup_id}"
            new_data_key = kms_v2.generate_data_key(
                tenant_id=tenant_id, purpose=purpose, resource_id=backup_id
            )
            if (new_data_key.algorithm != _ALGORITHM
                    or not isinstance(new_data_key.plaintext_key, bytes)
                    or len(new_data_key.plaintext_key) != 32):
                raise LegacyRewrapError("v2 KMS returned an invalid AES-256 data key")

            new_nonce = os.urandom(_NONCE_BYTES)
            new_header = {
                "version": 2,
                "tenant_id": tenant_id,
                "backup_id": backup_id,
                "purpose": purpose,
                "resource_id": backup_id,
                "key_id": new_data_key.key_id,
                "algorithm": _ALGORITHM,
                "nonce": base64.b64encode(new_nonce).decode("ascii"),
                "wrapped_data_key": base64.b64encode(new_data_key.wrapped_key).decode("ascii"),
            }
            new_header_bytes = json.dumps(
                new_header, sort_keys=True, separators=(",", ":")
            ).encode("utf-8")
            if len(new_header_bytes) > _HEADER_LIMIT:
                raise LegacyRewrapError("v2 metadata exceeds supported header limit")

            old_decryptor = Cipher(
                algorithms.AES(legacy_key), modes.GCM(nonce, tag)
            ).decryptor()
            old_decryptor.authenticate_additional_data(V1_MAGIC + header_bytes)
            new_encryptor = Cipher(
                algorithms.AES(new_data_key.plaintext_key), modes.GCM(new_nonce)
            ).encryptor()
            new_encryptor.authenticate_additional_data(V2_MAGIC + new_header_bytes)

            fd, temp_path = _new_private_temp(dst)
            plaintext_digest = hashlib.sha256()
            plaintext_bytes = 0
            with os.fdopen(fd, "wb") as output_file:
                fd = -1
                output_file.write(V2_MAGIC)
                output_file.write(struct.pack(">I", len(new_header_bytes)))
                output_file.write(new_header_bytes)
                remaining = ciphertext_length
                while remaining:
                    chunk = input_file.read(min(_CHUNK_BYTES, remaining))
                    if not chunk:
                        raise LegacyRewrapError("v1 ciphertext ended unexpectedly")
                    remaining -= len(chunk)
                    plaintext_chunk = old_decryptor.update(chunk)
                    plaintext_digest.update(plaintext_chunk)
                    plaintext_bytes += len(plaintext_chunk)
                    output_file.write(new_encryptor.update(plaintext_chunk))
                try:
                    final_plaintext = old_decryptor.finalize()
                except InvalidTag as exc:
                    raise LegacyRewrapError("v1 AES-GCM authentication failed") from exc
                plaintext_digest.update(final_plaintext)
                plaintext_bytes += len(final_plaintext)
                if (plaintext_bytes != manifest.plaintext_bytes
                        or plaintext_digest.hexdigest() != manifest.plaintext_sha256):
                    raise LegacyRewrapError("plaintext does not match trusted manifest")
                output_file.write(new_encryptor.update(final_plaintext))
                output_file.write(new_encryptor.finalize())
                output_file.write(new_encryptor.tag)
                output_file.flush()
                os.fsync(output_file.fileno())

        after = src.stat()
        if any(getattr(before, field) != getattr(after, field) for field in stable_fields):
            raise LegacyRewrapError("source backup changed during rewrap")
        _publish_no_replace(temp_path, dst)
        temp_path = None

        digest = hashlib.sha256()
        with dst.open("rb") as output_file:
            while chunk := output_file.read(_CHUNK_BYTES):
                digest.update(chunk)
        return {
            "tenant_id": tenant_id,
            "backup_id": backup_id,
            "manifest_id": manifest.manifest_id,
            "source_envelope_version": 1,
            "destination_envelope_version": 2,
            "source_sha256": source_digest,
            "destination_sha256": digest.hexdigest(),
            "destination_bytes": dst.stat().st_size,
            "plaintext_bytes_verified": plaintext_bytes,
            "plaintext_sha256_verified": plaintext_digest.hexdigest(),
            "destination_key_id": new_data_key.key_id,
        }
    except Exception:
        if fd >= 0:
            try:
                os.close(fd)
            except OSError:
                pass
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
        raise


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(_CHUNK_BYTES):
            digest.update(chunk)
    return digest.hexdigest()
