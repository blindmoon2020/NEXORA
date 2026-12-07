"""Managed signing and key-lifecycle contracts.

No homemade cryptography or local production fallback is provided. Production
signatures and key operations must be performed by an approved KMS/HSM.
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
        if not isinstance(self.key_id, str) or not self.key_id.strip():
            raise ValueError("key_id is required")
        if not isinstance(self.algorithm, str) or not self.algorithm.strip():
            raise ValueError("algorithm is required")
        if not isinstance(self.value, bytes) or not self.value:
            raise ValueError("signature bytes are required")


class ManagedSigner(Protocol):
    def sign(self, *, tenant_id: str, purpose: str, payload: bytes) -> Signature:
        """Sign with a non-exportable key held by an approved KMS/HSM."""

    def verify(self, *, tenant_id: str, purpose: str, payload: bytes,
               signature: Signature) -> bool:
        """Verify against the tenant's authorized key version."""

    def rotate(self, *, tenant_id: str, key_id: str) -> SigningKeyMetadata:
        """Rotate according to provider policy."""

    def revoke(self, *, tenant_id: str, key_id: str, reason: str) -> SigningKeyMetadata:
        """Revoke immediately and return provider-confirmed metadata."""


class KeyLifecycleStore(Protocol):
    def get_active(self, *, tenant_id: str, purpose: str,
                   bearer_token: str, now_ts: int) -> SigningKeyMetadata | None: ...

    def record_transition(self, *, previous: SigningKeyMetadata,
                          current: SigningKeyMetadata, reason: str,
                          bearer_token: str, now_ts: int) -> None: ...


class KeyLifecycleService:
    """Validates lifecycle transitions; delegates crypto to a managed KMS/HSM."""

    def __init__(self, *, signer: ManagedSigner, store: KeyLifecycleStore):
        if signer is None or store is None:
            raise TypeError("managed signer and durable lifecycle store are mandatory")
        self.signer, self.store = signer, store

    def rotate(self, *, tenant_id: str, key_id: str, reason: str,
               bearer_token: str, now_ts: int) -> SigningKeyMetadata:
        self._validate_context(tenant_id, key_id, reason, bearer_token, now_ts)
        previous = self._find_key(tenant_id, key_id, bearer_token=bearer_token, now_ts=now_ts)
        current = self.signer.rotate(tenant_id=tenant_id, key_id=key_id)
        if current.tenant_id != tenant_id or current.status is not KeyStatus.ACTIVE:
            raise RuntimeError("KMS returned invalid rotated key metadata")
        if current.key_id == previous.key_id or current.version <= previous.version:
            raise RuntimeError("KMS rotation must advance key identity and version")
        self.store.record_transition(previous=previous, current=current, reason=reason,
                                     bearer_token=bearer_token, now_ts=now_ts)
        return current

    def revoke(self, *, tenant_id: str, key_id: str, reason: str,
               bearer_token: str, now_ts: int) -> SigningKeyMetadata:
        self._validate_context(tenant_id, key_id, reason, bearer_token, now_ts)
        previous = self._find_key(tenant_id, key_id, bearer_token=bearer_token, now_ts=now_ts)
        current = self.signer.revoke(tenant_id=tenant_id, key_id=key_id, reason=reason)
        if (current.tenant_id != tenant_id or current.key_id != previous.key_id
                or current.version != previous.version
                or current.status is not KeyStatus.REVOKED):
            raise RuntimeError("KMS did not confirm revocation of the requested key version")
        self.store.record_transition(previous=previous, current=current, reason=reason,
                                     bearer_token=bearer_token, now_ts=now_ts)
        return current

    @staticmethod
    def _validate_context(tenant_id: str, key_id: str, reason: str,
                          bearer_token: str, now_ts: int) -> None:
        if not all(isinstance(v, str) and v.strip()
                   for v in (tenant_id, key_id, reason, bearer_token)):
            raise ValueError("tenant, key, reason and authenticated bearer token are required")
        if isinstance(now_ts, bool) or not isinstance(now_ts, int) or now_ts < 0:
            raise ValueError("now_ts must be a non-negative integer")

    def _find_key(self, tenant_id: str, key_id: str, *,
                  bearer_token: str, now_ts: int) -> SigningKeyMetadata:
        key = self.store.get_active(tenant_id=tenant_id, purpose="signing",
                                    bearer_token=bearer_token, now_ts=now_ts)
        if key is None or key.key_id != key_id:
            raise LookupError("active tenant signing key not found")
        if key.status is not KeyStatus.ACTIVE:
            raise ValueError("only active keys can be rotated or revoked")
        return key
