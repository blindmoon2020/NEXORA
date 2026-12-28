"""Fail-closed, tenant-scoped market-data licensing and usage checks."""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import re
from typing import Protocol

from .gateway import DataGateway, GatewayResult
from nexora.storage.postgres import PostgresTenantDatabase


class DataUsePurpose(str, Enum):
    RESEARCH = "research"
    PORTFOLIO_ANALYSIS = "portfolio_analysis"
    DISPLAY = "display"
    REDISTRIBUTION = "redistribution"
    EXTERNAL_AI = "external_ai"


class EntitlementStatus(str, Enum):
    ACTIVE = "active"
    SUSPENDED = "suspended"
    EXPIRED = "expired"
    REVOKED = "revoked"


@dataclass(frozen=True, slots=True)
class DataEntitlement:
    tenant_id: str
    provider_id: str
    territory_code: str
    instrument_scope: frozenset[str]
    purpose_scope: frozenset[DataUsePurpose]
    valid_from_ts: int
    valid_until_ts: int
    agreement_hash: str
    status: EntitlementStatus = EntitlementStatus.ACTIVE
    allow_storage: bool = False
    allow_display: bool = False
    allow_redistribution: bool = False
    allow_external_ai: bool = False
    retention_until_ts: int = 0

    def __post_init__(self) -> None:
        for name, value in (("tenant_id", self.tenant_id), ("provider_id", self.provider_id)):
            if not isinstance(value, str) or not value.strip() or value != value.strip():
                raise ValueError(f"{name} must be a non-empty normalized string")
        if not isinstance(self.territory_code, str) or not re.fullmatch(r"[A-Z]{2}", self.territory_code):
            raise ValueError("territory_code must be an uppercase ISO-3166 alpha-2 code")
        if not isinstance(self.instrument_scope, frozenset) or not self.instrument_scope:
            raise ValueError("instrument_scope must be a non-empty frozenset")
        if any(not isinstance(item, str) or not item.strip() or item != item.strip()
               for item in self.instrument_scope):
            raise ValueError("instrument_scope values must be normalized strings")
        if not isinstance(self.purpose_scope, frozenset) or not self.purpose_scope:
            raise ValueError("purpose_scope must be a non-empty frozenset")
        if any(not isinstance(item, DataUsePurpose) for item in self.purpose_scope):
            raise TypeError("purpose_scope must contain DataUsePurpose values")
        for name, value in (("valid_from_ts", self.valid_from_ts),
                            ("valid_until_ts", self.valid_until_ts)):
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{name} must be a non-negative integer")
        if self.valid_until_ts <= self.valid_from_ts:
            raise ValueError("valid_until_ts must be later than valid_from_ts")
        if (isinstance(self.retention_until_ts, bool)
                or not isinstance(self.retention_until_ts, int)
                or self.retention_until_ts <= self.valid_from_ts
                or self.retention_until_ts > self.valid_until_ts):
            raise ValueError("retention_until_ts must be within the entitlement validity window")
        if not isinstance(self.agreement_hash, str) or not re.fullmatch(r"[0-9a-f]{64}", self.agreement_hash):
            raise ValueError("agreement_hash must be a lowercase SHA-256 digest")
        if not isinstance(self.status, EntitlementStatus):
            raise TypeError("status must be EntitlementStatus")
        for name in ("allow_storage", "allow_display", "allow_redistribution", "allow_external_ai"):
            if type(getattr(self, name)) is not bool:
                raise TypeError(f"{name} must be a strict boolean")
        if self.allow_display and DataUsePurpose.DISPLAY not in self.purpose_scope:
            raise ValueError("display permission must be present in purpose_scope")
        if self.allow_redistribution and DataUsePurpose.REDISTRIBUTION not in self.purpose_scope:
            raise ValueError("redistribution permission must be present in purpose_scope")
        if self.allow_external_ai and DataUsePurpose.EXTERNAL_AI not in self.purpose_scope:
            raise ValueError("external AI permission must be present in purpose_scope")


@dataclass(frozen=True, slots=True)
class DataEntitlementDecision:
    allowed: bool
    reason: str


class DataEntitlementError(PermissionError):
    """Data use is not covered by an active, matching provider entitlement."""


