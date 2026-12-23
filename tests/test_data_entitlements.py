from nexora.data.entitlements import (
    DataEntitlement,
    DataEntitlementError,
    DataUsePurpose,
    EntitlementAwareDataGateway,
)
from nexora.data.gateway import DataGateway
from nexora.data.models import Candle
import pytest


TEST_CONTEXT_KEY = bytes.fromhex("cc" * 32)
TEST_CONTEXT_KEY_ID = "entitlement-test-v1"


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

    def resolve(self, *, bearer_token, tenant_id, provider_id, instrument, purpose, will_store, now_ts):
        return self.entitlement


def entitlement(**overrides):
    values = dict(
        tenant_id="tenant-1",
        provider_id="licensed-provider",
        territory_code="DE",
        instrument_scope=frozenset({"EURUSD"}),
        purpose_scope=frozenset({DataUsePurpose.RESEARCH, DataUsePurpose.PORTFOLIO_ANALYSIS}),
        valid_from_ts=0,
        valid_until_ts=1000,
        retention_until_ts=900,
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
        bearer_token="valid-token",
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
    with pytest.raises(DataEntitlementError):
        fetch(gateway)
    assert provider.calls == 0


def test_entitled_gateway_rejects_tenant_and_instrument_mismatch():
    gateway, provider = make_gateway(entitlement())
    for kwargs in ({"tenant_id": "tenant-2"}, {"instrument": "GBPUSD"}):
        with pytest.raises(DataEntitlementError):
            fetch(gateway, **kwargs)
    assert provider.calls == 0


def test_entitled_gateway_rejects_external_ai_and_storage_without_rights():
    gateway, provider = make_gateway(entitlement(
        purpose_scope=frozenset({DataUsePurpose.RESEARCH, DataUsePurpose.EXTERNAL_AI}),
        allow_storage=False,
        allow_external_ai=False,
    ))
    with pytest.raises(DataEntitlementError):
        fetch(gateway, purpose=DataUsePurpose.EXTERNAL_AI, will_store=False)
    with pytest.raises(DataEntitlementError):
        fetch(gateway, purpose=DataUsePurpose.RESEARCH, will_store=True)
    assert provider.calls == 0


def test_entitlement_validity_window_is_enforced():
    gateway, provider = make_gateway(entitlement(valid_until_ts=100, retention_until_ts=100))
    with pytest.raises(DataEntitlementError):
        fetch(gateway, now_ts=100)
    assert provider.calls == 0


from contextlib import contextmanager
from nexora.data.entitlements import PostgresDataEntitlementResolver
from nexora.security.identity import (
    AuthenticationBoundary, TenantMembership, VerifiedTokenClaims,
)
from nexora.storage.postgres import PostgresTenantDatabase


class EntitlementVerifier:
    def verify(self, token, *, issuer, audience, now_ts):
        if token != "valid-token":
            raise ValueError("invalid token")
        return VerifiedTokenClaims(
            subject="user-1", issuer=issuer, audiences=(audience,),
            issued_at=now_ts - 10, not_before=now_ts - 10,
            expires_at=now_ts + 300, token_id="entitlement-token",
        )


class EntitlementMemberships:
    def get_membership(self, *, subject, tenant_id):
        if subject != "user-1" or tenant_id != "tenant-1":
            return None
        return TenantMembership(
            subject, tenant_id, frozenset({"analyst"}),
            frozenset({"market_data:read"}), True,
        )


class EntitlementConnection:
    def __init__(self):
        self.in_transaction = False
        self.row = (
            "licensed-provider", "DE", ["EURUSD"],
            ["research", "portfolio_analysis"], True, False, False, False,
            0, 1000, 900, "a" * 64, "active",
        )

    @contextmanager
    def transaction(self):
        self.in_transaction = True
        try:
            yield self
        finally:
            self.in_transaction = False

    def execute(self, query, params=()):
        assert self.in_transaction
        if "pg_backend_pid" in query:
            self.pending = (123, "456")
        elif "establish_tenant_context" in query or "SELECT set_config" in query:
            self.pending = None
        else:
            assert "FROM nexora.data_entitlements" in query
            assert params[0] == "tenant-1"
            self.pending = self.row
        return self

    def fetchone(self):
        return self.pending


class EntitlementPool:
    def __init__(self):
        self.connection_obj = EntitlementConnection()

    @contextmanager
    def connection(self):
        yield self.connection_obj

    def close(self):
        pass


def test_postgres_entitlement_resolver_authenticates_and_reads_tenant_scope():
    boundary = AuthenticationBoundary(
        verifier=EntitlementVerifier(),
        memberships=EntitlementMemberships(),
        issuer="https://issuer.example",
        audience="nexora-api",
        revocations=NeverRevoked(),
    )
    database = PostgresTenantDatabase(
        pool=EntitlementPool(), authentication=boundary,
        tenant_context_signing_key=TEST_CONTEXT_KEY,
        tenant_context_key_id=TEST_CONTEXT_KEY_ID,
    )
    resolver = PostgresDataEntitlementResolver(database)
    result = resolver.resolve(
        bearer_token="valid-token",
        tenant_id="tenant-1",
        provider_id="licensed-provider",
        instrument="EURUSD",
        purpose=DataUsePurpose.RESEARCH,
        will_store=True,
        now_ts=100,
    )
    assert result is not None
    assert result.tenant_id == "tenant-1"
    assert result.provider_id == "licensed-provider"
    assert DataUsePurpose.RESEARCH in result.purpose_scope
    assert result.allow_storage is True


def test_entitlement_requires_valid_territory_and_mandatory_retention():
    with pytest.raises(ValueError, match="territory_code"):
        entitlement(territory_code="de")
    with pytest.raises(ValueError, match="retention_until_ts"):
        entitlement(retention_until_ts=None)
    with pytest.raises(ValueError, match="retention_until_ts"):
        entitlement(retention_until_ts=0)


def test_storage_is_denied_at_retention_deadline():
    gateway, provider = make_gateway(entitlement(retention_until_ts=100))
    with pytest.raises(DataEntitlementError, match="retention_window_expired"):
        fetch(gateway, now_ts=100)
    assert provider.calls == 0


class NeverRevoked:
    def register_session_and_check(self, *, issuer: str, token_id: str, subject: str, tenant_id: str, expires_at: int) -> bool:
        return False
