from contextlib import contextmanager

import pytest

from nexora.security.identity import (
    AuthenticationBoundary,
    AuthenticationError,
    TenantMembership,
    VerifiedTokenClaims,
)
from nexora.storage.postgres import PostgresTenantDatabase


TEST_CONTEXT_KEY = bytes.fromhex("77" * 32)
TEST_CONTEXT_KEY_ID = "storage-test-v1"



class FakeVerifier:
    def verify(self, token, *, issuer, audience, now_ts):
        assert token == "valid-token"
        return VerifiedTokenClaims(
            subject="user-1", issuer=issuer, audiences=(audience,),
            issued_at=now_ts - 10, not_before=now_ts - 10,
            expires_at=now_ts + 300, token_id="token-1",
        )


class FakeMemberships:
    def get_membership(self, *, subject, tenant_id):
        if subject != "user-1" or tenant_id != "tenant-1":
            return None
        return TenantMembership(
            subject=subject, tenant_id=tenant_id,
            roles=frozenset({"analyst"}), scopes=frozenset({"portfolio:read"}),
            active=True,
        )


class FakeConnection:
    def __init__(self):
        self.events = []
        self.in_transaction = False

    @contextmanager
    def transaction(self):
        self.in_transaction = True
        self.events.append(("begin", None))
        try:
            yield self
        except Exception:
            self.events.append(("rollback", None))
            raise
        else:
            self.events.append(("commit", None))
        finally:
            self.in_transaction = False

    def execute(self, query, params=()):
        assert self.in_transaction
        self.events.append((query, params))
        return self

    def fetchone(self):
        return (123, "456")


class FakePool:
    def __init__(self):
        self.connection_obj = FakeConnection()
        self.closed = False
        self.calls = 0

    @contextmanager
    def connection(self):
        self.calls += 1
        yield self.connection_obj

    def close(self):
        self.closed = True


def make_auth():
    return AuthenticationBoundary(
        verifier=FakeVerifier(), memberships=FakeMemberships(),
        issuer="https://issuer.example", audience="nexora-api",
        revocations=NeverRevoked(),
    )


def test_postgres_tenant_transaction_sets_verified_rls_context_first():
    pool = FakePool()
    database = PostgresTenantDatabase(
        pool=pool, authentication=make_auth(),
        tenant_context_signing_key=TEST_CONTEXT_KEY,
        tenant_context_key_id=TEST_CONTEXT_KEY_ID,
    )

    with database.tenant_transaction(
        bearer_token="valid-token", requested_tenant_id="tenant-1", now_ts=1000
    ) as (connection, principal):
        assert principal.subject == "user-1"
        assert principal.tenant_id == "tenant-1"
        assert connection.in_transaction
        assert connection.events[1] == (
            "SELECT pg_backend_pid(), pg_current_xact_id()::text", ()
        )
        assert connection.events[2][0].startswith(
            "SELECT nexora_private.establish_tenant_context("
        )
        assert connection.events[2][1][:3] == ("tenant-1", "user-1", ["portfolio:read"])
        assert connection.events[3] == (
            "SELECT set_config('nexora.tenant_id', %s, true)", ("tenant-1",)
        )
        assert connection.events[4:] == [
            ("SELECT set_config('statement_timeout', %s, true)", ("15000ms",)),
            ("SELECT set_config('lock_timeout', %s, true)", ("3000ms",)),
            ("SELECT set_config('idle_in_transaction_session_timeout', %s, true)", ("10000ms",)),
        ]

    assert pool.connection_obj.events[-1] == ("commit", None)
    assert not pool.connection_obj.in_transaction


def test_postgres_tenant_transaction_rejects_unverified_membership_before_checkout():
    pool = FakePool()
    database = PostgresTenantDatabase(
        pool=pool, authentication=make_auth(),
        tenant_context_signing_key=TEST_CONTEXT_KEY,
        tenant_context_key_id=TEST_CONTEXT_KEY_ID,
    )

    with pytest.raises(AuthenticationError):
        with database.tenant_transaction(
            bearer_token="valid-token", requested_tenant_id="tenant-2", now_ts=1000
        ):
            pass

    assert pool.calls == 0


def test_postgres_pool_close_is_forwarded():
    pool = FakePool()
    database = PostgresTenantDatabase(
        pool=pool, authentication=make_auth(),
        tenant_context_signing_key=TEST_CONTEXT_KEY,
        tenant_context_key_id=TEST_CONTEXT_KEY_ID,
    )
    database.close()
    assert pool.closed


