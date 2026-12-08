import math
import pytest

from nexora.data import Candle, inspect_candles
from nexora.risk import RiskGate, RiskLimits, RiskState


def candle(ts, o=100, h=102, l=99, c=101, v=10):
    return Candle(ts, o, h, l, c, v)


def state(**kwargs):
    base = dict(day_start_equity=10_000, peak_equity=10_000)
    base.update(kwargs)
    return RiskState(**base)


def test_candle_is_immutable_and_valid():
    c = candle(1)
    with pytest.raises((AttributeError, TypeError)):
        c.close = 99


@pytest.mark.parametrize("kwargs", [
    {"timestamp": -1}, {"open": float("nan")}, {"high": float("inf")},
    {"low": 0}, {"volume": -1}, {"high": 98}, {"open": 103}, {"close": 98},
])
def test_candle_rejects_invalid_values(kwargs):
    values = dict(timestamp=1, open=100, high=102, low=99, close=101, volume=10)
    values.update(kwargs)
    with pytest.raises(ValueError):
        Candle(**values)


def test_quality_inspection_does_not_reorder_or_mutate():
    rows = [candle(120), candle(60), candle(180)]
    report = inspect_candles(rows, expected_interval_seconds=60)
    assert report.out_of_order == 1
    assert [x.timestamp for x in rows] == [120, 60, 180]


def test_quality_detects_duplicates_and_gaps():
    report = inspect_candles([candle(0), candle(60), candle(180), candle(180)],
                             expected_interval_seconds=60)
    assert report.duplicates == 1
    assert report.missing_intervals == 1
    assert not report.acceptable


def test_quality_rejects_short_series():
    assert not inspect_candles([candle(1)]).acceptable


def test_quality_requires_valid_interval():
    with pytest.raises(ValueError):
        inspect_candles([candle(1), candle(2)], expected_interval_seconds=0)


def test_gate_approves_valid_trade():
    gate = RiskGate(RiskLimits())
    result = gate.evaluate(symbol="EURUSD", side="long", entry=100, stop=99,
                            equity=10_000, state=state())
    assert result.approved and result.units == pytest.approx(50)


@pytest.mark.parametrize("side,entry,stop", [
    ("long", 100, 100), ("long", 100, 101), ("short", 100, 100), ("short", 100, 99)
])
def test_gate_rejects_bad_stop_geometry(side, entry, stop):
    result = RiskGate(RiskLimits()).evaluate(symbol="X", side=side, entry=entry, stop=stop,
                                             equity=10_000, state=state())
    assert not result.approved and result.units == 0


@pytest.mark.parametrize("scalar", [0, -0.1, 1.00001, 1.5, float("nan"), float("inf")])
def test_gate_rejects_invalid_or_risk_increasing_scalar(scalar):
    result = RiskGate(RiskLimits()).evaluate(symbol="X", side="long", entry=100, stop=99,
                                             equity=10_000, state=state(), volatility_scalar=scalar)
    assert not result.approved


def test_gate_rejects_missing_baseline():
    result = RiskGate(RiskLimits()).evaluate(symbol="X", side="long", entry=100, stop=99,
                                             equity=10_000, state=RiskState(None, None))
    assert not result.approved and "baseline" in result.reason


def test_gate_rejects_non_finite_inputs():
    result = RiskGate(RiskLimits()).evaluate(symbol="X", side="long", entry=math.nan, stop=99,
                                             equity=10_000, state=state())
    assert not result.approved


def test_gate_includes_unrealized_loss_in_daily_cap():
    result = RiskGate(RiskLimits(daily_loss_cap_pct=2)).evaluate(
        symbol="X", side="long", entry=100, stop=99, equity=10_000,
        state=state(unrealized_pnl=-200))
    assert not result.approved and "daily loss" in result.reason


def test_gate_rejects_kill_switch():
    result = RiskGate(RiskLimits()).evaluate(symbol="X", side="long", entry=100, stop=99,
        equity=10_000, state=state(kill_switch_reason="operator halt"))
    assert not result.approved and "kill switch" in result.reason


def test_gate_rejects_drawdown_limit():
    result = RiskGate(RiskLimits(max_total_drawdown_pct=10)).evaluate(
        symbol="X", side="long", entry=100, stop=99, equity=8_900,
        state=state(peak_equity=10_000))
    assert not result.approved and "drawdown" in result.reason


def test_gate_rejects_position_and_trade_caps():
    gate = RiskGate(RiskLimits(max_daily_trades=2, max_open_positions=1))
    assert not gate.evaluate(symbol="X", side="long", entry=100, stop=99, equity=10_000,
                              state=state(daily_trades=2)).approved
    assert not gate.evaluate(symbol="X", side="long", entry=100, stop=99, equity=10_000,
                              state=state(open_positions=1)).approved


def test_gate_rejects_excessive_leverage():
    result = RiskGate(RiskLimits(max_leverage=0.1)).evaluate(
        symbol="X", side="long", entry=100, stop=99, equity=100,
        state=state(day_start_equity=100, peak_equity=100))
    assert not result.approved and "leverage" in result.reason


def test_limits_reject_non_finite_and_non_positive():
    with pytest.raises(ValueError):
        RiskLimits(max_leverage=float("inf"))
    with pytest.raises(ValueError):
        RiskLimits(risk_per_trade_pct=0)


def test_state_rejects_invalid_counters():
    with pytest.raises(ValueError):
        RiskState(10_000, 10_000, daily_trades=-1)
    with pytest.raises(ValueError):
        RiskState(10_000, 10_000, open_positions=1.5)


