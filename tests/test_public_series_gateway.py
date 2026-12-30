from __future__ import annotations

from contextlib import contextmanager

import pytest

from nexora.data.entitlements import (
    DataEntitlement,
    DataUsePurpose,
    EntitlementAwareDataGateway,
    EntitlementStatus,
)
from nexora.data.gateway import DataGateway
from nexora.data.models import Candle
from nexora.data.temporal_integrity import TemporalCandleRecord, TemporalObservation, candle_payload_sha256
from nexora.data.public_series_gateway import PublicSeriesDataGateway
from rights_attestation_support import signed_fixture
from nexora.data.public_series_rights import PublicSeriesRightsError, PublicSeriesRightsManifest, RightsDecision


class Provider:
    def __init__(self):
        self.calls = 0

    def fetch_candles(self, instrument, timeframe, start_ts, end_ts):
        self.calls += 1
        return (
            Candle(100, 100, 101, 99, 100),
            Candle(160, 100, 101, 99, 100),
        )

    def fetch_temporal_candles(self, instrument, timeframe, start_ts, end_ts, *, series_id):
        self.calls += 1
        candles = (Candle(100, 100, 101, 99, 100), Candle(160, 100, 101, 99, 100))
        return tuple(
            TemporalCandleRecord(
                candle,
                TemporalObservation(
                    source_id="oecd-statistics", series_id=series_id,
                    instrument_id=instrument, event_ts=candle.timestamp,
                    published_ts=candle.timestamp, revision_ts=candle.timestamp,
                    received_ts=161, ingested_ts=162, valuation_ts=candle.timestamp,
                    revision_id=f"revision-{candle.timestamp}",
                    payload_sha256=candle_payload_sha256(candle),
                ),
            )
            for candle in candles
        )


class Resolver:
    def resolve(self, *, bearer_token, tenant_id, provider_id, instrument, purpose, will_store, now_ts):
        return DataEntitlement(
            tenant_id=tenant_id,
            provider_id=provider_id,
            territory_code="DE",
            instrument_scope=frozenset({instrument}),
            purpose_scope=frozenset({DataUsePurpose.RESEARCH}),
            valid_from_ts=0,
            valid_until_ts=1000,
            retention_until_ts=900,
            agreement_hash="c" * 64,
            status=EntitlementStatus.ACTIVE,
            allow_storage=True,
        storage_retention_until_ts=800,
        )


def rights_manifest(**overrides):
    values = dict(
        provider_id="oecd-statistics",
        dataset_id="MEI_CLI",
        series_key="DEU.LI...AA...H",
        source_owner="OECD",
        source_url="https://sdmx.oecd.org/public/rest/v1/data/MEI_CLI",
        terms_url="https://www.oecd.org/en/about/terms-conditions.html",
        licence_id="OECD-Data-Terms",
        licence_version="2026-12-28",
        terms_sha256="a" * 64,
        metadata_sha256="b" * 64,
        attribution_text="Source: OECD, dataset MEI_CLI.",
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
    values.update(overrides)
    return PublicSeriesRightsManifest(**values)


def make_gateway(manifest):
    provider = Provider()
    raw = DataGateway(provider, source="oecd-statistics", max_age_seconds=120)
    entitled = EntitlementAwareDataGateway(raw, Resolver())
    attestation, registry, _ = signed_fixture(manifest, issued_at_ts=100)
    return PublicSeriesDataGateway(
        entitled, manifest, attestation=attestation, trust_registry=registry
    ), provider


def fetch(gateway, **overrides):
    args = dict(
        instrument="D.USD.EUR.SP00.A",
        timeframe="1d",
        start_ts=100,
        end_ts=160,
        dataset_id="MEI_CLI",
        series_key="DEU.LI...AA...H",
        territory="DE",
        bearer_token="synthetic-token",
        tenant_id="tenant-1",
        purpose=DataUsePurpose.RESEARCH,
        will_store=True,
        now_ts=170,
        expected_interval_seconds=60,
    )
    args.update(overrides)
    return gateway.fetch(**args)


def test_public_series_gateway_checks_rights_before_tenant_entitlement_and_provider():
    gateway, provider = make_gateway(rights_manifest())
    result = fetch(gateway)
    assert result.source == "oecd-statistics"
    assert len(result.temporal_observations) == 2
    assert result.temporal_observations[0].series_id == "MEI_CLI:DEU.LI...AA...H"
    assert provider.calls == 1


@pytest.mark.parametrize(
    ("manifest", "reason"),
    [
        (rights_manifest(decision=RightsDecision.CONDITIONAL), "rights_review_not_approved"),
        (rights_manifest(third_party_rights_verified=False), "third_party_rights_unverified"),
    ],
)
def test_public_series_gateway_denies_unapproved_rights_before_provider(manifest, reason):
    gateway, provider = make_gateway(manifest)
    with pytest.raises(PublicSeriesRightsError, match=reason):
        fetch(gateway)
    assert provider.calls == 0


def test_public_series_gateway_denies_wrong_series_territory_and_stale_rights():
    gateway, provider = make_gateway(rights_manifest())
    with pytest.raises(PublicSeriesRightsError, match="series_identity_mismatch"):
        fetch(gateway, series_key="OTHER.SERIES")
    with pytest.raises(PublicSeriesRightsError, match="territory_not_licensed"):
        fetch(gateway, territory="US")
    with pytest.raises(PublicSeriesRightsError, match="rights_revalidation_due"):
        fetch(gateway, now_ts=900)
    assert provider.calls == 0



def test_public_series_gateway_cannot_override_tenant_entitlement_territory():
    gateway, provider = make_gateway(rights_manifest(allowed_territories=frozenset({"US"})))
    from nexora.data.entitlements import DataEntitlementError

    with pytest.raises(DataEntitlementError, match="territory_mismatch"):
        fetch(gateway, territory="US")
    assert provider.calls == 0


def test_public_series_gateway_rejects_temporal_payload_digest_mismatch():
    gateway, provider = make_gateway(rights_manifest())
    original = provider.fetch_temporal_candles

    def tampered(instrument, timeframe, start_ts, end_ts, *, series_id):
        records = original(instrument, timeframe, start_ts, end_ts, series_id=series_id)
        first = records[0]
        bad = TemporalObservation(
            source_id=first.observation.source_id,
            series_id=first.observation.series_id,
            instrument_id=first.observation.instrument_id,
            event_ts=first.observation.event_ts,
            published_ts=first.observation.published_ts,
            revision_ts=first.observation.revision_ts,
            received_ts=first.observation.received_ts,
            ingested_ts=first.observation.ingested_ts,
            valuation_ts=first.observation.valuation_ts,
            revision_id=first.observation.revision_id,
            payload_sha256="f" * 64,
        )
        return (TemporalCandleRecord(first.candle, bad), *records[1:])

    provider.fetch_temporal_candles = tampered
    with pytest.raises(ValueError, match="payload digest"):
        fetch(gateway)
