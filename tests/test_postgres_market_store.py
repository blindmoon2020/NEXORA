from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

import pytest

from nexora.data.entitlements import DataUsePurpose
from nexora.data.postgres_store import (
    MarketObservationCursor,
    PostgresMarketObservationStore,
)
from nexora.security.identity import (
    AuthenticationBoundary, TenantMembership, VerifiedTokenClaims,
)
from nexora.storage.postgres import PostgresTenantDatabase


TEST_CONTEXT_KEY = bytes.fromhex("99" * 32)
TEST_CONTEXT_KEY_ID = "market-test-v1"


class Verifier:
    def verify(self, token, *, issuer, audience, now_ts):
        assert token == "valid"
        return VerifiedTokenClaims(
            subject="user-1", issuer=issuer, audiences=(audience,),
            issued_at=now_ts - 1, not_before=now_ts - 1,
            expires_at=now_ts + 300, token_id="market-page-token",
        )


class Memberships:
    def get_membership(self, *, subject, tenant_id):
        if subject != "user-1" or tenant_id != "tenant-1":
            return None
        return TenantMembership(
            subject, tenant_id, frozenset({"analyst"}),
            frozenset({"market_data:read"}), True,
        )


class CursorResult:
    def __init__(self, rows):
        self.rows = rows

    def fetchall(self):
        return self.rows

    def fetchone(self):
        return self.rows[0]


class Connection:
    def __init__(self, rows):
        self.rows = rows
        self.queries = []
        self.in_transaction = False

    @contextmanager
    def transaction(self):
        self.in_transaction = True
        try:
            yield self
        finally:
            self.in_transaction = False

    def execute(self, query, params=()):
        assert self.in_transaction
        self.queries.append((query, params))
        if "pg_backend_pid" in query:
            return CursorResult([(123, "456")])
        return CursorResult(self.rows)


class Pool:
    def __init__(self, connection):
        self.connection_obj = connection

    @contextmanager
    def connection(self):
        yield self.connection_obj

    def close(self):
        pass


def make_row(at, observation_id, instrument_id):
    return (
        at, observation_id, instrument_id, "1h", "licensed-feed", at,
        Decimal("1.1000000000"), Decimal("1.2000000000"),
        Decimal("1.0000000000"), Decimal("1.1500000000"),
        Decimal("100.0000000000"), "accepted",
    )


def make_store(rows, *, scopes=frozenset({"market_data:read"})):
    connection = Connection(rows)
    class ScopedMemberships:
        def get_membership(self, *, subject, tenant_id):
            if subject != "user-1" or tenant_id != "tenant-1":
                return None
            return TenantMembership(
                subject, tenant_id, frozenset({"analyst"}), scopes, True,
            )

    authentication = AuthenticationBoundary(
        verifier=Verifier(), memberships=ScopedMemberships(),
        issuer="https://issuer.example", audience="nexora-api",
        revocations=NeverRevoked(),
    )
    database = PostgresTenantDatabase(
        pool=Pool(connection), authentication=authentication,
        tenant_context_signing_key=TEST_CONTEXT_KEY,
        tenant_context_key_id=TEST_CONTEXT_KEY_ID,
    )
    return PostgresMarketObservationStore(database), connection


def test_market_observation_store_uses_bounded_keyset_pagination_and_decimal_values():
    instrument_id = uuid4()
    now = datetime.now(timezone.utc)
    rows = [
        make_row(now - timedelta(hours=1), uuid4(), instrument_id),
        make_row(now - timedelta(hours=2), uuid4(), instrument_id),
        make_row(now - timedelta(hours=3), uuid4(), instrument_id),
    ]
    store, connection = make_store(rows)

    page = store.list_page(
        bearer_token="valid", tenant_id="tenant-1", now_ts=int(now.timestamp()),
        instrument_id=instrument_id, interval_code="1h",
        start_at=now - timedelta(days=1), end_at=now,
        page_size=2,
        purpose=DataUsePurpose.DISPLAY,
    )

    assert len(page.observations) == 2
    assert page.has_more is True
    assert page.next_cursor == MarketObservationCursor(rows[1][0], rows[1][1])
    assert page.observations[0].close == Decimal("1.1500000000")
    assert isinstance(page.observations[0].close, Decimal)
    query, params = connection.queries[-1]
    assert "m.quality_status='accepted'" in query
    assert "FROM nexora.data_entitlements AS e" in query
    assert "JOIN nexora.tenants AS t ON t.tenant_id = m.tenant_id" in query
    assert "e.territory_code = t.territory_code" in query
    assert "e.valid_until > to_timestamp(%s)" in query
    assert "e.retention_until > to_timestamp(%s)" in query
    assert "e.retention_until IS NULL" not in query
    assert "e.allow_storage" in query
    assert "ORDER BY observed_at DESC, observation_id DESC" in query
    assert "LIMIT %s" in query
    assert "OFFSET" not in query.upper()
    assert params[0] == "tenant-1"
    assert params[5:9] == ("display", "display", "display", "display")
    assert params[-1] == 3


