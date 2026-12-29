from __future__ import annotations

import base64
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import struct
from uuid import uuid4

import pytest
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from nexora.security.legacy_backup_inventory import (
    InventoryStatus, LegacyBackupInventoryRecord, TrustedBackupManifest, V1_MAGIC,
)
from nexora.security.legacy_backup_rewrap import RecoveryApproval, rewrap_legacy_v1_backup_file
from nexora.security.legacy_backup_rewrap_service import (
    LegacyBackupRewrapCoordinator, RewrapInProgress, RewrapQuarantined,
)
from nexora.security.legacy_backup_rewrap_store import RewrapReservation
from nexora.storage.backup_provider import BackupObjectReceipt, BackupStorageError
from nexora.security.storage_contracts import DataKey


class LegacyKMS:
    def __init__(self, key):
        self.key = key

    def decrypt_data_key(self, *, tenant_id, key_id, wrapped_key):
        assert (tenant_id, key_id, wrapped_key) == ("tenant-a", "legacy-key-1", b"wrapped-v1")
        return self.key


class V2KMS:
    def __init__(self):
        self.keys = {}
        self.generate_calls = 0
        self.unwrap_calls = 0

    def generate_data_key(self, *, tenant_id, purpose, resource_id):
        assert tenant_id == "tenant-a"
        assert purpose == f"backup:{resource_id}"
        self.generate_calls += 1
        key = AESGCM.generate_key(bit_length=256)
        self.keys["v2-key-1"] = key
        return DataKey("v2-key-1", key, b"wrapped-v2-test", "AES-256-GCM")

    def decrypt_data_key(self, *, tenant_id, key_id, wrapped_key, purpose, resource_id):
        self.unwrap_calls += 1
        if (tenant_id, key_id, wrapped_key, purpose, resource_id) != (
            "tenant-a", "v2-key-1", b"wrapped-v2-test", "backup:backup-1", "backup-1"
        ):
            raise PermissionError("purpose/resource unwrap binding denied")
        return self.keys[key_id]


class InventoryVerifier:
    def verify(self, **kwargs):
        return kwargs["encrypted_sha256"] == inventory_record.encrypted_sha256


class ApprovalVerifier:
    def verify(self, *, tenant_id, backup_id, source_locator, object_version, approvals):
        return (
            tenant_id == "tenant-a"
            and backup_id == "backup-1"
            and len({item.approver_id for item in approvals}) == 2
            and all(item.scope == "legacy-backup-rewrap" for item in approvals)
        )


class FakeStorage:
    def __init__(self, *, source_bytes=None, source_version="legacy-version-7"):
        self.objects = {}
        self.source_version = source_version
        self.source_bytes = source_bytes
        self.download_calls = 0
        self.put_calls = 0

    def download(self, *, tenant_id, object_ref, destination_path):
        self.download_calls += 1
        if object_ref in self.objects:
            item = self.objects[object_ref]
            data = item["data"]
            destination_path.write_bytes(data)
            return item["receipt"]
        data = self.source_bytes
        destination_path.write_bytes(data)
        return BackupObjectReceipt(
            tenant_id=tenant_id, backup_id="backup-1", object_ref=object_ref,
            version_id=self.source_version, etag="source-etag", sha256=hashlib.sha256(data).hexdigest(),
            size_bytes=len(data), retention_until=datetime.now(timezone.utc)+timedelta(days=30),
            immutable=True, legal_hold=False,
        )

    def put_immutable(self, *, tenant_id, backup_id, source_path, sha256, retention_until, legal_hold=False):
        self.put_calls += 1
        data = Path(source_path).read_bytes()
        assert hashlib.sha256(data).hexdigest() == sha256
        object_ref = f"nexora/backups/{tenant_id}/{backup_id}.nxenc#version=destination-v1"
        receipt = BackupObjectReceipt(
            tenant_id=tenant_id, backup_id=backup_id, object_ref=object_ref,
            version_id="destination-v1", etag="destination-etag", sha256=sha256,
            size_bytes=len(data), retention_until=retention_until,
            immutable=True, legal_hold=legal_hold,
        )
        self.objects[object_ref] = {"data": data, "receipt": receipt}
        return receipt

    def lookup_existing(self, *, tenant_id, backup_id, require_legal_hold=False):
        object_ref = f"nexora/backups/{tenant_id}/{backup_id}.nxenc#version=destination-v1"
        item = self.objects.get(object_ref)
        if item is None:
            return None
        receipt = item["receipt"]
        if require_legal_hold and not receipt.legal_hold:
            raise RuntimeError("legal hold missing")
        return receipt

    def get_existing(self, *, tenant_id, backup_id, expected_sha256, expected_size_bytes, require_legal_hold=False):
        object_ref = f"nexora/backups/{tenant_id}/{backup_id}.nxenc#version=destination-v1"
        item = self.objects[object_ref]
        receipt = item["receipt"]
        if receipt.sha256 != expected_sha256 or receipt.size_bytes != expected_size_bytes:
            raise RuntimeError("existing object mismatch")
        if require_legal_hold and not receipt.legal_hold:
            raise RuntimeError("legal hold missing")
        return receipt