class DataEntitlementResolver(Protocol):
    def resolve(
        self, *, bearer_token: str, tenant_id: str, provider_id: str,
        instrument: str, purpose: DataUsePurpose, will_store: bool, now_ts: int
    ) -> DataEntitlement | None:
        """Resolve an entitlement from trusted tenant-scoped storage."""


def evaluate_data_entitlement(
    entitlement: DataEntitlement,
    *,
    tenant_id: str,
    provider_id: str,
    instrument: str,
    purpose: DataUsePurpose,
    now_ts: int,
    will_store: bool,
) -> DataEntitlementDecision:
    if not isinstance(entitlement, DataEntitlement):
        raise TypeError("entitlement must be DataEntitlement")
    for name, value in (("tenant_id", tenant_id), ("provider_id", provider_id), ("instrument", instrument)):
        if not isinstance(value, str) or not value.strip() or value != value.strip():
            raise ValueError(f"{name} must be a non-empty normalized string")
    if not isinstance(purpose, DataUsePurpose):
        raise TypeError("purpose must be DataUsePurpose")
    if type(will_store) is not bool:
        raise TypeError("will_store must be a strict boolean")
    if isinstance(now_ts, bool) or not isinstance(now_ts, int) or now_ts < 0:
        raise ValueError("now_ts must be a non-negative integer")
    if entitlement.status is not EntitlementStatus.ACTIVE:
        return DataEntitlementDecision(False, "entitlement_not_active")
    if entitlement.tenant_id != tenant_id:
        return DataEntitlementDecision(False, "tenant_mismatch")
    if entitlement.provider_id != provider_id:
        return DataEntitlementDecision(False, "provider_mismatch")
    if instrument not in entitlement.instrument_scope:
        return DataEntitlementDecision(False, "instrument_not_licensed")
    if not entitlement.valid_from_ts <= now_ts < entitlement.valid_until_ts:
        return DataEntitlementDecision(False, "entitlement_outside_validity_window")
    if purpose not in entitlement.purpose_scope:
        return DataEntitlementDecision(False, "purpose_not_licensed")
    if purpose is DataUsePurpose.DISPLAY and not entitlement.allow_display:
        return DataEntitlementDecision(False, "display_right_missing")
    if purpose is DataUsePurpose.REDISTRIBUTION and not entitlement.allow_redistribution:
        return DataEntitlementDecision(False, "redistribution_right_missing")
    if purpose is DataUsePurpose.EXTERNAL_AI and not entitlement.allow_external_ai:
        return DataEntitlementDecision(False, "external_ai_right_missing")
    if will_store and not entitlement.allow_storage:
        return DataEntitlementDecision(False, "storage_right_missing")
    if will_store and now_ts >= entitlement.retention_until_ts:
        return DataEntitlementDecision(False, "retention_window_expired")
    return DataEntitlementDecision(True, "licensed_use_authorized")


class EntitlementAwareDataGateway:
    """Require a matching licence before invoking the underlying market provider."""

    def __init__(self, gateway: DataGateway, resolver: DataEntitlementResolver):
        if not isinstance(gateway, DataGateway):
            raise TypeError("DataGateway is required")
        if not callable(getattr(resolver, "resolve", None)):
            raise TypeError("resolver must implement resolve()")
        self.gateway = gateway
        self.resolver = resolver

    def fetch(
        self,
        instrument: str,
        timeframe: str,
        start_ts: int,
        end_ts: int,
        *,
        bearer_token: str,
        tenant_id: str,
        purpose: DataUsePurpose,
        will_store: bool,
        now_ts: int,
        expected_interval_seconds: int,
        territory: str | None = None,
        series_id: str | None = None,
        require_temporal_provenance: bool = False,
    ) -> GatewayResult:
        if territory is not None and (
            not isinstance(territory, str) or not re.fullmatch(r"[A-Z]{2}", territory)
        ):
            raise ValueError("territory must be an uppercase ISO alpha-2 code")
        entitlement = self.resolver.resolve(
            bearer_token=bearer_token,
            tenant_id=tenant_id,
            provider_id=self.gateway.source,
            instrument=instrument,
            purpose=purpose,
            will_store=will_store,
            now_ts=now_ts,
        )
        if entitlement is None:
            raise DataEntitlementError("no matching data entitlement")
        if territory is not None and entitlement.territory_code != territory:
            raise DataEntitlementError("territory_mismatch")
        decision = evaluate_data_entitlement(
            entitlement,
            tenant_id=tenant_id,
            provider_id=self.gateway.source,
            instrument=instrument,
            purpose=purpose,
            now_ts=now_ts,
            will_store=will_store,
        )
        if not decision.allowed:
            raise DataEntitlementError(decision.reason)
        return self.gateway.fetch(
            instrument, timeframe, start_ts, end_ts,
            now_ts=now_ts, expected_interval_seconds=expected_interval_seconds,
            series_id=series_id,
            require_temporal_provenance=require_temporal_provenance,
        )


