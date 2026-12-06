from nexora.execution import AccountingFill, SQLiteAccountingLedger
from nexora.governance import SQLiteDecisionLedger
from nexora.storage import backup_sqlite, verify_sqlite
import pytest


def accounting_fill(fill_id="f1", qty=2, ts=1):
    return AccountingFill(fill_id, "EURUSD", "buy", qty, 1.1, 0.2, "USD", 1, 1, ts)


def test_sqlite_accounting_ledger_commits_fill_and_state_atomically(tmp_path):
    path = tmp_path / "accounting.db"
    ledger = SQLiteAccountingLedger(path, initial_cash_base=1000)
    state = ledger.apply_fill(accounting_fill())
    assert state.cash_base == pytest.approx(997.6)
    assert ledger.fill_count() == ledger.audit_count() == 1
    assert SQLiteAccountingLedger(path, initial_cash_base=1000).state() == state


def test_sqlite_accounting_ledger_duplicate_and_conflict(tmp_path):
    ledger = SQLiteAccountingLedger(tmp_path / "accounting.db", initial_cash_base=1000)
    fill = accounting_fill()
    state = ledger.apply_fill(fill)
    assert ledger.apply_fill(fill) == state
    with pytest.raises(ValueError, match="conflicting duplicate"):
        ledger.apply_fill(accounting_fill(qty=3))
    assert ledger.fill_count() == 1


def test_sqlite_decision_ledger_is_idempotent_and_tamper_evident(tmp_path):
    path = tmp_path / "decisions.db"
    ledger = SQLiteDecisionLedger(path)
    first = ledger.append("d1", {"approved": False, "reason": "risk limit"}, recorded_at=10)
    assert ledger.append("d1", {"approved": False, "reason": "risk limit"}, recorded_at=11) == first
    ledger.append("d2", {"approved": True, "reason": "within limits"}, recorded_at=12)
    assert ledger.count() == 2 and ledger.verify()


def test_sqlite_backup_is_integrity_checked_and_restorable(tmp_path):
    source, backup = tmp_path / "source.db", tmp_path / "backup.db"
    ledger = SQLiteDecisionLedger(source)
    ledger.append("d1", {"approved": False}, recorded_at=10)
    backup_sqlite(source, backup)
    verify_sqlite(backup)
    assert SQLiteDecisionLedger(backup).verify()
    assert SQLiteDecisionLedger(backup).count() == 1