class FakeReceiptStore:
    def __init__(self, *, state="RESERVED"):
        self.operation_id = uuid4()
        self.lease_token = uuid4()
        self.state = state
        self.receipt = None
        self.completed = []
        self.quarantined = []

    def begin(self, **kwargs):
        if self.state == "COMPLETED":
            return RewrapReservation(self.operation_id, "COMPLETED", None, None, self.receipt)
        if self.state == "IN_PROGRESS":
            return RewrapReservation(self.operation_id, "IN_PROGRESS", None, datetime.now(timezone.utc), None)
        if self.state == "QUARANTINED":
            return RewrapReservation(self.operation_id, "QUARANTINED", None, None, None)
        return RewrapReservation(
            self.operation_id, "RESERVED", self.lease_token,
            datetime.now(timezone.utc)+timedelta(minutes=5), None,
        )

    def quarantine(self, **kwargs):
        self.quarantined.append(kwargs)
        self.state = "QUARANTINED"

    def complete(self, **kwargs):
        self.receipt = dict(kwargs["receipt"])
        self.completed.append(kwargs)
        self.state = "COMPLETED"


def _legacy_envelope(plaintext: bytes):
    key = AESGCM.generate_key(bit_length=256)
    nonce = b"n" * 12
    header = {
        "version": 1, "tenant_id": "tenant-a", "backup_id": "backup-1",
        "key_id": "legacy-key-1", "algorithm": "AES-256-GCM",
        "nonce": base64.b64encode(nonce).decode(),
        "wrapped_data_key": base64.b64encode(b"wrapped-v1").decode(),
    }
    encoded = json.dumps(header, sort_keys=True, separators=(",", ":")).encode()
    encrypted = AESGCM(key).encrypt(nonce, plaintext, V1_MAGIC + encoded)
    return V1_MAGIC + struct.pack(">I", len(encoded)) + encoded + encrypted, key


plaintext = b"synthetic database backup payload" * 20
legacy_bytes, legacy_key = _legacy_envelope(plaintext)
inventory_record = LegacyBackupInventoryRecord(
    source_locator="vault/tenant-a/backup-1",
    object_version="legacy-version-7",
    encrypted_bytes=len(legacy_bytes),
    encrypted_sha256=hashlib.sha256(legacy_bytes).hexdigest(),
    envelope_version=1, tenant_id="tenant-a", backup_id="backup-1",
    key_id="legacy-key-1", manifest_id="trusted-manifest-1",
    expected_plaintext_bytes=len(plaintext),
    expected_plaintext_sha256=hashlib.sha256(plaintext).hexdigest(),
    status=InventoryStatus.ELIGIBLE_FOR_REVIEW, reason_code="OK",
)
manifest = TrustedBackupManifest(
    "tenant-a", "backup-1", len(plaintext), hashlib.sha256(plaintext).hexdigest(),
    "trusted-manifest-1",
)
approvals = (
    RecoveryApproval("approval-1", "operator-a", "legacy-backup-rewrap", "evidence-a"),
    RecoveryApproval("approval-2", "operator-b", "legacy-backup-rewrap", "evidence-b"),
)


def make_coordinator(*, source_bytes=legacy_bytes, state="RESERVED"):
    source = FakeStorage(source_bytes=source_bytes)
    destination = FakeStorage()
    store = FakeReceiptStore(state=state)
    coordinator = LegacyBackupRewrapCoordinator(
        source_storage=source, destination_storage=destination,
        receipt_store=store, legacy_kms=LegacyKMS(legacy_key), v2_kms=V2KMS(),
        inventory_verifier=InventoryVerifier(), approval_verifier=ApprovalVerifier(),
    )
    return coordinator, source, destination, store


def test_coordinator_rewraps_remote_v1_to_immutable_v2_and_persists_receipt():
    coordinator, source, destination, store = make_coordinator()
    result = coordinator.rewrap(
        tenant_id="tenant-a", bearer_token="signed-token", now_ts=100,
        idempotency_key="rewrap-request-0001",
        source_object_ref="vault/tenant-a/backup-1",
        inventory=inventory_record, trusted_manifest=manifest, approvals=approvals,
        retention_until=datetime.now(timezone.utc)+timedelta(days=90),
    )
    assert result["destination_immutable"] is True
    assert result["destination_version_id"] == "destination-v1"
    assert result["source_sha256"] == inventory_record.encrypted_sha256
    assert result["destination_sha256"] != inventory_record.encrypted_sha256
    assert result["approval_ids"] == ["approval-1", "approval-2"]
    assert store.state == "COMPLETED"
    assert len(store.completed) == 1
    assert source.download_calls == 1
    assert destination.put_calls == 1
    assert next(iter(destination.objects.values()))["data"].startswith(b"NEXORA-ENCRYPTED-BACKUP\x00\x02")


