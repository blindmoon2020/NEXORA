from __future__ import annotations

import hashlib
import json
import sqlite3

import pytest

from nexora.execution.accounting import AccountingFill
from nexora.execution.orders import Fill, Order, OrderStatus
from nexora.execution.sqlite_ledger import SQLitePaperLedger


def pair(fill_id="f-1", *, fee=1.0, timestamp=11):
    return (
        Fill(fill_id, "o-1", "EURUSD", "buy", 2.0, 100.0, timestamp),
        AccountingFill(fill_id, "EURUSD", "buy", 2.0, 100.0, fee, "USD", 1.0, 1.0, timestamp),
    )


def ledger_at(path):
    ledger = SQLitePaperLedger(path, initial_cash_base=1_000.0)
    ledger.create_order(Order("o-1", "EURUSD", "buy", 5.0, 10))
    return ledger


def test_legacy_apply_fill_cannot_bypass_accounting(tmp_path):
    ledger = ledger_at(tmp_path / "paper.db")
    order_fill, _ = pair()
    with pytest.raises(ValueError, match="accounting_fill is required"):
        ledger.apply_fill(order_fill)
    assert ledger.get_order("o-1").status is OrderStatus.PENDING
    assert ledger.fill_count("o-1") == 0
    assert ledger.accounting_fill_count() == 0
    assert ledger.accounting_audit_count() == 0


def test_legacy_apply_fill_compatibility_entry_routes_atomically(tmp_path):
    ledger = ledger_at(tmp_path / "paper.db")
    order_fill, accounting_fill = pair()
    updated = ledger.apply_fill(order_fill, accounting_fill)
    assert updated.filled_quantity == 2.0
    assert ledger.fill_count("o-1") == 1
    assert ledger.accounting_fill_count() == 1
    assert ledger.accounting_audit_count() == 1
    assert ledger.verify_audit_chain()


def test_audit_chain_is_append_only_for_normal_sql_mutations(tmp_path):
    ledger = ledger_at(tmp_path / "paper.db")
    ledger.apply_fill_and_accounting(*pair())
    with ledger._connect() as db:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            db.execute("UPDATE paper_accounting_audit SET payload='{}' WHERE fill_id='f-1'")
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            db.execute("DELETE FROM paper_accounting_audit WHERE fill_id='f-1'")
    assert ledger.verify_audit_chain()


def test_audit_verification_detects_privileged_tampering(tmp_path):
    ledger = ledger_at(tmp_path / "paper.db")
    ledger.apply_fill_and_accounting(*pair())
    with ledger._connect() as db:
        db.execute("DROP TRIGGER paper_accounting_audit_no_update")
        db.execute("UPDATE paper_accounting_audit SET payload=? WHERE fill_id='f-1'", ("{}",))
    assert ledger.verify_audit_chain() is False


def test_legacy_fill_without_accounting_is_rejected_without_partial_write(tmp_path):
    ledger = ledger_at(tmp_path / "paper.db")
    order_fill, accounting_fill = pair()
    payload = json.dumps({
        "order_id": order_fill.order_id, "symbol": order_fill.symbol,
        "side": order_fill.side, "quantity": order_fill.quantity,
        "price": order_fill.price, "timestamp": order_fill.timestamp,
    }, allow_nan=False, sort_keys=True)
    with ledger._connect() as db:
        db.execute("INSERT INTO paper_fills(fill_id,order_id,payload) VALUES(?,?,?)",
                   (order_fill.fill_id, order_fill.order_id, payload))
    with pytest.raises(ValueError, match="inconsistent or conflicting duplicate"):
        ledger.apply_fill_and_accounting(order_fill, accounting_fill)
    assert ledger.accounting_fill_count() == 0
    assert ledger.accounting_audit_count() == 0
    assert ledger.accounting_state().cash_base == 1_000.0


def test_pre_chain_audit_schema_is_migrated_and_verified(tmp_path):
    database = tmp_path / "legacy.db"
    event = json.dumps({"fill_id": "old-1", "symbol": "EURUSD"}, sort_keys=True)
    digest = hashlib.sha256(event.encode("utf-8")).hexdigest()
    with sqlite3.connect(database) as db:
        db.execute("""CREATE TABLE paper_accounting_audit (
            sequence INTEGER PRIMARY KEY AUTOINCREMENT, fill_id TEXT NOT NULL UNIQUE,
            event_hash TEXT NOT NULL, payload TEXT NOT NULL)""")
        db.execute("""CREATE TABLE paper_accounting_fills (
            fill_id TEXT PRIMARY KEY, payload TEXT NOT NULL)""")
        db.execute("INSERT INTO paper_accounting_fills(fill_id,payload) VALUES(?,?)",
                   ("old-1", event))
        db.execute("INSERT INTO paper_accounting_audit(fill_id,event_hash,payload) VALUES(?,?,?)",
                   ("old-1", digest, event))
    ledger = SQLitePaperLedger(database, initial_cash_base=0)
    assert ledger.verify_audit_chain()
    with sqlite3.connect(database) as db:
        row = db.execute(
            "SELECT previous_hash,chain_hash FROM paper_accounting_audit WHERE fill_id='old-1'"
        ).fetchone()
    assert row[0] == ""
    assert len(row[1]) == 64


def test_reopen_fails_closed_when_existing_chain_metadata_is_erased(tmp_path):
    database = tmp_path / "tampered.db"
    ledger = ledger_at(database)
    ledger.apply_fill_and_accounting(*pair())
    with ledger._connect() as db:
        db.execute("DROP TRIGGER paper_accounting_audit_no_update")
        db.execute("UPDATE paper_accounting_audit SET chain_hash='' WHERE fill_id='f-1'")
    with pytest.raises(RuntimeError, match="audit chain mismatch"):
        SQLitePaperLedger(database)


def test_partial_audit_chain_schema_fails_closed(tmp_path):
    database = tmp_path / "partial-schema.db"
    with sqlite3.connect(database) as db:
        db.execute("""CREATE TABLE paper_accounting_audit (
            sequence INTEGER PRIMARY KEY AUTOINCREMENT, fill_id TEXT NOT NULL UNIQUE,
            event_hash TEXT NOT NULL, payload TEXT NOT NULL,
            previous_hash TEXT NOT NULL DEFAULT '')""")
    with pytest.raises(RuntimeError, match="partial accounting audit-chain schema"):
        SQLitePaperLedger(database)
