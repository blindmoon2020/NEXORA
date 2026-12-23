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


TEST_CONTEXT_KEY = bytes.fromhex("bb" * 32)
TEST_CONTEXT_KEY_ID = "paper-order-test-v1"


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
    def __init__(
        self, *, approved_hash, existing_order=None, consumed=None,
        action_scope="paper_order:create", mfa_verified_at=None,
    ):
        self.approved_hash = approved_hash
        self.mfa_verified_at = mfa_verified_at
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
        if "pg_backend_pid" in query:
            self.pending = (123, "456")
        elif "establish_tenant_context" in query:
            self.pending = None
        elif "SELECT set_config" in query:
            self.pending = None
        elif "SELECT initiator_subject" in query:
            self.pending = (
                "initiator-1", self.approved_hash, self.consumed,
                datetime.now(timezone.utc) + timedelta(minutes=5),
                self.action_scope, "mfa", self.mfa_verified_at or datetime.now(timezone.utc),
            )
        elif "SELECT halted, generation" in query:
            self.pending = (False, 0)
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


def make_store(connection, *, allow_legacy_unsigned_approval_rows=True):
    boundary = AuthenticationBoundary(
        verifier=Verifier(), memberships=Memberships(),
        issuer="https://issuer.example", audience="nexora-api",
        revocations=NeverRevoked(),
    )
    database = PostgresTenantDatabase(
        pool=Pool(connection), authentication=boundary,
        tenant_context_signing_key=TEST_CONTEXT_KEY,
        tenant_context_key_id=TEST_CONTEXT_KEY_ID,
    )
    return PostgresPaperOrderStore(
        database, allow_legacy_unsigned_approval_rows=allow_legacy_unsigned_approval_rows
    )