def test_coordinator_returns_durable_completed_receipt_without_reprocessing():
    coordinator, source, destination, store = make_coordinator(state="COMPLETED")
    store.receipt = {"operation_id": "already-completed", "destination_version_id": "v2"}
    result = coordinator.rewrap(
        tenant_id="tenant-a", bearer_token="signed-token", now_ts=100,
        idempotency_key="rewrap-request-0001",
        source_object_ref="vault/tenant-a/backup-1",
        inventory=inventory_record, trusted_manifest=manifest, approvals=approvals,
        retention_until=datetime.now(timezone.utc)+timedelta(days=90),
    )
    assert result == store.receipt
    assert source.download_calls == 0
    assert destination.put_calls == 0


def test_coordinator_rejects_active_or_quarantined_replay():
    for state, error in (("IN_PROGRESS", RewrapInProgress), ("QUARANTINED", RewrapQuarantined)):
        coordinator, source, destination, store = make_coordinator(state=state)
        with pytest.raises(error):
            coordinator.rewrap(
                tenant_id="tenant-a", bearer_token="signed-token", now_ts=100,
                idempotency_key="rewrap-request-0001",
                source_object_ref="vault/tenant-a/backup-1",
                inventory=inventory_record, trusted_manifest=manifest, approvals=approvals,
                retention_until=datetime.now(timezone.utc)+timedelta(days=90),
            )
        assert source.download_calls == 0
        assert destination.put_calls == 0


def test_coordinator_rejects_untrusted_download_bytes_before_unwrap_or_publish():
    coordinator, source, destination, store = make_coordinator(source_bytes=b"tampered object")
    with pytest.raises(BackupStorageError, match="digest or size"):
        coordinator.rewrap(
            tenant_id="tenant-a", bearer_token="signed-token", now_ts=100,
            idempotency_key="rewrap-request-0001",
            source_object_ref="vault/tenant-a/backup-1",
            inventory=inventory_record, trusted_manifest=manifest, approvals=approvals,
            retention_until=datetime.now(timezone.utc)+timedelta(days=90),
        )
    assert destination.put_calls == 0
    assert store.completed == []



def test_coordinator_quarantines_downloaded_source_version_mismatch():
    source = FakeStorage(source_bytes=legacy_bytes, source_version="different-version")
    destination = FakeStorage()
    store = FakeReceiptStore()
    coordinator = LegacyBackupRewrapCoordinator(
        source_storage=source, destination_storage=destination,
        receipt_store=store, legacy_kms=LegacyKMS(legacy_key), v2_kms=V2KMS(),
        inventory_verifier=InventoryVerifier(), approval_verifier=ApprovalVerifier(),
    )
    with pytest.raises(BackupStorageError, match="source version"):
        coordinator.rewrap(
            tenant_id="tenant-a", bearer_token="signed-token", now_ts=100,
            idempotency_key="rewrap-request-0002",
            source_object_ref=inventory_record.source_locator,
            inventory=inventory_record, trusted_manifest=manifest, approvals=approvals,
            retention_until=datetime.now(timezone.utc)+timedelta(days=90),
        )
    assert store.state == "QUARANTINED"
    assert store.quarantined[0]["reason_code"] == "source_integrity_failed"
    assert destination.put_calls == 0


def test_coordinator_rejects_source_locator_not_bound_to_inventory():
    coordinator, source, destination, store = make_coordinator()
    with pytest.raises(PermissionError, match="inventoried locator"):
        coordinator.rewrap(
            tenant_id="tenant-a", bearer_token="signed-token", now_ts=100,
            idempotency_key="rewrap-request-0003",
            source_object_ref="vault/tenant-a/other-backup",
            inventory=inventory_record, trusted_manifest=manifest, approvals=approvals,
            retention_until=datetime.now(timezone.utc)+timedelta(days=90),
        )
    assert source.download_calls == 0
    assert destination.put_calls == 0


