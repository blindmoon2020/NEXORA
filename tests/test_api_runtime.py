from __future__ import annotations

import base64

import pytest

from nexora.api import runtime


def test_required_environment_values_must_be_normalized():
    with pytest.raises(ValueError, match="normalized non-empty"):
        runtime._required({"VALUE": " token "}, "VALUE")
    with pytest.raises(ValueError, match="normalized non-empty"):
        runtime._required({"VALUE": "  "}, "VALUE")


@pytest.mark.parametrize("value", ["0", "-1", "1.5", " 2", "999"])
def test_positive_integer_environment_values_fail_closed(value):
    with pytest.raises(ValueError):
        runtime._positive_int({"LIMIT": value}, "LIMIT", 10, 100)


def test_signing_key_requires_strict_base64_and_at_least_32_bytes():
    with pytest.raises(ValueError, match="strict Base64"):
        runtime._signing_key({"NEXORA_TENANT_CONTEXT_SIGNING_KEY_B64": "%%%not-base64%%%"})
    short = base64.b64encode(b"too-short").decode("ascii")
    with pytest.raises(ValueError, match="at least 32 bytes"):
        runtime._signing_key({"NEXORA_TENANT_CONTEXT_SIGNING_KEY_B64": short})
    good = base64.b64encode(b"k" * 32).decode("ascii")
    assert runtime._signing_key({"NEXORA_TENANT_CONTEXT_SIGNING_KEY_B64": good}) == b"k" * 32


def test_jwks_host_allowlist_is_normalized_and_unique():
    assert runtime._allowed_hosts({"NEXORA_OIDC_JWKS_ALLOWED_HOSTS": "keys.example.com, oidc.example.com"}) == (
        "keys.example.com", "oidc.example.com"
    )
    with pytest.raises(ValueError, match="unique"):
        runtime._allowed_hosts({"NEXORA_OIDC_JWKS_ALLOWED_HOSTS": "keys.example.com,keys.example.com"})


def test_runtime_requires_all_real_service_configuration_before_startup():
    with pytest.raises(ValueError, match="NEXORA_DATABASE_URL"):
        runtime.create_app_from_environment({})
    with pytest.raises(ValueError, match="NEXORA_OIDC_ISSUER"):
        runtime.create_app_from_environment({"NEXORA_DATABASE_URL": "postgresql://db/app?sslmode=verify-full"})


def test_runtime_rejects_non_verified_postgres_tls_before_opening_pools():
    env = {
        "NEXORA_DATABASE_URL": "postgresql://db/app?sslmode=require",
        "NEXORA_OIDC_ISSUER": "https://issuer.example.com/",
        "NEXORA_OIDC_AUDIENCE": "nexora-api",
        "NEXORA_OIDC_JWKS_URL": "https://issuer.example.com/.well-known/jwks.json",
        "NEXORA_TENANT_CONTEXT_KEY_ID": "ctx-2026-01",
        "NEXORA_TENANT_CONTEXT_SIGNING_KEY_B64": base64.b64encode(b"k" * 32).decode("ascii"),
    }
    with pytest.raises(ValueError, match="sslmode=verify-full"):
        runtime.create_app_from_environment(env)


