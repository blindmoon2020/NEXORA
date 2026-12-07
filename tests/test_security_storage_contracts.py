from __future__ import annotations

import pytest

from nexora.security.storage_contracts import DataKey, EncryptedRecord


def test_data_key_requires_wrapped_256_bit_key():
    with pytest.raises(ValueError):
        DataKey("key-1", b"short", b"wrapped", "AES-256-GCM")
    key = DataKey("key-1", b"x" * 32, b"wrapped", "AES-256-GCM")
    assert key.key_id == "key-1"


def test_encrypted_record_requires_tenant_and_authenticated_ciphertext_fields():
    with pytest.raises(ValueError):
        EncryptedRecord("tenant-a", "record-1", "key-1", "AES-256-GCM",
            b"nonce", b"", b"tag", b"wrapped")
    record = EncryptedRecord("tenant-a", "record-1", "key-1", "AES-256-GCM",
        b"nonce", b"ciphertext", b"tag", b"wrapped")
    assert record.tenant_id == "tenant-a"