def test_market_observation_store_applies_stable_cursor_and_tenant_context():
    instrument_id = uuid4()
    now = datetime.now(timezone.utc)
    rows = [make_row(now - timedelta(hours=3), uuid4(), instrument_id)]
    store, connection = make_store(rows)
    cursor = MarketObservationCursor(now - timedelta(hours=2), uuid4())

    page = store.list_page(
        bearer_token="valid", tenant_id="tenant-1", now_ts=int(now.timestamp()),
        instrument_id=instrument_id, interval_code="1h",
        start_at=now - timedelta(days=1), end_at=now,
        page_size=10, cursor=cursor,
    )

    query, params = connection.queries[-1]
    assert "(observed_at, observation_id) < (%s, %s)" in query
    assert params[-3:-1] == (cursor.observed_at, cursor.observation_id)
    assert page.has_more is False
    assert page.next_cursor is None


@pytest.mark.parametrize("page_size", [0, -1, 1001, True, 1.5])
def test_market_observation_store_rejects_unbounded_or_invalid_page_sizes(page_size):
    now = datetime.now(timezone.utc)
    store, _ = make_store([])
    with pytest.raises(ValueError):
        store.list_page(
            bearer_token="valid", tenant_id="tenant-1", now_ts=int(now.timestamp()),
            instrument_id=uuid4(), interval_code="1h",
            start_at=now - timedelta(days=1), end_at=now,
            page_size=page_size,
        )


def test_market_observation_store_rejects_naive_dates_and_out_of_range_cursor():
    now = datetime.now(timezone.utc)
    store, _ = make_store([])
    with pytest.raises(ValueError):
        store.list_page(
            bearer_token="valid", tenant_id="tenant-1", now_ts=int(now.timestamp()),
            instrument_id=uuid4(), interval_code="1h",
            start_at=now.replace(tzinfo=None), end_at=now,
        )
    with pytest.raises(ValueError):
        store.list_page(
            bearer_token="valid", tenant_id="tenant-1", now_ts=int(now.timestamp()),
            instrument_id=uuid4(), interval_code="1h",
            start_at=now - timedelta(days=1), end_at=now,
            cursor=MarketObservationCursor(now + timedelta(seconds=1), uuid4()),
        )


def test_market_observation_store_requires_market_data_read_scope():
    now = datetime.now(timezone.utc)
    store, connection = make_store([], scopes=frozenset({"portfolio:read"}))
    with pytest.raises(PermissionError, match="market_data:read"):
        store.list_page(
            bearer_token="valid", tenant_id="tenant-1", now_ts=int(now.timestamp()),
            instrument_id=uuid4(), interval_code="1h",
            start_at=now - timedelta(days=1), end_at=now,
        )
    assert not any("FROM nexora.market_observations" in query for query, _ in connection.queries)


def test_market_observation_store_rejects_invalid_entitlement_purpose():
    now = datetime.now(timezone.utc)
    store, connection = make_store([])
    with pytest.raises(TypeError):
        store.list_page(
            bearer_token="valid", tenant_id="tenant-1", now_ts=int(now.timestamp()),
            instrument_id=uuid4(), interval_code="1h",
            start_at=now - timedelta(days=1), end_at=now,
            purpose="portfolio_analysis",
        )
    assert not any("FROM nexora.market_observations" in query for query, _ in connection.queries)


class NeverRevoked:
    def register_session_and_check(self, *, issuer: str, token_id: str, subject: str, tenant_id: str, expires_at: int) -> bool:
        return False



class WriterResult:
    def __init__(self, rows=()):
        self.rows = list(rows)

    def fetchone(self):
        return self.rows[0] if self.rows else None


class WriterConnection:
    def __init__(self, function_results):
        self.function_results = list(function_results)
        self.function_calls = []
        self.function_attempts = []
        self.in_transaction = False

    @contextmanager
    def transaction(self):
        before = len(self.function_calls)
        self.in_transaction = True
        try:
            yield self
        except Exception:
            del self.function_calls[before:]
            raise
        finally:
            self.in_transaction = False

    def execute(self, query, params=()):
        assert self.in_transaction
        if "pg_backend_pid" in query:
            return WriterResult(rows=[(123, "456")])
        if "SELECT nexora.ingest_market_observation" in query:
            self.function_calls.append((query, params))
            self.function_attempts.append((query, params))
            rows = self.function_results.pop(0) if self.function_results else []
            return WriterResult(rows=rows)
        return WriterResult()


class WriterPool:
    def __init__(self, connection):
        self.connection_obj = connection

    @contextmanager
    def connection(self):
        yield self.connection_obj

    def close(self):
        pass


