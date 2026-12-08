import pytest
from nexora.data import Candle, DataGateway, SQLiteCandleStore
from nexora.risk import RiskState, SQLiteRiskStateStore
from nexora.execution import Fill, Order, SQLitePaperLedger
from nexora.execution.accounting import AccountingFill


class FakeProvider:
    def __init__(self, rows): self.rows = rows
    def fetch_candles(self, instrument, timeframe, start_ts, end_ts): return self.rows


def sample_rows():
    return (Candle(100, 100, 102, 99, 101, 10),
            Candle(160, 101, 103, 100, 102, 12),
            Candle(220, 102, 104, 101, 103, 11))


def test_gateway_accepts_fresh_valid_data():
    result = DataGateway(FakeProvider(sample_rows()), source="fixture", max_age_seconds=120).fetch(
        "EURUSD", "1m", 100, 220, now_ts=230, expected_interval_seconds=60)
    assert len(result.candles) == 3 and result.source == "fixture"


def test_gateway_rejects_stale_and_out_of_range_data():
    gateway = DataGateway(FakeProvider(sample_rows()), source="fixture", max_age_seconds=30)
    with pytest.raises(ValueError, match="stale"):
        gateway.fetch("EURUSD", "1m", 100, 220, now_ts=300, expected_interval_seconds=60)
    with pytest.raises(ValueError, match="outside"):
        DataGateway(FakeProvider((Candle(99, 100, 102, 99, 101),)), source="fixture",
                    max_age_seconds=120).fetch("EURUSD", "1m", 100, 220,
                    now_ts=100, expected_interval_seconds=60)


def test_sqlite_candle_store_preserves_source_duplicates(tmp_path):
    store = SQLiteCandleStore(tmp_path / "market.db")
    assert store.append("EURUSD", "1m", sample_rows(), source="provider-A", fetched_at=230) == 3
    assert store.append("EURUSD", "1m", sample_rows(), source="provider-A", fetched_at=231) == 0
    assert store.append("EURUSD", "1m", sample_rows(), source="provider-B", fetched_at=231) == 3
    assert len(store.read("EURUSD", "1m", 100, 220)) == 6


def test_risk_state_store_is_durable_versioned_and_audited(tmp_path):
    path = tmp_path / "risk.db"
    store = SQLiteRiskStateStore(path)
    state = RiskState(10000, 11000, realized_pnl_today=-10, unrealized_pnl=-20, as_of_ts=100)
    assert store.save("acct", state, expected_version=0, event="daily_snapshot") == 1
    assert SQLiteRiskStateStore(path).load("acct") == (state, 1)
    assert store.audit_count("acct") == 1
    with pytest.raises(RuntimeError, match="version conflict"):
        store.save("acct", state, expected_version=0, event="stale_writer")


def _paper_fill_pair(fill_id="f-1", quantity=2, price=1.1, timestamp=101):
    fill = Fill(fill_id, "o-1", "EURUSD", "buy", quantity, price, timestamp)
    accounting_fill = AccountingFill(
        fill_id, "EURUSD", "buy", quantity, price, 0.0, "USD", 1.0, 1.0, timestamp
    )
    return fill, accounting_fill


def test_paper_ledger_persists_and_replays_idempotent_fill(tmp_path):
    path = tmp_path / "paper.db"
    ledger = SQLitePaperLedger(path)
    ledger.create_order(Order("o-1", "EURUSD", "buy", 5, 100))
    pair = _paper_fill_pair()
    assert ledger.apply_fill_and_accounting(*pair)[0].filled_quantity == 2
    assert ledger.apply_fill_and_accounting(*pair)[0].filled_quantity == 2
    restarted = SQLitePaperLedger(path)
    assert restarted.get_order("o-1").filled_quantity == 2
    assert restarted.fill_count("o-1") == 1
    assert restarted.accounting_fill_count() == 1
    assert restarted.accounting_audit_count() == 1


def test_paper_ledger_rejects_overfill_atomically(tmp_path):
    ledger = SQLitePaperLedger(tmp_path / "paper.db")
    ledger.create_order(Order("o-1", "EURUSD", "buy", 5, 100))
    with pytest.raises(ValueError, match="overfill"):
        ledger.apply_fill_and_accounting(*_paper_fill_pair(quantity=6))
    assert ledger.get_order("o-1").filled_quantity == 0
    assert ledger.fill_count("o-1") == 0

def test_paper_ledger_rejects_conflicting_duplicate_fill(tmp_path):
    ledger = SQLitePaperLedger(tmp_path / "paper.db")
    ledger.create_order(Order("o-1", "EURUSD", "buy", 5, 100))
    ledger.apply_fill_and_accounting(*_paper_fill_pair(fill_id="same-id", quantity=2))
    with pytest.raises(ValueError, match="conflicting duplicate"):
        ledger.apply_fill_and_accounting(*_paper_fill_pair(fill_id="same-id", quantity=3))
    assert ledger.get_order("o-1").filled_quantity == 2


def test_paper_ledger_rejects_invalid_new_order(tmp_path):
    ledger = SQLitePaperLedger(tmp_path / "paper.db")
    with pytest.raises(ValueError, match="quantity"):
        ledger.create_order(Order("bad", "EURUSD", "buy", float("nan"), 100))


@pytest.mark.parametrize("interval", [True, 0, -1, 60.0, "60"])
def test_gateway_rejects_non_integer_or_invalid_intervals(interval):
    with pytest.raises(ValueError, match="expected_interval_seconds"):
        DataGateway(FakeProvider(sample_rows()), source="fixture", max_age_seconds=120).fetch(
            "EURUSD", "1m", 100, 220, now_ts=230, expected_interval_seconds=interval)


@pytest.mark.parametrize("time_values", [
    {"start_ts": True}, {"end_ts": "220"}, {"now_ts": False},
])
def test_gateway_rejects_boolean_or_coercible_timestamps(time_values):
    values = dict(start_ts=100, end_ts=220, now_ts=230)
    values.update(time_values)
    with pytest.raises(ValueError):
        DataGateway(FakeProvider(sample_rows()), source="fixture", max_age_seconds=120).fetch(
            "EURUSD", "1m", values["start_ts"], values["end_ts"],
            now_ts=values["now_ts"], expected_interval_seconds=60)


def test_gateway_rejects_provider_rows_with_wrong_types():
    gateway = DataGateway(FakeProvider((object(), object())), source="fixture", max_age_seconds=120)
    with pytest.raises(TypeError, match="unsupported observation"):
        gateway.fetch("EURUSD", "1m", 100, 220, now_ts=230, expected_interval_seconds=60)


def test_gateway_rejects_provider_without_fetch_contract():
    with pytest.raises(TypeError, match="fetch_candles"):
        DataGateway(object(), source="fixture", max_age_seconds=120)


def test_paper_ledger_legacy_apply_fill_fails_closed_without_accounting(tmp_path):
    ledger = SQLitePaperLedger(tmp_path / "paper.db")
    ledger.create_order(Order("o-1", "EURUSD", "buy", 5, 100))
    with pytest.raises(ValueError, match="accounting_fill is required"):
        ledger.apply_fill(Fill("f-1", "o-1", "EURUSD", "buy", 2, 1.1, 101))
    assert ledger.get_order("o-1").filled_quantity == 0
    assert ledger.fill_count("o-1") == 0
    assert ledger.accounting_fill_count() == 0
    assert ledger.accounting_audit_count() == 0
