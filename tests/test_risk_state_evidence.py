import pytest

from nexora.risk.evidence import RiskStateEvidence, assemble_risk_state


def evidence(**changes):
    values = dict(
        account_id="account-001", account_currency="USD",
        account_equity=100_000.0, positions_equity=100_000.0,
        day_start_equity=99_000.0, peak_equity=105_000.0,
        realized_pnl_today=125.0, fills_realized_pnl_today=125.0,
        unrealized_pnl=-50.0, daily_trades=4, fills_trade_count=4,
        open_positions=3, positions_open_count=3,
        account_source_id="custodian-account-api",
        positions_source_id="custodian-positions-api",
        fills_source_id="execution-fill-ledger",
        account_as_of_ts=995, positions_as_of_ts=990, fills_as_of_ts=992,
    )
    values.update(changes)
    return RiskStateEvidence(**values)


def test_assembler_builds_state_from_three_fresh_reconciled_sources():
    snapshot = assemble_risk_state(evidence(), now_ts=1_000, max_source_age_seconds=20)
    assert snapshot.account_id == "account-001"
    assert snapshot.account_currency == "USD"
    assert snapshot.equity == 100_000.0
    assert snapshot.risk_state.as_of_ts == 990
    assert snapshot.risk_state.daily_trades == 4
    assert snapshot.risk_state.open_positions == 3
    assert len(snapshot.source_digest_sha256) == 64
    assert snapshot.source_ids == (
        "custodian-account-api", "custodian-positions-api", "execution-fill-ledger"
    )


@pytest.mark.parametrize("field", [
    "account_as_of_ts", "positions_as_of_ts", "fills_as_of_ts",
])
def test_assembler_rejects_stale_source_independently(field):
    with pytest.raises(ValueError, match="stale"):
        assemble_risk_state(evidence(**{field: 1}), now_ts=1_000, max_source_age_seconds=30)


@pytest.mark.parametrize("field", [
    "account_as_of_ts", "positions_as_of_ts", "fills_as_of_ts",
])
def test_assembler_rejects_future_dated_source_independently(field):
    with pytest.raises(ValueError, match="future-dated"):
        assemble_risk_state(evidence(**{field: 1_001}), now_ts=1_000)


@pytest.mark.parametrize("changes, message", [
    ({"positions_equity": 99_999.0}, "equity does not reconcile"),
    ({"fills_realized_pnl_today": 124.0}, "realized P&L does not reconcile"),
    ({"fills_trade_count": 3}, "trade count does not reconcile"),
    ({"positions_open_count": 2}, "position count does not reconcile"),
])
def test_assembler_rejects_inconsistent_independent_sources(changes, message):
    with pytest.raises(ValueError, match=message):
        assemble_risk_state(evidence(**changes), now_ts=1_000)


def test_assembler_digest_changes_when_any_source_evidence_changes():
    first = assemble_risk_state(evidence(), now_ts=1_000)
    second = assemble_risk_state(
        evidence(account_source_id="custodian-account-api-v2"), now_ts=1_000
    )
    assert first.source_digest_sha256 != second.source_digest_sha256


@pytest.mark.parametrize("changes", [
    {"account_currency": "usd"},
    {"account_source_id": " "},
    {"account_equity": float("nan")},
    {"daily_trades": True},
    {"fills_as_of_ts": True},
])
def test_evidence_rejects_invalid_or_unverified_fields(changes):
    with pytest.raises(ValueError):
        evidence(**changes)


def test_assembler_rejects_invalid_freshness_and_reconciliation_controls():
    with pytest.raises(ValueError):
        assemble_risk_state(evidence(), now_ts=1_000, max_source_age_seconds=0)
    with pytest.raises(ValueError):
        assemble_risk_state(evidence(), now_ts=1_000, reconciliation_tolerance=-1)
