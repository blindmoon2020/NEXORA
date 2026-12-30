"""Timestamped, allowlisted FX conversion using Decimal arithmetic.

Only explicit direct currency pairs are accepted. Missing, stale, future-dated,
wide-spread or inconsistent quotes fail closed; no synthetic fallback is used.
All financial inputs and outputs are normalized to Decimal. Legacy float inputs
are accepted through Decimal(str(value)) to avoid importing their binary
representation into subsequent calculations; callers should pass Decimal.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, localcontext
import math
import re
from typing import Literal, Mapping, Protocol, Sequence


_CURRENCY = re.compile(r"^[A-Z]{3}$")
_FX_PRECISION = 40
_FX_SCALE = Decimal("10000")
_Number = Decimal | int | float | str
FxConversionDirection = Literal["asset", "liability"]
_FX_ROUNDING_MODES = {
    "ROUND_CEILING", "ROUND_DOWN", "ROUND_FLOOR", "ROUND_HALF_DOWN",
    "ROUND_HALF_EVEN", "ROUND_HALF_UP", "ROUND_UP", "ROUND_05UP",
}


def quantize_fx_amount(amount: _Number, *, decimal_places: int, rounding_mode: str) -> Decimal:
    """Apply an explicit caller-selected quantization policy; never inferred by FX."""
    value = _decimal("amount", amount, non_negative=True)
    if isinstance(decimal_places, bool) or not isinstance(decimal_places, int) or not 0 <= decimal_places <= 18:
        raise ValueError("decimal_places must be an integer between 0 and 18")
    if rounding_mode not in _FX_ROUNDING_MODES:
        raise ValueError("rounding_mode must be an explicit supported Decimal rounding mode")
    quantum = Decimal(1).scaleb(-decimal_places)
    with localcontext() as context:
        context.prec = max(_FX_PRECISION, len(value.as_tuple().digits) + decimal_places + 4)
        return value.quantize(quantum, rounding=rounding_mode)


def _currency(name: str, value: str) -> None:
    if not isinstance(value, str) or not _CURRENCY.fullmatch(value):
        raise ValueError(f"{name} must be a three-letter uppercase currency code")


def _timestamp(name: str, value: int) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{name} must be a non-negative integer")


def _decimal(name: str, value: _Number, *, non_negative: bool = False,
             positive: bool = False) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (Decimal, int, float, str)):
        raise ValueError(f"{name} must be a Decimal-compatible numeric value")
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError(f"{name} must be finite")
    try:
        result = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"{name} must be a valid decimal number") from exc
    if not result.is_finite():
        raise ValueError(f"{name} must be finite")
    if positive and result <= 0:
        raise ValueError(f"{name} must be positive")
    if non_negative and result < 0:
        raise ValueError(f"{name} must be non-negative")
    return result


@dataclass(frozen=True, slots=True)
class FxQuote:
    base_currency: str
    quote_currency: str
    provider_id: str
    event_ts: int
    received_ts: int
    bid: Decimal
    ask: Decimal

    def __post_init__(self) -> None:
        _currency("base_currency", self.base_currency)
        _currency("quote_currency", self.quote_currency)
        if self.base_currency == self.quote_currency:
            raise ValueError("FX quote currencies must be different")
        if not isinstance(self.provider_id, str) or not self.provider_id.strip():
            raise ValueError("provider_id must be a non-empty string")
        _timestamp("event_ts", self.event_ts)
        _timestamp("received_ts", self.received_ts)
        if self.event_ts > self.received_ts:
            raise ValueError("FX event timestamp cannot exceed receive timestamp")
        bid = _decimal("bid", self.bid, positive=True)
        ask = _decimal("ask", self.ask, positive=True)
        if bid > ask:
            raise ValueError("FX bid cannot exceed ask")
        object.__setattr__(self, "bid", bid)
        object.__setattr__(self, "ask", ask)


class FxRateProvider(Protocol):
    provider_id: str

    def fetch_fx_quote(
        self, base_currency: str, quote_currency: str, *, received_ts: int
    ) -> FxQuote:
        """Return a direct pair with original provider event timestamp."""


@dataclass(frozen=True, slots=True)
class FxConversionAttempt:
    provider_id: str
    accepted: bool
    reason: str


@dataclass(frozen=True, slots=True)
class FxConversionResult:
    from_currency: str
    to_currency: str
    amount: Decimal
    converted_amount: Decimal
    rate: Decimal
    provider_id: str
    event_ts: int
    received_ts: int
    spread_bps: Decimal
    attempts: tuple[FxConversionAttempt, ...]
    conversion_direction: FxConversionDirection = "liability"

    def __post_init__(self) -> None:
        _currency("from_currency", self.from_currency)
        _currency("to_currency", self.to_currency)
        if not isinstance(self.provider_id, str) or not self.provider_id.strip():
            raise ValueError("provider_id must be a non-empty string")
        amount = _decimal("amount", self.amount, non_negative=True)
        converted = _decimal("converted_amount", self.converted_amount, non_negative=True)
        rate = _decimal("rate", self.rate, positive=True)
        spread = _decimal("spread_bps", self.spread_bps, non_negative=True)
        _timestamp("event_ts", self.event_ts)
        _timestamp("received_ts", self.received_ts)
        if self.event_ts > self.received_ts:
            raise ValueError("FX result event timestamp cannot exceed receive timestamp")
        if not isinstance(self.attempts, tuple):
            raise ValueError("attempts must be an immutable tuple")
        if self.conversion_direction not in ("asset", "liability"):
            raise ValueError("conversion_direction must be 'asset' or 'liability'")
        with localcontext() as context:
            context.prec = _FX_PRECISION
            expected = amount * rate
        if converted != expected:
            raise ValueError("converted_amount must exactly match Decimal amount multiplied by rate")
        object.__setattr__(self, "amount", amount)
        object.__setattr__(self, "converted_amount", converted)
        object.__setattr__(self, "rate", rate)
        object.__setattr__(self, "spread_bps", spread)


class FxConversionError(RuntimeError):
    def __init__(self, attempts: Sequence[FxConversionAttempt]):
        self.attempts = tuple(attempts)
        super().__init__("no configured FX provider returned an acceptable direct quote")


class FxProviderRegistry:
    """Explicit provider allowlist; never imports or discovers vendors implicitly."""

    def __init__(self, providers: Sequence[FxRateProvider]):
        registry: dict[str, FxRateProvider] = {}
        for provider in providers:
            provider_id = getattr(provider, "provider_id", "")
            if not isinstance(provider_id, str) or not provider_id.strip():
                raise ValueError("every FX provider must expose a non-empty provider_id")
            if provider_id in registry:
                raise ValueError(f"duplicate FX provider_id: {provider_id}")
            registry[provider_id] = provider
        self._providers: Mapping[str, FxRateProvider] = dict(registry)

    def get(self, provider_id: str) -> FxRateProvider:
        try:
            return self._providers[provider_id]
        except KeyError as exc:
            raise KeyError(f"FX provider is not allowlisted: {provider_id}") from exc


class FxConversionService:
    """Priority fallback with freshness and spread gates for risk conversion.

    Asset balances use bid (liquidation value); liability balances use ask
    (cover cost). Amounts are absolute and direction is preserved in the result.
    Conversion never quantizes implicitly; callers must explicitly apply a
    currency precision and rounding mode with quantize_fx_amount. Inverse-pair
    discovery is not supported.
    """

    def __init__(self, registry: FxProviderRegistry, *, provider_priority: Sequence[str]):
        if len(set(provider_priority)) != len(provider_priority):
            raise ValueError("provider_priority must contain no duplicates")
        for provider_id in provider_priority:
            registry.get(provider_id)
        self.registry = registry
        self.provider_priority = tuple(provider_priority)

    def convert_for_risk(
        self,
        amount: _Number,
        *,
        from_currency: str,
        to_currency: str,
        now_ts: int,
        max_age_seconds: int = 30,
        max_spread_bps: _Number = Decimal("25"),
        conversion_direction: FxConversionDirection = "liability",
    ) -> FxConversionResult:
        _currency("from_currency", from_currency)
        _currency("to_currency", to_currency)
        _timestamp("now_ts", now_ts)
        if isinstance(max_age_seconds, bool) or not isinstance(max_age_seconds, int) or max_age_seconds < 1:
            raise ValueError("max_age_seconds must be a positive integer")
        spread_limit = _decimal("max_spread_bps", max_spread_bps, non_negative=True)
        if conversion_direction not in ("asset", "liability"):
            raise ValueError("conversion_direction must be 'asset' or 'liability'")
        amount_decimal = _decimal("amount", amount, non_negative=True)

        if from_currency == to_currency:
            return FxConversionResult(
                from_currency, to_currency, amount_decimal, amount_decimal,
                Decimal("1"), "identity", now_ts, now_ts, Decimal("0"), (),
                conversion_direction,
            )

        attempts: list[FxConversionAttempt] = []
        for provider_id in self.provider_priority:
            provider = self.registry.get(provider_id)
            try:
                quote = provider.fetch_fx_quote(
                    from_currency, to_currency, received_ts=now_ts
                )
                if not isinstance(quote, FxQuote):
                    raise TypeError("provider returned unsupported FX quote type")
                if quote.provider_id != provider_id:
                    raise ValueError("FX provider identity mismatch")
                if (quote.base_currency, quote.quote_currency) != (from_currency, to_currency):
                    raise ValueError("FX provider returned a different currency pair")
                if quote.received_ts > now_ts or quote.event_ts > now_ts:
                    raise ValueError("FX quote is future-dated")
                if now_ts - quote.event_ts > max_age_seconds:
                    raise ValueError("FX quote is stale")
                with localcontext() as context:
                    context.prec = _FX_PRECISION
                    midpoint = (quote.bid + quote.ask) / Decimal("2")
                    spread_bps = (quote.ask - quote.bid) / midpoint * _FX_SCALE
                    if not spread_bps.is_finite() or spread_bps > spread_limit:
                        raise ValueError("FX quote spread exceeds configured limit")
                    rate = quote.bid if conversion_direction == "asset" else quote.ask
                    converted = amount_decimal * rate
                if not converted.is_finite():
                    raise ValueError("converted risk amount is not finite")
                attempts.append(FxConversionAttempt(provider_id, True, "accepted"))
                return FxConversionResult(
                    from_currency, to_currency, amount_decimal, converted, rate,
                    provider_id, quote.event_ts, quote.received_ts, spread_bps,
                    tuple(attempts), conversion_direction,
                )
            except Exception as exc:
                # Exception text may contain vendor URLs or credentials.
                attempts.append(FxConversionAttempt(provider_id, False, type(exc).__name__))
        raise FxConversionError(attempts)
