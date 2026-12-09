from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import sqlite3

import pytest

from nexora.execution.accounting import AccountingFill
from nexora.execution.orders import Fill, Order
from nexora.execution.sqlite_ledger import SQLitePaperLedger


def seed(ledger: SQLitePaperLedger) -> tuple[Fill, AccountingFill]:
    ledger.create_order(Order("order-1", "EURUSD", "buy", 10.0, 100))
    fill = Fill("fill-1", "order-1", "EURUSD", "buy", 2.0, 1.1, 101)
    accounting = AccountingFill(
        fill_id="fill-1", symbol="EURUSD", side="buy", quantity=2.0,
        price=1.1, fee=0.2, currency="EUR", contract_multiplier=1.0,
        fx_to_base=1.08, timestamp=101,
    )
    return fill, accounting


def test_concurrent_duplicate_fill_is_applied_exactly_once(tmp_path):
    path = tmp_path / "concurrent-ledger.db"
    first = SQLitePaperLedger(path, initial_cash_base=10_000)
    second = SQLitePaperLedger(path, initial_cash_base=10_000)
    fill, accounting = seed(first)

    def apply(ledger):
        return ledger.apply_fill_and_accounting(fill, accounting)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(apply, (first, second)))

    assert results[0] == results[1]
    order = first.get_order("order-1")
    assert order is not None
    assert order.filled_quantity == pytest.approx(2.0)
    assert order.fill_ids == ("fill-1",)
    assert first.fill_count("order-1") == 1
    assert first.accounting_fill_count() == 1
    assert first.accounting_audit_count() == 1
    assert first.verify_audit_chain()


def test_crash_between_fill_and_audit_insert_rolls_back_everything(tmp_path):
    ledger = SQLitePaperLedger(tmp_path / "crash-recovery.db", initial_cash_base=10_000)
    fill, accounting = seed(ledger)
    before = ledger.accounting_state()

    with ledger._connect() as db:
        db.execute("""
            CREATE TRIGGER inject_audit_failure
            BEFORE INSERT ON paper_accounting_audit
            BEGIN SELECT RAISE(ABORT, 'simulated process crash before audit commit'); END
        """)

    with pytest.raises(sqlite3.IntegrityError, match="simulated process crash"):
        ledger.apply_fill_and_accounting(fill, accounting)

    order_after_failure = ledger.get_order("order-1")
    assert order_after_failure is not None
    assert order_after_failure.filled_quantity == 0
    assert order_after_failure.fill_ids == ()
    assert ledger.fill_count("order-1") == 0
    assert ledger.accounting_fill_count() == 0
    assert ledger.accounting_audit_count() == 0
    assert ledger.accounting_state() == before

    with ledger._connect() as db:
        db.execute("DROP TRIGGER inject_audit_failure")

    recovered_order, recovered_state = ledger.apply_fill_and_accounting(fill, accounting)
    assert recovered_order.filled_quantity == pytest.approx(2.0)
    assert recovered_order.fill_ids == ("fill-1",)
    assert recovered_state == ledger.accounting_state()
    assert ledger.fill_count("order-1") == 1
    assert ledger.accounting_fill_count() == 1
    assert ledger.accounting_audit_count() == 1
    assert ledger.verify_audit_chain()


def test_conflicting_duplicate_fill_after_restart_is_rejected_without_mutation(tmp_path):
    path = tmp_path / "conflicting-replay.db"
    ledger = SQLitePaperLedger(path, initial_cash_base=10_000)
    fill, accounting = seed(ledger)
    ledger.apply_fill_and_accounting(fill, accounting)

    reopened = SQLitePaperLedger(path, initial_cash_base=0)
    before_state = reopened.accounting_state()
    conflicting_fill = Fill(
        "fill-1", "order-1", "EURUSD", "buy", 3.0, 1.1, 101
    )
    conflicting_accounting = AccountingFill(
        fill_id="fill-1", symbol="EURUSD", side="buy", quantity=3.0,
        price=1.1, fee=0.2, currency="EUR", contract_multiplier=1.0,
        fx_to_base=1.08, timestamp=101,
    )
    with pytest.raises(ValueError, match="conflicting duplicate"):
        reopened.apply_fill_and_accounting(conflicting_fill, conflicting_accounting)

    assert reopened.accounting_state() == before_state
    assert reopened.fill_count("order-1") == 1
    assert reopened.accounting_fill_count() == 1
    assert reopened.accounting_audit_count() == 1
    assert reopened.verify_audit_chain()
