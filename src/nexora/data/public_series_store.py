"""Rights-manifest gate for persistence of licensed public statistical series."""
from __future__ import annotations

from nexora.data.entitlements import DataUsePurpose, EntitlementAwareCandleStore
from nexora.data.temporal_integrity import TemporalCandleRecord, validate_temporal_candle_records
from nexora.data.public_series_rights import (
    PublicSeriesRightsError,
    PublicSeriesRightsManifest,
    authorize_authenticated_public_series_use,
)


class SyntheticPublicSeriesCandleStore:
    """Test-only in-memory rights wrapper; never use for production persistence."""

    def __init__(
        self,
        store: EntitlementAwareCandleStore,
        manifest: PublicSeriesRightsManifest,
        *,
        attestation: object,
        trust_registry: object,
    ) -> None:
        if not isinstance(store, EntitlementAwareCandleStore):
            raise TypeError("EntitlementAwareCandleStore is required")
        if not isinstance(manifest, PublicSeriesRightsManifest):
            raise TypeError("PublicSeriesRightsManifest is required")
        self.store = store
        self.manifest = manifest
        self.attestation = attestation
        self.trust_registry = trust_registry

    def append(
        self,
        instrument: str,
        timeframe: str,
        candles: tuple,
        *,
        dataset_id: str,
        series_key: str,
        territory: str,
        source: str,
        fetched_at: int,
        bearer_token: str,
        tenant_id: str,
        now_ts: int,
        temporal_observations: tuple,
    ) -> int:
        decision = authorize_authenticated_public_series_use(
            self.manifest,
            attestation=self.attestation,
            trust_registry=self.trust_registry,
            provider_id=source,
            dataset_id=dataset_id,
            series_key=series_key,
            territory=territory,
            purpose=DataUsePurpose.RESEARCH,
            will_store=True,
            now_ts=now_ts,
        )
        if not decision.allowed:
            raise PublicSeriesRightsError(decision.reason)
        if not isinstance(temporal_observations, tuple):
            raise TypeError("temporal_observations must be an immutable tuple")
        records = tuple(
            TemporalCandleRecord(candle, observation)
            for candle, observation in zip(candles, temporal_observations, strict=True)
        )
        validate_temporal_candle_records(
            records, source_id=source, series_id=f"{dataset_id}:{series_key}",
            instrument_id=instrument, as_of_ts=now_ts,
        )
        return self.store.append(
            instrument, timeframe, candles,
            source=source,
            fetched_at=fetched_at,
            bearer_token=bearer_token,
            tenant_id=tenant_id,
            now_ts=now_ts,
            territory=territory,
            temporal_observations=temporal_observations,
        )


# Production public-series persistence is exclusively the transaction-aware
# PostgreSQL implementation. Keep the former in-memory adapter explicitly named
# SyntheticPublicSeriesCandleStore for isolated tests only.
from nexora.data.postgres_public_series import (
    PostgresPublicSeriesCandleStore as PublicSeriesCandleStore,
)