class EntitlementAwareCandleStore:
    """Require a tenant-scoped storage entitlement before persisting candles.

    The delegate must itself be tenant-aware and accept tenant_id on append.
    The current raw SQLite adapter is not tenant-isolated and is intentionally
    incompatible; it must not receive multi-tenant licensed observations.
    """

    def __init__(self, store: object, resolver: DataEntitlementResolver):
        if not callable(getattr(store, "append", None)):
            raise TypeError("store must implement append()")
        if not callable(getattr(resolver, "resolve", None)):
            raise TypeError("resolver must implement resolve()")
        self.store = store
        self.resolver = resolver

    def append(
        self,
        instrument: str,
        timeframe: str,
        candles: tuple,
        *,
        source: str,
        fetched_at: int,
        bearer_token: str,
        tenant_id: str,
        now_ts: int,
        territory: str | None = None,
        temporal_observations: tuple[object, ...] | None = None,
        rights_terms_sha256: str | None = None,
        rights_metadata_sha256: str | None = None,
    ) -> int:
        if territory is not None and (
            not isinstance(territory, str) or not re.fullmatch(r"[A-Z]{2}", territory)
        ):
            raise ValueError("territory must be an uppercase ISO alpha-2 code")
        for name, value in (
            ("instrument", instrument), ("timeframe", timeframe),
            ("bearer_token", bearer_token), ("tenant_id", tenant_id),
            ("source", source),
        ):
            if not isinstance(value, str) or not value.strip() or value != value.strip():
                raise ValueError(f"{name} must be a normalized non-empty string")
        if not isinstance(candles, tuple):
            raise TypeError("candles must be an immutable tuple")
        if isinstance(now_ts, bool) or not isinstance(now_ts, int) or now_ts < 0:
            raise ValueError("now_ts must be a non-negative integer")
        if isinstance(fetched_at, bool) or not isinstance(fetched_at, int) or fetched_at < 0:
            raise ValueError("fetched_at must be a non-negative integer")
        if fetched_at > now_ts:
            raise ValueError("fetched_at cannot be later than authorization time")
        entitlement = self.resolver.resolve(
            bearer_token=bearer_token,
            tenant_id=tenant_id,
            provider_id=source,
            instrument=instrument,
            purpose=DataUsePurpose.RESEARCH,
            will_store=True,
            now_ts=now_ts,
        )
        if entitlement is None:
            raise DataEntitlementError("no matching storage entitlement")
        if territory is not None and entitlement.territory_code != territory:
            raise DataEntitlementError("territory_mismatch")
        if not entitlement.valid_from_ts <= fetched_at < entitlement.valid_until_ts:
            raise DataEntitlementError("observation_outside_entitlement_validity_window")
        if fetched_at >= entitlement.retention_until_ts:
            raise DataEntitlementError("observation_outside_entitlement_retention_window")
        decision = evaluate_data_entitlement(
            entitlement,
            tenant_id=tenant_id,
            provider_id=source,
            instrument=instrument,
            purpose=DataUsePurpose.RESEARCH,
            now_ts=now_ts,
            will_store=True,
        )
        if not decision.allowed:
            raise DataEntitlementError(decision.reason)
        if temporal_observations is not None:
            if not isinstance(temporal_observations, tuple) or len(temporal_observations) != len(candles):
                raise ValueError("temporal_observations must be a tuple aligned with candles")
            append_with_provenance = getattr(self.store, "append_with_provenance", None)
            if not callable(append_with_provenance):
                raise TypeError("storage delegate must implement append_with_provenance")
            if rights_terms_sha256 is None or rights_metadata_sha256 is None:
                raise DataEntitlementError("database-backed public-series rights digests are required")
            return append_with_provenance(
                instrument, timeframe, candles, source=source, fetched_at=fetched_at,
                tenant_id=tenant_id, bearer_token=bearer_token, now_ts=now_ts,
                temporal_observations=temporal_observations,
                rights_terms_sha256=rights_terms_sha256,
                rights_metadata_sha256=rights_metadata_sha256,
            )
        return self.store.append(
            instrument, timeframe, candles, source=source, fetched_at=fetched_at,
            tenant_id=tenant_id,
        )


