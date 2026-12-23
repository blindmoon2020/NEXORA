"""Versioned provider-neutral backup receipt contract (v2).

The v1 S3 receipt remains supported. This module adds an explicit v2 model
without pretending that every object store has provider version IDs or the
same retention primitive.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
import hashlib
import re
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote
import uuid

from .backup_provider import (
    BackupArtifactManifest,
    BackupObjectReceipt,
    BackupStorageError,
)


class RetentionEvidenceKind(str, Enum):
    OBJECT_ENFORCED = "OBJECT_ENFORCED"
    PREFIX_POLICY_OBSERVED = "PREFIX_POLICY_OBSERVED"
    CLIENT_DECLARED = "CLIENT_DECLARED"
    UNSUPPORTED = "UNSUPPORTED"
    UNKNOWN = "UNKNOWN"


class RetentionEvidenceScope(str, Enum):
    OBJECT = "OBJECT"
    PREFIX = "PREFIX"
    NONE = "NONE"


class LegalHoldState(str, Enum):
    ENABLED = "ENABLED"
    DISABLED = "DISABLED"
    UNSUPPORTED = "UNSUPPORTED"
    UNKNOWN = "UNKNOWN"


def _required(value: str, field: str) -> None:
    if not isinstance(value, str) or not value.strip() or value != value.strip():
        raise ValueError(f"{field} must be a non-empty normalized string")


def _utc(value: datetime, field: str) -> None:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")


def _sha256(value: str, field: str) -> None:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
        raise ValueError(f"{field} must be a lowercase SHA-256 digest")


@dataclass(frozen=True, slots=True)
class BackupRetentionEvidence:
    kind: RetentionEvidenceKind
    scope: RetentionEvidenceScope
    observed_at: datetime
    retention_until: datetime | None = None
    policy_sha256: str | None = None
    enforcement_mode: str | None = None
    legal_hold: LegalHoldState = LegalHoldState.UNKNOWN
    source_reference: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.kind, RetentionEvidenceKind):
            raise ValueError("kind must be a RetentionEvidenceKind")
        if not isinstance(self.scope, RetentionEvidenceScope):
            raise ValueError("scope must be a RetentionEvidenceScope")
        if not isinstance(self.legal_hold, LegalHoldState):
            raise ValueError("legal_hold must be a LegalHoldState")
        _utc(self.observed_at, "observed_at")
        if self.retention_until is not None:
            _utc(self.retention_until, "retention_until")
        if self.policy_sha256 is not None:
            _sha256(self.policy_sha256, "policy_sha256")
        if self.enforcement_mode is not None:
            _required(self.enforcement_mode, "enforcement_mode")
        if self.source_reference is not None:
            _required(self.source_reference, "source_reference")

        if self.kind is RetentionEvidenceKind.OBJECT_ENFORCED:
            if self.scope is not RetentionEvidenceScope.OBJECT:
                raise ValueError("OBJECT_ENFORCED evidence must have OBJECT scope")
            if self.retention_until is None or self.enforcement_mode is None:
                raise ValueError("OBJECT_ENFORCED evidence requires retention_until and enforcement_mode")
        elif self.kind is RetentionEvidenceKind.PREFIX_POLICY_OBSERVED:
            if self.scope is not RetentionEvidenceScope.PREFIX or self.policy_sha256 is None:
                raise ValueError("PREFIX_POLICY_OBSERVED evidence requires PREFIX scope and policy_sha256")
        elif self.kind in {RetentionEvidenceKind.UNSUPPORTED, RetentionEvidenceKind.UNKNOWN}:
            if self.scope is not RetentionEvidenceScope.NONE:
                raise ValueError("unsupported or unknown retention evidence must use NONE scope")


@dataclass(frozen=True, slots=True)
class BackupObjectReceiptV2:
    tenant_id: str
    backup_id: str
    object_id: str
    object_locator: str
    provider_id: str
    content_sha256: str
    size_bytes: int
    retention: BackupRetentionEvidence
    provider_version_id: str | None = None
    generation_token: str | None = None
    contract_version: int = 2

    def __post_init__(self) -> None:
        for field in ("tenant_id", "backup_id", "object_id", "object_locator", "provider_id"):
            _required(getattr(self, field), field)
        try:
            parsed = uuid.UUID(self.object_id)
        except (ValueError, TypeError, AttributeError) as exc:
            raise ValueError("object_id must be a UUID") from exc
        if str(parsed) != self.object_id:
            raise ValueError("object_id must use canonical UUID notation")
        _sha256(self.content_sha256, "content_sha256")
        if isinstance(self.size_bytes, bool) or not isinstance(self.size_bytes, int) or self.size_bytes < 1:
            raise ValueError("size_bytes must be a positive integer")
        if not isinstance(self.retention, BackupRetentionEvidence):
            raise ValueError("retention must be BackupRetentionEvidence")
        if self.provider_version_id is not None:
            _required(self.provider_version_id, "provider_version_id")
        if self.generation_token is not None:
            _required(self.generation_token, "generation_token")
        if type(self.contract_version) is not int or self.contract_version != 2:
            raise ValueError("contract_version must be 2")


def new_object_id() -> str:
    """Create a canonical NEXORA object identity; never reuse it."""
    return str(uuid.uuid4())


def validate_upload_receipt_v2(
    manifest: BackupArtifactManifest,
    receipt: BackupObjectReceiptV2,
    *,
    now: datetime,
    requested_retention_until: datetime,
    require_legal_hold: bool = False,
) -> None:
    """Require exact-object enforcement and matching encrypted content evidence."""
    _utc(now, "now")
    _utc(requested_retention_until, "requested_retention_until")
    if type(require_legal_hold) is not bool:
        raise TypeError("require_legal_hold must be a strict boolean")
    if requested_retention_until <= now:
        raise ValueError("requested retention must extend beyond now")
    if receipt.tenant_id != manifest.tenant_id or receipt.backup_id != manifest.backup_id:
        raise BackupStorageError("storage receipt tenant or backup identity mismatch")
    if receipt.content_sha256 != manifest.encrypted_sha256 or receipt.size_bytes != manifest.encrypted_bytes:
        raise BackupStorageError("stored object digest or size does not match encrypted manifest")
    evidence = receipt.retention
    if evidence.kind is not RetentionEvidenceKind.OBJECT_ENFORCED:
        raise BackupStorageError("exact object-level retention enforcement was not confirmed")
    if evidence.retention_until is None or evidence.retention_until < requested_retention_until:
        raise BackupStorageError("storage provider retention is shorter than requested retention")
    if evidence.retention_until <= now:
        raise BackupStorageError("storage retention is already expired")
    if require_legal_hold and evidence.legal_hold is not LegalHoldState.ENABLED:
        raise BackupStorageError("storage provider did not confirm required legal hold")


def validate_download_receipt_v2(
    *,
    tenant_id: str,
    object_id: str,
    expected_sha256: str,
    expected_size_bytes: int,
    receipt: BackupObjectReceiptV2,
    destination_path: Path,
) -> None:
    """Verify stable object identity and actual downloaded bytes before restore."""
    _required(tenant_id, "tenant_id")
    _required(object_id, "object_id")
    _sha256(expected_sha256, "expected_sha256")
    if isinstance(expected_size_bytes, bool) or not isinstance(expected_size_bytes, int) or expected_size_bytes < 1:
        raise ValueError("expected_size_bytes must be a positive integer")
    if receipt.tenant_id != tenant_id or receipt.object_id != object_id:
        raise BackupStorageError("download receipt tenant or object identity mismatch")
    if receipt.content_sha256 != expected_sha256 or receipt.size_bytes != expected_size_bytes:
        raise BackupStorageError("download receipt digest or size mismatch")
    if not destination_path.is_file():
        raise BackupStorageError("storage provider did not create the requested download")
    digest = hashlib.sha256()
    size = 0
    with destination_path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
            size += len(chunk)
    if digest.hexdigest() != expected_sha256 or size != expected_size_bytes:
        raise BackupStorageError("downloaded bytes failed SHA-256 or size verification")


def _s3_object_id(tenant_id: str, backup_id: str, locator: str, version_id: str) -> str:
    return str(uuid.uuid5(
        uuid.NAMESPACE_URL,
        f"nexora:s3:{tenant_id}:{backup_id}:{locator}:{version_id}",
    ))


def from_legacy_s3_receipt(
    receipt: BackupObjectReceipt,
    *,
    object_id: str | None = None,
    observed_at: datetime | None = None,
) -> BackupObjectReceiptV2:
    """Map a verified v1 S3 receipt to v2 without inventing provider semantics."""
    _required(receipt.version_id, "legacy S3 version_id")
    if not isinstance(receipt.object_ref, str) or "#version=" not in receipt.object_ref:
        raise BackupStorageError("legacy S3 object_ref must contain an explicit provider version")
    locator, encoded_version = receipt.object_ref.rsplit("#version=", 1)
    if unquote(encoded_version) != receipt.version_id:
        raise BackupStorageError("legacy S3 object reference and provider version disagree")
    stable_id = object_id or _s3_object_id(
        receipt.tenant_id, receipt.backup_id, locator, receipt.version_id
    )
    timestamp = observed_at or datetime.now(timezone.utc)
    _utc(timestamp, "observed_at")
    evidence = BackupRetentionEvidence(
        kind=(
            RetentionEvidenceKind.OBJECT_ENFORCED
            if receipt.immutable else RetentionEvidenceKind.CLIENT_DECLARED
        ),
        scope=(
            RetentionEvidenceScope.OBJECT
            if receipt.immutable else RetentionEvidenceScope.NONE
        ),
        observed_at=timestamp,
        retention_until=receipt.retention_until,
        enforcement_mode="S3 Object Lock confirmed by v1 provider receipt" if receipt.immutable else None,
        # The v1 boolean is false both when hold is off and when the provider
        # could not establish hold state; never upgrade that ambiguity to proof.
        legal_hold=(
            LegalHoldState.ENABLED if receipt.legal_hold else LegalHoldState.UNKNOWN
        ),
    )
    return BackupObjectReceiptV2(
        tenant_id=receipt.tenant_id,
        backup_id=receipt.backup_id,
        object_id=stable_id,
        object_locator=locator,
        provider_id="s3",
        provider_version_id=receipt.version_id,
        generation_token=receipt.etag,
        content_sha256=receipt.sha256,
        size_bytes=receipt.size_bytes,
        retention=evidence,
    )


class S3BackupReceiptCompatibilityAdapter:
    """Additive v2 facade over the unchanged v1 S3 provider."""

    def __init__(self, provider: Any) -> None:
        if not callable(getattr(provider, "put_immutable", None)) or not callable(getattr(provider, "download", None)):
            raise TypeError("provider must implement the v1 S3 backup methods")
        self._provider = provider

    def put_immutable(self, **kwargs: Any) -> BackupObjectReceiptV2:
        legacy = self._provider.put_immutable(**kwargs)
        return from_legacy_s3_receipt(legacy)

    def download(
        self,
        *,
        tenant_id: str,
        receipt: BackupObjectReceiptV2,
        destination_path: Path,
    ) -> BackupObjectReceiptV2:
        if receipt.provider_id != "s3" or receipt.provider_version_id is None:
            raise BackupStorageError("receipt is not an explicitly versioned S3 object")
        if receipt.tenant_id != tenant_id:
            raise BackupStorageError("download receipt tenant or object identity mismatch")
        expected_object_id = _s3_object_id(
            receipt.tenant_id, receipt.backup_id,
            receipt.object_locator, receipt.provider_version_id,
        )
        if receipt.object_id != expected_object_id:
            raise BackupStorageError("v2 S3 object identity does not match its locator and provider version")
        object_ref = (
            f"{receipt.object_locator}#version={quote(receipt.provider_version_id, safe='')}"
        )
        legacy = self._provider.download(
            tenant_id=tenant_id,
            object_ref=object_ref,
            destination_path=destination_path,
        )
        downloaded = from_legacy_s3_receipt(
            legacy, object_id=receipt.object_id, observed_at=receipt.retention.observed_at
        )
        if (
            downloaded.tenant_id != receipt.tenant_id
            or downloaded.backup_id != receipt.backup_id
            or downloaded.object_locator != receipt.object_locator
            or downloaded.provider_version_id != receipt.provider_version_id
            or downloaded.content_sha256 != receipt.content_sha256
            or downloaded.size_bytes != receipt.size_bytes
        ):
            raise BackupStorageError("downloaded S3 object does not match the requested v2 receipt")
        return downloaded
