import pytest

from nexora.data.instruments import (
    Instrument, InstrumentRegistry, UnverifiedInstrumentError,
    UnknownInstrumentError, Venue,
)


def venue(verified=True):
    return Venue("XNYS", "New York Stock Exchange", "US", "America/New_York", "USD", verified)


def instrument(verified=True, active=True, **overrides):
    values = dict(
        instrument_id="us-aapl", symbol="AAPL", asset_class="equity",
        venue_id="XNYS", quote_currency="USD", contract_multiplier=1.0,
        tick_size=0.01, tick_value=0.01, settlement_cycle="T+1",
        verified=verified, active=active, lot_size_increment=1.0,
        minimum_order_size=1.0, trading_calendar_id="XNYS",
        source_id="test-fixture", source_reference="fixture:instrument/us-aapl",
        source_as_of_ts=900, effective_from_ts=0, expires_at_ts=2_000,
    )
    values.update(overrides)
    return Instrument(**values)


def registry(*, venue_verified=True, instrument_verified=True, **instrument_overrides):
    return InstrumentRegistry(
        venues={"XNYS": venue(venue_verified)},
        instruments={"us-aapl": instrument(instrument_verified, **instrument_overrides)},
    )


def test_registry_resolves_only_explicitly_registered_instruments():
    r = registry()
    assert r.resolve(venue_id="XNYS", symbol="AAPL").instrument_id == "us-aapl"
    with pytest.raises(UnknownInstrumentError):
        r.resolve(venue_id="XNYS", symbol="UNKNOWN")


def test_investment_readiness_requires_verified_and_current_source_backed_metadata():
    assert registry().require_investment_ready("us-aapl", now_ts=1_000).symbol == "AAPL"
    for r in (registry(venue_verified=False), registry(instrument_verified=False)):
        with pytest.raises(UnverifiedInstrumentError):
            r.require_investment_ready("us-aapl", now_ts=1_000)


def test_inactive_instrument_is_not_investment_ready():
    r = InstrumentRegistry(venues={"XNYS": venue()}, instruments={
        "us-aapl": instrument(active=False)
    })
    with pytest.raises(UnverifiedInstrumentError):
        r.require_investment_ready("us-aapl", now_ts=1_000)


def test_registry_rejects_duplicate_venue_symbol_and_missing_venue():
    r = registry()
    with pytest.raises(ValueError):
        r.register_instrument(instrument())
    with pytest.raises(UnknownInstrumentError):
        InstrumentRegistry(instruments={"x": Instrument(
            "x", "X", "equity", "MISSING", "USD", 1, 0.01, 0.01, "T+1", True
        )})


def test_instrument_rejects_nonfinite_or_nonpositive_contract_metadata():
    with pytest.raises(ValueError):
        instrument(tick_size=float("nan"))
    with pytest.raises(ValueError):
        Venue("bad", "Bad venue", "US", "Unknown/Timezone", "USD", True)
    with pytest.raises(ValueError, match="ISO-3166"):
        Venue("bad-country", "Bad country", "de", "Europe/Berlin", "EUR", True)
    with pytest.raises(ValueError, match="ISO-3166"):
        Venue("bad-country", "Bad country", "DEU", "Europe/Berlin", "EUR", True)
    with pytest.raises(ValueError):
        instrument(lot_size_increment=0)
    with pytest.raises(ValueError):
        instrument(source_as_of_ts=True)


@pytest.mark.parametrize("overrides, now_ts, reason", [
    ({"source_id": None}, 1_000, "provenance"),
    ({"trading_calendar_id": None}, 1_000, "provenance"),
    ({"source_as_of_ts": 1_001}, 1_000, "future-dated"),
    ({"source_as_of_ts": 1}, 1_000, "stale"),
    ({"effective_from_ts": 1_001}, 1_000, "not yet effective"),
    ({"expires_at_ts": 1_000}, 1_000, "expired"),
    ({"minimum_order_size": 1.5, "lot_size_increment": 1.0}, 1_000, "integer multiple"),
])
def test_investment_readiness_rejects_incomplete_stale_or_inconsistent_metadata(
    overrides, now_ts, reason
):
    with pytest.raises(UnverifiedInstrumentError, match=reason):
        registry(**overrides).require_investment_ready(
            "us-aapl", now_ts=now_ts, max_age_seconds=100
        )


def test_investment_readiness_rejects_invalid_time_controls():
    r = registry()
    with pytest.raises(ValueError):
        r.require_investment_ready("us-aapl", now_ts=True)
    with pytest.raises(ValueError):
        r.require_investment_ready("us-aapl", now_ts=1_000, max_age_seconds=0)
