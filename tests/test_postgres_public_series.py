from __future__ import annotations

from decimal import Decimal
from uuid import UUID

import pytest

import nexora.data.postgres_public_series as atomic
from nexora.data.gateway import GatewayResult
from nexora.data.entitlements import DataUsePurpose
from nexora.data.models import Candle
from nexora.data.quality import DataQualityReport
from nexora.data.public_series_rights import PublicSeriesRightsManifest, RightsDecision
from nexora.data.temporal_integrity import TemporalObservation, candle_payload_sha256


def manifest():
    return PublicSeriesRightsManifest(
        provider_id="synthetic-provider",
        dataset_id="SYNTHETIC",
        series_key="DE.TEST",
        source_owner="Synthetic test fixture",
        source_url="https://example.invalid/data",
        terms_url="https://example.invalid/terms",
        licence_id="TEST-ONLY",
        licence_version="1",
        terms_sha256="a" * 64,
        metadata_sha256="b" * 64,
        attribution_text="Synthetic test data",
        allowed_territories=frozenset({"DE"}),
        purpose_scope=frozenset({DataUsePurpose.RESEARCH}),
        valid_from_ts=0,
        valid_until_ts=1000,
        revalidate_at_ts=900,
        third_party_rights_verified=True,
        decision=RightsDecision.APPROVED,
        allow_storage=True,
        storage_retention_until_ts=800,
    )


class FakeWriter:
    def __init__(self):
        self.call = None

    def append_batch_with_rights(self, observations, **kwargs):
        self.call = (observations, kwargs)
        return len(observations)


class FakeRegistry:
    pass


def gateway_result():
    candles = (
        Candle(100, 100, 102, 99, 101, 10),
        Candle(160, 101, 103, 100, 102, 12),
    )
    temporal = tuple(
        TemporalObservation(
            source_id="synthetic-provider",
            series_id="SYNTHETIC:DE.TEST",
            instrument_id="EURUSD",
            event_ts=c.timestamp,
            published_ts=c.timestamp,
            revision_ts=c.timestamp,
            received_ts=c.timestamp + 1,
            ingested_ts=c.timestamp + 2,
            valuation_ts=c.timestamp,
            revision_id=f"rev-{c.timestamp}",
            payload_sha256=candle_payload_sha256(c),
        )
        for c in candles
    )
    return GatewayResult(
        instrument="EURUSD",
        timeframe="1m",
        candles=candles,
        quality=DataQualityReport(2, 0, 0, 0, 0, 0, 60, ()),
        fetched_at=170,
        source="synthetic-provider",
        temporal_observations=temporal,
    )


def test_atomic_public_series_store_converts_and_delegates_on_single_writer(monkeypatch):
    monkeypatch.setattr(atomic, "PostgresMarketObservationWriter", FakeWriter)
    monkeypatch.setattr(atomic, "PostgresRightsTrustRegistry", FakeRegistry)
    writer, registry = FakeWriter(), FakeRegistry()
    instrument_id = UUID("00000000-0000-0000-0000-000000000123")
    store = atomic.PostgresPublicSeriesCandleStore(
        writer, instrument_ids={"EURUSD": instrument_id}, rights_registry=registry
    )
    m = manifest()
    attestation = object()
    count = store.append_gateway_result(
        gateway_result(), manifest=m, attestation=attestation, territory="DE",
        bearer_token="test-token", tenant_id="00000000-0000-0000-0000-000000000456",
        now_ts=200,
    )
    assert count == 2
    observations, kwargs = writer.call
    assert all(item.instrument_id == instrument_id for item in observations)
    assert observations[0].open == Decimal("100")
    assert observations[0].fetched_at.timestamp() == 170
    assert kwargs["manifest"] is m
    assert kwargs["attestation"] is attestation
    assert kwargs["rights_registry"] is registry
    first_ids = tuple(item.observation_id for item in observations)
    store.append_gateway_result(
        gateway_result(), manifest=m, attestation=attestation, territory="DE",
        bearer_token="test-token", tenant_id="00000000-0000-0000-0000-000000000456",
        now_ts=200,
    )
    replay_observations, _ = writer.call
    assert tuple(item.observation_id for item in replay_observations) == first_ids


def test_atomic_public_series_store_fails_closed_without_instrument_mapping(monkeypatch):
    monkeypatch.setattr(atomic, "PostgresMarketObservationWriter", FakeWriter)
    monkeypatch.setattr(atomic, "PostgresRightsTrustRegistry", FakeRegistry)
    store = atomic.PostgresPublicSeriesCandleStore(
        FakeWriter(), instrument_ids={"GBPUSD": UUID(int=1)}, rights_registry=FakeRegistry()
    )
    with pytest.raises(PermissionError, match="instrument_id_mapping_missing"):
        store.append_gateway_result(
            gateway_result(), manifest=manifest(), attestation=object(), territory="DE",
            bearer_token="test-token", tenant_id="00000000-0000-0000-0000-000000000456",
            now_ts=200,
        )


def test_atomic_public_series_store_rejects_missing_temporal_provenance(monkeypatch):
    monkeypatch.setattr(atomic, "PostgresMarketObservationWriter", FakeWriter)
    monkeypatch.setattr(atomic, "PostgresRightsTrustRegistry", FakeRegistry)
    store = atomic.PostgresPublicSeriesCandleStore(
        FakeWriter(), instrument_ids={"EURUSD": UUID(int=1)}, rights_registry=FakeRegistry()
    )
    result = gateway_result()
    result = GatewayResult(
        result.instrument, result.timeframe, result.candles, result.quality,
        result.fetched_at, result.source, (),
    )
    with pytest.raises(PermissionError, match="temporal_provenance_required"):
        store.append_gateway_result(
            result, manifest=manifest(), attestation=object(), territory="DE",
            bearer_token="test-token", tenant_id="00000000-0000-0000-0000-000000000456",
            now_ts=200,
        )


def test_public_series_store_public_entrypoint_is_the_atomic_postgres_adapter():
    from nexora.data.public_series_store import PublicSeriesCandleStore

    assert PublicSeriesCandleStore is atomic.PostgresPublicSeriesCandleStore
