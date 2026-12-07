"""Managed signing and key-lifecycle contracts.

This module deliberately contains no homemade cryptography or local production fallback.
A production adapter must call an approved KMS/HSM, enforce tenant policy, and emit
provider-backed audit evidence. Tests should use explicit fakes only.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Protocol


class KeyStatus(str, Enum):
    ACTIVE = "active"
    ROTATING = "rotating"
    RETIRED = "retired"
    REVOKED = "revoked"


@dataclass(frozen=True, slots=True)
class SigningKeyMetadata:
    tenant_id: str
    key_id: str
    provider: str
    algorithm: str
    version: int
    status: KeyStatus

    def __post_init__(self) -> None:
        for name in ("tenant_id", "key_id", "provider", "algorithm"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} is required")
        if isinstance(self.version, bool) or not isinstance(self.version, int) or self.version < 1:
            raise ValueError("version must be a positive integer")
        if not isinstance(self.status, KeyStatus):
            raise TypeError("status must be KeyStatus")


@dataclass(frozen=True, slots=True)
class Signature:
    key_id: str
    algorithm: str
    value: bytes

    def __post_init__(self) -> None:
        if not self.key_id.strip() or not self.algorithm.strip() or not self.value:
            raise ValueError("signature metadata and bytes are required")


class ManagedSigner(Protocol):
    def sign(self, *, tenant_id: str, purpose: str, payload: bytes) -> Signature:
        """Sign using a non-exportable key held by an approved KMS/HSM."""

    def verify(self, *, tenant_id: str, purpose: str, payload: bytes,
               signature: Signature) -> bool:
        """Verify against the tenant's authorized key version."""

    def rotate(self, *, tenant_id: str, key_id: str) -> SigningKeyMetadata:
        """Rotate according to provider policy; old public verification remains available."""

    def revoke(self, *, tenant_id: str, key_id: str, reason: str,\n               bearer_token: str, now_ts: int) -> SigningKeyMetadata:
        """Revoke immediately and return provider-confirmed metadata."""


class KeyLifecycleStore(Protocol):
    def get_active(self, *, tenant_id: str, purpose: str,
                   bearer_token: str, now_ts: int) -> SigningKeyMetadata | None: ...
    def record_transition(self, *, previous: SigningKeyMetadata,
                          current: SigningKeyMetadata, reason: str,
                          bearer_token: str, now_ts: int) -> None: ...


class KeyLifecycleService:
    """Validates lifecycle transitions; delegates all cryptographic work to a KMS/HSM."""

    def __init__(self, *, signer: ManagedSigner, store: KeyLifecycleStore):
        if signer is None or store is None:
            raise TypeError("managed signer and durable lifecycle store are mandatory")
        self.signer, self.store = signer, store

    def rotate(self, *, tenant_id: str, key_id: str, reason: str,\n               bearer_token: str, now_ts: int) -> SigningKeyMetadata:
        if not all(isinstance(v, str) and v.strip() for v in (tenant_id, key_id, reason)):
            raise ValueError("tenant, key and rotation reason are required")
        previous = self._find_key(tenant_id, key_id, bearer_token=bearer_token, now_ts=now_ts)
        if previous.status is not KeyStatus.ACTIVE:
            raise ValueError("only an active key can be rotated")
        current = self.signer.rotate(tenant_id=tenant_id, key_id=key_id)
        if current.tenant_id != tenant_id or current.status is not KeyStatus.ACTIVE:
            raise RuntimeError("KMS returned invalid rotated key metadata")
        if current.key_id == previous.key_id or current.version <= previous.version:
            raise RuntimeError("KMS rotation must advance key identity or version")
        self.store.record_transition(previous=previous, current=current, reason=reason,\n                                     bearer_token=bearer_token, now_ts=now_ts)
        return current

    def revoke(self, *, tenant_id: str, key_id: str, reason: str) -> SigningKeyMetadata:
        if not all(isinstance(v, str) and v.strip() for v in (tenant_id, key_id, reason)):
            raise ValueError("tenant, key and revocation reason are required")
        previous = self._find_key(tenant_id, key_id, bearer_token=bearer_token, now_ts=now_ts)
        if previous.status in (KeyStatus.REVOKED, KeyStatus.RETIRED):
            raise ValueError("key is already revoked or retired")
        current = self.signer.revoke(tenant_id=tenant_id, key_id=key_id, reason=reason)
        if current.tenant_id != tenant_id or current.status is not KeyStatus.REVOKED:
            raise RuntimeError("KMS did not confirm key revocation")
        self.store.record_transition(previous=previous, current=current, reason=reason,\n                                     bearer_token=bearer_token, now_ts=now_ts)
        return current

    def _find_key(self, tenant_id: str, key_id: str, *, bearer_token: str, now_ts: int) -> SigningKeyMetadata:\n        matches = [self.store.get_active(tenant_id=tenant_id, purpose="signing",\n                                         bearer_token=bearer_token, now_ts=now_ts)]
        key = next((item for item in matches if item and item.key_id == key_id), None)
        if key is None:
            raise LookupError("active tenant signing key not found")
        return key