def test_paper_order_consumes_approval_and_inserts_inside_same_transaction():
    digest = "a" * 64
    connection = ScriptedConnection(approved_hash=digest)
    store = make_store(connection)
    order_id = store.create_approved_order(
        bearer_token="valid", tenant_id="tenant-1", now_ts=int(datetime.now(timezone.utc).timestamp()),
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


def test_paper_order_rejects_stale_mfa_evidence():
    now = datetime.now(timezone.utc)
    connection = ScriptedConnection(
        approved_hash="a" * 64,
        mfa_verified_at=now - timedelta(minutes=10),
    )
    store = make_store(connection)
    with pytest.raises(ApprovalRejected, match="stale"):
        store.create_approved_order(
            bearer_token="valid", tenant_id="tenant-1",
            now_ts=int(now.timestamp()),
            approval_id=uuid4(), portfolio_id=uuid4(), instrument_id=uuid4(),
            idempotency_key="idempotency-stale-mfa", decision_hash="a" * 64,
            side="buy", quantity=Decimal("1"),
        )
    assert connection.rolled_back
    assert not any("INSERT INTO nexora.paper_orders" in q for q, _ in connection.queries)


def test_paper_order_rejects_future_mfa_evidence():
    now = datetime.now(timezone.utc)
    connection = ScriptedConnection(
        approved_hash="a" * 64,
        mfa_verified_at=now + timedelta(minutes=2),
    )
    store = make_store(connection)
    with pytest.raises(ApprovalRejected, match="future"):
        store.create_approved_order(
            bearer_token="valid", tenant_id="tenant-1",
            now_ts=int(now.timestamp()),
            approval_id=uuid4(), portfolio_id=uuid4(), instrument_id=uuid4(),
            idempotency_key="idempotency-future-mfa", decision_hash="a" * 64,
            side="buy", quantity=Decimal("1"),
        )
    assert connection.rolled_back


def test_paper_order_rejects_naive_mfa_timestamp():
    now = datetime.now(timezone.utc)
    connection = ScriptedConnection(
        approved_hash="a" * 64,
        mfa_verified_at=now.replace(tzinfo=None),
    )
    store = make_store(connection)
    with pytest.raises(ApprovalRejected, match="timezone-aware"):
        store.create_approved_order(
            bearer_token="valid", tenant_id="tenant-1",
            now_ts=int(now.timestamp()),
            approval_id=uuid4(), portfolio_id=uuid4(), instrument_id=uuid4(),
            idempotency_key="idempotency-naive-mfa", decision_hash="a" * 64,
            side="buy", quantity=Decimal("1"),
        )
    assert connection.rolled_back


@pytest.mark.parametrize(
    "kwargs",
    [
        {"maximum_mfa_age_seconds": 0},
        {"maximum_mfa_age_seconds": True},
        {"clock_skew_seconds": -1},
        {"clock_skew_seconds": False},
    ],
)
def test_paper_order_store_rejects_invalid_mfa_freshness_policy(kwargs):
    connection = ScriptedConnection(approved_hash="a" * 64)
    boundary = AuthenticationBoundary(
        verifier=Verifier(), memberships=Memberships(),
        issuer="https://issuer.example", audience="nexora-api",
        revocations=NeverRevoked(),
    )
    database = PostgresTenantDatabase(
        pool=Pool(connection), authentication=boundary,
        tenant_context_signing_key=TEST_CONTEXT_KEY,
        tenant_context_key_id=TEST_CONTEXT_KEY_ID,
    )
    with pytest.raises(ValueError):
        PostgresPaperOrderStore(database, **kwargs)


def test_idempotent_retry_returns_existing_order_even_after_mfa_freshness_window():
    now = datetime.now(timezone.utc)
    digest = "a" * 64
    approval_id, portfolio_id, instrument_id, order_id = (uuid4() for _ in range(4))
    existing = (
        order_id, approval_id, portfolio_id, instrument_id,
        digest, "buy", Decimal("1.000000000000"),
    )
    connection = ScriptedConnection(
        approved_hash=digest,
        existing_order=existing,
        consumed=now,
        mfa_verified_at=now - timedelta(minutes=10),
    )
    store = make_store(connection)
    result = store.create_approved_order(
        bearer_token="valid", tenant_id="tenant-1", now_ts=int(now.timestamp()),
        approval_id=approval_id, portfolio_id=portfolio_id, instrument_id=instrument_id,
        idempotency_key="idempotency-old-mfa", decision_hash=digest,
        side="buy", quantity=Decimal("1.000000000000"),
    )
    assert result == order_id
    assert not any("UPDATE nexora.human_approvals" in q for q, _ in connection.queries)
    assert not any("INSERT INTO nexora.paper_orders" in q for q, _ in connection.queries)


class AccountingConnection:
    def __init__(self):
        self.pending = None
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
            self.pending = (123, "456")
        elif "establish_tenant_context" in query or "SELECT set_config" in query:
            self.pending = None
        elif "INSERT INTO nexora.paper_accounting_accounts" in query:
            self.pending = (params[1],)
        elif "INSERT INTO nexora.audit_events" in query:
            self.pending = None
        elif "SELECT base_currency,cash_base" in query:
            self.pending = ("USD", Decimal("10000"))
        elif "SELECT nexora.initialize_paper_account" in query:
            self.pending = (True,)
        elif "SELECT nexora.record_paper_fill_and_accounting" in query:
            self.pending = (params[0],)
        elif "SELECT nexora.verify_paper_accounting_audit" in query:
            self.pending = (True,)
        else:
            raise AssertionError(f"unexpected accounting SQL: {query}")
        return self

    def fetchone(self):
        return self.pending


class AccountingMemberships:
    def __init__(self, scopes):
        self.scopes = frozenset(scopes)

    def get_membership(self, *, subject, tenant_id):
        return TenantMembership(
            subject=subject, tenant_id=tenant_id,
            roles=frozenset({"portfolio_manager"}),
            scopes=self.scopes, active=True,
        )


def make_accounting_store(connection, scopes):
    boundary = AuthenticationBoundary(
        verifier=Verifier(), memberships=AccountingMemberships(scopes),
        issuer="https://issuer.example", audience="nexora-api",
        revocations=NeverRevoked(),
    )
    database = PostgresTenantDatabase(
        pool=Pool(connection), authentication=boundary,
        tenant_context_signing_key=TEST_CONTEXT_KEY,
        tenant_context_key_id=TEST_CONTEXT_KEY_ID,
    )
    return PostgresPaperOrderStore(database, allow_legacy_unsigned_approval_rows=True)


def test_postgres_paper_accounting_store_uses_authenticated_scopes_and_atomic_function():
    from decimal import Decimal

    connection = AccountingConnection()
    store = make_accounting_store(
        connection,
        {"paper_order:create", "paper_order:fill", "paper_account:initialize", "paper_accounting:audit:read"},
    )
    portfolio_id, fill_id, order_id = uuid4(), uuid4(), uuid4()
    store.initialize_paper_account(
        bearer_token="valid", tenant_id="tenant-1", now_ts=1000,
        portfolio_id=portfolio_id, base_currency="USD",
        initial_cash_base=Decimal("10000"),
    )
    executed_at = datetime.now(timezone.utc)
    result = store.record_paper_fill_and_accounting(
        bearer_token="valid", tenant_id="tenant-1", now_ts=1000,
        fill_id=fill_id, order_id=order_id,
        execution_price=Decimal("100"), executed_quantity=Decimal("1"),
        fee_amount=Decimal("1"), fee_currency="EUR",
        executed_at=executed_at, contract_multiplier=Decimal("1"),
        price_fx_to_base=Decimal("1.2"), fee_fx_to_base=Decimal("1.2"),
    )
    assert result == fill_id
    assert any("nexora.initialize_paper_account" in query for query, _ in connection.queries)
    assert store.verify_paper_accounting_audit(
        bearer_token="valid", tenant_id="tenant-1", now_ts=1000,
        portfolio_id=portfolio_id,
    ) is True
    assert any("nexora.record_paper_fill_and_accounting" in query for query, _ in connection.queries)


def test_postgres_paper_accounting_store_rejects_missing_scope_and_invalid_decimal():
    from decimal import Decimal

    connection = AccountingConnection()
    store = make_accounting_store(connection, {"paper_order:create"})
    with pytest.raises(PermissionError, match="paper_order:fill"):
        store.record_paper_fill_and_accounting(
            bearer_token="valid", tenant_id="tenant-1", now_ts=1000,
            fill_id=uuid4(), order_id=uuid4(),
            execution_price=Decimal("100"), executed_quantity=Decimal("1"),
            fee_amount=Decimal("0"), fee_currency="EUR",
            executed_at=datetime.now(timezone.utc),
            contract_multiplier=Decimal("1"), price_fx_to_base=Decimal("1"),
            fee_fx_to_base=Decimal("1"),
        )
    with pytest.raises(ValueError, match="execution_price"):
        store.record_paper_fill_and_accounting(
            bearer_token="valid", tenant_id="tenant-1", now_ts=1000,
            fill_id=uuid4(), order_id=uuid4(),
            execution_price=Decimal("NaN"), executed_quantity=Decimal("1"),
            fee_amount=Decimal("0"), fee_currency="EUR",
            executed_at=datetime.now(timezone.utc),
            contract_multiplier=Decimal("1"), price_fx_to_base=Decimal("1"),
            fee_fx_to_base=Decimal("1"),
        )
    assert not any("nexora.record_paper_fill_and_accounting" in query for query, _ in connection.queries)


def test_unsigned_approval_rows_are_rejected_by_default():
    connection = ScriptedConnection(approved_hash="a" * 64)
    store = make_store(connection, allow_legacy_unsigned_approval_rows=False)
    with pytest.raises(ApprovalRejected, match="verified signed approval evidence is required"):
        store.create_approved_order(
            bearer_token="valid", tenant_id="tenant-1", now_ts=1000,
            approval_id=uuid4(), portfolio_id=uuid4(), instrument_id=uuid4(),
            idempotency_key="idempotency-no-unsigned", decision_hash="a" * 64,
            side="buy", quantity=Decimal("1"),
        )
    assert connection.queries == []


class NeverRevoked:
    def register_session_and_check(self, *, issuer: str, token_id: str, subject: str, tenant_id: str, expires_at: int) -> bool:
        return False
