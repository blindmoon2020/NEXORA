"""Atomic public-series ingestion: provider fetch followed by rights-locked PG16 storage.

The provider gateway performs its fail-closed pre-fetch policy checks. Persistence is
performed only by PostgresMarketObservationWriter.append_batch_with_rights, which
revalidates the signed approval and tenant entitlement inside the same transaction
as the insert. No in-memory trust registry is accepted by this storage boundary.
"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID, uuid5, NAMESPACE_URL
from collections.abc import Mapping

from nexora.data.gateway import GatewayResult
from nexora.data.postgres_rights_registry import PostgresRightsTrustRegistry
from nexora.data.postgres_store import (
    PostgresMarketObservation,
    PostgresMarketObservationWriter,
)
from nexora.data.public_series_rights import PublicSeriesRightsManifest
from nexora.data.temporal_integrity import (
    TemporalCandleRecord,
    validate_temporal_candle_records,
)


class PostgresPublicSeriesCandleStore:
    """Convert a validated GatewayResult into an atomic rights-gated PG16 batch."""

    def __init__(
        self,
        writer: PostgresMarketObservationWriter,
        *,
        instrument_ids: Mapping[str, UUID],
        rights_registry: PostgresRightsTrustRegistry,
    ) -> None:
        if not isinstance(writer, PostgresMarketObservationWriter):
            raise TypeError("PostgresMarketObservationWriter is required")
        if not isinstance(rights_registry, PostgresRightsTrustRegistry):
            raise TypeError("PostgresRightsTrustRegistry is required")
        if not isinstance(instrument_ids, Mapping) or not instrument_ids:
            raise TypeError("instrument_ids must be a non-empty trusted mapping")
        normalized: dict[str, UUID] = {}
        for symbol, instrument_id in instrument_ids.items():
            if not isinstance(symbol, str) or not symbol.strip() or symbol != symbol.strip():
                raise ValueError("instrument mapping symbols must be normalized")
            if not isinstance(instrument_id, UUID):
                raise TypeError("instrument mapping values must be UUID")
            normalized[symbol] = instrument_id
        self._writer = writer
        self._instrument_ids = normalized
        self._rights_registry = rights_registry

    def append_gateway_result(
        self,
        result: GatewayResult,
        *,
        manifest: PublicSeriesRightsManifest,
        attestation,
        territory: str,
        bearer_token: str,
        tenant_id: str,
        now_ts: int,
    ) -> int:
        if not isinstance(result, GatewayResult):
            raise TypeError("GatewayResult is required")
        if not isinstance(manifest, PublicSeriesRightsManifest):
            raise TypeError("PublicSeriesRightsManifest is required")
        if result.source != manifest.provider_id:
            raise PermissionError("provider_manifest_identity_mismatch")
        if not result.temporal_observations:
            raise PermissionError("temporal_provenance_required")
        instrument_id = self._instrument_ids.get(result.instrument)
        if instrument_id is None:
            raise PermissionError("instrument_id_mapping_missing")

        records = tuple(
            TemporalCandleRecord(candle, observation)
            for candle, observation in zip(
                result.candles, result.temporal_observations, strict=True
            )
        )
        candles, temporal = validate_temporal_candle_records(
            records,
            source_id=manifest.provider_id,
            series_id=f"{manifest.dataset_id}:{manifest.series_key}",
            instrument_id=result.instrument,
            as_of_ts=now_ts,
        )
        fetched_at = datetime.fromtimestamp(result.fetched_at, tz=timezone.utc)
        observations = tuple(
            PostgresMarketObservation(
                observed_at=datetime.fromtimestamp(candle.timestamp, tz=timezone.utc),
                observation_id=uuid5(
                    NAMESPACE_URL,
                    "|".join((
                        tenant_id, manifest.provider_id, manifest.dataset_id,
                        manifest.series_key, result.instrument, result.timeframe,
                        str(candle.timestamp), temporal_item.payload_sha256,
                    )),
                ),
                instrument_id=instrument_id,
                interval_code=result.timeframe,
                source_id=manifest.provider_id,
                fetched_at=fetched_at,
                open=Decimal(str(candle.open)),
                high=Decimal(str(candle.high)),
                low=Decimal(str(candle.low)),
                close=Decimal(str(candle.close)),
                volume=Decimal(str(candle.volume)),
                quality_status="accepted",
            )
            for candle, temporal_item in zip(candles, temporal, strict=True)
        )
        return self._writer.append_batch_with_rights(
            observations,
            bearer_token=bearer_token,
            tenant_id=tenant_id,
            now_ts=now_ts,
            manifest=manifest,
            attestation=attestation,
            territory=territory,
            rights_registry=self._rights_registry,
        )


class PostgresPublicSeriesIngestion:
    """Compose the existing rights-aware Provider Gateway with atomic PG storage."""

    def __init__(
        self,
        gateway,
        store: PostgresPublicSeriesCandleStore,
        *,
        manifest: PublicSeriesRightsManifest,
        attestation,
        territory: str,
    ) -> None:
        from nexora.data.public_series_gateway import PublicSeriesDataGateway

        if not isinstance(gateway, PublicSeriesDataGateway):
            raise TypeError("PublicSeriesDataGateway is required")
        if not isinstance(store, PostgresPublicSeriesCandleStore):
            raise TypeError("PostgresPublicSeriesCandleStore is required")
        if not isinstance(manifest, PublicSeriesRightsManifest):
            raise TypeError("PublicSeriesRightsManifest is required")
        if not isinstance(territory, str) or territory not in manifest.allowed_territories:
            raise ValueError("territory must be explicitly licensed by the manifest")
        self._gateway = gateway
        self._store = store
        self._manifest = manifest
        self._attestation = attestation
        self._territory = territory

    def fetch_and_store(
        self,
        instrument: str,
        timeframe: str,
        start_ts: int,
        end_ts: int,
        *,
        dataset_id: str,
        series_key: str,
        bearer_token: str,
        tenant_id: str,
        purpose,
        will_store: bool,
        now_ts: int,
        expected_interval_seconds: int,
    ) -> int:
        if not will_store:
            raise PermissionError("atomic_storage_path_requires_will_store_true")
        if dataset_id != self._manifest.dataset_id or series_key != self._manifest.series_key:
            raise PermissionError("series_manifest_identity_mismatch")
        result = self._gateway.fetch(
            instrument, timeframe, start_ts, end_ts,
            dataset_id=dataset_id,
            series_key=series_key,
            territory=self._territory,
            bearer_token=bearer_token,
            tenant_id=tenant_id,
            purpose=purpose,
            will_store=True,
            now_ts=now_ts,
            expected_interval_seconds=expected_interval_seconds,
        )
        return self._store.append_gateway_result(
            result,
            manifest=self._manifest,
            attestation=self._attestation,
            territory=self._territory,
            bearer_token=bearer_token,
            tenant_id=tenant_id,
            now_ts=now_ts,
        )
