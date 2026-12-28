"""Provider-neutral KMS, envelope-encryption and protected-backup contracts.

No local crypto fallback is provided. Production implementations must use an approved
KMS/HSM and tenant-scoped storage with authenticated encryption and key rotation.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True, slots=True)
class DataKey:
    key_id: str
    plaintext_key: bytes
    wrapped_key: bytes
    algorithm: str

    def __post_init__(self) -> None:
        if not all(isinstance(v, str) and v.strip() for v in (self.key_id, self.algorithm)):
            raise ValueError("key_id and algorithm are required")
        if not isinstance(self.plaintext_key, bytes) or len(self.plaintext_key) != 32:
            raise ValueError("data-encryption key must contain exactly 256 bits")
        if not isinstance(self.wrapped_key, bytes) or not self.wrapped_key:
            raise ValueError("KMS-wrapped key material is required")


class KeyManagementProvider(Protocol):
    def generate_data_key(
        self, *, tenant_id: str, purpose: str, resource_id: str
    ) -> DataKey:
        """Wrap a DEK with mandatory tenant, purpose and resource authorization context."""

    def decrypt_data_key(
        self, *, tenant_id: str, key_id: str, wrapped_key: bytes,
        purpose: str, resource_id: str,
    ) -> bytes:
        """Unwrap only when tenant, purpose and resource exactly match the wrap context."""

    def rotate_key(self, *, tenant_id: str, key_id: str) -> str:
        """Rotate key material and return the new managed key identifier."""

    def revoke_key(self, *, tenant_id: str, key_id: str) -> None:
        """Revoke a managed key; future unwrap operations must fail closed."""


@dataclass(frozen=True, slots=True)
class EncryptedRecord:
    tenant_id: str
    record_id: str
    key_id: str
    algorithm: str
    nonce: bytes
    ciphertext: bytes
    authentication_tag: bytes
    wrapped_data_key: bytes

    def __post_init__(self) -> None:
        for name, value in (("tenant_id", self.tenant_id), ("record_id", self.record_id),
                            ("key_id", self.key_id), ("algorithm", self.algorithm)):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} is required")
        for name, value in (("nonce", self.nonce), ("ciphertext", self.ciphertext),
                            ("authentication_tag", self.authentication_tag),
                            ("wrapped_data_key", self.wrapped_data_key)):
            if not isinstance(value, bytes) or not value:
                raise ValueError(f"{name} must be non-empty bytes")


class TenantEncryptedStore(Protocol):
    def put(self, record: EncryptedRecord) -> None:
        """Persist authenticated ciphertext with tenant-scoped authorization."""

    def get(self, *, tenant_id: str, record_id: str) -> EncryptedRecord | None:
        """Return ciphertext only for the authorized tenant."""


class ProtectedBackupProvider(Protocol):
    def create_backup(self, *, tenant_id: str, destination_ref: str, encryption_key_id: str) -> str:
        """Create immutable encrypted backup; return its evidence identifier."""

    def verify_and_restore(self, *, tenant_id: str, backup_evidence_id: str, target_ref: str) -> None:
        """Verify integrity, tenant scope and encryption before restore."""