def _seed_published_v2(destination, store, v2_kms, tmp_path):
    source_path = tmp_path / "source-v1.nxenc"
    v2_path = tmp_path / "published-v2.nxenc"
    source_path.write_bytes(legacy_bytes)
    local_receipt = rewrap_legacy_v1_backup_file(
        source_path, v2_path, tenant_id="tenant-a", backup_id="backup-1",
        source_locator=inventory_record.source_locator,
        object_version=inventory_record.object_version,
        expected_source_encrypted_bytes=inventory_record.encrypted_bytes,
        expected_source_encrypted_sha256=inventory_record.encrypted_sha256,
        trusted_manifest=manifest, inventory_verifier=InventoryVerifier(),
        approvals=approvals, approval_verifier=ApprovalVerifier(),
        legacy_kms=LegacyKMS(legacy_key), v2_kms=v2_kms,
    )
    backup_id = f"rewrap-{store.operation_id.hex}"
    object_ref = f"nexora/backups/tenant-a/{backup_id}.nxenc#version=destination-v1"
    retention = datetime.now(timezone.utc) + timedelta(days=90)
    if retention.microsecond:
        retention = retention.replace(microsecond=0) + timedelta(seconds=1)
    receipt = BackupObjectReceipt(
        tenant_id="tenant-a", backup_id=backup_id, object_ref=object_ref,
        version_id="destination-v1", etag="destination-etag",
        sha256=local_receipt.destination_encrypted_sha256,
        size_bytes=local_receipt.destination_encrypted_bytes,
        retention_until=retention, immutable=True, legal_hold=False,
    )
    destination.objects[object_ref] = {"data": v2_path.read_bytes(), "receipt": receipt}
    destination.put_calls = 1  # the first worker published, then crashed before PostgreSQL completion
    return local_receipt, receipt


def test_coordinator_recovers_published_v2_after_crash_before_receipt(tmp_path):
    source, destination, store = FakeStorage(source_bytes=legacy_bytes), FakeStorage(), FakeReceiptStore()
    v2_kms = V2KMS()
    coordinator = LegacyBackupRewrapCoordinator(
        source_storage=source, destination_storage=destination, receipt_store=store,
        legacy_kms=LegacyKMS(legacy_key), v2_kms=v2_kms,
        inventory_verifier=InventoryVerifier(), approval_verifier=ApprovalVerifier(),
    )
    _, published = _seed_published_v2(destination, store, v2_kms, tmp_path)
    result = coordinator.rewrap(
        tenant_id="tenant-a", bearer_token="signed-token", now_ts=200,
        idempotency_key="rewrap-request-after-crash",
        source_object_ref=inventory_record.source_locator,
        inventory=inventory_record, trusted_manifest=manifest, approvals=approvals,
        retention_until=published.retention_until,
    )
    assert result["destination_version_id"] == "destination-v1"
    assert result["destination_sha256"] == published.sha256
    assert destination.put_calls == 1
    assert destination.download_calls == 1
    assert source.download_calls == 0
    assert v2_kms.generate_calls == 1  # retry did not generate a different DEK/nonce
    assert v2_kms.unwrap_calls == 1
    assert store.state == "COMPLETED"
    assert len(store.completed) == 1


def test_coordinator_quarantines_existing_v2_that_fails_gcm_verification(tmp_path):
    source, destination, store = FakeStorage(source_bytes=legacy_bytes), FakeStorage(), FakeReceiptStore()
    v2_kms = V2KMS()
    coordinator = LegacyBackupRewrapCoordinator(
        source_storage=source, destination_storage=destination, receipt_store=store,
        legacy_kms=LegacyKMS(legacy_key), v2_kms=v2_kms,
        inventory_verifier=InventoryVerifier(), approval_verifier=ApprovalVerifier(),
    )
    _, published = _seed_published_v2(destination, store, v2_kms, tmp_path)
    object_ref = published.object_ref
    corrupted = bytearray(destination.objects[object_ref]["data"])
    corrupted[-1] ^= 0x01
    destination.objects[object_ref]["data"] = bytes(corrupted)
    corrupted_digest = hashlib.sha256(corrupted).hexdigest()
    destination.objects[object_ref]["receipt"] = BackupObjectReceipt(
        tenant_id=published.tenant_id, backup_id=published.backup_id,
        object_ref=published.object_ref, version_id=published.version_id,
        etag=published.etag, sha256=corrupted_digest, size_bytes=len(corrupted),
        retention_until=published.retention_until, immutable=True, legal_hold=False,
    )
    with pytest.raises(Exception, match="authentication"):
        coordinator.rewrap(
            tenant_id="tenant-a", bearer_token="signed-token", now_ts=200,
            idempotency_key="rewrap-request-corrupt-existing",
            source_object_ref=inventory_record.source_locator,
            inventory=inventory_record, trusted_manifest=manifest, approvals=approvals,
            retention_until=published.retention_until,
        )
    assert destination.put_calls == 1
    assert source.download_calls == 0
    assert store.state == "QUARANTINED"
    assert store.quarantined[0]["reason_code"] == "destination_integrity_failed"
