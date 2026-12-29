"""Authorized legacy backup rewrap orchestration across object storage and PostgreSQL.

This service is recovery-only. It requires a previously inventoried source,
two-person approval verification, a trusted manifest, legacy/v2 KMS adapters,
tenant-scoped versioned object storage, and a durable PostgreSQL receipt store.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import tempfile
from pathlib import Path
import time
from typing import Any, Mapping, Protocol

from nexora.security.legacy_backup_inventory import (
    InventoryStatus, LegacyBackupInventoryRecord, TrustedBackupManifest,
)
from nexora.security.legacy_backup_rewrap import (
    LegacyBackupSourceIntegrityError, LegacyBackupDestinationIntegrityError,
    LegacyBackupRewrapReceipt, LegacyKeyUnwrapper, PurposeBoundKeyProvider,
    RecoveryApproval, RecoveryApprovalVerifier, TrustedInventoryEvidenceVerifier,
    rewrap_legacy_v1_backup_file, verify_v2_backup_file,
)
from nexora.security.legacy_backup_rewrap_store import (
    PostgresBackupRewrapReceiptStore, RewrapReservation,
)
from nexora.storage.backup_provider import (
    BackupArtifactManifest, BackupObjectReceipt, BackupObjectStorageProvider,
    BackupStorageError, validate_download_receipt, validate_upload_receipt,
)


class RewrapInProgress(RuntimeError):
    """A different worker currently owns the unexpired rewrap lease."""


class RewrapQuarantined(RuntimeError):
    """The source identity was previously quarantined and cannot be replayed."""


class RewrapConflict(RuntimeError):
    """The source or idempotency key was already used with different identity."""


class RecoverableBackupObjectProvider(BackupObjectStorageProvider, Protocol):
    def lookup_existing(
        self, *, tenant_id: str, backup_id: str, require_legal_hold: bool = False,
    ) -> BackupObjectReceipt | None:
        """Look up a deterministic immutable object without assuming a retry digest."""

    def get_existing(
        self, *, tenant_id: str, backup_id: str,
        expected_sha256: str, expected_size_bytes: int,
        require_legal_hold: bool = False,
    ) -> BackupObjectReceipt:
        """Return provider evidence for a deterministic object already published."""


class LegacyBackupRewrapCoordinator:
    """Coordinate remote download, isolated rewrap, immutable upload and durable receipt."""

    def __init__(
        self,
        *,
        source_storage: BackupObjectStorageProvider,
        destination_storage: BackupObjectStorageProvider,
        receipt_store: PostgresBackupRewrapReceiptStore,
        legacy_kms: LegacyKeyUnwrapper,
        v2_kms: PurposeBoundKeyProvider,
        inventory_verifier: TrustedInventoryEvidenceVerifier,
        approval_verifier: RecoveryApprovalVerifier,
    ) -> None:
        self._source_storage = source_storage
        self._destination_storage = destination_storage
        self._receipt_store = receipt_store
        self._legacy_kms = legacy_kms
        self._v2_kms = v2_kms
        self._inventory_verifier = inventory_verifier
        self._approval_verifier = approval_verifier

    def rewrap(
        self,
        *,
        tenant_id: str,
        bearer_token: str,
        now_ts: int,
        idempotency_key: str,
        source_object_ref: str,
        inventory: LegacyBackupInventoryRecord,
        trusted_manifest: TrustedBackupManifest,
        approvals: tuple[RecoveryApproval, RecoveryApproval],
        retention_until: datetime,
        require_legal_hold: bool = False,
        lease_seconds: int = 300,
    ) -> Mapping[str, Any]:
        if inventory.status is not InventoryStatus.ELIGIBLE_FOR_REVIEW:
            raise PermissionError("legacy inventory record is not eligible for recovery review")
        if (
            inventory.tenant_id != tenant_id
            or inventory.backup_id != trusted_manifest.backup_id
            or inventory.manifest_id != trusted_manifest.manifest_id
            or inventory.expected_plaintext_bytes != trusted_manifest.plaintext_bytes
            or inventory.expected_plaintext_sha256 != trusted_manifest.plaintext_sha256
        ):
            raise PermissionError("inventory identity does not match independently trusted manifest")
        if not isinstance(source_object_ref, str) or not source_object_ref.strip():
            raise ValueError("source_object_ref must be a non-empty object reference")
        if source_object_ref != inventory.source_locator:
            raise PermissionError("source object reference does not match the inventoried locator")
        if (
            not isinstance(retention_until, datetime)
            or retention_until.tzinfo is None
            or retention_until.utcoffset() is None
        ):
            raise ValueError("retention_until must be timezone-aware")
        # S3-compatible providers persist retention at whole-second precision.
        # Round UP, never down, so normalization cannot shorten the requested
        # retention window and the verified receipt can be compared exactly.
        retention_until = retention_until.astimezone(timezone.utc)
        if retention_until.microsecond:
            retention_until = retention_until.replace(microsecond=0) + timedelta(seconds=1)
        if type(require_legal_hold) is not bool:
            raise TypeError("require_legal_hold must be a strict boolean")
        if self._inventory_verifier.verify(
            manifest=trusted_manifest, source_locator=inventory.source_locator,
            object_version=inventory.object_version, encrypted_bytes=inventory.encrypted_bytes,
            encrypted_sha256=inventory.encrypted_sha256,
        ) is not True:
            raise PermissionError("independent inventory provenance verification failed")
        if self._approval_verifier.verify(
            tenant_id=tenant_id, backup_id=trusted_manifest.backup_id,
            source_locator=inventory.source_locator, object_version=inventory.object_version,
            approvals=approvals,
        ) is not True:
            raise PermissionError("independent recovery approval verification failed")

        reservation = self._receipt_store.begin(
            tenant_id=tenant_id,
            bearer_token=bearer_token,
            now_ts=now_ts,
            idempotency_key=idempotency_key,
            backup_id=trusted_manifest.backup_id,
            source_locator=inventory.source_locator,
            source_version=inventory.object_version,
            source_sha256=inventory.encrypted_sha256,
            source_bytes=inventory.encrypted_bytes,
            lease_seconds=lease_seconds,
        )
        if reservation.state == "COMPLETED":
            if reservation.receipt is None:
                raise RuntimeError("completed rewrap operation has no durable receipt")
            return reservation.receipt
        if reservation.state == "QUARANTINED":
            raise RewrapQuarantined("source backup is quarantined and cannot be replayed")
        if reservation.state != "RESERVED" or reservation.lease_token is None:
            raise RewrapInProgress("another worker owns the active rewrap lease")

        destination_backup_id = f"rewrap-{reservation.operation_id.hex}"
        lookup_existing = getattr(self._destination_storage, "lookup_existing", None)
        if not callable(lookup_existing):
            raise RuntimeError("destination provider must support deterministic lookup for crash recovery")

        with tempfile.TemporaryDirectory(prefix="nexora-legacy-rewrap-") as workdir:
            root = Path(workdir)
            source_path = root / "legacy-v1.nxenc"
            v2_path = root / "rewrapped-v2.nxenc"
            existing_path = root / "existing-v2.nxenc"

            def recover_existing(receipt: BackupObjectReceipt):
                downloaded = self._destination_storage.download(
                    tenant_id=tenant_id,
                    object_ref=receipt.object_ref,
                    destination_path=existing_path,
                )
                validate_download_receipt(
                    tenant_id=tenant_id,
                    object_ref=receipt.object_ref,
                    expected_sha256=receipt.sha256,
                    expected_size_bytes=receipt.size_bytes,
                    receipt=downloaded,
                    destination_path=existing_path,
                )
                verified = verify_v2_backup_file(
                    existing_path,
                    tenant_id=tenant_id,
                    backup_id=trusted_manifest.backup_id,
                    expected_plaintext_sha256=trusted_manifest.plaintext_sha256,
                    expected_plaintext_bytes=trusted_manifest.plaintext_bytes,
                    kms=self._v2_kms,
                )
                local = LegacyBackupRewrapReceipt(
                    status="REWRAPPED_VERIFIED",
                    tenant_id=tenant_id,
                    backup_id=trusted_manifest.backup_id,
                    source_locator=inventory.source_locator,
                    source_object_version=inventory.object_version,
                    source_encrypted_bytes=inventory.encrypted_bytes,
                    source_encrypted_sha256=inventory.encrypted_sha256,
                    destination_locator=receipt.object_ref,
                    destination_encrypted_bytes=verified.encrypted_bytes,
                    destination_encrypted_sha256=verified.encrypted_sha256,
                    source_key_id=inventory.key_id,
                    destination_key_id=verified.key_id,
                    manifest_id=trusted_manifest.manifest_id,
                    plaintext_bytes=verified.plaintext_bytes,
                    plaintext_sha256=verified.plaintext_sha256,
                    approval_ids=(approvals[0].approval_id, approvals[1].approval_id),
                )
                return local, receipt

            destination_receipt = lookup_existing(
                tenant_id=tenant_id,
                backup_id=destination_backup_id,
                require_legal_hold=require_legal_hold,
            )
            if destination_receipt is not None:
                try:
                    local_receipt, destination_receipt = recover_existing(destination_receipt)
                except (BackupStorageError, LegacyBackupDestinationIntegrityError, PermissionError, ValueError):
                    self._receipt_store.quarantine(
                        tenant_id=tenant_id, bearer_token=bearer_token, now_ts=int(time.time()),
                        operation_id=reservation.operation_id, lease_token=reservation.lease_token,
                        reason_code="destination_integrity_failed",
                    )
                    raise
            else:
                source_receipt = self._source_storage.download(
                    tenant_id=tenant_id,
                    object_ref=source_object_ref,
                    destination_path=source_path,
                )
                try:
                    validate_download_receipt(
                        tenant_id=tenant_id,
                        object_ref=source_object_ref,
                        expected_sha256=inventory.encrypted_sha256,
                        expected_size_bytes=inventory.encrypted_bytes,
                        receipt=source_receipt,
                        destination_path=source_path,
                    )
                    if source_receipt.version_id != inventory.object_version:
                        raise BackupStorageError("downloaded source version does not match trusted inventory")
                except BackupStorageError:
                    self._receipt_store.quarantine(
                        tenant_id=tenant_id, bearer_token=bearer_token, now_ts=int(time.time()),
                        operation_id=reservation.operation_id, lease_token=reservation.lease_token,
                        reason_code="source_integrity_failed",
                    )
                    raise
                try:
                    local_receipt = rewrap_legacy_v1_backup_file(
                        source_path,
                        v2_path,
                        tenant_id=tenant_id,
                        backup_id=trusted_manifest.backup_id,
                        source_locator=inventory.source_locator,
                        object_version=inventory.object_version,
                        expected_source_encrypted_bytes=inventory.encrypted_bytes,
                        expected_source_encrypted_sha256=inventory.encrypted_sha256,
                        trusted_manifest=trusted_manifest,
                        inventory_verifier=self._inventory_verifier,
                        approvals=approvals,
                        approval_verifier=self._approval_verifier,
                        legacy_kms=self._legacy_kms,
                        v2_kms=self._v2_kms,
                    )
                except LegacyBackupSourceIntegrityError:
                    self._receipt_store.quarantine(
                        tenant_id=tenant_id, bearer_token=bearer_token, now_ts=int(time.time()),
                        operation_id=reservation.operation_id, lease_token=reservation.lease_token,
                        reason_code="source_integrity_failed",
                    )
                    raise
                destination_digest = local_receipt.destination_encrypted_sha256
                destination_size = local_receipt.destination_encrypted_bytes
                try:
                    destination_receipt = self._destination_storage.put_immutable(
                        tenant_id=tenant_id,
                        backup_id=destination_backup_id,
                        source_path=v2_path,
                        sha256=destination_digest,
                        retention_until=retention_until,
                        legal_hold=require_legal_hold,
                    )
                except Exception:
                    # A concurrent worker may have published the immutable object first.
                    existing = lookup_existing(
                        tenant_id=tenant_id,
                        backup_id=destination_backup_id,
                        require_legal_hold=require_legal_hold,
                    )
                    if existing is None:
                        raise
                    try:
                        local_receipt, destination_receipt = recover_existing(existing)
                    except (BackupStorageError, LegacyBackupDestinationIntegrityError, PermissionError, ValueError):
                        self._receipt_store.quarantine(
                            tenant_id=tenant_id, bearer_token=bearer_token, now_ts=int(time.time()),
                            operation_id=reservation.operation_id, lease_token=reservation.lease_token,
                            reason_code="destination_integrity_failed",
                        )
                        raise

            destination_digest = local_receipt.destination_encrypted_sha256
            destination_size = local_receipt.destination_encrypted_bytes
            manifest = BackupArtifactManifest(
                tenant_id=tenant_id,
                backup_id=destination_backup_id,
                created_at=datetime.now(timezone.utc),
                artifact_format="NEXORA-ENCRYPTED-BACKUP-v2",
                encryption_algorithm="AES-256-GCM",
                key_id=local_receipt.destination_key_id,
                plaintext_sha256=trusted_manifest.plaintext_sha256,
                plaintext_bytes=trusted_manifest.plaintext_bytes,
                encrypted_sha256=destination_digest,
                encrypted_bytes=destination_size,
                schema_version=2,
            )
            validate_upload_receipt(
                manifest,
                destination_receipt,
                now=datetime.now(timezone.utc),
                requested_retention_until=retention_until,
                require_legal_hold=require_legal_hold,
            )

        durable_receipt = {
            "tenant_id": tenant_id,
            "backup_id": trusted_manifest.backup_id,
            "source_locator": inventory.source_locator,
            "source_version": inventory.object_version,
            "source_sha256": inventory.encrypted_sha256,
            "source_bytes": inventory.encrypted_bytes,
            "destination_backup_id": destination_backup_id,
            "destination_object_ref": destination_receipt.object_ref,
            "destination_version_id": destination_receipt.version_id,
            "destination_sha256": destination_receipt.sha256,
            "destination_bytes": destination_receipt.size_bytes,
            "destination_etag": destination_receipt.etag,
            "destination_retention_until": destination_receipt.retention_until.astimezone(timezone.utc).isoformat(),
            "destination_immutable": destination_receipt.immutable,
            "destination_legal_hold": destination_receipt.legal_hold,
            "manifest_id": trusted_manifest.manifest_id,
            "source_key_id": local_receipt.source_key_id,
            "destination_key_id": local_receipt.destination_key_id,
            "plaintext_bytes": local_receipt.plaintext_bytes,
            "plaintext_sha256": local_receipt.plaintext_sha256,
            "approval_ids": list(local_receipt.approval_ids),
            "completed_at": datetime.now(timezone.utc).isoformat(),
        }
        self._receipt_store.complete(
            tenant_id=tenant_id,
            bearer_token=bearer_token,
            now_ts=int(time.time()),
            operation_id=reservation.operation_id,
            lease_token=reservation.lease_token,
            receipt=durable_receipt,
        )
        return durable_receipt
