"""Durable PostgreSQL persistence for point-in-time market-data provenance.

The writer revalidates the provider envelope and delegates the final entitlement,
tenant-context, idempotency and append-only checks to one PostgreSQL transaction.
"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
import re
from uuid import uuid4

from nexora.data.models import Candle
from nexora.data.temporal_integrity import TemporalObservation, candle_payload_sha256
from nexora.storage.postgres import PostgresTenantDatabase


class PostgresTemporalMarketObservationWriter:
    """Persist candles and their temporal lineage atomically under tenant RLS."""

    _INSERT = """SELECT nexora.ingest_market_observation_with_temporal_provenance(
        %s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,
        %s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s
    )"""

    def __init__(self, database: PostgresTenantDatabase):
        if not isinstance(database, PostgresTenantDatabase):
            raise TypeError("PostgresTenantDatabase is required")
        self._database = database

    def append(self, instrument: str, timeframe: str, candles: tuple, **kwargs) -> int:
        """Reject legacy writes: this adapter is reserved for provenance-bound series."""
        raise TypeError("temporal provenance is required for PostgreSQL public-series storage")

    def append_with_provenance(
        self,
        instrument: str,
        timeframe: str,
        candles: tuple[Candle, ...],
        *,
        source: str,
        fetched_at: int,
        tenant_id: str,
        bearer_token: str,
        now_ts: int,
        temporal_observations: tuple[TemporalObservation, ...],
        rights_terms_sha256: str,
        rights_metadata_sha256: str,
    ) -> int:
        for name, value in (
            ("instrument", instrument), ("timeframe", timeframe),
            ("source", source), ("tenant_id", tenant_id),
            ("bearer_token", bearer_token),
        ):
            if not isinstance(value, str) or not value.strip() or value != value.strip():
                raise ValueError(f"{name} must be a normalized non-empty string")
        for name, value in (("fetched_at", fetched_at), ("now_ts", now_ts)):
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{name} must be a non-negative Unix timestamp")
        if fetched_at > now_ts:
            raise ValueError("fetched_at cannot be later than authorization time")
        for name, value in (("rights_terms_sha256", rights_terms_sha256),
                            ("rights_metadata_sha256", rights_metadata_sha256)):
            if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
                raise ValueError(f"{name} must be a lowercase SHA-256 digest")
        if not isinstance(candles, tuple) or not candles:
            raise ValueError("candles must be a non-empty immutable tuple")
        if len(candles) > 1000:
            raise ValueError("observation batch cannot exceed 1000 rows")
        if not isinstance(temporal_observations, tuple) or len(temporal_observations) != len(candles):
            raise ValueError("temporal_observations must be a tuple aligned with candles")

        previous_timestamp = -1
        for candle, metadata in zip(candles, temporal_observations, strict=True):
            if not isinstance(candle, Candle):
                raise TypeError("candles must contain validated Candle values")
            if not isinstance(metadata, TemporalObservation):
                raise TypeError("temporal_observations must contain TemporalObservation values")
            if candle.timestamp <= previous_timestamp:
                raise ValueError("candles must be strictly increasing and unique")
            previous_timestamp = candle.timestamp
            if (metadata.source_id, metadata.instrument_id, metadata.event_ts) != (
                source, instrument, candle.timestamp
            ):
                raise ValueError("temporal provenance identity does not match stored candle")
            if metadata.payload_sha256 != candle_payload_sha256(candle):
                raise ValueError("temporal payload digest does not match stored candle")
            if max(
                metadata.event_ts, metadata.published_ts, metadata.revision_ts,
                metadata.received_ts, metadata.ingested_ts, metadata.valuation_ts,
            ) > now_ts:
                raise ValueError("temporal provenance is not visible at the storage cutoff")

        inserted = 0
        with self._database.tenant_transaction(
            bearer_token=bearer_token,
            requested_tenant_id=tenant_id,
            now_ts=now_ts,
        ) as (connection, principal):
            if principal.tenant_id != tenant_id:
                raise PermissionError("authenticated tenant does not match requested tenant")
            if "market_data:write" not in principal.scopes:
                raise PermissionError("market_data:write scope is required")
            fetched_at_dt = datetime.fromtimestamp(fetched_at, tz=timezone.utc)
            for candle, metadata in zip(candles, temporal_observations, strict=True):
                result = connection.execute(
                    self._INSERT,
                    (
                        datetime.fromtimestamp(candle.timestamp, tz=timezone.utc),
                        uuid4(),
                        instrument,
                        timeframe,
                        source,
                        fetched_at_dt,
                        Decimal(str(candle.open)),
                        Decimal(str(candle.high)),
                        Decimal(str(candle.low)),
                        Decimal(str(candle.close)),
                        Decimal(str(candle.volume)),
                        metadata.series_id,
                        rights_terms_sha256,
                        rights_metadata_sha256,
                        metadata.event_ts,
                        metadata.published_ts,
                        metadata.revision_ts,
                        metadata.received_ts,
                        metadata.ingested_ts,
                        metadata.valuation_ts,
                        metadata.revision_id,
                        metadata.payload_sha256,
                    ),
                )
                row = result.fetchone()
                if row is None or row[0] is None:
                    raise PermissionError(
                        "no active storage entitlement covers this tenant, source, "
                        "instrument, territory and observation timestamp"
                    )
                if row[0] is True:
                    inserted += 1
                elif row[0] is not False:
                    raise RuntimeError("temporal ingestion function returned an invalid result")
        return inserted



def build_public_series_postgres_store(*, database, resolver, rights_manifest):
    """Wire the full public-series rights -> entitlement -> PostgreSQL path.

    The factory intentionally exposes no non-temporal fallback. Public-series
    persistence always passes through the exact-series rights gate, the
    tenant entitlement resolver and the atomic PostgreSQL provenance writer.
    """
    from nexora.data.entitlements import EntitlementAwareCandleStore
    from nexora.data.public_series_store import PublicSeriesCandleStore

    writer = PostgresTemporalMarketObservationWriter(database)
    entitlement_store = EntitlementAwareCandleStore(writer, resolver)
    return PublicSeriesCandleStore(entitlement_store, rights_manifest)
