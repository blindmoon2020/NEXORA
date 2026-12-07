from nexora.data.entitlements import (
    DataEntitlement,
    DataEntitlementError,
    DataUsePurpose,
    EntitlementAwareDataGateway,
)
from nexora.data.gateway import DataGateway
from nexora.data.models import Candle


class Provider:
    def __init__(self):
        self.calls = 0

    def fetch_candles(self, instrument, timeframe, start_ts, end_ts):
        self.calls += 1
        return (
            Candle(90, 10, 11, 9, 10.5, 100),
            Candle(95, 10.5, 11.5, 10, 11, 120),
        )


class Resolver:
    def __init__(self, entitlement):
        self.entitlement = entitlement

    def resolve(self, *, tenant_id, provider_id, instrument, now_ts):
        return self.entitlement


def entitlement(**overrides):
    values = dict(
        tenant_id="tenant-1",
        provider_id="licensed-provider",
        instrument_scope=frozenset({"EURUSD"}),
        purpose_scope=frozenset({DataUsePurpose.RESEARCH, DataUsePurpose.PORTFOLIO_ANALYSIS}),
        valid_from_ts=0,
        valid_until_ts=1000,
        agreement_hash="a" * 64,
        allow_storage=True,
    )
    values.update(overrides)
    return DataEntitlement(**values)


def make_gateway(ent):
    provider = Provider()
    raw = DataGateway(provider, source="licensed-provider", max_age_seconds=60)
    return EntitlementAwareDataGateway(raw, Resolver(ent)), provider


def fetch(gateway, **overrides):
    args = dict(
        instrument="EURUSD",
        timeframe="5s",
        start_ts=80,
        end_ts=100,
        tenant_id="tenant-1",
        purpose=DataUsePurpose.RESEARCH,
        will_store=True,
        now_ts=100,
        expected_interval_seconds=5,
    )
    args.update(overrides)
    return gateway.fetch(**args)


def test_entitled_gateway_allows_valid_tenant_provider_instrument_and_purpose():
    gateway, provider = make_gateway(entitlement())
    result = fetch(gateway)
    assert result.source == "licensed-provider"
    assert len(result.candles) == 2
    assert provider.calls == 1


def test_entitled_gateway_fails_closed_before_provider_call_without_entitlement():
    provider = Provider()
    raw = DataGateway(provider, source="licensed-provider", max_age_seconds=60)
    gateway = EntitlementAwareDataGateway(raw, Resolver(None))
    try:
        fetch(gateway)
        assert False, "expected DataEntitlementError"
    except DataEntitlementError:
        pass
    assert provider.calls == 0


def test_entitled_gateway_rejects_tenant_and_instrument_mismatch():
    gateway, provider = make_gateway(entitlement())
    for kwargs in ({"tenant_id": "tenant-2"}, {"instrument": "GBPUSD"}):
        try:
            fetch(gateway, **kwargs)
            assert False, "expected DataEntitlementError"
        except DataEntitlementError:
            pass
    assert provider.calls == 0


def test_entitled_gateway_rejects_external_ai_and_storage_without_rights():
    gateway, provider = make_gateway(entitlement(
        purpose_scope=frozenset({DataUsePurpose.RESEARCH, DataUsePurpose.EXTERNAL_AI}),
        allow_storage=False,
        allow_external_ai=False,
    ))
    try:
        fetch(gateway, purpose=DataUsePurpose.EXTERNAL_AI, will_store=False)
        assert False, "expected DataEntitlementError"
    except DataEntitlementError:
        pass
    try:
        fetch(gateway, purpose=DataUsePurpose.RESEARCH, will_store=True)
        assert False, "expected DataEntitlementError"
    except DataEntitlementError:
        pass
    assert provider.calls == 0


def test_entitlement_validity_window_is_enforced():
    gateway, provider = make_gateway(entitlement(valid_until_ts=100))
    try:
        fetch(gateway, now_ts=100)
        assert False, "expected DataEntitlementError"
    except DataEntitlementError:
        pass
    assert provider.calls == 0