@pytest.mark.parametrize("kwargs", [
    {"open": True}, {"high": False}, {"low": "99"}, {"volume": True},
])
def test_candle_rejects_boolean_and_coercible_ohlcv_values(kwargs):
    values = dict(timestamp=1, open=100, high=102, low=99, close=101, volume=10)
    values.update(kwargs)
    with pytest.raises(ValueError):
        Candle(**values)


@pytest.mark.parametrize("kwargs", [
    {"risk_per_trade_pct": True}, {"daily_loss_cap_pct": False},
    {"max_leverage": "3.0"},
])
def test_risk_limits_reject_boolean_and_coercible_numeric_values(kwargs):
    with pytest.raises(ValueError):
        RiskLimits(**kwargs)


@pytest.mark.parametrize("kwargs", [
    {"realized_pnl_today": True}, {"unrealized_pnl": "0"},
    {"day_start_equity": True}, {"kill_switch_reason": ""},
])
def test_risk_state_rejects_boolean_coercible_and_empty_control_values(kwargs):
    values = {"day_start_equity": 10_000, "peak_equity": 10_000}
    values.update(kwargs)
    with pytest.raises(ValueError):
        RiskState(**values)


@pytest.mark.parametrize("kwargs", [
    {"entry": True}, {"stop": "99"}, {"equity": False},
    {"volatility_scalar": "1.0"},
])
def test_risk_gate_fails_closed_on_boolean_or_coercible_numbers(kwargs):
    values = dict(symbol="EURUSD", side="long", entry=100, stop=99,
                  equity=10_000, state=state())
    values.update(kwargs)
    result = RiskGate(RiskLimits()).evaluate(**values)
    assert not result.approved



def test_quality_rejects_boolean_or_float_interval_and_invalid_rows():
    with pytest.raises(ValueError):
        inspect_candles([candle(1), candle(2)], expected_interval_seconds=True)
    with pytest.raises(ValueError):
        inspect_candles([candle(1), candle(2)], expected_interval_seconds=1.0)
    with pytest.raises(TypeError):
        inspect_candles([object(), object()])


def test_quality_rejects_boolean_return_threshold():
    with pytest.raises(ValueError):
        inspect_candles([candle(1), candle(2)], max_return_multiple=True)



def test_risk_gate_requires_fresh_timestamped_state_for_paper_workflow():
    gate = RiskGate(RiskLimits())
    base = dict(symbol="EURUSD", side="long", entry=100, stop=99,
                equity=10_000, now_ts=1_000)
    missing = gate.evaluate(**base, state=RiskState(10_000, 10_000))
    stale = gate.evaluate(
        **base, state=RiskState(10_000, 10_000, as_of_ts=900)
    )
    future = gate.evaluate(
        **base, state=RiskState(10_000, 10_000, as_of_ts=1_001)
    )
    fresh = gate.evaluate(
        **base, state=RiskState(10_000, 10_000, as_of_ts=990)
    )
    assert not missing.approved and "timestamp missing" in missing.reason
    assert not stale.approved and "stale" in stale.reason
    assert not future.approved and "future-dated" in future.reason
    assert fresh.approved


def test_risk_gate_rejects_invalid_freshness_controls():
    gate = RiskGate(RiskLimits())
    result = gate.evaluate(
        symbol="EURUSD", side="long", entry=100, stop=99, equity=10_000,
        state=RiskState(10_000, 10_000, as_of_ts=990),
        now_ts=1_000, max_state_age_seconds=True,
    )
    assert not result.approved
    assert "max_state_age_seconds" in result.reason



@pytest.mark.parametrize(
    "multiplier,fx,expected_units",
    [
        (1.0, 1.0, 50.0),
        (100.0, 1.0, 0.5),
        (100.0, 1.2, 50.0 / 120.0),
        (0.01, 150.0, 50.0 / 1.5),
    ],
)
def test_risk_gate_sizes_positions_in_account_currency(multiplier, fx, expected_units):
    result = RiskGate(RiskLimits()).evaluate(
        symbol="SYNTHETIC", side="long", entry=100, stop=99, equity=10_000,
        state=state(as_of_ts=990), now_ts=1_000,
        unit_value_multiplier=multiplier, quote_to_account_fx=fx,
    )
    assert result.approved
    assert result.units == pytest.approx(expected_units)
    assert result.units * (100 - 99) * multiplier * fx == pytest.approx(50.0)


@pytest.mark.parametrize(
    "multiplier,fx",
    [
        (0, 1.0), (-1, 1.0), (1.0, 0), (1.0, -1),
        (True, 1.0), (1.0, False), (float("nan"), 1.0),
        (1.0, float("inf")),
    ],
)
def test_risk_gate_rejects_invalid_contract_multiplier_or_fx(multiplier, fx):
    result = RiskGate(RiskLimits()).evaluate(
        symbol="SYNTHETIC", side="long", entry=100, stop=99, equity=10_000,
        state=state(as_of_ts=990), unit_value_multiplier=multiplier,
        quote_to_account_fx=fx,
    )
    assert not result.approved
    assert result.units == 0


def test_risk_gate_rejects_non_finite_account_currency_exposure():
    result = RiskGate(RiskLimits()).evaluate(
        symbol="SYNTHETIC", side="long", entry=1e308, stop=1e308 - 1e292,
        equity=10_000, state=state(as_of_ts=990), unit_value_multiplier=1e308,
        quote_to_account_fx=1e308,
    )
    assert not result.approved
    assert "account-currency risk per unit" in result.reason
