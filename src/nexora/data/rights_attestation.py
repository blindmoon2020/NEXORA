"""Authenticated, exact-series data-rights approvals.

The in-memory registry is a reference/test implementation only. Production
deployments must inject a separately administered registry implementation.
Private signing keys are deliberately not handled by this module.
"""
from __future__ import annotations

from dataclasses import dataclass, fields
from enum import Enum
import hashlib
import re
import json
import threading
from typing import Protocol

from .entitlements import DataUsePurpose
from .public_series_rights import PublicSeriesRightsManifest


class RightsAttestationError(PermissionError):
    """A signed data-rights approval is absent, invalid, stale or revoked."""


@dataclass(frozen=True, slots=True)
class RightsTrustKey:
    key_id: str
    public_key: bytes
    reviewer_id: str
    organization: str
    authorized_roles: frozenset[str]
    valid_from_ts: int
    valid_until_ts: int
    independent_reviewer: bool = True
    revoked_at_ts: int | None = None

    def __post_init__(self) -> None:
        for name in ("key_id", "reviewer_id", "organization"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip() or value != value.strip():
                raise ValueError(f"{name} must be a normalized non-empty string")
        if not isinstance(self.public_key, bytes) or len(self.public_key) != 32:
            raise ValueError("Ed25519 public_key must contain exactly 32 bytes")
        if not isinstance(self.authorized_roles, frozenset) or not self.authorized_roles:
            raise ValueError("authorized_roles must be a non-empty frozenset")
        if any(not isinstance(role, str) or not role.strip() for role in self.authorized_roles):
            raise ValueError("authorized_roles must contain non-empty strings")
        for name, value in (("valid_from_ts", self.valid_from_ts),
                            ("valid_until_ts", self.valid_until_ts)):
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{name} must be a non-negative integer")
        if self.valid_until_ts <= self.valid_from_ts:
            raise ValueError("key validity window is invalid")
        if self.revoked_at_ts is not None and (
            isinstance(self.revoked_at_ts, bool) or not isinstance(self.revoked_at_ts, int)
            or self.revoked_at_ts < 0
        ):
            raise ValueError("revoked_at_ts must be None or a non-negative integer")
        if type(self.independent_reviewer) is not bool:
            raise TypeError("independent_reviewer must be a strict boolean")


@dataclass(frozen=True, slots=True)
class ActiveRightsApproval:
    approval_id: str
    revision: int
    manifest_sha256: str

    def __post_init__(self) -> None:
        if not isinstance(self.approval_id, str) or not self.approval_id.strip():
            raise ValueError("approval_id is required")
        if isinstance(self.revision, bool) or not isinstance(self.revision, int) or self.revision < 1:
            raise ValueError("revision must be a positive integer")
        if (not isinstance(self.manifest_sha256, str) or len(self.manifest_sha256) != 64
                or any(ch not in "0123456789abcdef" for ch in self.manifest_sha256)):
            raise ValueError("manifest_sha256 must be a lowercase SHA-256 digest")


class RightsTrustRegistryProtocol(Protocol):
    def get_key(self, key_id: str) -> RightsTrustKey | None: ...
    def get_active_approval(
        self, provider_id: str, dataset_id: str, series_key: str
    ) -> ActiveRightsApproval | None: ...
    def is_approval_revoked(self, approval_id: str) -> bool: ...


class RightsTrustRegistry:
    """Thread-safe in-memory reference registry; not durable production storage.

    Production must inject an implementation backed by an independently
    administered control plane and durable, audited key/approval state.
    """

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._keys: dict[str, RightsTrustKey] = {}
        self._active: dict[tuple[str, str, str], ActiveRightsApproval] = {}
        self._revoked_approvals: set[str] = set()

    def add_key(self, key: RightsTrustKey) -> None:
        if not isinstance(key, RightsTrustKey):
            raise TypeError("key must be RightsTrustKey")
        with self._lock:
            if key.key_id in self._keys:
                raise ValueError("key_id already exists; rotate with a new key_id")
            self._keys[key.key_id] = key

    def revoke_key(self, key_id: str, *, revoked_at_ts: int) -> None:
        if isinstance(revoked_at_ts, bool) or not isinstance(revoked_at_ts, int) or revoked_at_ts < 0:
            raise ValueError("revoked_at_ts must be a non-negative integer")
        with self._lock:
            key = self._keys.get(key_id)
            if key is None:
                raise KeyError("unknown key_id")
            self._keys[key_id] = RightsTrustKey(
                key_id=key.key_id, public_key=key.public_key,
                reviewer_id=key.reviewer_id, organization=key.organization,
                authorized_roles=key.authorized_roles,
                valid_from_ts=key.valid_from_ts, valid_until_ts=key.valid_until_ts,
                independent_reviewer=key.independent_reviewer,
                revoked_at_ts=revoked_at_ts,
            )

    def activate_approval(
        self, provider_id: str, dataset_id: str, series_key: str,
        approval: ActiveRightsApproval,
    ) -> None:
        if not all(isinstance(item, str) and item.strip() for item in
                   (provider_id, dataset_id, series_key)):
            raise ValueError("exact provider, dataset and series identity are required")
        if not isinstance(approval, ActiveRightsApproval):
            raise TypeError("approval must be ActiveRightsApproval")
        identity = (provider_id, dataset_id, series_key)
        with self._lock:
            previous = self._active.get(identity)
            if previous is not None and approval.revision <= previous.revision:
                raise ValueError("approval revision must increase; replay or downgrade rejected")
            if approval.approval_id in self._revoked_approvals:
                raise ValueError("revoked approval_id cannot be reactivated")
            self._active[identity] = approval

    def revoke_approval(self, approval_id: str) -> None:
        if not isinstance(approval_id, str) or not approval_id.strip():
            raise ValueError("approval_id is required")
        with self._lock:
            self._revoked_approvals.add(approval_id)
            for identity, approval in tuple(self._active.items()):
                if approval.approval_id == approval_id:
                    del self._active[identity]

    def get_key(self, key_id: str) -> RightsTrustKey | None:
        with self._lock:
            return self._keys.get(key_id)

    def get_active_approval(
        self, provider_id: str, dataset_id: str, series_key: str
    ) -> ActiveRightsApproval | None:
        with self._lock:
            return self._active.get((provider_id, dataset_id, series_key))

    def is_approval_revoked(self, approval_id: str) -> bool:
        with self._lock:
            return approval_id in self._revoked_approvals


@dataclass(frozen=True, slots=True)
class RightsApprovalAttestation:
    approval_id: str
    revision: int
    manifest_sha256: str
    reviewer_id: str
    reviewer_organization: str
    reviewer_role: str
    review_reference: str
    conflict_of_interest_declared: bool
    issued_at_ts: int
    key_id: str
    signature: bytes

    def __post_init__(self) -> None:
        for name in (
            "approval_id", "manifest_sha256", "reviewer_id",
            "reviewer_organization", "reviewer_role", "review_reference", "key_id",
        ):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip() or value != value.strip():
                raise ValueError(f"{name} must be a normalized non-empty string")
        if len(self.manifest_sha256) != 64 or any(
            ch not in "0123456789abcdef" for ch in self.manifest_sha256
        ):
            raise ValueError("manifest_sha256 must be a lowercase SHA-256 digest")
        if isinstance(self.revision, bool) or not isinstance(self.revision, int) or self.revision < 1:
            raise ValueError("revision must be a positive integer")
        if isinstance(self.issued_at_ts, bool) or not isinstance(self.issued_at_ts, int) or self.issued_at_ts < 0:
            raise ValueError("issued_at_ts must be a non-negative integer")
        if type(self.conflict_of_interest_declared) is not bool:
            raise TypeError("conflict_of_interest_declared must be a strict boolean")
        if not isinstance(self.signature, bytes) or len(self.signature) != 64:
            raise ValueError("Ed25519 signature must contain exactly 64 bytes")

    def signing_payload(self) -> bytes:
        payload = {
            "approval_id": self.approval_id,
            "revision": self.revision,
            "manifest_sha256": self.manifest_sha256,
            "reviewer_id": self.reviewer_id,
            "reviewer_organization": self.reviewer_organization,
            "reviewer_role": self.reviewer_role,
            "review_reference": self.review_reference,
            "conflict_of_interest_declared": self.conflict_of_interest_declared,
            "issued_at_ts": self.issued_at_ts,
            "key_id": self.key_id,
            "algorithm": "Ed25519",
            "schema_version": 1,
        }
        return json.dumps(
            payload, sort_keys=True, separators=(",", ":"),
            ensure_ascii=False, allow_nan=False,
        ).encode("utf-8")


def rights_manifest_sha256(manifest: PublicSeriesRightsManifest) -> str:
    """Hash every rights-bearing manifest field using deterministic JSON."""
    if not isinstance(manifest, PublicSeriesRightsManifest):
        raise TypeError("manifest must be PublicSeriesRightsManifest")
    payload = {}
    for item in fields(manifest):
        value = getattr(manifest, item.name)
        if isinstance(value, Enum):
            value = value.value
        elif isinstance(value, frozenset):
            value = sorted(member.value if isinstance(member, Enum) else member for member in value)
        payload[item.name] = value
    encoded = json.dumps(
        payload, sort_keys=True, separators=(",", ":"),
        ensure_ascii=False, allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def verify_rights_approval(
    manifest: PublicSeriesRightsManifest,
    attestation: RightsApprovalAttestation | None,
    registry: RightsTrustRegistryProtocol | None,
    *,
    now_ts: int,
) -> None:
    """Verify signed manifest digest, reviewer authority, active key and revision.

    Every failure raises RightsAttestationError. This function intentionally
    does not create, sign, persist or legally approve a rights decision.
    """
    if isinstance(now_ts, bool) or not isinstance(now_ts, int) or now_ts < 0:
        raise ValueError("now_ts must be a non-negative integer")
    if not isinstance(manifest, PublicSeriesRightsManifest):
        raise RightsAttestationError("rights_manifest_missing")
    if not isinstance(attestation, RightsApprovalAttestation):
        raise RightsAttestationError("rights_attestation_missing")
    if registry is None:
        raise RightsAttestationError("rights_trust_registry_missing")
    for method in ("get_key", "get_active_approval", "is_approval_revoked"):
        if not callable(getattr(registry, method, None)):
            raise RightsAttestationError("rights_trust_registry_invalid")

    digest = rights_manifest_sha256(manifest)
    if digest != attestation.manifest_sha256:
        raise RightsAttestationError("rights_manifest_hash_mismatch")
    if attestation.conflict_of_interest_declared:
        raise RightsAttestationError("reviewer_conflict_of_interest")
    if not manifest.valid_from_ts <= attestation.issued_at_ts < manifest.valid_until_ts:
        raise RightsAttestationError("attestation_issued_outside_manifest_validity")
    if attestation.issued_at_ts > now_ts:
        raise RightsAttestationError("attestation_issued_in_future")

    try:
        key = registry.get_key(attestation.key_id)
    except Exception as exc:
        raise RightsAttestationError("rights_trust_registry_unavailable") from exc
    if not isinstance(key, RightsTrustKey):
        raise RightsAttestationError("rights_signing_key_unknown")
    if key.revoked_at_ts is not None:
        raise RightsAttestationError("rights_signing_key_revoked")
    if not key.valid_from_ts <= now_ts < key.valid_until_ts:
        raise RightsAttestationError("rights_signing_key_outside_validity")
    if not key.valid_from_ts <= attestation.issued_at_ts < key.valid_until_ts:
        raise RightsAttestationError("attestation_issued_outside_key_validity")
    if not key.independent_reviewer:
        raise RightsAttestationError("reviewer_not_independent")
    if (key.reviewer_id, key.organization) != (
        attestation.reviewer_id, attestation.reviewer_organization
    ):
        raise RightsAttestationError("reviewer_identity_mismatch")
    if attestation.reviewer_role not in key.authorized_roles:
        raise RightsAttestationError("reviewer_role_not_authorized")
    if "data_rights:approve" not in key.authorized_roles:
        raise RightsAttestationError("reviewer_lacks_data_rights_authority")

    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
        Ed25519PublicKey.from_public_bytes(key.public_key).verify(
            attestation.signature, attestation.signing_payload()
        )
    except ImportError as exc:
        raise RightsAttestationError("ed25519_verifier_unavailable") from exc
    except (InvalidSignature, ValueError, TypeError) as exc:
        raise RightsAttestationError("rights_signature_invalid") from exc

    if registry.is_approval_revoked(attestation.approval_id):
        raise RightsAttestationError("rights_approval_revoked")
    try:
        active = registry.get_active_approval(
            manifest.provider_id, manifest.dataset_id, manifest.series_key
        )
    except Exception as exc:
        raise RightsAttestationError("rights_trust_registry_unavailable") from exc
    if active is None:
        raise RightsAttestationError("rights_approval_not_active")
    if (active.approval_id, active.revision, active.manifest_sha256) != (
        attestation.approval_id, attestation.revision, digest
    ):
        raise RightsAttestationError("rights_approval_replayed_or_superseded")


@dataclass(frozen=True, slots=True)
class RightsApprovalBinding:
    manifest: PublicSeriesRightsManifest
    attestation: RightsApprovalAttestation
    territory: str

    def __post_init__(self) -> None:
        if not isinstance(self.manifest, PublicSeriesRightsManifest):
            raise TypeError("manifest must be PublicSeriesRightsManifest")
        if not isinstance(self.attestation, RightsApprovalAttestation):
            raise TypeError("attestation must be RightsApprovalAttestation")
        if not isinstance(self.territory, str) or not re.fullmatch(r"[A-Z]{2}", self.territory):
            raise ValueError("territory must be an uppercase ISO alpha-2 code")


class AuthenticatedRightsGate:
    """Exact-identity lookup and verification gate used before provider I/O.

    Bindings are immutable process configuration. They are not approvals by
    themselves: each binding is accepted only when its signature, trust key,
    reviewer authority, active revision and requested purpose verify.
    """

    def __init__(
        self,
        bindings: dict[tuple[str, str, str, str], RightsApprovalBinding],
        trust_registry: RightsTrustRegistryProtocol,
    ) -> None:
        if not isinstance(bindings, dict) or not bindings:
            raise ValueError("at least one exact rights approval binding is required")
        if trust_registry is None:
            raise TypeError("a separately administered trust registry is required")
        normalized = {}
        for identity, binding in bindings.items():
            if (not isinstance(identity, tuple) or len(identity) != 4
                    or any(not isinstance(part, str) or not part.strip() for part in identity)):
                raise ValueError("binding keys must be exact (provider,dataset,series,territory) tuples")
            if not isinstance(binding, RightsApprovalBinding):
                raise TypeError("every binding must be RightsApprovalBinding")
            manifest = binding.manifest
            if identity != (
                manifest.provider_id, manifest.dataset_id,
                manifest.series_key, binding.territory,
            ):
                raise ValueError("binding key must exactly match its manifest identity and territory")
            normalized[identity] = binding
        self._bindings = normalized
        self._trust_registry = trust_registry

    def authorize(
        self,
        *,
        provider_id: str,
        dataset_id: str,
        series_key: str,
        territory: str,
        purpose: DataUsePurpose,
        will_store: bool,
        now_ts: int,
        will_backup: bool = False,
    ) -> None:
        identity = (provider_id, dataset_id, series_key, territory)
        binding = self._bindings.get(identity)
        if binding is None:
            raise RightsAttestationError("rights_approval_not_found")
        from .public_series_rights import authorize_authenticated_public_series_use

        decision = authorize_authenticated_public_series_use(
            binding.manifest,
            attestation=binding.attestation,
            trust_registry=self._trust_registry,
            provider_id=provider_id,
            dataset_id=dataset_id,
            series_key=series_key,
            territory=territory,
            purpose=purpose,
            will_store=will_store,
            now_ts=now_ts,
            will_backup=will_backup,
        )
        if not decision.allowed:
            raise RightsAttestationError(decision.reason)
