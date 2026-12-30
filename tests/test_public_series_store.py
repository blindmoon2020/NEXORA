from __future__ import annotations

import pytest

from nexora.data.entitlements import (
    DataEntitlement,
    DataEntitlementError,
    DataUsePurpose,
    EntitlementAwareCandleStore,
    EntitlementStatus,
)
from nexora.data.models import Candle
from nexora.data.temporal_integrity import TemporalObservation, candle_payload_sha256
from nexora.data.public_series_rights import PublicSeriesRightsManifest, RightsDecision, PublicSeriesRightsError
from nexora.data.public_series_store import PublicSeriesCandleStore
from rights_attestation_support import signed_fixture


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


class Store:
    def __init__(self):
        self.calls = 0

    def append(self, instrument, timeframe, candles, *, source, fetched_at, tenant_id):
        self.calls += 1
        return len(candles)

    def append_with_provenance(self, instrument, timeframe, candles, *, source, fetched_at,
                               tenant_id, temporal_observations):
        self.calls += 1
        self.persisted_temporal_observations = temporal_observations
        return len(candles)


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


def make_store(manifest):
    delegate = Store()
    tenant_store = EntitlementAwareCandleStore(delegate, Resolver())
    attestation, registry, _ = signed_fixture(manifest)
    return PublicSeriesCandleStore(
        tenant_store, manifest, attestation=attestation, trust_registry=registry
    ), delegate


def append(store, **overrides):
    candle = Candle(100, 100, 101, 99, 100)
    observation = TemporalObservation(
        source_id="oecd-statistics", series_id="MEI_CLI:DEU.LI...AA...H",
        instrument_id="D.USD.EUR.SP00.A", event_ts=100, published_ts=100,
        revision_ts=100, received_ts=151, ingested_ts=152, valuation_ts=100,
        revision_id="synthetic-revision-100", payload_sha256=candle_payload_sha256(candle),
    )
    args = dict(
        instrument="D.USD.EUR.SP00.A",
        timeframe="1d",
        candles=(candle,),
        dataset_id="MEI_CLI",
        series_key="DEU.LI...AA...H",
        territory="DE",
        source="oecd-statistics",
        fetched_at=150,
        bearer_token="synthetic-token",
        tenant_id="tenant-1",
        now_ts=200,
        temporal_observations=(observation,),
    )
    args.update(overrides)
    return store.append(**args)


def test_public_series_storage_requires_rights_and_tenant_entitlement():
    store, delegate = make_store(rights_manifest())
    assert append(store) == 1
    assert delegate.calls == 1
    assert len(delegate.persisted_temporal_observations) == 1


@pytest.mark.parametrize(
    ("manifest", "reason"),
    [
        (rights_manifest(decision=RightsDecision.CONDITIONAL), "rights_review_not_approved"),
        (rights_manifest(third_party_rights_verified=False), "third_party_rights_unverified"),
        (rights_manifest(allow_storage=False), "storage_right_missing"),
    ],
)
def test_public_series_storage_denies_unapproved_rights_before_delegate(manifest, reason):
    store, delegate = make_store(manifest)
    with pytest.raises(PublicSeriesRightsError, match=reason):
        append(store)
    assert delegate.calls == 0


def test_public_series_storage_cannot_override_tenant_territory():
    store, delegate = make_store(rights_manifest(allowed_territories=frozenset({"US"})))
    with pytest.raises(DataEntitlementError, match="territory_mismatch"):
        append(store, territory="US")
    assert delegate.calls == 0


def test_public_series_storage_fails_closed_when_delegate_cannot_persist_provenance():
    class LegacyStore:
        def append(self, instrument, timeframe, candles, *, source, fetched_at, tenant_id):
            raise AssertionError("legacy append must not be called for provenance-bound series")

    tenant_store = EntitlementAwareCandleStore(LegacyStore(), Resolver())
    manifest = rights_manifest()
    attestation, registry, _ = signed_fixture(manifest)
    store = PublicSeriesCandleStore(
        tenant_store, manifest, attestation=attestation, trust_registry=registry
    )
    with pytest.raises(TypeError, match="append_with_provenance"):
        append(store)
