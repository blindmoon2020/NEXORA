"""Provider-neutral, fail-closed routing for current market quotes.

Concrete vendor adapters implement MarketDataProvider and are registered explicitly.
This module intentionally contains no vendor credentials or network dependencies.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Mapping, Protocol, Sequence


@dataclass(frozen=True, slots=True)
class MarketQuote:
    instrument: str
    provider_id: str
    event_ts: int
    received_ts: int
    currency: str
    last: float | None = None
    bid: float | None = None
    ask: float | None = None
    volume: float | None = None

    def __post_init__(self) -> None:
        if not self.instrument or self.instrument.strip() != self.instrument:
            raise ValueError("instrument is required and must be normalized")
        if not self.provider_id or self.provider_id.strip() != self.provider_id:
            raise ValueError("provider_id is required and must be normalized")
        if isinstance(self.event_ts, bool) or not isinstance(self.event_ts, int) or self.event_ts < 0:
            raise ValueError("event_ts must be a non-negative integer")
        if isinstance(self.received_ts, bool) or not isinstance(self.received_ts, int) or self.received_ts < 0:
            raise ValueError("received_ts must be a non-negative integer")
        if self.event_ts > self.received_ts:
            raise ValueError("provider event time cannot be later than receive time")
        if (not isinstance(self.currency, str) or len(self.currency) != 3
                or not self.currency.isascii() or not self.currency.isalpha()
                or self.currency.upper() != self.currency):
            raise ValueError("currency must be a three-letter uppercase ASCII code")
        present = (self.last, self.bid, self.ask, self.volume)
        if all(value is None for value in present[:3]):
            raise ValueError("at least one of last, bid or ask is required")
        for name, value in (("last", self.last), ("bid", self.bid), ("ask", self.ask), ("volume", self.volume)):
            if value is not None and (isinstance(value, bool) or not math.isfinite(float(value))):
                raise ValueError(f"{name} must be finite")
            if value is not None and ((name == "volume" and value < 0) or (name != "volume" and value <= 0)):
                raise ValueError(f"{name} is outside its valid range")
        if self.bid is not None and self.ask is not None and self.bid > self.ask:
            raise ValueError("bid cannot exceed ask")


class MarketDataProvider(Protocol):
    provider_id: str

    def fetch_quote(self, instrument: str, *, received_ts: int) -> MarketQuote:
        """Fetch one quote; implementations must preserve provider timestamps."""


@dataclass(frozen=True, slots=True)
class ProviderAttempt:
    provider_id: str
    accepted: bool
    reason: str


@dataclass(frozen=True, slots=True)
class RoutedQuote:
    quote: MarketQuote
    attempts: tuple[ProviderAttempt, ...]


class ProviderUnavailableError(RuntimeError):
    def __init__(self, attempts: Sequence[ProviderAttempt]):
        self.attempts = tuple(attempts)
        super().__init__("no configured market-data provider returned an acceptable quote")


class ProviderRegistry:
    """Explicit allowlist of provider adapters; no dynamic imports or implicit vendors."""

    def __init__(self, providers: Sequence[MarketDataProvider]):
        registry: dict[str, MarketDataProvider] = {}
        for provider in providers:
            provider_id = getattr(provider, "provider_id", "")
            if not isinstance(provider_id, str) or not provider_id.strip():
                raise ValueError("every provider must expose a non-empty provider_id")
            if provider_id in registry:
                raise ValueError(f"duplicate provider_id: {provider_id}")
            registry[provider_id] = provider
        self._providers: Mapping[str, MarketDataProvider] = dict(registry)

    def get(self, provider_id: str) -> MarketDataProvider:
        try:
            return self._providers[provider_id]
        except KeyError as exc:
            raise KeyError(f"provider is not allowlisted: {provider_id}") from exc

    @property
    def provider_ids(self) -> tuple[str, ...]:
        return tuple(self._providers)


class MarketDataRouter:
    """Priority-based failover. Never averages conflicting quotes or hides provenance."""

    def __init__(self, registry: ProviderRegistry, *, provider_priority: Sequence[str]):
        if not provider_priority or len(set(provider_priority)) != len(provider_priority):
            raise ValueError("provider_priority must be non-empty and contain no duplicates")
        for provider_id in provider_priority:
            registry.get(provider_id)
        self.registry = registry
        self.provider_priority = tuple(provider_priority)

    def get_quote(self, instrument: str, *, now_ts: int, max_age_seconds: int) -> RoutedQuote:
        if not isinstance(instrument, str) or not instrument.strip():
            raise ValueError("instrument is required")
        if isinstance(now_ts, bool) or not isinstance(now_ts, int) or now_ts < 0:
            raise ValueError("now_ts must be a non-negative integer")
        if isinstance(max_age_seconds, bool) or not isinstance(max_age_seconds, int) or max_age_seconds <= 0:
            raise ValueError("max_age_seconds must be a positive integer")
        attempts: list[ProviderAttempt] = []
        for provider_id in self.provider_priority:
            provider = self.registry.get(provider_id)
            try:
                quote = provider.fetch_quote(instrument, received_ts=now_ts)
                if not isinstance(quote, MarketQuote):
                    raise TypeError("provider returned an unsupported quote type")
                if quote.provider_id != provider_id:
                    raise ValueError("provider identity does not match registered adapter")
                if quote.instrument != instrument:
                    raise ValueError("provider returned a different instrument")
                if quote.received_ts > now_ts:
                    raise ValueError("quote receive time is future-dated")
                if quote.event_ts > now_ts:
                    raise ValueError("quote is future-dated")
                if now_ts - quote.event_ts > max_age_seconds:
                    raise ValueError("quote is stale")
                attempts.append(ProviderAttempt(provider_id, True, "accepted"))
                return RoutedQuote(quote, tuple(attempts))
            except Exception as exc:
                # Do not expose provider exception text, which may contain URLs or secrets.
                attempts.append(ProviderAttempt(provider_id, False, type(exc).__name__))
        raise ProviderUnavailableError(attempts)
