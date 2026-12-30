import pytest
from decimal import Decimal

from nexora.data.fx import (
    FxConversionError, FxConversionService, FxProviderRegistry, FxQuote, quantize_fx_amount,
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
    assert result.rate == Decimal("1.081")
    assert result.converted_amount == Decimal("108.100")
    assert result.provider_id == "primary"
    assert result.event_ts == 990
    assert result.attempts[-1].accepted


def test_same_currency_conversion_is_identity_without_external_provider():
    result = service().convert_for_risk(
        50, from_currency="USD", to_currency="USD", now_ts=1_000
    )
    assert result.rate == 1
    assert result.converted_amount == Decimal("50")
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
    provider = FakeFxProvider("primary", quote("primary", bid="1.0", ask="1.1"))
    with pytest.raises(FxConversionError):
        service(provider).convert_for_risk(
            "9.9e999999", from_currency="EUR", to_currency="USD", now_ts=1_000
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

def test_fx_conversion_matches_independent_decimal_reference_exactly():
    from decimal import localcontext

    bid = Decimal("1.234500000001")
    ask = Decimal("1.234700000009")
    amount = Decimal("9876543210.123456789")
    quote_value = FxQuote("EUR", "USD", "primary", 990, 995, bid, ask)
    result = service(FakeFxProvider("primary", quote_value)).convert_for_risk(
        amount, from_currency="EUR", to_currency="USD", now_ts=1_000,
        max_age_seconds=30, max_spread_bps=Decimal("2"),
    )
    with localcontext() as context:
        context.prec = 40
        midpoint = (bid + ask) / Decimal("2")
        expected_spread = (ask - bid) / midpoint * Decimal("10000")
        expected_amount = amount * ask
    assert result.rate == ask
    assert result.amount == amount
    assert result.converted_amount == expected_amount
    assert result.spread_bps == expected_spread
    with localcontext() as context:
        context.prec = 40
        assert result.converted_amount == result.amount * result.rate


def test_fx_decimal_input_validation_rejects_negative_nonfinite_and_boolean_values():
    fx = service(FakeFxProvider("primary", quote("primary")))
    for invalid in (-1, Decimal("-0.01"), True, float("nan"), float("inf")):
        with pytest.raises(ValueError):
            fx.convert_for_risk(
                invalid, from_currency="EUR", to_currency="USD", now_ts=1_000
            )


def test_fx_decimal_conversion_does_not_apply_implicit_currency_rounding():
    precise = Decimal("0.000000000123456789")
    provider = FakeFxProvider(
        "primary",
        FxQuote("EUR", "USD", "primary", 990, 995,
                Decimal("1.000000000001"), Decimal("1.000000000009")),
    )
    result = service(provider).convert_for_risk(
        precise, from_currency="EUR", to_currency="USD", now_ts=1_000,
    )
    assert result.converted_amount == precise * Decimal("1.000000000009")
    assert result.converted_amount.as_tuple().exponent < -2



def test_fx_conversion_direction_uses_bid_for_assets_and_ask_for_liabilities():
    fx = service(FakeFxProvider("primary", quote("primary", bid="1.0800", ask="1.0820")))
    asset = fx.convert_for_risk(
        Decimal("100"), from_currency="EUR", to_currency="USD", now_ts=1_000,
        conversion_direction="asset",
    )
    liability = fx.convert_for_risk(
        Decimal("100"), from_currency="EUR", to_currency="USD", now_ts=1_000,
        conversion_direction="liability",
    )
    assert asset.rate == Decimal("1.0800")
    assert asset.converted_amount == Decimal("108.0000")
    assert asset.conversion_direction == "asset"
    assert liability.rate == Decimal("1.0820")
    assert liability.converted_amount == Decimal("108.2000")
    assert liability.conversion_direction == "liability"


def test_fx_spread_limit_is_inclusive_at_exact_boundary_and_rejects_below():
    from decimal import localcontext
    bid, ask = Decimal("1.0000"), Decimal("1.0010")
    with localcontext() as context:
        context.prec = 40
        exact_spread = (ask - bid) / ((ask + bid) / Decimal("2")) * Decimal("10000")
    provider = FakeFxProvider("primary", quote("primary", bid=bid, ask=ask))
    accepted = service(provider).convert_for_risk(
        Decimal("1"), from_currency="EUR", to_currency="USD", now_ts=1_000,
        max_spread_bps=exact_spread,
    )
    assert accepted.spread_bps == exact_spread
    with pytest.raises(FxConversionError):
        service(provider).convert_for_risk(
            Decimal("1"), from_currency="EUR", to_currency="USD", now_ts=1_000,
            max_spread_bps=exact_spread - Decimal("0.000000000001"),
        )


@pytest.mark.parametrize(
    ("rounding_mode", "expected"),
    [
        ("ROUND_HALF_EVEN", Decimal("1.24")),
        ("ROUND_HALF_UP", Decimal("1.24")),
        ("ROUND_DOWN", Decimal("1.23")),
        ("ROUND_UP", Decimal("1.24")),
    ],
)
def test_fx_rounding_requires_explicit_places_and_mode(rounding_mode, expected):
    assert quantize_fx_amount(
        Decimal("1.235"), decimal_places=2, rounding_mode=rounding_mode,
    ) == expected


def test_fx_rounding_is_never_implicit_and_invalid_policy_is_rejected():
    raw = Decimal("1.23456789")
    assert quantize_fx_amount(raw, decimal_places=8, rounding_mode="ROUND_HALF_EVEN") == raw
    with pytest.raises(ValueError):
        quantize_fx_amount(raw, decimal_places=2, rounding_mode="automatic")
    with pytest.raises(ValueError):
        quantize_fx_amount(raw, decimal_places=-1, rounding_mode="ROUND_HALF_UP")
