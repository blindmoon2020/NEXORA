"""Tenant-scoped PostgreSQL market-observation reads with stable keyset pagination.

Only quality-accepted observations are returned. Financial numeric values remain
Decimal values; this adapter never converts database prices to binary floats.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID

from nexora.storage.postgres import PostgresTenantDatabase
from .entitlements import DataUsePurpose
from .postgres_rights_registry import PostgresRightsTrustRegistry
from .public_series_rights import PublicSeriesRightsManifest, authorize_public_series_use


@dataclass(frozen=True, slots=True)
class MarketObservationCursor:
    observed_at: datetime
    observation_id: UUID

    def __post_init__(self) -> None:
        if not isinstance(self.observed_at, datetime) or self.observed_at.tzinfo is None or self.observed_at.utcoffset() is None:
            raise ValueError("cursor observed_at must be timezone-aware")
        if not isinstance(self.observation_id, UUID):
            raise TypeError("cursor observation_id must be UUID")


@dataclass(frozen=True, slots=True)
class PostgresMarketObservation:
    observed_at: datetime
    observation_id: UUID
    instrument_id: UUID
    interval_code: str
    source_id: str
    fetched_at: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal
    quality_status: str

    def __post_init__(self) -> None:
        for name in ("observed_at", "fetched_at"):
            value = getattr(self, name)
            if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
                raise ValueError(f"{name} must be timezone-aware")
        for name in ("observation_id", "instrument_id"):
            if not isinstance(getattr(self, name), UUID):
                raise TypeError(f"{name} must be UUID")
        for name in ("interval_code", "source_id"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip() or value != value.strip():
                raise ValueError(f"{name} must be a normalized non-empty string")
        for name in ("open", "high", "low", "close", "volume"):
            value = getattr(self, name)
            if not isinstance(value, Decimal) or not value.is_finite():
                raise TypeError(f"{name} must be a finite Decimal")
        if min(self.open, self.high, self.low, self.close) <= 0 or self.volume < 0:
            raise ValueError("OHLC values must be positive and volume non-negative")
        if self.high < max(self.open, self.close, self.low):
            raise ValueError("high must be greater than or equal to all OHLC values")
        if self.low > min(self.open, self.close, self.high):
            raise ValueError("low must be less than or equal to all OHLC values")
        if self.fetched_at < self.observed_at:
            raise ValueError("fetched_at cannot precede observed_at")
        if self.quality_status != "accepted":
            raise ValueError("only accepted observations may leave this repository")


@dataclass(frozen=True, slots=True)
class MarketObservationPage:
    observations: tuple[PostgresMarketObservation, ...]
    next_cursor: MarketObservationCursor | None
    has_more: bool


class PostgresMarketObservationStore:
    """Read accepted market observations using tenant RLS and bounded keyset pages."""

    _SELECT = """SELECT m.observed_at, m.observation_id, m.instrument_id, m.interval_code,
                        m.source_id, m.fetched_at, m.open, m.high, m.low, m.close,
                        m.volume, m.quality_status
                 FROM nexora.market_observations AS m
                 JOIN nexora.instruments AS i ON i.instrument_id = m.instrument_id
                 JOIN nexora.tenants AS t ON t.tenant_id = m.tenant_id
                 WHERE m.tenant_id=%s AND m.instrument_id=%s AND m.interval_code=%s
                   AND m.quality_status='accepted'
                   AND m.observed_at >= %s AND m.observed_at < %s
                   AND EXISTS (
                       SELECT 1 FROM nexora.data_entitlements AS e
                       WHERE e.tenant_id = m.tenant_id
                         AND e.territory_code = t.territory_code
                         AND e.provider_id = m.source_id
                         AND i.canonical_symbol = ANY(e.instrument_scope)
                         AND %s = ANY(e.purpose_scope)
                         AND e.allow_storage
                         AND (%s <> 'display' OR e.allow_display)
                         AND (%s <> 'redistribution' OR e.allow_redistribution)
                         AND (%s <> 'external_ai' OR e.allow_external_ai)
                         AND e.status = 'active'
                         AND e.valid_from <= to_timestamp(%s)
                         AND e.valid_until > to_timestamp(%s)
                         AND e.retention_until > to_timestamp(%s)
                   )"""

    def __init__(self, database: PostgresTenantDatabase):
        if not isinstance(database, PostgresTenantDatabase):
            raise TypeError("PostgresTenantDatabase is required")
        self._database = database

    def list_page(
        self,
        *,
        bearer_token: str,
        tenant_id: str,
        now_ts: int,
        instrument_id: UUID,
        interval_code: str,
        start_at: datetime,
        end_at: datetime,
        page_size: int = 500,
        cursor: MarketObservationCursor | None = None,
        purpose: DataUsePurpose = DataUsePurpose.PORTFOLIO_ANALYSIS,
    ) -> MarketObservationPage:
        if not isinstance(instrument_id, UUID):
            raise TypeError("instrument_id must be UUID")
        if not isinstance(purpose, DataUsePurpose):
            raise TypeError("purpose must be DataUsePurpose")
        if not isinstance(interval_code, str) or not interval_code.strip() or interval_code != interval_code.strip():
            raise ValueError("interval_code must be a normalized non-empty string")
        for name, value in (("start_at", start_at), ("end_at", end_at)):
            if not isinstance(value, datetime) or value.tzinfo is None:
                raise ValueError(f"{name} must be timezone-aware")
        if start_at >= end_at:
            raise ValueError("start_at must be earlier than end_at")
        if isinstance(page_size, bool) or not isinstance(page_size, int) or not 1 <= page_size <= 1000:
            raise ValueError("page_size must be an integer between 1 and 1000")
        if cursor is not None:
            if not isinstance(cursor, MarketObservationCursor):
                raise TypeError("cursor must be MarketObservationCursor or None")
            if not start_at <= cursor.observed_at < end_at:
                raise ValueError("cursor must fall inside the requested time range")

        query = self._SELECT
        params: list[object] = [
            tenant_id, instrument_id, interval_code, start_at, end_at,
            purpose.value, purpose.value, purpose.value, purpose.value,
            now_ts, now_ts, now_ts,
        ]
        if cursor is not None:
            query += " AND (observed_at, observation_id) < (%s, %s)"
            params.extend((cursor.observed_at, cursor.observation_id))
        query += " ORDER BY observed_at DESC, observation_id DESC LIMIT %s"
        params.append(page_size + 1)

        with self._database.tenant_transaction(
            bearer_token=bearer_token,
            requested_tenant_id=tenant_id,
            now_ts=now_ts,
        ) as (connection, principal):
            if "market_data:read" not in principal.scopes:
                raise PermissionError("market_data:read scope is required")
            params[0] = principal.tenant_id
            rows = connection.execute(query, tuple(params)).fetchall()

        has_more = len(rows) > page_size
        visible_rows = rows[:page_size]
        observations = tuple(PostgresMarketObservation(*row) for row in visible_rows)
        next_cursor = None
        if has_more and observations:
            last = observations[-1]
            next_cursor = MarketObservationCursor(last.observed_at, last.observation_id)
        return MarketObservationPage(
            observations=observations,
            next_cursor=next_cursor,
            has_more=has_more,
        )


class PostgresMarketObservationWriter:
    """Persist licensed observations through a narrow SECURITY DEFINER function.

    The application role receives EXECUTE only; it has no direct SELECT/INSERT
    privileges on entitlement or market-observation tables. PostgreSQL verifies
    signed tenant context, scope, RLS and the active storage entitlement inside
    the same transaction as the insert.
    """

    _INSERT = """SELECT nexora.ingest_market_observation(
        %s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s
    )"""

    def __init__(self, database: PostgresTenantDatabase):
        if not isinstance(database, PostgresTenantDatabase):
            raise TypeError("PostgresTenantDatabase is required")
        self._database = database

    def append_batch(
        self,
        observations: tuple[PostgresMarketObservation, ...],
        *,
        bearer_token: str,
        tenant_id: str,
        now_ts: int,
    ) -> int:
        if not isinstance(observations, tuple) or not observations:
            raise ValueError("observations must be a non-empty immutable tuple")
        if len(observations) > 1000:
            raise ValueError("observation batch cannot exceed 1000 rows")
        if any(not isinstance(item, PostgresMarketObservation) for item in observations):
            raise TypeError("observations must contain PostgresMarketObservation values")
        if not isinstance(bearer_token, str) or not bearer_token.strip():
            raise ValueError("trusted bearer_token is required")
        if not isinstance(tenant_id, str) or not tenant_id.strip():
            raise ValueError("tenant_id is required")
        try:
            tenant_uuid = UUID(tenant_id)
        except (ValueError, TypeError, AttributeError) as exc:
            raise ValueError("tenant_id must be a UUID") from exc
        if isinstance(now_ts, bool) or not isinstance(now_ts, int) or now_ts < 0:
            raise ValueError("now_ts must be a non-negative Unix timestamp")
        now = datetime.fromtimestamp(now_ts, tz=timezone.utc)
        if any(item.fetched_at > now for item in observations):
            raise ValueError("market observation cannot be fetched in the future")

        inserted = 0
        with self._database.tenant_transaction(
            bearer_token=bearer_token,
            requested_tenant_id=str(tenant_uuid),
            now_ts=now_ts,
        ) as (connection, principal):
            if principal.tenant_id != str(tenant_uuid):
                raise PermissionError("authenticated tenant does not match requested tenant")
            if "market_data:write" not in principal.scopes:
                raise PermissionError("market_data:write scope is required")

            for item in observations:
                result = connection.execute(
                    self._INSERT,
                    (
                        item.observed_at, item.observation_id, item.instrument_id,
                        item.interval_code, item.source_id, item.fetched_at,
                        item.open, item.high, item.low, item.close, item.volume,
                    ),
                )
                row = result.fetchone()
                if row is None or row[0] is None:
                    raise PermissionError(
                        "no active storage entitlement covers this tenant, provider, "
                        "instrument, territory and observation timestamp"
                    )
                if row[0] is True:
                    inserted += 1
                elif row[0] is not False:
                    raise RuntimeError("market ingestion function returned an invalid result")
        return inserted


    def append_batch_with_rights(
        self,
        observations: tuple[PostgresMarketObservation, ...],
        *,
        bearer_token: str,
        tenant_id: str,
        now_ts: int,
        manifest,
        attestation,
        territory: str,
        rights_registry: PostgresRightsTrustRegistry,
    ) -> int:
        """Authorize and persist in one tenant transaction on the same connection.

        The registry's PostgreSQL row locks remain held until every observation
        has been inserted and this method's transaction commits or rolls back.
        """
        if not isinstance(rights_registry, PostgresRightsTrustRegistry):
            raise TypeError("PostgresRightsTrustRegistry is required")
        if not isinstance(manifest, PublicSeriesRightsManifest):
            raise TypeError("PublicSeriesRightsManifest is required")
        if not isinstance(observations, tuple) or not observations:
            raise ValueError("observations must be a non-empty immutable tuple")
        if len(observations) > 1000:
            raise ValueError("observation batch cannot exceed 1000 rows")
        if any(not isinstance(item, PostgresMarketObservation) for item in observations):
            raise TypeError("observations must contain PostgresMarketObservation values")
        if not isinstance(bearer_token, str) or not bearer_token.strip():
            raise ValueError("trusted bearer_token is required")
        try:
            tenant_uuid = UUID(tenant_id)
        except (ValueError, TypeError, AttributeError) as exc:
            raise ValueError("tenant_id must be a UUID") from exc
        if isinstance(now_ts, bool) or not isinstance(now_ts, int) or now_ts < 0:
            raise ValueError("now_ts must be a non-negative Unix timestamp")
        if any(item.fetched_at > datetime.fromtimestamp(now_ts, tz=timezone.utc)
               for item in observations):
            raise ValueError("market observation cannot be fetched in the future")
        if any(item.source_id != manifest.provider_id for item in observations):
            raise ValueError("every observation source must match the approved provider")

        inserted = 0
        with self._database.tenant_transaction(
            bearer_token=bearer_token,
            requested_tenant_id=str(tenant_uuid),
            now_ts=now_ts,
        ) as (connection, principal):
            if principal.tenant_id != str(tenant_uuid):
                raise PermissionError("authenticated tenant does not match requested tenant")
            if "market_data:write" not in principal.scopes:
                raise PermissionError("market_data:write scope is required")

            # This SELECT obtains transaction-scoped SHARE locks on both the
            # exact approval and its signing key. Do not move it outside this
            # transaction or use a second pooled connection for the inserts.
            rights_registry.authorize(
                connection, manifest, attestation,
                territory=territory, now_ts=now_ts,
            )
            decision = authorize_public_series_use(
                manifest,
                provider_id=manifest.provider_id,
                dataset_id=manifest.dataset_id,
                series_key=manifest.series_key,
                territory=territory,
                purpose=DataUsePurpose.RESEARCH,
                will_store=True,
                now_ts=now_ts,
            )
            if not decision.allowed:
                raise PermissionError(decision.reason)
            for item in observations:
                fetched_ts = int(item.fetched_at.timestamp())
                if not manifest.valid_from_ts <= fetched_ts < manifest.valid_until_ts:
                    raise PermissionError("observation_outside_rights_validity_window")
                if manifest.storage_retention_until_ts is None or fetched_ts >= manifest.storage_retention_until_ts:
                    raise PermissionError("observation_outside_rights_storage_retention")
                result = connection.execute(
                    self._INSERT,
                    (
                        item.observed_at, item.observation_id, item.instrument_id,
                        item.interval_code, item.source_id, item.fetched_at,
                        item.open, item.high, item.low, item.close, item.volume,
                    ),
                )
                row = result.fetchone()
                if row is None or row[0] is None:
                    raise PermissionError(
                        "no active tenant storage entitlement covers this observation"
                    )
                if row[0] is True:
                    inserted += 1
                elif row[0] is not False:
                    raise RuntimeError("market ingestion function returned an invalid result")
        return inserted
