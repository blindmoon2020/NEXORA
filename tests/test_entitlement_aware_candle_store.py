from __future__ import annotations

import pytest

from nexora.data.entitlements import (
    DataEntitlement,
    DataEntitlementError,
    DataUsePurpose,
    EntitlementAwareCandleStore,
    EntitlementStatus,
)


def licensed_entitlement(**changes):
    values = dict(
        tenant_id="tenant-a",
        provider_id="official-provider",
        territory_code="DE",
        instrument_scope=frozenset({"EURUSD"}),
        purpose_scope=frozenset({DataUsePurpose.RESEARCH}),
        valid_from_ts=100,
        valid_until_ts=500,
        retention_until_ts=400,
        agreement_hash="a" * 64,
        status=EntitlementStatus.ACTIVE,
        allow_storage=True,
        allow_display=False,
        allow_redistribution=False,
        allow_external_ai=False,
    )
    values.update(changes)
    return DataEntitlement(**values)


class Resolver:
    def __init__(self, item):
        self.item = item
        self.calls = []

    def resolve(self, **kwargs):
        self.calls.append(kwargs)
        return self.item


class Store:
    def __init__(self):
        self.calls = []

    def append(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        return 1


def persist(wrapper):
    return wrapper.append(
        "EURUSD", "1d", (), source="official-provider", fetched_at=190,
        bearer_token="trusted-token", tenant_id="tenant-a", now_ts=200,
    )


def test_storage_denied_before_local_store_when_no_entitlement():
    store = Store()
    resolver = Resolver(None)
    wrapper = EntitlementAwareCandleStore(store, resolver)
    with pytest.raises(DataEntitlementError, match="no matching storage entitlement"):
        persist(wrapper)
    assert store.calls == []
    assert resolver.calls[0]["will_store"] is True


@pytest.mark.parametrize(
    "item,reason",
    [
        (licensed_entitlement(allow_storage=False), "storage_right_missing"),
        (licensed_entitlement(status=EntitlementStatus.SUSPENDED), "entitlement_not_active"),
        (licensed_entitlement(retention_until_ts=200), "retention_window_expired"),
        (licensed_entitlement(tenant_id="tenant-b"), "tenant_mismatch"),
        (licensed_entitlement(provider_id="other-provider"), "provider_mismatch"),
    ],
)
def test_invalid_or_insufficient_storage_rights_never_reach_store(item, reason):
    store = Store()
    wrapper = EntitlementAwareCandleStore(store, Resolver(item))
    with pytest.raises(DataEntitlementError, match=reason):
        persist(wrapper)
    assert store.calls == []


def test_valid_tenant_provider_and_retention_right_allows_storage():
    store = Store()
    resolver = Resolver(licensed_entitlement())
    wrapper = EntitlementAwareCandleStore(store, resolver)
    assert persist(wrapper) == 1
    assert len(store.calls) == 1
    assert store.calls[0][1]["source"] == "official-provider"
    assert store.calls[0][1]["tenant_id"] == "tenant-a"


def test_non_tenant_aware_raw_store_is_incompatible_and_never_called():
    class RawStore:
        def __init__(self):
            self.called = False

        def append(self, instrument, timeframe, candles, *, source, fetched_at):
            self.called = True
            return 1

    raw = RawStore()
    wrapper = EntitlementAwareCandleStore(raw, Resolver(licensed_entitlement()))
    with pytest.raises(TypeError):
        persist(wrapper)
    assert raw.called is False


@pytest.mark.parametrize(
    "fetched_at,reason",
    [
        (99, "observation_outside_entitlement_validity_window"),
        (400, "observation_outside_entitlement_retention_window"),
    ],
)
def test_observation_timestamp_must_be_inside_licensed_validity_and_retention(
    fetched_at, reason
):
    store = Store()
    wrapper = EntitlementAwareCandleStore(store, Resolver(licensed_entitlement()))
    with pytest.raises(DataEntitlementError, match=reason):
        wrapper.append(
            "EURUSD", "1d", (), source="official-provider", fetched_at=fetched_at,
            bearer_token="trusted-token", tenant_id="tenant-a", now_ts=450,
        )
    assert store.calls == []


def test_entitlement_aware_candle_store_is_exported_from_data_package():
    from nexora.data import EntitlementAwareCandleStore as PublicStoreBoundary

    assert PublicStoreBoundary is EntitlementAwareCandleStore
