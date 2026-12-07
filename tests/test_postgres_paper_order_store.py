from contextlib import contextmanager
from datetime import datetime, timezone, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest

from nexora.execution.postgres_store import ApprovalRejected, PostgresPaperOrderStore
from nexora.security.identity import (
    AuthenticationBoundary, TenantMembership, VerifiedTokenClaims,
)
from nexora.storage.postgres import PostgresTenantDatabase


class Verifier:
    def verify(self, token, *, issuer, audience, now_ts):
        return VerifiedTokenClaims(
            subject="initiator-1", issuer=issuer, audiences=(audience,),
            issued_at=now_ts - 1, not_before=now_ts - 1,
            expires_at=now_ts + 600, token_id="token-1",
        )


class Memberships:
    def get_membership(self, *, subject, tenant_id):
        return TenantMembership(
            subject=subject, tenant_id=tenant_id,
            roles=frozenset({"portfolio_manager"}),
            scopes=frozenset({"paper_order:create"}), active=True,
        )


class ScriptedConnection:
    def __init__(self, *, approved_hash, existing_order=None, consumed=None, action_scope="paper_order:create"):
        self.approved_hash = approved_hash
        self.existing_order = existing_order
        self.consumed = consumed
        self.action_scope = action_scope
        self.pending = None
        self.queries = []
        self.in_transaction = False
        self.committed = False
        self.rolled_back = False

    @contextmanager
    def transaction(self):
        self.in_transaction = True
        try:
            yield self
        except Exception:
            self.rolled_back = True
            raise
        else:
            self.committed = True
        finally:
            self.in_transaction = False

    def execute(self, query, params=()):
        assert self.in_transaction
        self.queries.append((query, params))
        if "SELECT set_config" in query:
            self.pending = None
        elif "SELECT initiator_subject" in query:
            self.pending = (
                "initiator-1", self.approved_hash, self.consumed,
                datetime.now(timezone.utc) + timedelta(minutes=5),
                self.action_scope, "mfa", datetime.now(timezone.utc),
            )
        elif "SELECT order_id, approval_id" in query:
            self.pending = self.existing_order
        elif "UPDATE nexora.human_approvals" in query:
            self.pending = (params[1],)
        elif "INSERT INTO nexora.paper_orders" in query:
            self.pending = (uuid4(),)
        else:
            raise AssertionError(f"unexpected SQL: {query}")
        return self

    def fetchone(self):
        return self.pending


class Pool:
    def __init__(self, connection):
        self.conn = connection

    @contextmanager
    def connection(self):
        yield self.conn

    def close(self):
        pass


def make_store(connection):
    boundary = AuthenticationBoundary(
        verifier=Verifier(), memberships=Memberships(),
        issuer="https://issuer.example", audience="nexora-api",
    )
    database = PostgresTenantDatabase(pool=Pool(connection), authentication=boundary)
    return PostgresPaperOrderStore(database)


def test_paper_order_consumes_approval_and_inserts_inside_same_transaction():
    digest = "a" * 64
    connection = ScriptedConnection(approved_hash=digest)
    store = make_store(connection)
    order_id = store.create_approved_order(
        bearer_token="valid", tenant_id="tenant-1", now_ts=1000,
        approval_id=uuid4(), portfolio_id=uuid4(), instrument_id=uuid4(),
        idempotency_key="idempotency-0001", decision_hash=digest,
        side="buy", quantity=Decimal("1.250000000000"),
    )
    assert isinstance(order_id, type(uuid4()))
    assert connection.committed
    assert not connection.rolled_back
    assert any("UPDATE nexora.human_approvals" in q for q, _ in connection.queries)
    assert any("INSERT INTO nexora.paper_orders" in q for q, _ in connection.queries)


def test_paper_order_rejects_approval_decision_hash_mismatch():
    connection = ScriptedConnection(approved_hash="b" * 64)
    store = make_store(connection)
    with pytest.raises(ApprovalRejected):
        store.create_approved_order(
            bearer_token="valid", tenant_id="tenant-1", now_ts=1000,
            approval_id=uuid4(), portfolio_id=uuid4(), instrument_id=uuid4(),
            idempotency_key="idempotency-0002", decision_hash="a" * 64,
            side="buy", quantity=Decimal("1"),
        )
    assert connection.rolled_back
    assert not any("INSERT INTO nexora.paper_orders" in q for q, _ in connection.queries)


def test_paper_order_rejects_approval_for_wrong_action_scope():
    connection = ScriptedConnection(
        approved_hash="a" * 64, action_scope="portfolio:rebalance"
    )
    store = make_store(connection)
    with pytest.raises(ApprovalRejected):
        store.create_approved_order(
            bearer_token="valid", tenant_id="tenant-1", now_ts=1000,
            approval_id=uuid4(), portfolio_id=uuid4(), instrument_id=uuid4(),
            idempotency_key="idempotency-0003", decision_hash="a" * 64,
            side="buy", quantity=Decimal("1"),
        )
    assert connection.rolled_back


def test_paper_order_rejects_quantity_beyond_database_precision():
    connection = ScriptedConnection(approved_hash="a" * 64)
    store = make_store(connection)
    with pytest.raises(ValueError):
        store.create_approved_order(
            bearer_token="valid", tenant_id="tenant-1", now_ts=1000,
            approval_id=uuid4(), portfolio_id=uuid4(), instrument_id=uuid4(),
            idempotency_key="idempotency-0004", decision_hash="a" * 64,
            side="buy", quantity=Decimal("0.0000000000001"),
        )
