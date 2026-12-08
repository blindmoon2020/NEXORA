from __future__ import annotations

import json
import sqlite3

import pytest

from nexora.execution.accounting import AccountingFill
from nexora.execution.orders import Fill, Order, apply_fill as apply_order_fill
from nexora.execution.sqlite_ledger import SQLitePaperLedger


def _legacy_pair():
    order_fill = Fill("legacy-fill", "legacy-order", "EURUSD", "buy", 2, 100, 11)
    accounting_fill = AccountingFill(
        "legacy-fill", "EURUSD", "buy", 2, 100, 1, "USD", 1, 1, 11
    )
    return order_fill, accounting_fill


def _make_legacy_ledger(tmp_path):
    ledger = SQLitePaperLedger(tmp_path / "legacy.sqlite", initial_cash_base=1_000)
    ledger.create_order(Order("legacy-order", "EURUSD", "buy", 5, 10))
    order_fill, accounting_fill = _legacy_pair()
    updated = apply_order_fill(ledger.get_order("legacy-order"), order_fill)
    order_payload = json.dumps({
        "order_id": order_fill.order_id, "symbol": order_fill.symbol,
        "side": order_fill.side, "quantity": order_fill.quantity,
        "price": order_fill.price, "timestamp": order_fill.timestamp,
    }, sort_keys=True, allow_nan=False)
    with ledger._connect() as db:
        db.execute(
            "UPDATE paper_orders SET payload=? WHERE order_id=?",
            (ledger._encode_order(updated), order_fill.order_id),
        )
        db.execute(
            "INSERT INTO paper_fills(fill_id,order_id,payload) VALUES(?,?,?)",
            (order_fill.fill_id, order_fill.order_id, order_payload),
        )
    return ledger, order_fill, accounting_fill


def test_legacy_fill_blocks_new_execution_until_reviewed_reconciliation(tmp_path):
    ledger, legacy_fill, accounting_fill = _make_legacy_ledger(tmp_path)
    assert ledger.legacy_unaccounted_fill_count() == 1
    next_fill = Fill("next-fill", "legacy-order", "EURUSD", "buy", 1, 101, 12)
    next_accounting = AccountingFill(
        "next-fill", "EURUSD", "buy", 1, 101, 0, "USD", 1, 1, 12
    )
    with pytest.raises(RuntimeError, match="legacy paper fills lack accounting evidence"):
        ledger.apply_fill_and_accounting(next_fill, next_accounting)

    state = ledger.record_legacy_fill_accounting(
        legacy_fill, accounting_fill, reviewed_by="independent-reviewer",
        reason="matched to retained paper execution record",
    )
    assert state.cash_base == pytest.approx(799)
    assert ledger.legacy_unaccounted_fill_count() == 0
    assert ledger.verify_audit_chain()

    updated_order, updated_state = ledger.apply_fill_and_accounting(
        next_fill, next_accounting
    )
    assert updated_order.filled_quantity == 3
    assert updated_state.cash_base == pytest.approx(698)
    assert ledger.verify_audit_chain()


def test_legacy_reconciliation_rejects_mismatched_event_and_missing_review_fields(tmp_path):
    ledger, legacy_fill, accounting_fill = _make_legacy_ledger(tmp_path)
    wrong = AccountingFill(
        accounting_fill.fill_id, accounting_fill.symbol, accounting_fill.side,
        accounting_fill.quantity, accounting_fill.price + 1, accounting_fill.fee,
        accounting_fill.currency, accounting_fill.contract_multiplier,
        accounting_fill.fx_to_base, accounting_fill.timestamp,
    )
    with pytest.raises(ValueError, match="same event"):
        ledger.record_legacy_fill_accounting(
            legacy_fill, wrong, reviewed_by="reviewer", reason="mismatch"
        )
    with pytest.raises(ValueError, match="reviewed_by"):
        ledger.record_legacy_fill_accounting(
            legacy_fill, accounting_fill, reviewed_by=" ", reason="reviewed"
        )
    with pytest.raises(ValueError, match="reason"):
        ledger.record_legacy_fill_accounting(
            legacy_fill, accounting_fill, reviewed_by="reviewer", reason=""
        )
    assert ledger.legacy_unaccounted_fill_count() == 1
    assert ledger.accounting_fill_count() == 0