def make_writer(*, tenant_id, function_results, scopes=frozenset({"market_data:write"})):
    from nexora.data.postgres_store import PostgresMarketObservationWriter

    connection = WriterConnection(function_results)

    class ScopedMemberships:
        def get_membership(self, *, subject, tenant_id):
            if subject != "user-1":
                return None
            return TenantMembership(
                subject, tenant_id, frozenset({"analyst"}), scopes, True,
            )

    authentication = AuthenticationBoundary(
        verifier=Verifier(), memberships=ScopedMemberships(),
        issuer="https://issuer.example", audience="nexora-api",
        revocations=NeverRevoked(),
    )
    database = PostgresTenantDatabase(
        pool=WriterPool(connection), authentication=authentication,
        tenant_context_signing_key=TEST_CONTEXT_KEY,
        tenant_context_key_id=TEST_CONTEXT_KEY_ID,
    )
    return PostgresMarketObservationWriter(database), connection


def market_observation(*, instrument_id, source_id="licensed-feed", fetched_at=None):
    from decimal import Decimal
    from nexora.data.postgres_store import PostgresMarketObservation

    now = datetime.fromtimestamp(1_700_000_000, timezone.utc)
    return PostgresMarketObservation(
        observed_at=now - timedelta(seconds=5),
        observation_id=uuid4(),
        instrument_id=instrument_id,
        interval_code="1m",
        source_id=source_id,
        fetched_at=fetched_at or now,
        open=Decimal("1.1000000000"),
        high=Decimal("1.2000000000"),
        low=Decimal("1.0000000000"),
        close=Decimal("1.1500000000"),
        volume=Decimal("100.0000000000"),
        quality_status="accepted",
    )


def test_postgres_market_writer_uses_execute_only_database_function():
    tenant_id = str(uuid4())
    instrument_id = uuid4()
    writer, connection = make_writer(
        tenant_id=tenant_id, function_results=[[(True,)]],
    )
    count = writer.append_batch(
        (market_observation(instrument_id=instrument_id),),
        bearer_token="valid", tenant_id=tenant_id, now_ts=1_700_000_000,
    )
    assert count == 1
    assert len(connection.function_calls) == 1
    query, params = connection.function_calls[0]
    assert "nexora.ingest_market_observation" in query
    assert params[2] == instrument_id
    assert params[4] == "licensed-feed"
    assert params[6] > 0
    assert params[7] > params[6]
    assert params[8] < params[6]
    assert len(params) == 11


def test_postgres_market_writer_denies_missing_entitlement_before_insert():
    tenant_id = str(uuid4())
    writer, connection = make_writer(tenant_id=tenant_id, function_results=[[(None,)]])
    with pytest.raises(PermissionError, match="no active storage entitlement"):
        writer.append_batch(
            (market_observation(instrument_id=uuid4()),),
            bearer_token="valid", tenant_id=tenant_id, now_ts=1_700_000_000,
        )
    assert len(connection.function_attempts) == 1
    assert connection.function_calls == []


def test_postgres_market_writer_requires_dedicated_write_scope():
    tenant_id = str(uuid4())
    writer, connection = make_writer(
        tenant_id=tenant_id, function_results=[[(True,)]],
        scopes=frozenset({"market_data:read"}),
    )
    with pytest.raises(PermissionError, match="market_data:write"):
        writer.append_batch(
            (market_observation(instrument_id=uuid4()),),
            bearer_token="valid", tenant_id=tenant_id, now_ts=1_700_000_000,
        )
    assert connection.function_calls == []


def test_postgres_market_writer_batch_is_atomic_when_later_entitlement_is_missing():
    tenant_id = str(uuid4())
    writer, connection = make_writer(
        tenant_id=tenant_id, function_results=[[(True,)], [(None,)]],
    )
    observations = (
        market_observation(instrument_id=uuid4()),
        market_observation(instrument_id=uuid4()),
    )
    with pytest.raises(PermissionError, match="no active storage entitlement"):
        writer.append_batch(
            observations, bearer_token="valid", tenant_id=tenant_id,
            now_ts=1_700_000_000,
        )
    assert len(connection.function_attempts) == 2
    assert connection.function_calls == []


def test_postgres_market_writer_rejects_future_fetched_timestamp_before_database_access():
    tenant_id = str(uuid4())
    writer, connection = make_writer(
        tenant_id=tenant_id, function_results=[[(True,)]],
    )
    future = datetime.fromtimestamp(1_700_000_001, timezone.utc)
    observation = market_observation(instrument_id=uuid4(), fetched_at=future)
    with pytest.raises(ValueError, match="future"):
        writer.append_batch(
            (observation,), bearer_token="valid", tenant_id=tenant_id,
            now_ts=1_700_000_000,
        )
    assert connection.function_calls == []
