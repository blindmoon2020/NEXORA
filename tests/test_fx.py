import pytest

from nexora.data.fx import (
    FxConversionError, FxConversionService, FxProviderRegistry, FxQuote,
)


class FakeFxProvider:
    def __init__(self, provider_id, quote=None, error=None):
        self.provider_id = provider_id
        self.quote = quote
        self.error = error

    def fetch_fx_quote(self, base_currency, quote_currency, *, received_ts):
        if self.error:
            raise self.error
        return self.quote


def quote(provider_id="primary", *, bid=1.08, ask=1.081, event_ts=990, received_ts=995,
          base="EUR", target="USD"):
    return FxQuote(base, target, provider_id, event_ts, received_ts, bid, ask)


def service(*providers):
    ids = [p.provider_id for p in providers]
    return FxConversionService(FxProviderRegistry(providers), provider_priority=ids)


def test_fx_conversion_uses_conservative_ask_and_preserves_provenance():
    result = service(FakeFxProvider("primary", quote())).convert_for_risk(
        100, from_currency="EUR", to_currency="USD", now_ts=1_000,
        max_age_seconds=30, max_spread_bps=20,
    )
    assert result.rate == pytest.approx(1.081)
    assert result.converted_amount == pytest.approx(108.1)
    assert result.provider_id == "primary"
    assert result.event_ts == 990
    assert result.attempts[-1].accepted


def test_same_currency_conversion_is_identity_without_external_provider():
    result = service().convert_for_risk(
        50, from_currency="USD", to_currency="USD", now_ts=1_000
    )
    assert result.rate == 1
    assert result.converted_amount == 50
    assert result.provider_id == "identity"


def test_fx_service_fails_over_after_stale_or_wide_spread_primary():
    stale = FakeFxProvider("stale", quote("stale", event_ts=1))
    fallback = FakeFxProvider("fallback", quote("fallback"))
    result = service(stale, fallback).convert_for_risk(
        100, from_currency="EUR", to_currency="USD", now_ts=1_000,
        max_age_seconds=30, max_spread_bps=20,
    )
    assert result.provider_id == "fallback"
    assert [x.accepted for x in result.attempts] == [False, True]

    wide = FakeFxProvider("wide", quote("wide", bid=1.0, ask=1.1))
    result = service(wide, fallback).convert_for_risk(
        100, from_currency="EUR", to_currency="USD", now_ts=1_000,
        max_age_seconds=30, max_spread_bps=20,
    )
    assert result.provider_id == "fallback"


@pytest.mark.parametrize("bad_quote", [
    quote("wrong", event_ts=990),
    quote("primary", event_ts=1_001, received_ts=1_002),
    quote("primary", received_ts=1_001),
    quote("primary", event_ts=900),
    quote("primary", base="GBP", target="USD"),
])
def test_fx_service_rejects_mismatched_future_or_stale_quotes(bad_quote):
    with pytest.raises(FxConversionError):
        service(FakeFxProvider("primary", bad_quote)).convert_for_risk(
            100, from_currency="EUR", to_currency="USD", now_ts=1_000,
            max_age_seconds=30, max_spread_bps=25,
        )


def test_fx_service_rejects_missing_provider_and_never_uses_default_rate():
    with pytest.raises(FxConversionError) as error:
        service().convert_for_risk(100, from_currency="EUR", to_currency="USD", now_ts=1_000)
    assert error.value.attempts == ()


def test_fx_service_rejects_overflow_and_invalid_inputs():
    provider = FakeFxProvider("primary", quote("primary", bid=1e308, ask=1e308))
    with pytest.raises(FxConversionError):
        service(provider).convert_for_risk(
            1e308, from_currency="EUR", to_currency="USD", now_ts=1_000
        )
    with pytest.raises(ValueError):
        service().convert_for_risk(True, from_currency="EUR", to_currency="USD", now_ts=1_000)
    with pytest.raises(ValueError):
        service().convert_for_risk(1, from_currency="eur", to_currency="USD", now_ts=1_000)


def test_fx_quote_rejects_invalid_prices_and_time_order():
    with pytest.raises(ValueError):
        FxQuote("EUR", "USD", "x", 10, 9, 1.0, 1.1)
    with pytest.raises(ValueError):
        FxQuote("EUR", "USD", "x", 9, 10, 1.1, 1.0)
