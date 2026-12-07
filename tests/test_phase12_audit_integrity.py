from __future__ import annotations

import json
import sqlite3

import pytest

from nexora.execution.accounting import AccountingFill
from nexora.execution.orders import Fill, Order, apply_fill
from nexora.execution.sqlite_ledger import SQLitePaperLedger


def pair(fill_id="legacy-1", *, qty=2.0, price=100.0, ts=11):
    order_fill = Fill(fill_id, "order-legacy", "EURUSD", "buy", qty, price, ts)
    accounting_fill = AccountingFill(
        fill_id, "EURUSD", "buy", qty, price, 1.0, "USD", 1.0, 1.0, ts
    )
    return order_fill, accounting_fill


def make_legacy_database(tmp_path):
    path = tmp_path / "legacy.db"
    ledger = SQLitePaperLedger(path, initial_cash_base=1_000)
    ledger.create_order(Order("order-legacy", "EURUSD", "buy", 5, 10))
    order_fill, accounting_fill = pair()
    updated = apply_fill(ledger.get_order("order-legacy"), order_fill)
    legacy_payload = json.dumps({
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
            (order_fill.fill_id, order_fill.order_id, legacy_payload),
        )
    return ledger, order_fill, accounting_fill


def test_order_only_fill_api_fails_closed(tmp_path):
    ledger = SQLitePaperLedger(tmp_path / "paper.db", initial_cash_base=1_000)
    ledger.create_order(Order("o1", "EURUSD", "buy", 1, 10))
    fill = Fill("f1", "o1", "EURUSD", "buy", 1, 100, 11)
    with pytest.raises(RuntimeError, match="order-only fills are disabled"):
        ledger.apply_fill(fill)
    assert ledger.get_order("o1").filled_quantity == 0
    assert ledger.fill_count("o1") == 0


def test_legacy_fill_blocks_new_execution_until_explicit_reconciliation(tmp_path):
    ledger, legacy_fill, accounting_fill = make_legacy_database(tmp_path)
    assert ledger.legacy_unaccounted_fill_count() == 1

    next_fill = Fill("next", "order-legacy", "EURUSD", "buy", 1, 101, 12)
    next_accounting = AccountingFill(
        "next", "EURUSD", "buy", 1, 101, 0, "USD", 1, 1, 12
    )
    with pytest.raises(RuntimeError, match="legacy paper fills lack accounting evidence"):
        ledger.apply_fill_and_accounting(next_fill, next_accounting)

    state = ledger.record_legacy_fill_accounting(
        legacy_fill, accounting_fill, reviewed_by="independent-reviewer",
        reason="matched to retained paper execution record",
    )
    assert state.cash_base == pytest.approx(799)
    assert ledger.legacy_unaccounted_fill_count() == 0
    assert ledger.verify_audit_chain() is True

    updated_order, updated_state = ledger.apply_fill_and_accounting(
        next_fill, next_accounting
    )
    assert updated_order.filled_quantity == 3
    assert updated_state.cash_base == pytest.approx(698)
    assert ledger.verify_audit_chain() is True


def test_legacy_reconciliation_rejects_mismatched_economic_evidence(tmp_path):
    ledger, legacy_fill, accounting_fill = make_legacy_database(tmp_path)
    wrong = AccountingFill(
        accounting_fill.fill_id, accounting_fill.symbol, accounting_fill.side,
        accounting_fill.quantity, accounting_fill.price + 1, accounting_fill.fee,
        accounting_fill.currency, accounting_fill.contract_multiplier,
        accounting_fill.fx_to_base, accounting_fill.timestamp,
    )
    with pytest.raises(ValueError, match="same event"):
        ledger.record_legacy_fill_accounting(
            legacy_fill, wrong, reviewed_by="reviewer", reason="attempt"
        )
    assert ledger.legacy_unaccounted_fill_count() == 1
    assert ledger.accounting_fill_count() == 0


def test_legacy_reconciliation_requires_reviewer_and_reason(tmp_path):
    ledger, legacy_fill, accounting_fill = make_legacy_database(tmp_path)
    with pytest.raises(ValueError, match="reviewed_by"):
        ledger.record_legacy_fill_accounting(
            legacy_fill, accounting_fill, reviewed_by=" ", reason="reviewed"
        )
    with pytest.raises(ValueError, match="reason"):
        ledger.record_legacy_fill_accounting(
            legacy_fill, accounting_fill, reviewed_by="reviewer", reason=""
        )
    assert ledger.legacy_unaccounted_fill_count() == 1


def test_audit_and_fill_evidence_are_append_only_at_sql_boundary(tmp_path):
    ledger = SQLitePaperLedger(tmp_path / "paper.db", initial_cash_base=1_000)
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
    assert ledger.verify_audit_chain() is True


def test_audit_chain_detects_out_of_band_payload_tampering(tmp_path):
    ledger = SQLitePaperLedger(tmp_path / "paper.db", initial_cash_base=1_000)
    ledger.create_order(Order("o1", "EURUSD", "buy", 1, 10))
    fill = Fill("f1", "o1", "EURUSD", "buy", 1, 100, 11)
    accounting = AccountingFill("f1", "EURUSD", "buy", 1, 100, 0, "USD", 1, 1, 11)
    ledger.apply_fill_and_accounting(fill, accounting)
    assert ledger.verify_audit_chain() is True

    with ledger._connect() as db:
        db.execute("DROP TRIGGER nexora_paper_accounting_audit_update_guard")
        db.execute("UPDATE paper_accounting_audit SET payload='{}' WHERE fill_id='f1'")
    assert ledger.verify_audit_chain() is False


def test_audit_chain_detects_deleted_accounting_evidence(tmp_path):
    ledger = SQLitePaperLedger(tmp_path / "paper.db", initial_cash_base=1_000)
    ledger.create_order(Order("o1", "EURUSD", "buy", 1, 10))
    fill = Fill("f1", "o1", "EURUSD", "buy", 1, 100, 11)
    accounting = AccountingFill("f1", "EURUSD", "buy", 1, 100, 0, "USD", 1, 1, 11)
    ledger.apply_fill_and_accounting(fill, accounting)
    with ledger._connect() as db:
        db.execute("DROP TRIGGER nexora_paper_accounting_fills_delete_guard")
        db.execute("DELETE FROM paper_accounting_fills WHERE fill_id='f1'")
    assert ledger.verify_audit_chain() is False

def test_corrupt_audit_chain_blocks_subsequent_fill(tmp_path):
    ledger = SQLitePaperLedger(tmp_path / "paper.db", initial_cash_base=1_000)
    ledger.create_order(Order("o1", "EURUSD", "buy", 2, 10))
    first = Fill("f1", "o1", "EURUSD", "buy", 1, 100, 11)
    first_accounting = AccountingFill("f1", "EURUSD", "buy", 1, 100, 0, "USD", 1, 1, 11)
    ledger.apply_fill_and_accounting(first, first_accounting)
    with ledger._connect() as db:
        db.execute("DROP TRIGGER nexora_paper_accounting_audit_update_guard")
        db.execute("UPDATE paper_accounting_audit SET payload='{}' WHERE fill_id='f1'")

    second = Fill("f2", "o1", "EURUSD", "buy", 1, 101, 12)
    second_accounting = AccountingFill("f2", "EURUSD", "buy", 1, 101, 0, "USD", 1, 1, 12)
    with pytest.raises(RuntimeError, match="audit chain is invalid"):
        ledger.apply_fill_and_accounting(second, second_accounting)
    assert ledger.get_order("o1").filled_quantity == 1
    assert ledger.fill_count("o1") == 1

def test_backup_restore_preserves_order_accounting_and_audit_chain(tmp_path):
    live_path = tmp_path / "live.db"
    backup_path = tmp_path / "backup.db"
    ledger = SQLitePaperLedger(live_path, initial_cash_base=1_000)
    ledger.create_order(Order("o1", "EURUSD", "buy", 2, 10))
    fill = Fill("f1", "o1", "EURUSD", "buy", 1, 100, 11)
    accounting = AccountingFill("f1", "EURUSD", "buy", 1, 100, 2, "USD", 1, 1, 11)
    ledger.apply_fill_and_accounting(fill, accounting)

    assert ledger.backup_to(backup_path) == str(backup_path)
    restored = SQLitePaperLedger(backup_path, initial_cash_base=0)
    assert restored.get_order("o1").filled_quantity == 1
    assert restored.accounting_state().cash_base == pytest.approx(898)
    assert restored.accounting_fill_count() == 1
    assert restored.accounting_audit_count() == 1
    assert restored.verify_audit_chain() is True
    with pytest.raises(FileExistsError):
        ledger.backup_to(backup_path)


def test_backup_refuses_invalid_audit_chain(tmp_path):
    ledger = SQLitePaperLedger(tmp_path / "live.db", initial_cash_base=1_000)
    ledger.create_order(Order("o1", "EURUSD", "buy", 1, 10))
    fill = Fill("f1", "o1", "EURUSD", "buy", 1, 100, 11)
    accounting = AccountingFill("f1", "EURUSD", "buy", 1, 100, 0, "USD", 1, 1, 11)
    ledger.apply_fill_and_accounting(fill, accounting)
    with ledger._connect() as db:
        db.execute("DROP TRIGGER nexora_paper_accounting_audit_update_guard")
        db.execute("UPDATE paper_accounting_audit SET payload='{}' WHERE fill_id='f1'")
    with pytest.raises(RuntimeError, match="invalid audit evidence"):
        ledger.backup_to(tmp_path / "must-not-exist.db")
    assert not (tmp_path / "must-not-exist.db").exists()

def make_pre_chain_audit_database(path, *, corrupt_hash=False):
    import hashlib
    from nexora.execution.accounting import AccountingState, Position

    fill = AccountingFill("old-fill", "EURUSD", "buy", 1, 100, 1, "USD", 1, 1, 11)
    state = AccountingState(
        cash_base=899, realized_pnl_base=0, fees_paid_base=1,
        positions=(Position("EURUSD", 1, 100),),
        applied_fills=(fill,), last_timestamp=11,
    )
    state_payload = SQLitePaperLedger._encode_accounting_state(state)
    fill_payload = json.dumps({
        "fill_id": fill.fill_id, "symbol": fill.symbol, "side": fill.side,
        "quantity": fill.quantity, "price": fill.price, "fee": fill.fee,
        "currency": fill.currency, "contract_multiplier": fill.contract_multiplier,
        "fx_to_base": fill.fx_to_base, "timestamp": fill.timestamp,
    }, sort_keys=True, allow_nan=False)
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE paper_accounting_state(singleton INTEGER PRIMARY KEY,payload TEXT NOT NULL)")
    db.execute("CREATE TABLE paper_accounting_fills(fill_id TEXT PRIMARY KEY,payload TEXT NOT NULL)")
    db.execute("""CREATE TABLE paper_accounting_audit(
        sequence INTEGER PRIMARY KEY AUTOINCREMENT, fill_id TEXT NOT NULL UNIQUE,
        event_hash TEXT NOT NULL, payload TEXT NOT NULL)""")
    db.execute("INSERT INTO paper_accounting_state VALUES(1,?)", (state_payload,))
    db.execute("INSERT INTO paper_accounting_fills VALUES(?,?)", (fill.fill_id, fill_payload))
    digest = hashlib.sha256(fill_payload.encode("utf-8")).hexdigest()
    if corrupt_hash:
        digest = "0" * 64
    db.execute(
        "INSERT INTO paper_accounting_audit(fill_id,event_hash,payload) VALUES(?,?,?)",
        (fill.fill_id, digest, fill_payload),
    )
    db.commit()
    db.close()


def test_legacy_audit_hashes_require_explicit_reviewed_migration(tmp_path):
    path = tmp_path / "pre-chain.db"
    make_pre_chain_audit_database(path)
    ledger = SQLitePaperLedger(path, initial_cash_base=0)
    assert ledger.verify_audit_chain() is False
    assert ledger.accounting_audit_count() == 1

    new_head = ledger.migrate_legacy_audit_chain(
        reviewed_by="independent-reviewer",
        reason="verified retained legacy payload hash and matching accounting fill",
    )
    assert len(new_head) == 64
    assert ledger.verify_audit_chain() is True
    with ledger._connect() as db:
        migration = db.execute(
            "SELECT reviewed_by,reason,legacy_event_count,new_head_hash "
            "FROM paper_accounting_audit_migrations"
        ).fetchone()
    assert migration == (
        "independent-reviewer",
        "verified retained legacy payload hash and matching accounting fill",
        1,
        new_head,
    )
    assert SQLitePaperLedger(path, initial_cash_base=0).verify_audit_chain() is True
    with ledger._connect() as db:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            db.execute("UPDATE paper_accounting_audit_migrations SET reason='tampered'")
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            db.execute("DELETE FROM paper_accounting_audit_migrations")


def test_legacy_audit_migration_rejects_tampered_unverifiable_hash(tmp_path):
    path = tmp_path / "tampered-pre-chain.db"
    make_pre_chain_audit_database(path, corrupt_hash=True)
    ledger = SQLitePaperLedger(path, initial_cash_base=0)
    with pytest.raises(ValueError, match="legacy audit payload hash mismatch"):
        ledger.migrate_legacy_audit_chain(
            reviewed_by="reviewer", reason="attempted migration"
        )
    assert ledger.verify_audit_chain() is False
    with ledger._connect() as db:
        assert db.execute("SELECT COUNT(*) FROM paper_accounting_audit_migrations").fetchone()[0] == 0
