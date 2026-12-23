from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from nexora.portfolio.postgres_store import PortfolioCursor, PostgresPortfolioStore
from nexora.security.identity import (
    AuthenticationBoundary, TenantMembership, VerifiedTokenClaims,
)
from nexora.storage.postgres import PostgresTenantDatabase


TEST_CONTEXT_KEY = bytes.fromhex("aa" * 32)
TEST_CONTEXT_KEY_ID = "portfolio-test-v1"


class Verifier:
    def verify(self, token, *, issuer, audience, now_ts):
        assert token == "valid"
        return VerifiedTokenClaims(
            subject="user-1", issuer=issuer, audiences=(audience,),
            issued_at=now_ts - 1, not_before=now_ts - 1,
            expires_at=now_ts + 300, token_id="portfolio-page-token",
        )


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
        return self

    def fetchall(self):
        return self.rows

    def fetchone(self):
        return (123, "456")


class Pool:
    def __init__(self, connection):
        self.conn = connection

    @contextmanager
    def connection(self):
        yield self.conn

    def close(self):
        pass


def make_store(rows, *, scopes=frozenset({"portfolio:read"})):
    connection = Connection(rows)

    class Memberships:
        def get_membership(self, *, subject, tenant_id):
            if subject != "user-1" or tenant_id != "tenant-a":
                return None
            return TenantMembership(subject, tenant_id, frozenset({"analyst"}), scopes, True)

    authentication = AuthenticationBoundary(
        verifier=Verifier(), memberships=Memberships(),
        issuer="https://issuer.example", audience="nexora-api",
        revocations=NeverRevoked(),
    )
    database = PostgresTenantDatabase(
        pool=Pool(connection), authentication=authentication,
        tenant_context_signing_key=TEST_CONTEXT_KEY,
        tenant_context_key_id=TEST_CONTEXT_KEY_ID,
    )
    return PostgresPortfolioStore(database), connection


def test_portfolio_store_uses_bounded_stable_keyset_pagination():
    now = datetime.now(timezone.utc)
    rows = [
        (uuid4(), "Portfolio A", "EUR", 1, now, now - timedelta(minutes=1)),
        (uuid4(), "Portfolio B", "USD", 2, now, now - timedelta(minutes=2)),
        (uuid4(), "Portfolio C", "GBP", 1, now, now - timedelta(minutes=3)),
    ]
    store, connection = make_store(rows)
    page = store.list_page(
        bearer_token="valid", tenant_id="tenant-a",
        now_ts=int(now.timestamp()), page_size=2,
    )
    assert len(page.portfolios) == 2
    assert page.has_more is True
    assert page.next_cursor == PortfolioCursor(rows[1][5], rows[1][0])
    query, params = connection.queries[-1]
    assert "ORDER BY updated_at DESC, portfolio_id DESC" in query
    assert "LIMIT %s" in query and "OFFSET" not in query.upper()
    assert params == ("tenant-a", 3)


def test_portfolio_store_binds_cursor_and_requires_read_scope():
    now = datetime.now(timezone.utc)
    cursor = PortfolioCursor(now - timedelta(minutes=1), uuid4())
    store, connection = make_store([])
    page = store.list_page(
        bearer_token="valid", tenant_id="tenant-a",
        now_ts=int(now.timestamp()), cursor=cursor,
    )
    query, params = connection.queries[-1]
    assert "(updated_at, portfolio_id) < (%s, %s)" in query
    assert params[1:3] == (cursor.updated_at, cursor.portfolio_id)
    assert page.portfolios == ()

    denied, denied_connection = make_store([], scopes=frozenset({"market_data:read"}))
    with pytest.raises(PermissionError, match="portfolio:read"):
        denied.list_page(
            bearer_token="valid", tenant_id="tenant-a",
            now_ts=int(now.timestamp()),
        )
    assert not any("FROM nexora.portfolios" in query for query, _ in denied_connection.queries)


@pytest.mark.parametrize("page_size", [0, -1, 101, True, 1.5])
def test_portfolio_store_rejects_unbounded_page_sizes(page_size):
    now = datetime.now(timezone.utc)
    store, _ = make_store([])
    with pytest.raises(ValueError):
        store.list_page(
            bearer_token="valid", tenant_id="tenant-a",
            now_ts=int(now.timestamp()), page_size=page_size,
        )


def test_portfolio_cursor_rejects_naive_datetime():
    with pytest.raises(ValueError):
        PortfolioCursor(datetime.now(), uuid4())


class NeverRevoked:
    def register_session_and_check(self, *, issuer: str, token_id: str, subject: str, tenant_id: str, expires_at: int) -> bool:
        return False
