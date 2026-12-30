from __future__ import annotations

import pytest
from decimal import Decimal

from nexora.data.fx import (
    FxConversionError,
    FxConversionService,
    FxProviderRegistry,
    FxQuote,
)


class StaticProvider:
    def __init__(self, provider_id: str, quote: FxQuote):
        self.provider_id = provider_id
        self.quote = quote

    def fetch_fx_quote(self, base_currency: str, quote_currency: str, *, received_ts: int):
        return self.quote


def service_for(quote: FxQuote) -> FxConversionService:
    provider = StaticProvider("licensed-test-feed", quote)
    return FxConversionService(
        FxProviderRegistry([provider]),
        provider_priority=("licensed-test-feed",),
    )


def test_fx_conversion_uses_direct_pair_ask_and_preserves_quote_provenance():
    quote = FxQuote("EUR", "USD", "licensed-test-feed", 1_700_000_000,
                    1_700_000_001, 1.0999, 1.1001)
    result = service_for(quote).convert_for_risk(
        100.0, from_currency="EUR", to_currency="USD",
        now_ts=1_700_000_002, max_age_seconds=5, max_spread_bps=3,
    )
    assert result.rate == Decimal("1.1001")
    assert result.converted_amount == Decimal("110.01000")
    assert result.provider_id == "licensed-test-feed"
    assert result.event_ts == 1_700_000_000
    assert result.received_ts == 1_700_000_001
    assert result.attempts[0].accepted


@pytest.mark.parametrize(
    "quote",
    [
        FxQuote("USD", "EUR", "licensed-test-feed", 1_700_000_000,
                1_700_000_001, 0.90, 0.91),
        FxQuote("EUR", "USD", "wrong-feed", 1_700_000_000,
                1_700_000_001, 1.09, 1.10),
    ],
)
def test_fx_conversion_rejects_pair_or_provider_identity_mismatch(quote):
    with pytest.raises(FxConversionError):
        service_for(quote).convert_for_risk(
            100.0, from_currency="EUR", to_currency="USD",
            now_ts=1_700_000_002, max_age_seconds=5,
        )


def test_fx_conversion_rejects_stale_quote_and_wide_spread():
    stale = FxQuote("EUR", "USD", "licensed-test-feed", 1_699_999_000,
                    1_700_000_001, 1.0999, 1.1001)
    with pytest.raises(FxConversionError):
        service_for(stale).convert_for_risk(
            100.0, from_currency="EUR", to_currency="USD",
            now_ts=1_700_000_002, max_age_seconds=5,
        )

    wide = FxQuote("EUR", "USD", "licensed-test-feed", 1_700_000_000,
                   1_700_000_001, 1.09, 1.11)
    with pytest.raises(FxConversionError):
        service_for(wide).convert_for_risk(
            100.0, from_currency="EUR", to_currency="USD",
            now_ts=1_700_000_002, max_age_seconds=5, max_spread_bps=10,
        )


def test_fx_conversion_rejects_future_quote_and_overflow():
    future = FxQuote("EUR", "USD", "licensed-test-feed", 1_700_000_003,
                     1_700_000_003, 1.09, 1.10)
    with pytest.raises(FxConversionError):
        service_for(future).convert_for_risk(
            100.0, from_currency="EUR", to_currency="USD",
            now_ts=1_700_000_002, max_age_seconds=5,
        )

    valid = FxQuote("EUR", "USD", "licensed-test-feed", 1_700_000_000,
                    1_700_000_001, 1.09, 1.10)
    with pytest.raises(FxConversionError):
        service_for(valid).convert_for_risk(
            Decimal("9.9e999999"), from_currency="EUR", to_currency="USD",
            now_ts=1_700_000_002, max_age_seconds=5,
        )


def test_fx_conversion_identity_pair_does_not_require_external_provider():
    result = service_for(FxQuote(
        "EUR", "USD", "licensed-test-feed", 1_700_000_000,
        1_700_000_001, 1.09, 1.10,
    )).convert_for_risk(
        123.45, from_currency="USD", to_currency="USD",
        now_ts=1_700_000_002,
    )
    assert result.converted_amount == Decimal("123.45")
    assert result.rate == 1.0
    assert result.provider_id == "identity"