def test_market_data_route_uses_the_same_read_scope_as_postgres_store():
    from types import SimpleNamespace
    from nexora.api.app import NexoraAPI
    from nexora.security.identity import (
        AuthenticationBoundary, TenantMembership, VerifiedTokenClaims,
    )

    issuer = "https://issuer.example.com/"
    audience = "nexora-api"
    tenant_id = "00000000-0000-4000-8000-000000000001"

    class Verifier:
        def verify(self, token, *, issuer, audience, now_ts):
            return VerifiedTokenClaims(
                subject="user-1", issuer=issuer, audiences=(audience,),
                issued_at=99, not_before=99, expires_at=1000, token_id="jti-1",
            )

    class Memberships:
        def get_membership(self, *, subject, tenant_id):
            return TenantMembership(
                subject=subject, tenant_id=tenant_id,
                roles=frozenset({"analyst"}),
                scopes=frozenset({"market_data:read"}), active=True,
            )

    class Revocations:
        def register_session_and_check(self, **kwargs):
            return False

    class Store:
        def list_page(self, **kwargs):
            assert kwargs["purpose"] is not None
            return SimpleNamespace(observations=(), next_cursor=None, has_more=False)

    auth = AuthenticationBoundary(
        verifier=Verifier(), memberships=Memberships(), issuer=issuer,
        audience=audience, revocations=Revocations(),
    )
    api = NexoraAPI(auth, clock=lambda: 100, market_observation_store=Store())
    environ = {
        "REQUEST_METHOD": "GET",
        "PATH_INFO": "/v1/market-data/observations",
        "QUERY_STRING": (
            "instrument_id=00000000-0000-4000-8000-000000000002"
            "&interval_code=1d&start_at=2026-01-01T00:00:00Z"
            "&end_at=2026-01-02T00:00:00Z"
        ),
        "HTTP_AUTHORIZATION": "Bearer verified-test-token",
        "HTTP_X_TENANT_ID": tenant_id,
    }
    response = {}
    def start_response(status, headers):
        response["status"] = status
        response["headers"] = headers
    body = b"".join(api._market_data(environ, start_response))
    assert response["status"] == "200 OK"
    assert b'"observations":[]' in body


def test_runtime_composes_and_closes_real_service_boundaries(monkeypatch):
    import sys
    import types

    pytest.importorskip("psycopg")
    pools = []

    class FakePool:
        def __init__(self, **kwargs):
            self.kwargs = kwargs
            self.closed = False
            pools.append(self)
        def close(self):
            self.closed = True

    fake_pool_module = types.ModuleType("psycopg_pool")
    fake_pool_module.ConnectionPool = FakePool
    monkeypatch.setitem(sys.modules, "psycopg_pool", fake_pool_module)

    class FakeDatabase:
        def __init__(self):
            self.closed = False
            self.kwargs = None
        def close(self):
            self.closed = True
        @classmethod
        def from_dsn(cls, dsn, **kwargs):
            instance = cls()
            instance.kwargs = {"dsn": dsn, **kwargs}
            return instance

    database_instances = []
    original_database = runtime.PostgresTenantDatabase
    class DatabaseFactory:
        @classmethod
        def from_dsn(cls, dsn, **kwargs):
            instance = FakeDatabase.from_dsn(dsn, **kwargs)
            database_instances.append(instance)
            return instance

    monkeypatch.setattr(runtime, "PostgresTenantDatabase", DatabaseFactory)
    monkeypatch.setattr(runtime, "build_postgres_authentication_boundary", lambda **kwargs: object())
    monkeypatch.setattr(runtime, "PostgresPortfolioStore", lambda database: object())
    monkeypatch.setattr(runtime, "PostgresMarketObservationStore", lambda database: object())
    monkeypatch.setattr(runtime, "NexoraAPI", lambda authentication, **kwargs: (lambda environ, start_response: []))

    env = {
        "NEXORA_DATABASE_URL": "postgresql://nexora:secret@db.example.com/nexora?sslmode=verify-full",
        "NEXORA_OIDC_ISSUER": "https://issuer.example.com/",
        "NEXORA_OIDC_AUDIENCE": "nexora-api",
        "NEXORA_OIDC_JWKS_URL": "https://issuer.example.com/.well-known/jwks.json",
        "NEXORA_TENANT_CONTEXT_KEY_ID": "ctx-2026-01",
        "NEXORA_TENANT_CONTEXT_SIGNING_KEY_B64": base64.b64encode(b"k" * 32).decode("ascii"),
    }
    app = runtime.create_app_from_environment(env)
    assert len(pools) == 1
    assert len(database_instances) == 1
    assert database_instances[0].kwargs["require_tls"] is True
    assert database_instances[0].kwargs["application_name"] == "nexora-api-data"
    app.close()
    app.close()
    assert database_instances[0].closed is True
    assert pools[0].closed is True
