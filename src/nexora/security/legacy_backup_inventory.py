"""Metadata-only inventory for legacy encrypted backup envelope v1.

This module never unwraps keys, decrypts payloads, or emits wrapped key material.
It is intentionally separate from the normal backup decryptor and is safe to
run only against an explicitly authorized inventory source.
"""
from __future__ import annotations

import base64
from dataclasses import dataclass
from enum import Enum
import hashlib
import json
from pathlib import Path
import struct
from typing import Any

V1_MAGIC = b"NEXORA-ENCRYPTED-BACKUP\x00\x01"
HEADER_LIMIT = 64 * 1024
NONCE_BYTES = 12
TAG_BYTES = 16
ALGORITHM = "AES-256-GCM"


class InventoryStatus(str, Enum):
    ELIGIBLE_FOR_REVIEW = "ELIGIBLE_FOR_REVIEW"
    QUARANTINED = "QUARANTINED"


@dataclass(frozen=True, slots=True)
class TrustedBackupManifest:
    """Independently sourced manifest evidence; never derive it from this object."""

    tenant_id: str
    backup_id: str
    plaintext_bytes: int
    plaintext_sha256: str
    manifest_id: str

    def __post_init__(self) -> None:
        for name, value in (
            ("tenant_id", self.tenant_id),
            ("backup_id", self.backup_id),
            ("manifest_id", self.manifest_id),
        ):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} is required")
        if (
            isinstance(self.plaintext_bytes, bool)
            or not isinstance(self.plaintext_bytes, int)
            or self.plaintext_bytes < 0
        ):
            raise ValueError("plaintext_bytes must be a non-negative integer")
        if (
            not isinstance(self.plaintext_sha256, str)
            or len(self.plaintext_sha256) != 64
            or any(ch not in "0123456789abcdef" for ch in self.plaintext_sha256)
        ):
            raise ValueError("plaintext_sha256 must be a lowercase SHA-256 digest")


@dataclass(frozen=True, slots=True)
class LegacyBackupInventoryRecord:
    source_locator: str
    object_version: str
    encrypted_bytes: int
    encrypted_sha256: str
    envelope_version: int | None
    tenant_id: str | None
    backup_id: str | None
    key_id: str | None
    manifest_id: str | None
    expected_plaintext_bytes: int | None
    expected_plaintext_sha256: str | None
    status: InventoryStatus
    reason_code: str


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate header key")
        result[key] = value
    return result


def _read_v1_header(path: Path) -> tuple[dict[str, Any] | None, str]:
    with path.open("rb") as stream:
        if stream.read(len(V1_MAGIC)) != V1_MAGIC:
            return None, "UNKNOWN_ENVELOPE"
        raw_length = stream.read(4)
        if len(raw_length) != 4:
            return None, "TRUNCATED_HEADER_LENGTH"
        header_length = struct.unpack(">I", raw_length)[0]
        if not 1 <= header_length <= HEADER_LIMIT:
            return None, "INVALID_HEADER_LENGTH"
        raw_header = stream.read(header_length)
        if len(raw_header) != header_length:
            return None, "TRUNCATED_HEADER"
        if path.stat().st_size < stream.tell() + TAG_BYTES:
            return None, "TRUNCATED_ENVELOPE"
    try:
        header = json.loads(raw_header.decode("utf-8"), object_pairs_hook=_unique_object)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
        return None, "INVALID_HEADER_JSON"
    if not isinstance(header, dict):
        return None, "INVALID_HEADER_SHAPE"
    if type(header.get("version")) is not int or header.get("version") != 1 or header.get("algorithm") != ALGORITHM:
        return None, "UNSUPPORTED_VERSION_OR_ALGORITHM"
    required = ("tenant_id", "backup_id", "key_id", "nonce", "wrapped_data_key")
    if set(header) != {"version", "algorithm", *required}:
        return None, "UNSUPPORTED_HEADER_FIELDS"
    if any(not isinstance(header.get(field), str) or not header[field].strip() for field in required):
        return None, "MISSING_HEADER_IDENTITY"
    try:
        nonce = base64.b64decode(header["nonce"], validate=True)
        wrapped_key = base64.b64decode(header["wrapped_data_key"], validate=True)
    except (ValueError, TypeError):
        return None, "INVALID_KEY_METADATA_ENCODING"
    if len(nonce) != NONCE_BYTES or not wrapped_key:
        return None, "INVALID_KEY_METADATA"
    return header, "OK"


def inventory_legacy_v1_backup(
    source: str | Path,
    *,
    source_locator: str,
    object_version: str,
    trusted_manifest: TrustedBackupManifest | None,
) -> LegacyBackupInventoryRecord:
    """Inventory a v1 candidate without KMS access or plaintext processing.

    A candidate is only eligible for a separately authorized recovery review.
    Missing/conflicting manifest evidence is quarantined. The function hashes
    ciphertext bytes only and deliberately omits nonce and wrapped key bytes.
    """
    path = Path(source)
    if not isinstance(source_locator, str) or not source_locator.strip():
        raise ValueError("source_locator is required")
    if not isinstance(object_version, str) or not object_version.strip():
        raise ValueError("object_version is required")
    if not path.is_file():
        raise FileNotFoundError(path)

    before = path.stat()
    encrypted_hash = hashlib.sha256()
    encrypted_bytes = 0
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            encrypted_hash.update(chunk)
            encrypted_bytes += len(chunk)

    header, parse_status = _read_v1_header(path)
    after = path.stat()
    stable_fields = ("st_dev", "st_ino", "st_size", "st_mtime_ns", "st_ctime_ns")
    if any(getattr(before, field) != getattr(after, field) for field in stable_fields):
        raise RuntimeError("source backup changed during inventory")
    tenant_id = header.get("tenant_id") if header else None
    backup_id = header.get("backup_id") if header else None
    key_id = header.get("key_id") if header else None

    manifest_id = trusted_manifest.manifest_id if trusted_manifest else None
    expected_bytes = trusted_manifest.plaintext_bytes if trusted_manifest else None
    expected_hash = trusted_manifest.plaintext_sha256 if trusted_manifest else None

    status = InventoryStatus.QUARANTINED
    reason = parse_status
    if header is not None:
        if trusted_manifest is None:
            reason = "MISSING_TRUSTED_MANIFEST"
        elif (
            trusted_manifest.tenant_id != tenant_id
            or trusted_manifest.backup_id != backup_id
        ):
            reason = "MANIFEST_IDENTITY_MISMATCH"
        else:
            status = InventoryStatus.ELIGIBLE_FOR_REVIEW
            reason = "METADATA_MATCH_REQUIRES_AUTHORIZED_RECOVERY_REVIEW"

    return LegacyBackupInventoryRecord(
        source_locator=source_locator,
        object_version=object_version,
        encrypted_bytes=encrypted_bytes,
        encrypted_sha256=encrypted_hash.hexdigest(),
        envelope_version=1 if header is not None else None,
        tenant_id=tenant_id,
        backup_id=backup_id,
        key_id=key_id,
        manifest_id=manifest_id,
        expected_plaintext_bytes=expected_bytes,
        expected_plaintext_sha256=expected_hash,
        status=status,
        reason_code=reason,
    )
