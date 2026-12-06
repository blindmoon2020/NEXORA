import pytest

from nexora.data.instruments import (
    Instrument, InstrumentRegistry, UnverifiedInstrumentError,
    UnknownInstrumentError, Venue,
)


def venue(verified=True):
    return Venue("XNYS", "New York Stock Exchange", "US", "America/New_York", "USD", verified)


def instrument(verified=True, active=True):
    return Instrument("us-aapl", "AAPL", "equity", "XNYS", "USD",
                      1.0, 0.01, 0.01, "T+1", verified, active)


def registry(*, venue_verified=True, instrument_verified=True):
    return InstrumentRegistry(
        venues={"XNYS": venue(venue_verified)},
        instruments={"us-aapl": instrument(instrument_verified)},
    )


def test_registry_resolves_only_explicitly_registered_instruments():
    r = registry()
    assert r.resolve(venue_id="XNYS", symbol="AAPL").instrument_id == "us-aapl"
    with pytest.raises(UnknownInstrumentError):
        r.resolve(venue_id="XNYS", symbol="UNKNOWN")


def test_investment_readiness_requires_both_instrument_and_venue_verified():
    assert registry().require_investment_ready("us-aapl").symbol == "AAPL"
    for r in (registry(venue_verified=False), registry(instrument_verified=False)):
        with pytest.raises(UnverifiedInstrumentError):
            r.require_investment_ready("us-aapl")


def test_inactive_instrument_is_not_investment_ready():
    r = InstrumentRegistry(venues={"XNYS": venue()}, instruments={
        "us-aapl": instrument(active=False)
    })
    with pytest.raises(UnverifiedInstrumentError):
        r.require_investment_ready("us-aapl")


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
        Instrument("x", "X", "equity", "XNYS", "USD", 1, float("nan"), 0.01, "T+1", True)
    with pytest.raises(ValueError):
        Venue("bad", "Bad venue", "US", "Unknown/Timezone", "USD", True)