class PostgresDataEntitlementResolver:
    """Resolve licence evidence through an authenticated, tenant-scoped PostgreSQL session."""

    def __init__(self, database: PostgresTenantDatabase):
        if not isinstance(database, PostgresTenantDatabase):
            raise TypeError("PostgresTenantDatabase is required")
        self.database = database

    def resolve(
        self,
        *,
        bearer_token: str,
        tenant_id: str,
        provider_id: str,
        instrument: str,
        purpose: DataUsePurpose,
        will_store: bool,
        now_ts: int,
    ) -> DataEntitlement | None:
        if not isinstance(purpose, DataUsePurpose):
            raise TypeError("purpose must be DataUsePurpose")
        if type(will_store) is not bool:
            raise TypeError("will_store must be a strict boolean")
        if isinstance(now_ts, bool) or not isinstance(now_ts, int) or now_ts < 0:
            raise ValueError("now_ts must be a non-negative integer")
        for name, value in (("provider_id", provider_id), ("instrument", instrument)):
            if not isinstance(value, str) or not value.strip() or value != value.strip():
                raise ValueError(f"{name} must be a non-empty normalized string")
        with self.database.tenant_transaction(
            bearer_token=bearer_token,
            requested_tenant_id=tenant_id,
            now_ts=now_ts,
        ) as (connection, principal):
            if "market_data:read" not in principal.scopes:
                raise PermissionError("market_data:read scope is required")
            row = connection.execute(
                """SELECT e.provider_id, e.territory_code, e.instrument_scope, e.purpose_scope,
                          e.allow_storage, e.allow_display, e.allow_redistribution,
                          e.allow_external_ai, floor(EXTRACT(EPOCH FROM e.valid_from))::bigint,
                          floor(EXTRACT(EPOCH FROM e.valid_until))::bigint,
                          floor(EXTRACT(EPOCH FROM e.retention_until))::bigint,
                          e.agreement_hash, e.status
                   FROM nexora.data_entitlements e
                   JOIN nexora.tenants t ON t.tenant_id=e.tenant_id
                   WHERE e.tenant_id=%s AND e.provider_id=%s
                     AND t.territory_code IS NOT NULL
                     AND e.territory_code=t.territory_code
                     AND e.instrument_scope @> ARRAY[%s]::text[]
                     AND e.purpose_scope @> ARRAY[%s]::text[]
                     AND e.status='active'
                     AND e.valid_from <= to_timestamp(%s)
                     AND e.valid_until > to_timestamp(%s)
                     AND (NOT %s OR e.allow_storage)
                     AND (%s <> 'display' OR e.allow_display)
                     AND (%s <> 'redistribution' OR e.allow_redistribution)
                     AND (%s <> 'external_ai' OR e.allow_external_ai)
                     AND (NOT %s OR e.retention_until > to_timestamp(%s))
                   ORDER BY e.valid_until DESC
                   LIMIT 1""",
                (
                    principal.tenant_id, provider_id, instrument, purpose.value,
                    now_ts, now_ts, will_store, purpose.value,
                    purpose.value, purpose.value, will_store, now_ts,
                ),
            ).fetchone()
            if row is None:
                return None
            (
                resolved_provider, territory_code, instruments, purposes, allow_storage,
                allow_display, allow_redistribution, allow_external_ai,
                valid_from, valid_until, retention_until, agreement_hash, status,
            ) = row
            return DataEntitlement(
                tenant_id=principal.tenant_id,
                provider_id=resolved_provider,
                territory_code=territory_code,
                instrument_scope=frozenset(instruments),
                purpose_scope=frozenset(DataUsePurpose(item) for item in purposes),
                valid_from_ts=int(valid_from),
                valid_until_ts=int(valid_until),
                retention_until_ts=int(retention_until),
                agreement_hash=str(agreement_hash).strip(),
                status=EntitlementStatus(status),
                allow_storage=allow_storage,
                allow_display=allow_display,
                allow_redistribution=allow_redistribution,
                allow_external_ai=allow_external_ai,
            )
