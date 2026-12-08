from __future__ import annotations

import sqlite3

import pytest

from nexora.execution.accounting import AccountingFill
from nexora.execution.orders import Fill, Order, OrderStatus
from nexora.execution.sqlite_ledger import SQLitePaperLedger


def make_pair(*, fill_id="fill-1", fee=2.0, quantity=4.0, timestamp=101):
    order_fill = Fill(
        fill_id=fill_id, order_id="order-1", symbol="EURUSD",
        side="buy", quantity=quantity, price=1.1, timestamp=timestamp,
    )
    accounting_fill = AccountingFill(
        fill_id=fill_id, symbol="EURUSD", side="buy", quantity=quantity,
        price=1.1, fee=fee, currency="USD", contract_multiplier=1.0,
        fx_to_base=1.0, timestamp=timestamp,
    )
    return order_fill, accounting_fill


def make_ledger(tmp_path):
    ledger = SQLitePaperLedger(tmp_path / "paper.db", initial_cash_base=10_000)
    ledger.create_order(Order("order-1", "EURUSD", "buy", 10, 100))
    return ledger


def test_fill_order_and_accounting_commit_atomically(tmp_path):
    ledger = make_ledger(tmp_path)
    order_fill, accounting_fill = make_pair()
    order, state = ledger.apply_fill_and_accounting(order_fill, accounting_fill)

    assert order.status is OrderStatus.PARTIALLY_FILLED
    assert order.filled_quantity == 4
    assert state.cash_base == pytest.approx(9_993.6)
    assert state.positions[0].quantity == 4
    assert ledger.fill_count("order-1") == 1
    assert ledger.accounting_fill_count() == 1
    assert ledger.accounting_audit_count() == 1
    assert ledger.accounting_state() == state


def test_duplicate_fill_is_idempotent_across_order_and_accounting(tmp_path):
    ledger = make_ledger(tmp_path)
    pair = make_pair()
    first = ledger.apply_fill_and_accounting(*pair)
    second = ledger.apply_fill_and_accounting(*pair)

    assert second == first
    assert ledger.fill_count("order-1") == 1
    assert ledger.accounting_fill_count() == 1
    assert ledger.accounting_audit_count() == 1


def test_conflicting_duplicate_or_mismatched_economic_fill_is_rejected(tmp_path):
    ledger = make_ledger(tmp_path)
    order_fill, accounting_fill = make_pair()
    ledger.apply_fill_and_accounting(order_fill, accounting_fill)

    with pytest.raises(ValueError, match="conflicting duplicate"):
        ledger.apply_fill_and_accounting(
            order_fill, make_pair(fee=3.0)[1]
        )

    with pytest.raises(ValueError, match="same event"):
        ledger.apply_fill_and_accounting(
            order_fill, make_pair(fill_id="different-id")[1]
        )


def test_accounting_failure_rolls_back_order_fill_and_audit(tmp_path):
    ledger = make_ledger(tmp_path)
    order_fill, accounting_fill = make_pair()
    with ledger._connect() as db:
        db.execute("""
            CREATE TRIGGER fail_accounting_audit
            BEFORE INSERT ON paper_accounting_audit
            BEGIN SELECT RAISE(ABORT, 'simulated audit storage failure'); END
        """)

    with pytest.raises(sqlite3.IntegrityError, match="simulated audit storage failure"):
        ledger.apply_fill_and_accounting(order_fill, accounting_fill)

    assert ledger.get_order("order-1").status is OrderStatus.PENDING
    assert ledger.fill_count("order-1") == 0
    assert ledger.accounting_fill_count() == 0
    assert ledger.accounting_audit_count() == 0
    assert ledger.accounting_state().cash_base == 10_000


def test_unknown_order_and_invalid_accounting_fill_fail_closed(tmp_path):
    ledger = SQLitePaperLedger(tmp_path / "paper.db", initial_cash_base=10_000)
    order_fill, accounting_fill = make_pair()
    with pytest.raises(ValueError, match="unknown paper order"):
        ledger.apply_fill_and_accounting(order_fill, accounting_fill)


def test_accounting_survives_ledger_restart(tmp_path):
    database = tmp_path / "paper.db"
    ledger = SQLitePaperLedger(database, initial_cash_base=10_000)
    ledger.create_order(Order("order-1", "EURUSD", "buy", 10, 100))
    pair = make_pair()
    ledger.apply_fill_and_accounting(*pair)

    reopened = SQLitePaperLedger(database, initial_cash_base=0)
    assert reopened.accounting_state().cash_base == pytest.approx(9_993.6)
    assert reopened.get_order("order-1").filled_quantity == 4
    assert reopened.accounting_audit_count() == 1


def test_concurrent_duplicate_fill_is_applied_once(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    database = tmp_path / "paper.db"
    ledger = SQLitePaperLedger(database, initial_cash_base=10_000)
    ledger.create_order(Order("order-1", "EURUSD", "buy", 10, 100))
    pair = make_pair()

    def apply_once():
        worker = SQLitePaperLedger(database, initial_cash_base=0)
        return worker.apply_fill_and_accounting(*pair)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: apply_once(), range(2)))

    assert results[0] == results[1]
    reopened = SQLitePaperLedger(database, initial_cash_base=0)
    assert reopened.fill_count("order-1") == 1
    assert reopened.accounting_fill_count() == 1
    assert reopened.accounting_audit_count() == 1
    assert reopened.accounting_state().cash_base == pytest.approx(9_993.6)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("quantity", True),
        ("price", True),
        ("fee", True),
        ("contract_multiplier", True),
        ("fx_to_base", True),
    ],
)
def test_accounting_fill_rejects_boolean_numeric_fields(tmp_path, field, value):
    ledger = make_ledger(tmp_path)
    order_fill, accounting_fill = make_pair()
    changed = accounting_fill.__class__(
        **{**accounting_fill.__dict__, field: value}
    )
    with pytest.raises(ValueError, match="boolean|numeric|positive|fee"):
        ledger.apply_fill_and_accounting(order_fill, changed)
    assert ledger.get_order("order-1").filled_quantity == 0
    assert ledger.fill_count("order-1") == 0
    assert ledger.accounting_fill_count() == 0
    assert ledger.accounting_audit_count() == 0
