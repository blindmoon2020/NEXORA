"""Series-level public-data rights manifests and fail-closed authorization.

Public accessibility is not treated as a licence. Every series must have an
immutable, reviewable rights snapshot before the Data Gateway may use it.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import re
from urllib.parse import urlsplit

from .entitlements import DataUsePurpose


_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_TERRITORY = re.compile(r"^[A-Z]{2}$")


class RightsDecision(str, Enum):
    APPROVED = "approved"
    CONDITIONAL = "conditional"
    REJECTED = "rejected"


class PublicSeriesRightsError(PermissionError):
    """The exact public data series is not approved for the requested use."""


@dataclass(frozen=True, slots=True)
class PublicSeriesRightsManifest:
    provider_id: str
    dataset_id: str
    series_key: str
    source_owner: str
    source_url: str
    terms_url: str
    licence_id: str
    licence_version: str
    terms_sha256: str
    metadata_sha256: str
    attribution_text: str
    allowed_territories: frozenset[str]
    purpose_scope: frozenset[DataUsePurpose]
    valid_from_ts: int
    valid_until_ts: int
    revalidate_at_ts: int
    third_party_rights_verified: bool
    decision: RightsDecision
    allow_storage: bool = False
    allow_display: bool = False
    allow_redistribution: bool = False
    allow_external_ai: bool = False
    allow_backup: bool = False
    storage_retention_until_ts: int | None = None
    backup_retention_until_ts: int | None = None

    def __post_init__(self) -> None:
        for name in (
            "provider_id", "dataset_id", "series_key", "source_owner",
            "licence_id", "licence_version", "attribution_text",
        ):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip() or value != value.strip():
                raise ValueError(f"{name} must be a normalized non-empty string")
        for name in ("source_url", "terms_url"):
            value = getattr(self, name)
            parsed = urlsplit(value) if isinstance(value, str) else None
            if (parsed is None or parsed.scheme != "https" or not parsed.hostname
                    or parsed.username is not None or parsed.password is not None
                    or parsed.fragment):
                raise ValueError(f"{name} must be an absolute credential-free HTTPS URL")
        for name in ("terms_sha256", "metadata_sha256"):
            if not isinstance(getattr(self, name), str) or not _SHA256.fullmatch(getattr(self, name)):
                raise ValueError(f"{name} must be a lowercase SHA-256 digest")
        if not isinstance(self.allowed_territories, frozenset) or not self.allowed_territories:
            raise ValueError("allowed_territories must be a non-empty frozenset")
        if any(not isinstance(item, str) or not _TERRITORY.fullmatch(item)
               for item in self.allowed_territories):
            raise ValueError("allowed_territories must contain uppercase ISO alpha-2 codes")
        if not isinstance(self.purpose_scope, frozenset) or not self.purpose_scope:
            raise ValueError("purpose_scope must be a non-empty frozenset")
        if any(not isinstance(item, DataUsePurpose) for item in self.purpose_scope):
            raise TypeError("purpose_scope must contain DataUsePurpose values")
        for name, value in (
            ("valid_from_ts", self.valid_from_ts),
            ("valid_until_ts", self.valid_until_ts),
            ("revalidate_at_ts", self.revalidate_at_ts),
        ):
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{name} must be a non-negative integer")
        if not self.valid_from_ts < self.revalidate_at_ts < self.valid_until_ts:
            raise ValueError("revalidate_at_ts must be after start and no later than validity end")
        if self.valid_until_ts <= self.valid_from_ts:
            raise ValueError("valid_until_ts must be later than valid_from_ts")
        if type(self.third_party_rights_verified) is not bool:
            raise TypeError("third_party_rights_verified must be a strict boolean")
        if not isinstance(self.decision, RightsDecision):
            raise TypeError("decision must be RightsDecision")
        for name in (
            "allow_storage", "allow_display", "allow_redistribution",
            "allow_external_ai", "allow_backup",
        ):
            if type(getattr(self, name)) is not bool:
                raise TypeError(f"{name} must be a strict boolean")
        for name, value in (
            ("storage_retention_until_ts", self.storage_retention_until_ts),
            ("backup_retention_until_ts", self.backup_retention_until_ts),
        ):
            if value is not None and (
                isinstance(value, bool) or not isinstance(value, int) or value < 0
            ):
                raise ValueError(f"{name} must be None or a non-negative integer")
        if self.allow_storage and self.storage_retention_until_ts is None:
            raise ValueError("storage permission requires an explicit retention deadline")
        if self.storage_retention_until_ts is not None and (
            self.storage_retention_until_ts <= self.valid_from_ts
            or self.storage_retention_until_ts > self.valid_until_ts
        ):
            raise ValueError("storage retention deadline must be within manifest validity")
        if self.allow_backup and (
            not self.allow_storage or self.backup_retention_until_ts is None
        ):
            raise ValueError("backup permission requires storage permission and an explicit retention deadline")
        if not self.allow_backup and self.backup_retention_until_ts is not None:
            raise ValueError("backup retention deadline requires backup permission")
        if self.backup_retention_until_ts is not None and (
            self.backup_retention_until_ts <= self.valid_from_ts
            or self.backup_retention_until_ts > self.valid_until_ts
        ):
            raise ValueError("backup retention deadline must be within manifest validity")
        if self.allow_display and DataUsePurpose.DISPLAY not in self.purpose_scope:
            raise ValueError("display permission requires DISPLAY purpose")
        if self.allow_redistribution and DataUsePurpose.REDISTRIBUTION not in self.purpose_scope:
            raise ValueError("redistribution permission requires REDISTRIBUTION purpose")
        if self.allow_external_ai and DataUsePurpose.EXTERNAL_AI not in self.purpose_scope:
            raise ValueError("external AI permission requires EXTERNAL_AI purpose")


@dataclass(frozen=True, slots=True)
class PublicSeriesRightsAuthorization:
    allowed: bool
    reason: str


def authorize_public_series_use(
    manifest: PublicSeriesRightsManifest,
    *,
    provider_id: str,
    dataset_id: str,
    series_key: str,
    territory: str,
    purpose: DataUsePurpose,
    will_store: bool,
    now_ts: int,
    will_backup: bool = False,
) -> PublicSeriesRightsAuthorization:
    """Authorize one exact series and use; no fuzzy dataset/provider matching."""
    if not isinstance(manifest, PublicSeriesRightsManifest):
        raise TypeError("manifest must be PublicSeriesRightsManifest")
    for name, value in (
        ("provider_id", provider_id), ("dataset_id", dataset_id),
        ("series_key", series_key), ("territory", territory),
    ):
        if not isinstance(value, str) or not value.strip() or value != value.strip():
            raise ValueError(f"{name} must be a normalized non-empty string")
    if not _TERRITORY.fullmatch(territory):
        raise ValueError("territory must be an uppercase ISO alpha-2 code")
    if not isinstance(purpose, DataUsePurpose):
        raise TypeError("purpose must be DataUsePurpose")
    if type(will_store) is not bool or type(will_backup) is not bool:
        raise TypeError("will_store and will_backup must be strict booleans")
    if will_backup and not will_store:
        raise ValueError("backup requires persistent storage")
    if isinstance(now_ts, bool) or not isinstance(now_ts, int) or now_ts < 0:
        raise ValueError("now_ts must be a non-negative integer")

    if manifest.decision is not RightsDecision.APPROVED:
        return PublicSeriesRightsAuthorization(False, "rights_review_not_approved")
    if not manifest.third_party_rights_verified:
        return PublicSeriesRightsAuthorization(False, "third_party_rights_unverified")
    if (manifest.provider_id, manifest.dataset_id, manifest.series_key) != (
        provider_id, dataset_id, series_key
    ):
        return PublicSeriesRightsAuthorization(False, "series_identity_mismatch")
    if territory not in manifest.allowed_territories:
        return PublicSeriesRightsAuthorization(False, "territory_not_licensed")
    if not manifest.valid_from_ts <= now_ts < manifest.valid_until_ts:
        return PublicSeriesRightsAuthorization(False, "rights_outside_validity_window")
    if now_ts >= manifest.revalidate_at_ts:
        return PublicSeriesRightsAuthorization(False, "rights_revalidation_due")
    if purpose not in manifest.purpose_scope:
        return PublicSeriesRightsAuthorization(False, "purpose_not_licensed")
    if purpose is DataUsePurpose.DISPLAY and not manifest.allow_display:
        return PublicSeriesRightsAuthorization(False, "display_right_missing")
    if purpose is DataUsePurpose.REDISTRIBUTION and not manifest.allow_redistribution:
        return PublicSeriesRightsAuthorization(False, "redistribution_right_missing")
    if purpose is DataUsePurpose.EXTERNAL_AI and not manifest.allow_external_ai:
        return PublicSeriesRightsAuthorization(False, "external_ai_right_missing")
    if will_store and not manifest.allow_storage:
        return PublicSeriesRightsAuthorization(False, "storage_right_missing")
    if will_store and (
        manifest.storage_retention_until_ts is None
        or now_ts >= manifest.storage_retention_until_ts
    ):
        return PublicSeriesRightsAuthorization(False, "storage_retention_expired")
    if will_backup and not manifest.allow_backup:
        return PublicSeriesRightsAuthorization(False, "backup_right_missing")
    if will_backup and (
        manifest.backup_retention_until_ts is None
        or now_ts >= manifest.backup_retention_until_ts
    ):
        return PublicSeriesRightsAuthorization(False, "backup_retention_expired")
    return PublicSeriesRightsAuthorization(True, "public_series_use_authorized")


def authorize_authenticated_public_series_use(
    manifest: PublicSeriesRightsManifest,
    *,
    attestation: object,
    trust_registry: object,
    provider_id: str,
    dataset_id: str,
    series_key: str,
    territory: str,
    purpose: DataUsePurpose,
    will_store: bool,
    now_ts: int,
    will_backup: bool = False,
) -> PublicSeriesRightsAuthorization:
    """Require a signed, active reviewer attestation before policy authorization."""
    from .rights_attestation import RightsAttestationError, verify_rights_approval

    try:
        verify_rights_approval(
            manifest, attestation, trust_registry, now_ts=now_ts
        )
    except RightsAttestationError as exc:
        return PublicSeriesRightsAuthorization(False, str(exc))
    return authorize_public_series_use(
        manifest,
        provider_id=provider_id,
        dataset_id=dataset_id,
        series_key=series_key,
        territory=territory,
        purpose=purpose,
        will_store=will_store,
        now_ts=now_ts,
        will_backup=will_backup,
    )