def test_audit_chain_tampering_is_detected_and_blocks_following_fill(tmp_path):
    ledger = SQLitePaperLedger(tmp_path / "paper.sqlite", initial_cash_base=1_000)
    ledger.create_order(Order("o1", "EURUSD", "buy", 2, 10))
    first = Fill("f1", "o1", "EURUSD", "buy", 1, 100, 11)
    first_accounting = AccountingFill("f1", "EURUSD", "buy", 1, 100, 0, "USD", 1, 1, 11)
    ledger.apply_fill_and_accounting(first, first_accounting)
    assert ledger.verify_audit_chain()
    with ledger._connect() as db:
        db.execute("DROP TRIGGER paper_accounting_audit_no_update")
        db.execute("UPDATE paper_accounting_audit SET payload='{}' WHERE fill_id='f1'")

    second = Fill("f2", "o1", "EURUSD", "buy", 1, 101, 12)
    second_accounting = AccountingFill("f2", "EURUSD", "buy", 1, 101, 0, "USD", 1, 1, 12)
    with pytest.raises(RuntimeError, match="audit chain is invalid"):
        ledger.apply_fill_and_accounting(second, second_accounting)
    assert not ledger.verify_audit_chain()
    assert ledger.get_order("o1").filled_quantity == 1
    assert ledger.fill_count("o1") == 1


def test_fill_and_audit_evidence_are_append_only(tmp_path):
    ledger = SQLitePaperLedger(tmp_path / "paper.sqlite", initial_cash_base=1_000)
    ledger.create_order(Order("o1", "EURUSD", "buy", 1, 10))
    fill = Fill("f1", "o1", "EURUSD", "buy", 1, 100, 11)
    accounting = AccountingFill("f1", "EURUSD", "buy", 1, 100, 0, "USD", 1, 1, 11)
    ledger.apply_fill_and_accounting(fill, accounting)
    with ledger._connect() as db:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            db.execute("UPDATE paper_accounting_audit SET payload='{}' WHERE fill_id='f1'")
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            db.execute("DELETE FROM paper_accounting_audit WHERE fill_id='f1'")
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            db.execute("UPDATE paper_accounting_fills SET payload='{}' WHERE fill_id='f1'")
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            db.execute("DELETE FROM paper_fills WHERE fill_id='f1'")
    assert ledger.verify_audit_chain()


def test_backup_restore_preserves_order_accounting_and_audit_chain(tmp_path):
    live = SQLitePaperLedger(tmp_path / "live.sqlite", initial_cash_base=1_000)
    live.create_order(Order("o1", "EURUSD", "buy", 2, 10))
    fill = Fill("f1", "o1", "EURUSD", "buy", 1, 100, 11)
    accounting = AccountingFill("f1", "EURUSD", "buy", 1, 100, 2, "USD", 1, 1, 11)
    live.apply_fill_and_accounting(fill, accounting)
    backup_path = tmp_path / "backup.sqlite"
    assert live.backup_to(backup_path) == str(backup_path)
    restored = SQLitePaperLedger(backup_path, initial_cash_base=0)
    assert restored.get_order("o1").filled_quantity == 1
    assert restored.accounting_state().cash_base == pytest.approx(898)
    assert restored.accounting_fill_count() == 1
    assert restored.accounting_audit_count() == 1
    assert restored.verify_audit_chain()
    with pytest.raises(FileExistsError):
        live.backup_to(backup_path)


def test_backup_refuses_corrupt_audit_evidence(tmp_path):
    ledger = SQLitePaperLedger(tmp_path / "live.sqlite", initial_cash_base=1_000)
    ledger.create_order(Order("o1", "EURUSD", "buy", 1, 10))
    fill = Fill("f1", "o1", "EURUSD", "buy", 1, 100, 11)
    accounting = AccountingFill("f1", "EURUSD", "buy", 1, 100, 0, "USD", 1, 1, 11)
    ledger.apply_fill_and_accounting(fill, accounting)
    with ledger._connect() as db:
        db.execute("DROP TRIGGER paper_accounting_audit_no_update")
        db.execute("UPDATE paper_accounting_audit SET payload='{}' WHERE fill_id='f1'")
    destination = tmp_path / "must-not-exist.sqlite"
    with pytest.raises(RuntimeError, match="invalid audit evidence"):
        ledger.backup_to(destination)
    assert not destination.exists()
