import pytest

from nexora.execution.accounting import (
    AccountingFill, AccountingState, apply_accounting_fill, apply_accounting_fills,
)


def fill(fill_id, side, qty, price, *, fee=0, fx=1, multiplier=1, ts=1, symbol="EURUSD"):
    return AccountingFill(fill_id, symbol, side, qty, price, fee, "USD", multiplier, fx, ts)


def test_buy_then_partial_sell_tracks_cash_cost_and_realized_pnl():
    state = AccountingState(cash_base=10_000)
    state = apply_accounting_fill(state, fill("b1", "buy", 10, 100, fee=2, ts=1))
    state = apply_accounting_fill(state, fill("s1", "sell", 4, 120, fee=1, ts=2))
    position = state.positions[0]
    assert position.quantity == 6
    assert position.average_cost_base == 100
    assert state.realized_pnl_base == 80
    assert state.fees_paid_base == 3
    assert state.cash_base == 9_477


def test_weighted_average_cost_and_close_position():
    state = AccountingState(1_000)
    state = apply_accounting_fills(state, [
        fill("b1", "buy", 2, 100, ts=1),
        fill("b2", "buy", 2, 120, ts=2),
        fill("s1", "sell", 4, 130, ts=3),
    ])
    assert state.positions == ()
    assert state.realized_pnl_base == 80
    assert state.cash_base == 1_080


def test_short_position_and_cover_are_accounted():
    state = AccountingState(0)
    state = apply_accounting_fill(state, fill("s1", "sell", 3, 50, ts=1))
    state = apply_accounting_fill(state, fill("b1", "buy", 2, 40, ts=2))
    assert state.positions[0].quantity == -1
    assert state.realized_pnl_base == 20
    assert state.positions[0].average_cost_base == 50


def test_reversal_realizes_closed_quantity_and_resets_new_cost():
    state = AccountingState(0)
    state = apply_accounting_fill(state, fill("b1", "buy", 2, 100, ts=1))
    state = apply_accounting_fill(state, fill("s1", "sell", 3, 110, ts=2))
    assert state.positions[0].quantity == -1
    assert state.positions[0].average_cost_base == 110
    assert state.realized_pnl_base == 20


def test_fx_multiplier_and_fee_are_converted_to_base_currency():
    state = AccountingState(5_000)
    state = apply_accounting_fill(
        state, fill("b1", "buy", 2, 10, fee=1, fx=1.2, multiplier=100, ts=1)
    )
    assert state.cash_base == 2_598.8
    assert state.fees_paid_base == 1.2
    assert state.positions[0].average_cost_base == 1_200


def test_duplicate_fill_is_idempotent_but_conflicting_reuse_is_rejected():
    state = AccountingState(1_000)
    item = fill("same", "buy", 1, 100)
    once = apply_accounting_fill(state, item)
    assert apply_accounting_fill(once, item) == once
    with pytest.raises(ValueError, match="conflicting duplicate"):
        apply_accounting_fill(once, fill("same", "buy", 2, 100))


@pytest.mark.parametrize("item", [
    fill("", "buy", 1, 10),
    fill("x", "hold", 1, 10),
    fill("x", "buy", float("nan"), 10),
    fill("x", "buy", 1, float("inf")),
    fill("x", "buy", 1, 10, fee=-1),
    fill("x", "buy", 1, 10, fx=0),
    fill("x", "buy", 1, 10, multiplier=float("nan")),
])
def test_invalid_fill_is_rejected(item):
    with pytest.raises(ValueError):
        apply_accounting_fill(AccountingState(0), item)


def test_out_of_order_fills_are_rejected_without_reordering():
    with pytest.raises(ValueError, match="monotonic"):
        apply_accounting_fills(AccountingState(0), [
            fill("later", "buy", 1, 10, ts=2),
            fill("earlier", "sell", 1, 11, ts=1),
        ])
