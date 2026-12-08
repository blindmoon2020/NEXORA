import sqlite3

import pytest

from nexora.risk.models import RiskState
from nexora.risk.sqlite_state import SQLiteRiskStateStore


def valid_state(**changes):
    values = {
        "day_start_equity": 100_000,
        "peak_equity": 100_000,
        "realized_pnl_today": 0.0,
        "unrealized_pnl": 0.0,
        "daily_trades": 0,
        "open_positions": 0,
        "kill_switch_reason": None,\n        "as_of_ts": 100,
    }
    values.update(changes)
    return RiskState(**values)


def test_risk_state_store_versions_are_atomic_and_audited(tmp_path):
    store = SQLiteRiskStateStore(tmp_path / "risk-state.db")
    assert store.save("account-a", valid_state(), expected_version=0, event="initialize") == 1
    loaded = store.load("account-a")
    assert loaded == (valid_state(), 1)
    assert store.save(
        "account-a", valid_state(realized_pnl_today=-25),
        expected_version=1, event="daily-loss-update",
    ) == 2
    assert store.audit_count("account-a") == 2
    with pytest.raises(RuntimeError, match="version conflict"):
        store.save("account-a", valid_state(), expected_version=1, event="stale-write")


@pytest.mark.parametrize("account_id,event,version", [
    (None, "update", 0),
    ("account-a", None, 0),
    ("account-a", "update", True),
    ("account-a", "update", 1.0),
    ("account-a", "update", -1),
])
def test_risk_state_store_rejects_invalid_identity_and_version_types(
    tmp_path, account_id, event, version
):
    store = SQLiteRiskStateStore(tmp_path / "risk-state.db")
    with pytest.raises(ValueError):
        store.save(account_id, valid_state(), expected_version=version, event=event)


def test_risk_state_store_requires_validated_risk_state(tmp_path):
    store = SQLiteRiskStateStore(tmp_path / "risk-state.db")
    with pytest.raises(TypeError, match="RiskState"):
        store.save("account-a", object(), expected_version=0, event="initialize")


@pytest.mark.parametrize("statement", [
    "UPDATE risk_audit SET event='tampered' WHERE account_id='account-a'",
    "DELETE FROM risk_audit WHERE account_id='account-a'",
])
def test_risk_audit_rows_are_append_only(tmp_path, statement):
    path = tmp_path / "risk-state.db"
    store = SQLiteRiskStateStore(path)
    store.save("account-a", valid_state(), expected_version=0, event="initialize")
    with sqlite3.connect(path) as db:
        with pytest.raises(sqlite3.IntegrityError, match="risk audit is append-only"):
            db.execute(statement)
    assert store.audit_count("account-a") == 1



def test_risk_state_store_requires_timestamped_monotonic_snapshots(tmp_path):
    store = SQLiteRiskStateStore(tmp_path / "risk-state.db")
    with pytest.raises(ValueError, match="as_of_ts"):
        store.save("account-a", RiskState(100_000, 100_000), expected_version=0, event="init")
    assert store.save("account-a", valid_state(as_of_ts=200), expected_version=0, event="init") == 1
    with pytest.raises(ValueError, match="monotonic"):
        store.save(
            "account-a", valid_state(as_of_ts=199),
            expected_version=1, event="older-snapshot",
        )
    assert store.load("account-a") == (valid_state(as_of_ts=200), 1)
    assert store.audit_count("account-a") == 1


@pytest.mark.parametrize("account_id,event", [
    (" account-a", "init"),
    ("account-a ", "init"),
    ("account-a", " init"),
    ("account-a", "init "),
])
def test_risk_state_store_rejects_non_normalized_identifiers(tmp_path, account_id, event):
    store = SQLiteRiskStateStore(tmp_path / "risk-state.db")
    with pytest.raises(ValueError, match="normalized"):
        store.save(account_id, valid_state(), expected_version=0, event=event)