@pytest.mark.parametrize(
    "kwargs",
    [
        {"statement_timeout_ms": 0},
        {"lock_timeout_ms": -1},
        {"idle_transaction_timeout_ms": True},
        {"statement_timeout_ms": 300001},
    ],
)
def test_postgres_tenant_database_rejects_unsafe_transaction_limits(kwargs):
    with pytest.raises(ValueError):
        PostgresTenantDatabase(
            pool=FakePool(), authentication=make_auth(),
            tenant_context_signing_key=TEST_CONTEXT_KEY,
            tenant_context_key_id=TEST_CONTEXT_KEY_ID, **kwargs
        )



@pytest.mark.parametrize("max_waiting", [0, -1, 1001, True, 1.5])
def test_postgres_dsn_factory_rejects_unbounded_pool_waiters_before_connect(max_waiting):
    with pytest.raises(ValueError, match="max_waiting"):
        PostgresTenantDatabase.from_dsn(
            "postgresql://nexora:secret@localhost/nexora",
            authentication=make_auth(),
            tenant_context_signing_key=TEST_CONTEXT_KEY,
            tenant_context_key_id=TEST_CONTEXT_KEY_ID,
            max_waiting=max_waiting,
        )


def test_postgres_dsn_factory_requires_full_tls_verification_by_default():
    pytest.importorskip("psycopg")
    with pytest.raises(ValueError, match="sslmode=verify-full"):
        PostgresTenantDatabase.from_dsn(
            "postgresql://nexora:secret@localhost/nexora?sslmode=prefer",
            authentication=make_auth(),
            tenant_context_signing_key=TEST_CONTEXT_KEY,
            tenant_context_key_id=TEST_CONTEXT_KEY_ID,
        )


class NeverRevoked:
    def register_session_and_check(self, *, issuer: str, token_id: str, subject: str, tenant_id: str, expires_at: int) -> bool:
        return False



def test_postgres_dsn_factory_rejects_missing_revocation_store_before_pool_creation():
    authentication = AuthenticationBoundary(
        verifier=FakeVerifier(),
        memberships=FakeMemberships(),
        issuer="https://issuer.example",
        audience="nexora-api",
    )
    with pytest.raises(TypeError, match="token revocation store"):
        PostgresTenantDatabase.from_dsn(
            "postgresql://nexora:secret@localhost/nexora?sslmode=verify-full",
            authentication=authentication,
            tenant_context_signing_key=TEST_CONTEXT_KEY,
            tenant_context_key_id=TEST_CONTEXT_KEY_ID,
        )


def test_postgres_dsn_factory_closes_pool_if_final_construction_fails(monkeypatch):
    import sys
    import types

    pool_module = types.ModuleType("psycopg_pool")
    created = []

    class FakeConnectionPool:
        def __init__(self, **kwargs):
            self.closed = False
            created.append(self)

        def close(self):
            self.closed = True

    pool_module.ConnectionPool = FakeConnectionPool
    psycopg_package = types.ModuleType("psycopg")
    psycopg_package.__path__ = []
    conninfo_module = types.ModuleType("psycopg.conninfo")
    conninfo_module.conninfo_to_dict = lambda dsn: {"sslmode": "verify-full"}
    monkeypatch.setitem(sys.modules, "psycopg", psycopg_package)
    monkeypatch.setitem(sys.modules, "psycopg.conninfo", conninfo_module)
    monkeypatch.setitem(sys.modules, "psycopg_pool", pool_module)

    original_init = PostgresTenantDatabase.__init__

    def fail_after_pool_open(self, **kwargs):
        raise RuntimeError("simulated constructor failure")

    monkeypatch.setattr(PostgresTenantDatabase, "__init__", fail_after_pool_open)
    with pytest.raises(RuntimeError, match="simulated constructor failure"):
        PostgresTenantDatabase.from_dsn(
            "postgresql://nexora:secret@localhost/nexora?sslmode=verify-full",
            authentication=make_auth(),
            tenant_context_signing_key=TEST_CONTEXT_KEY,
            tenant_context_key_id=TEST_CONTEXT_KEY_ID,
        )
    assert len(created) == 1
    assert created[0].closed is True
    monkeypatch.setattr(PostgresTenantDatabase, "__init__", original_init)
