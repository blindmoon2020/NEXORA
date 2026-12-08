"""Point-in-time market-series alignment and FX conversion controls.

Calendar timestamps and corporate-action evidence must be supplied by an
authoritative, licensed source. This module validates their consistency; it
does not create exchange calendars or certify vendor data.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import re
from typing import Literal, Sequence


def _identifier(name: str, value: object) -> None:
    if not isinstance(value, str) or not value or value != value.strip():
        raise ValueError(f"{name} must be a non-empty normalized string")


def _timestamp(name: str, value: object) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{name} must be a non-negative integer timestamp")


def _currency(name: str, value: object) -> None:
    if not isinstance(value, str) or not re.fullmatch(r"[A-Z]{3}", value):
        raise ValueError(f"{name} must be an uppercase three-letter currency code")


def _finite_return(name: str, value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a finite numeric return")
    try:
        number = float(value)
    except (OverflowError, TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a finite numeric return") from exc
    if not math.isfinite(number) or number <= -1:
        raise ValueError(f"{name} must be finite and greater than -100%")
    return number


@dataclass(frozen=True, slots=True)
class ResearchPriceObservation:
    instrument_id: str
    timestamp: int
    price: float
    currency: str
    calendar_id: str
    source_id: str

    def __post_init__(self) -> None:
        _identifier("instrument_id", self.instrument_id)
        _timestamp("timestamp", self.timestamp)
        if isinstance(self.price, bool) or not isinstance(self.price, (int, float)):
            raise ValueError("price must be finite and positive")
        try:
            price = float(self.price)
        except (OverflowError, TypeError, ValueError) as exc:
            raise ValueError("price must be finite and positive") from exc
        if not math.isfinite(price) or price <= 0:
            raise ValueError("price must be finite and positive")
        _currency("currency", self.currency)
        _identifier("calendar_id", self.calendar_id)
        _identifier("source_id", self.source_id)


@dataclass(frozen=True, slots=True)
class CorporateActionEvidence:
    instrument_id: str
    source_id: str
    dataset_version: str
    adjusted_through_timestamp: int
    known_at_timestamp: int
    complete: bool

    def __post_init__(self) -> None:
        _identifier("instrument_id", self.instrument_id)
        _identifier("source_id", self.source_id)
        _identifier("dataset_version", self.dataset_version)
        _timestamp("adjusted_through_timestamp", self.adjusted_through_timestamp)
        _timestamp("known_at_timestamp", self.known_at_timestamp)
        if type(self.complete) is not bool:
            raise ValueError("complete must be a strict boolean")


@dataclass(frozen=True, slots=True)
class MarketSeriesValidationReport:
    instrument_id: str
    currency: str
    calendar_id: str
    expected_count: int
    received_count: int
    missing_timestamps: tuple[int, ...]
    unexpected_timestamps: tuple[int, ...]
    stale: bool
    corporate_action_coverage_valid: bool
    issues: tuple[str, ...]

    @property
    def acceptable(self) -> bool:
        return not self.issues

    def require_acceptable(self) -> None:
        if not self.acceptable:
            raise ValueError("research market series rejected: " + "; ".join(self.issues))


def validate_market_series(
    observations: Sequence[ResearchPriceObservation],
    *,
    expected_timestamps: Sequence[int],
    as_of_timestamp: int,
    max_age_seconds: int,
    expected_currency: str,
    expected_calendar_id: str,
    corporate_action_evidence: CorporateActionEvidence | None = None,
    require_corporate_action_adjustment: bool = False,
) -> MarketSeriesValidationReport:
    """Validate observations against a supplied authoritative calendar schedule."""
    if isinstance(observations, (str, bytes)) or not isinstance(observations, Sequence):
        raise TypeError("observations must be a sequence")
    if isinstance(expected_timestamps, (str, bytes)) or not isinstance(expected_timestamps, Sequence):
        raise TypeError("expected_timestamps must be a sequence")
    if not observations:
        raise ValueError("at least one market observation is required")
    if not expected_timestamps:
        raise ValueError("expected calendar timestamps are required")
    _timestamp("as_of_timestamp", as_of_timestamp)
    if isinstance(max_age_seconds, bool) or not isinstance(max_age_seconds, int) or max_age_seconds <= 0:
        raise ValueError("max_age_seconds must be a positive integer")
    _currency("expected_currency", expected_currency)
    _identifier("expected_calendar_id", expected_calendar_id)
    if type(require_corporate_action_adjustment) is not bool:
        raise ValueError("require_corporate_action_adjustment must be a strict boolean")

    expected = tuple(expected_timestamps)
    actual_rows = tuple(observations)
    if any(not isinstance(row, ResearchPriceObservation) for row in actual_rows):
        raise TypeError("observations must contain ResearchPriceObservation values")
    for timestamp in expected:
        _timestamp("expected calendar timestamp", timestamp)
    if any(left >= right for left, right in zip(expected, expected[1:])):
        raise ValueError("expected calendar timestamps must be strictly increasing and unique")
    actual = tuple(row.timestamp for row in actual_rows)
    if any(left >= right for left, right in zip(actual, actual[1:])):
        raise ValueError("market observations must be strictly increasing and unique")

    instrument_ids = {row.instrument_id for row in actual_rows}
    currencies = {row.currency for row in actual_rows}
    calendars = {row.calendar_id for row in actual_rows}
    sources = {row.source_id for row in actual_rows}
    if len(instrument_ids) != 1 or len(currencies) != 1 or len(calendars) != 1:
        raise ValueError("one series must contain exactly one instrument, currency and calendar")
    if len(sources) != 1:
        raise ValueError("one series must have one consistent source identifier")
    instrument_id = actual_rows[0].instrument_id
    if actual_rows[0].currency != expected_currency:
        raise ValueError("market series currency does not match requested research currency")
    if actual_rows[0].calendar_id != expected_calendar_id:
        raise ValueError("market series calendar does not match authoritative calendar")

    expected_set, actual_set = set(expected), set(actual)
    missing = tuple(timestamp for timestamp in expected if timestamp not in actual_set)
    unexpected = tuple(timestamp for timestamp in actual if timestamp not in expected_set)
    future = any(timestamp > as_of_timestamp for timestamp in actual)
    stale = as_of_timestamp - actual[-1] > max_age_seconds or future

    if corporate_action_evidence is not None and not isinstance(corporate_action_evidence, CorporateActionEvidence):
        raise TypeError("corporate_action_evidence must be CorporateActionEvidence")

    coverage_valid = True
    if require_corporate_action_adjustment:
        evidence = corporate_action_evidence
        coverage_valid = (
            evidence is not None
            and evidence.instrument_id == instrument_id
            and evidence.complete is True
            and evidence.known_at_timestamp <= as_of_timestamp
            and evidence.adjusted_through_timestamp >= actual[-1]
        )
    elif corporate_action_evidence is not None:
        coverage_valid = corporate_action_evidence.instrument_id == instrument_id

    issues: list[str] = []
    if missing:
        issues.append("missing_expected_calendar_observations")
    if unexpected:
        issues.append("observations_outside_calendar_schedule")
    if stale:
        issues.append("stale_or_future_dated_observations")
    if not coverage_valid:
        issues.append("corporate_action_adjustment_evidence_missing_or_incomplete")
    return MarketSeriesValidationReport(
        instrument_id=instrument_id,
        currency=expected_currency,
        calendar_id=expected_calendar_id,
        expected_count=len(expected),
        received_count=len(actual),
        missing_timestamps=missing,
        unexpected_timestamps=unexpected,
        stale=stale,
        corporate_action_coverage_valid=coverage_valid,
        issues=tuple(issues),
    )


def convert_return_to_base_currency(
    local_asset_return: float,
    fx_return: float,
    *,
    quote_convention: Literal["base_per_local", "local_per_base"],
) -> float:
    """Convert a local-asset return using an aligned FX return.

    base_per_local: FX quote is units of base currency per one local unit.
    local_per_base: FX quote is units of local currency per one base unit.
    """
    asset = _finite_return("local_asset_return", local_asset_return)
    fx = _finite_return("fx_return", fx_return)
    if quote_convention == "base_per_local":
        converted = (1.0 + asset) * (1.0 + fx) - 1.0
    elif quote_convention == "local_per_base":
        converted = (1.0 + asset) / (1.0 + fx) - 1.0
    else:
        raise ValueError("quote_convention must be base_per_local or local_per_base")
    if not math.isfinite(converted):
        raise ValueError("base-currency return is not finite")
    return converted
