"""Provider-neutral immutable backup storage contracts and evidence validation.

This module defines the boundary for future object-storage adapters. It does not
connect to a cloud provider and cannot itself guarantee remote immutability.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Protocol
import re


_SHA256 = re.compile(r"^[0-9a-f]{64}$")


class BackupStorageError(RuntimeError):
    """Raised when a storage provider violates the backup evidence contract."""


def _required(value: str, field: str) -> None:
    if not isinstance(value, str) or not value.strip() or value != value.strip():
        raise ValueError(f"{field} must be a non-empty normalized string")


def _utc(value: datetime, field: str) -> None:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")


def _sha256(value: str, field: str) -> None:
    if not isinstance(value, str) or not _SHA256.fullmatch(value):
        raise ValueError(f"{field} must be a lowercase SHA-256 hex digest")


@dataclass(frozen=True, slots=True)
class BackupArtifactManifest:
    tenant_id: str
    backup_id: str
    created_at: datetime
    artifact_format: str
    encryption_algorithm: str
    key_id: str
    plaintext_sha256: str
    encrypted_sha256: str
    encrypted_bytes: int
    schema_version: int

    def __post_init__(self) -> None:
        for field in ("tenant_id", "backup_id", "artifact_format", "encryption_algorithm", "key_id"):
            _required(getattr(self, field), field)
        _utc(self.created_at, "created_at")
        _sha256(self.plaintext_sha256, "plaintext_sha256")
        _sha256(self.encrypted_sha256, "encrypted_sha256")
        if isinstance(self.encrypted_bytes, bool) or not isinstance(self.encrypted_bytes, int) or self.encrypted_bytes < 1:
            raise ValueError("encrypted_bytes must be a positive integer")
        if isinstance(self.schema_version, bool) or not isinstance(self.schema_version, int) or self.schema_version < 1:
            raise ValueError("schema_version must be a positive integer")


@dataclass(frozen=True, slots=True)
class BackupObjectReceipt:
    tenant_id: str
    backup_id: str
    object_ref: str
    version_id: str
    etag: str
    sha256: str
    size_bytes: int
    retention_until: datetime
    immutable: bool
    legal_hold: bool

    def __post_init__(self) -> None:
        for field in ("tenant_id", "backup_id", "object_ref", "version_id", "etag"):
            _required(getattr(self, field), field)
        _sha256(self.sha256, "sha256")
        _utc(self.retention_until, "retention_until")
        if isinstance(self.size_bytes, bool) or not isinstance(self.size_bytes, int) or self.size_bytes < 1:
            raise ValueError("size_bytes must be a positive integer")
        if not isinstance(self.immutable, bool) or not isinstance(self.legal_hold, bool):
            raise ValueError("immutable and legal_hold must be booleans")


class BackupObjectStorageProvider(Protocol):
    """Adapter contract for tenant-scoped immutable encrypted backup objects."""

    def put_immutable(
        self, *, tenant_id: str, backup_id: str, source_path: Path,
        sha256: str, retention_until: datetime, legal_hold: bool = False,
    ) -> BackupObjectReceipt:
        """Upload without overwrite and return provider-versioned retention evidence."""

    def download(
        self, *, tenant_id: str, object_ref: str, destination_path: Path,
    ) -> BackupObjectReceipt:
        """Download only for the authorized tenant; caller verifies digest before restore."""


def validate_upload_receipt(
    manifest: BackupArtifactManifest, receipt: BackupObjectReceipt, *, now: datetime,
) -> None:
    """Fail closed unless provider evidence matches the encrypted artifact and retention request."""
    _utc(now, "now")
    if receipt.tenant_id != manifest.tenant_id or receipt.backup_id != manifest.backup_id:
        raise BackupStorageError("storage receipt tenant or backup identity mismatch")
    if receipt.sha256 != manifest.encrypted_sha256 or receipt.size_bytes != manifest.encrypted_bytes:
        raise BackupStorageError("stored object digest or size does not match encrypted manifest")
    if not receipt.immutable:
        raise BackupStorageError("storage provider did not confirm immutable retention")
    if receipt.retention_until <= now:
        raise BackupStorageError("storage retention is already expired")


def validate_download_receipt(
    *, tenant_id: str, object_ref: str, expected_sha256: str,
    expected_size_bytes: int, receipt: BackupObjectReceipt, destination_path: Path,
) -> None:
    """Verify provider identity and downloaded bytes before decryption or database restore."""
    _required(tenant_id, "tenant_id")
    _required(object_ref, "object_ref")
    _sha256(expected_sha256, "expected_sha256")
    if receipt.tenant_id != tenant_id or receipt.object_ref != object_ref:
        raise BackupStorageError("download receipt tenant or object identity mismatch")
    if receipt.sha256 != expected_sha256 or receipt.size_bytes != expected_size_bytes:
        raise BackupStorageError("download receipt digest or size mismatch")
    if not destination_path.is_file():
        raise BackupStorageError("storage provider did not create the requested download")
    import hashlib
    digest = hashlib.sha256()
    size = 0
    with destination_path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
            size += len(chunk)
    if digest.hexdigest() != expected_sha256 or size != expected_size_bytes:
        raise BackupStorageError("downloaded bytes failed SHA-256 or size verification")
