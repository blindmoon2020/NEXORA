"""Timestamped, allowlisted FX conversion for risk calculations.

Only explicit direct currency pairs are accepted. Missing, stale, future-dated,
wide-spread or inconsistent quotes fail closed; no synthetic fallback is used.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import re
from typing import Mapping, Protocol, Sequence


_CURRENCY = re.compile(r"^[A-Z]{3}$")


def _currency(name: str, value: str) -> None:
    if not isinstance(value, str) or not _CURRENCY.fullmatch(value):
        raise ValueError(f"{name} must be a three-letter uppercase currency code")


def _timestamp(name: str, value: int) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{name} must be a non-negative integer")


def _positive(name: str, value: float) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be numeric")
    if not math.isfinite(float(value)) or value <= 0:
        raise ValueError(f"{name} must be finite and positive")


@dataclass(frozen=True, slots=True)
class FxQuote:
    base_currency: str
    quote_currency: str
    provider_id: str
    event_ts: int
    received_ts: int
    bid: float
    ask: float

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
        _positive("bid", self.bid)
        _positive("ask", self.ask)
        if self.bid > self.ask:
            raise ValueError("FX bid cannot exceed ask")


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
    amount: float
    converted_amount: float
    rate: float
    provider_id: str
    event_ts: int
    received_ts: int
    spread_bps: float
    attempts: tuple[FxConversionAttempt, ...]

    def __post_init__(self) -> None:
        _currency("from_currency", self.from_currency)
        _currency("to_currency", self.to_currency)
        if not isinstance(self.provider_id, str) or not self.provider_id.strip():
            raise ValueError("provider_id must be a non-empty string")
        for name, value in (("amount", self.amount), ("converted_amount", self.converted_amount)):
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"{name} must be numeric")
            if not math.isfinite(float(value)) or value < 0:
                raise ValueError(f"{name} must be finite and non-negative")
        _positive("rate", self.rate)
        _timestamp("event_ts", self.event_ts)
        _timestamp("received_ts", self.received_ts)
        if self.event_ts > self.received_ts:
            raise ValueError("FX result event timestamp cannot exceed receive timestamp")
        if isinstance(self.spread_bps, bool) or not isinstance(self.spread_bps, (int, float)):
            raise ValueError("spread_bps must be numeric")
        if not math.isfinite(float(self.spread_bps)) or self.spread_bps < 0:
            raise ValueError("spread_bps must be finite and non-negative")
        if not isinstance(self.attempts, tuple):
            raise ValueError("attempts must be an immutable tuple")
        if not math.isclose(
            float(self.converted_amount), float(self.amount) * float(self.rate),
            rel_tol=1e-12, abs_tol=1e-12,
        ):
            raise ValueError("converted_amount must match amount multiplied by rate")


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

    The accepted conversion rate is the direct-pair ask, deliberately
    conservative for sizing risk in the account currency. Inverse-pair
    discovery and synthetic/default rates are intentionally not supported.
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
        amount: float,
        *,
        from_currency: str,
        to_currency: str,
        now_ts: int,
        max_age_seconds: int = 30,
        max_spread_bps: float = 25.0,
    ) -> FxConversionResult:
        _currency("from_currency", from_currency)
        _currency("to_currency", to_currency)
        _timestamp("now_ts", now_ts)
        if isinstance(max_age_seconds, bool) or not isinstance(max_age_seconds, int) or max_age_seconds < 1:
            raise ValueError("max_age_seconds must be a positive integer")
        if isinstance(max_spread_bps, bool) or not isinstance(max_spread_bps, (int, float)):
            raise ValueError("max_spread_bps must be numeric")
        if not math.isfinite(float(max_spread_bps)) or max_spread_bps < 0:
            raise ValueError("max_spread_bps must be finite and non-negative")
        if isinstance(amount, bool) or not isinstance(amount, (int, float)):
            raise ValueError("amount must be numeric")
        if not math.isfinite(float(amount)) or amount < 0:
            raise ValueError("amount must be finite and non-negative")

        if from_currency == to_currency:
            return FxConversionResult(
                from_currency, to_currency, float(amount), float(amount), 1.0,
                "identity", now_ts, now_ts, 0.0, (),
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
                midpoint = (quote.bid + quote.ask) / 2.0
                spread_bps = (quote.ask - quote.bid) / midpoint * 10_000.0
                if not math.isfinite(spread_bps) or spread_bps > max_spread_bps:
                    raise ValueError("FX quote spread exceeds configured limit")
                # Ask is used to avoid understating account-currency risk.
                rate = float(quote.ask)
                converted = float(amount) * rate
                if not math.isfinite(converted):
                    raise ValueError("converted risk amount overflowed")
                attempts.append(FxConversionAttempt(provider_id, True, "accepted"))
                return FxConversionResult(
                    from_currency, to_currency, float(amount), converted, rate,
                    provider_id, quote.event_ts, quote.received_ts, spread_bps,
                    tuple(attempts),
                )
            except Exception as exc:
                # Exception text may contain vendor URLs or credentials.
                attempts.append(FxConversionAttempt(provider_id, False, type(exc).__name__))
        raise FxConversionError(attempts)
