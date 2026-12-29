from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import json
from uuid import uuid4

import pytest

from nexora.security.legacy_backup_rewrap_store import PostgresBackupRewrapReceiptStore
from nexora.storage.postgres import PostgresTenantDatabase


class Result:
    def __init__(self, row):
        self.row = row

    def fetchone(self):
        return self.row


class Connection:
    def __init__(self, row):
        self.row = row
        self.calls = []

    def execute(self, query, params=()):
        self.calls.append((query, params))
        return Result(self.row)


class Principal:
    def __init__(self, tenant_id="tenant-a", scopes=("backup:rewrap",)):
        self.tenant_id = tenant_id
        self.scopes = scopes


class FakeDatabase(PostgresTenantDatabase):
    def __init__(self, connection, principal=None):
        self.connection = connection
        self.principal = principal or Principal()
        self.transactions = []

    @contextmanager
    def tenant_transaction(self, *, bearer_token, requested_tenant_id, now_ts):
        self.transactions.append((bearer_token, requested_tenant_id, now_ts))
        yield self.connection, self.principal


def test_begin_reservation_returns_database_owned_lease_and_receipt_state():
    operation_id, token = uuid4(), uuid4()
    expires = datetime(2026, 12, 29, tzinfo=timezone.utc)
    connection = Connection((operation_id, "RESERVED", token, expires, None))
    database = FakeDatabase(connection)
    store = PostgresBackupRewrapReceiptStore(database)

    reservation = store.begin(
        tenant_id="tenant-a", bearer_token="signed-token", now_ts=100,
        idempotency_key="rewrap-request-0001", backup_id="backup-1",
        source_locator="vault/tenant-a/backup-1", source_version="version-7",
        source_sha256="a" * 64, source_bytes=4096, lease_token=token,
    )

    assert reservation.operation_id == operation_id
    assert reservation.state == "RESERVED"
    assert reservation.lease_token == token
    assert reservation.lease_expires_at == expires
    assert reservation.receipt is None
    assert "nexora.begin_backup_rewrap" in connection.calls[0][0]
    assert database.transactions == [("signed-token", "tenant-a", 100)]


def test_begin_rejects_noncanonical_digest_and_boolean_size_before_database_call():
    connection = Connection(None)
    store = PostgresBackupRewrapReceiptStore(FakeDatabase(connection))
    args = dict(
        tenant_id="tenant-a", bearer_token="signed-token", now_ts=100,
        idempotency_key="rewrap-request-0001", backup_id="backup-1",
        source_locator="vault/tenant-a/backup-1", source_version="version-7",
        source_sha256="A" * 64, source_bytes=4096,
    )
    with pytest.raises(ValueError, match="lowercase SHA-256"):
        store.begin(**args)
    args["source_sha256"] = "a" * 64
    args["source_bytes"] = True
    with pytest.raises(ValueError, match="positive integer"):
        store.begin(**args)
    assert connection.calls == []


def test_store_requires_authenticated_tenant_and_explicit_rewrap_scope():
    connection = Connection(None)
    store = PostgresBackupRewrapReceiptStore(FakeDatabase(
        connection, Principal(tenant_id="tenant-b", scopes=("backup:read",))
    ))
    with pytest.raises(PermissionError, match="authenticated tenant"):
        store.begin(
            tenant_id="tenant-a", bearer_token="signed-token", now_ts=100,
            idempotency_key="rewrap-request-0001", backup_id="backup-1",
            source_locator="vault/tenant-a/backup-1", source_version="version-7",
            source_sha256="a" * 64, source_bytes=4096,
        )
    assert connection.calls == []


def test_complete_serializes_only_json_receipt_and_uses_narrow_database_function():
    operation_id, lease_token = uuid4(), uuid4()
    connection = Connection((True,))
    store = PostgresBackupRewrapReceiptStore(FakeDatabase(connection))
    receipt = {
        "tenant_id": "tenant-a",
        "backup_id": "backup-1",
        "source_sha256": "a" * 64,
        "source_bytes": 4096,
        "source_version": "version-7",
        "destination_object_ref": "nexora/backups/tenant-a/backup-1-v2#version=v2",
        "destination_version_id": "v2",
        "destination_sha256": "b" * 64,
        "destination_bytes": 4200,
        "destination_etag": "etag-v2",
        "destination_retention_until": "2027-12-29T00:00:00Z",
        "destination_immutable": True,
        "destination_legal_hold": False,
        "manifest_id": "manifest-1",
        "approval_ids": ["reviewer-a", "reviewer-b"],
    }

    store.complete(
        tenant_id="tenant-a", bearer_token="signed-token", now_ts=100,
        operation_id=operation_id, lease_token=lease_token, receipt=receipt,
    )

    query, params = connection.calls[0]
    assert "nexora.complete_backup_rewrap" in query
    assert params[0] == operation_id
    assert params[1] == lease_token
    assert json.loads(params[2]) == receipt
    assert "wrapped_key" not in params[2]
    assert "plaintext" not in params[2]


def test_quarantine_uses_non_secret_reason_code_and_database_lease():
    operation_id, lease_token = uuid4(), uuid4()
    connection = Connection((True,))
    store = PostgresBackupRewrapReceiptStore(FakeDatabase(connection))

    store.quarantine(
        tenant_id="tenant-a", bearer_token="signed-token", now_ts=100,
        operation_id=operation_id, lease_token=lease_token, reason_code="manifest_mismatch",
    )

    query, params = connection.calls[0]
    assert "nexora.quarantine_backup_rewrap" in query
    assert params == (operation_id, lease_token, "manifest_mismatch")
