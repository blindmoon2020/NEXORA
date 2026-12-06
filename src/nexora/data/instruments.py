"""Verified instrument and venue metadata contracts.

Adapted from the asset-master design in aurora-quant-platform. No source
catalogue rows are imported: unverified market hours and contract assumptions
must never become executable instrument facts.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import re
from typing import Mapping
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


_CURRENCY = re.compile(r"^[A-Z]{3}$")


def _required_text(name: str, value: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string")


@dataclass(frozen=True, slots=True)
class Venue:
    venue_id: str
    name: str
    country_code: str
    timezone: str
    currency: str
    verified: bool

    def __post_init__(self) -> None:
        for name, value in (("venue_id", self.venue_id), ("name", self.name),
                            ("country_code", self.country_code)):
            _required_text(name, value)
        if not _CURRENCY.fullmatch(self.currency):
            raise ValueError("venue currency must be a three-letter uppercase code")
        try:
            ZoneInfo(self.timezone)
        except (ZoneInfoNotFoundError, TypeError) as exc:
            raise ValueError("venue timezone must be a valid IANA timezone") from exc
        if not isinstance(self.verified, bool):
            raise TypeError("venue verified flag must be boolean")


@dataclass(frozen=True, slots=True)
class Instrument:
    instrument_id: str
    symbol: str
    asset_class: str
    venue_id: str
    quote_currency: str
    contract_multiplier: float
    tick_size: float
    tick_value: float
    settlement_cycle: str
    verified: bool
    active: bool = True

    def __post_init__(self) -> None:
        for name, value in (
            ("instrument_id", self.instrument_id), ("symbol", self.symbol),
            ("asset_class", self.asset_class), ("venue_id", self.venue_id),
            ("settlement_cycle", self.settlement_cycle),
        ):
            _required_text(name, value)
        if not _CURRENCY.fullmatch(self.quote_currency):
            raise ValueError("quote_currency must be a three-letter uppercase code")
        for name, value in (
            ("contract_multiplier", self.contract_multiplier),
            ("tick_size", self.tick_size), ("tick_value", self.tick_value),
        ):
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"{name} must be numeric")
            if not math.isfinite(float(value)) or value <= 0:
                raise ValueError(f"{name} must be finite and positive")
        if not isinstance(self.verified, bool) or not isinstance(self.active, bool):
            raise TypeError("verified and active flags must be boolean")


class UnknownInstrumentError(KeyError):
    """Raised when an instrument or venue has not been explicitly registered."""


class UnverifiedInstrumentError(ValueError):
    """Raised when metadata is present but not approved for investment use."""


class InstrumentRegistry:
    """Explicit registry: unknown symbols and unverified metadata fail closed."""

    def __init__(
        self,
        *,
        venues: Mapping[str, Venue] | None = None,
        instruments: Mapping[str, Instrument] | None = None,
    ) -> None:
        self._venues: dict[str, Venue] = {}
        self._instruments: dict[str, Instrument] = {}
        self._venue_symbols: dict[tuple[str, str], str] = {}
        for venue in (venues or {}).values():
            self.register_venue(venue)
        for instrument in (instruments or {}).values():
            self.register_instrument(instrument)

    def register_venue(self, venue: Venue) -> None:
        if not isinstance(venue, Venue):
            raise TypeError("venue must be a Venue")
        if venue.venue_id in self._venues:
            raise ValueError(f"duplicate venue_id: {venue.venue_id}")
        self._venues[venue.venue_id] = venue

    def register_instrument(self, instrument: Instrument) -> None:
        if not isinstance(instrument, Instrument):
            raise TypeError("instrument must be an Instrument")
        if instrument.instrument_id in self._instruments:
            raise ValueError(f"duplicate instrument_id: {instrument.instrument_id}")
        if instrument.venue_id not in self._venues:
            raise UnknownInstrumentError(f"unknown venue: {instrument.venue_id}")
        key = (instrument.venue_id, instrument.symbol)
        if key in self._venue_symbols:
            raise ValueError(f"duplicate symbol on venue: {key}")
        self._instruments[instrument.instrument_id] = instrument
        self._venue_symbols[key] = instrument.instrument_id

    def get(self, instrument_id: str) -> Instrument:
        try:
            return self._instruments[instrument_id]
        except KeyError as exc:
            raise UnknownInstrumentError(instrument_id) from exc

    def resolve(self, *, venue_id: str, symbol: str) -> Instrument:
        try:
            instrument_id = self._venue_symbols[(venue_id, symbol)]
        except KeyError as exc:
            raise UnknownInstrumentError(f"{venue_id}:{symbol}") from exc
        return self.get(instrument_id)

    def require_investment_ready(self, instrument_id: str) -> Instrument:
        instrument = self.get(instrument_id)
        venue = self._venues[instrument.venue_id]
        if not instrument.active:
            raise UnverifiedInstrumentError("instrument is inactive")
        if not instrument.verified or not venue.verified:
            raise UnverifiedInstrumentError("instrument and venue metadata must both be verified")
        return instrument

    @property
    def instrument_count(self) -> int:
        return len(self._instruments)

    @property
    def venue_count(self) -> int:
        return len(self._venues)
