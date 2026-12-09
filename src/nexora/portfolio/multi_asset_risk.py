"""Timestamp-aligned, base-currency multi-asset portfolio risk primitives.

Returns are simple returns. FX returns must represent the change in base-currency
value of one unit of the asset's quote currency. Missing observations are never
forward-filled or silently dropped.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import re
from typing import Mapping, Sequence

from .risk_budget import PortfolioRiskReport, assess_portfolio_risk

_CURRENCY = re.compile(r"^[A-Z]{3}$")


@dataclass(frozen=True, slots=True)
class ReturnObservation:
    timestamp: int
    value: float

    def __post_init__(self) -> None:
        if isinstance(self.timestamp, bool) or not isinstance(self.timestamp, int) or self.timestamp < 0:
            raise ValueError("return timestamp must be a non-negative integer")
        if (isinstance(self.value, bool) or not isinstance(self.value, (int, float))
                or not math.isfinite(float(self.value)) or self.value <= -1.0):
            raise ValueError("simple return must be finite and greater than -100%")


@dataclass(frozen=True, slots=True)
class BaseCurrencyReturnPanel:
    base_currency: str
    timestamps: tuple[int, ...]
    returns: Mapping[str, tuple[float, ...]]
    source_currencies: Mapping[str, str]


@dataclass(frozen=True, slots=True)
class MultiAssetRiskResult:
    panel: BaseCurrencyReturnPanel
    risk: PortfolioRiskReport


def _validate_series(name: str, observations: Sequence[ReturnObservation]) -> tuple[ReturnObservation, ...]:
    if not isinstance(observations, Sequence) or isinstance(observations, (str, bytes)) or not observations:
        raise ValueError(f"{name} observations must be a non-empty sequence")
    result = tuple(observations)
    if any(not isinstance(item, ReturnObservation) for item in result):
        raise TypeError(f"{name} observations must contain ReturnObservation values")
    timestamps = tuple(item.timestamp for item in result)
    if timestamps != tuple(sorted(set(timestamps))):
        raise ValueError(f"{name} timestamps must be unique and strictly increasing")
    return result


def build_base_currency_return_panel(
    local_returns: Mapping[str, Sequence[ReturnObservation]],
    quote_currencies: Mapping[str, str],
    fx_returns: Mapping[str, Sequence[ReturnObservation]],
    *,
    base_currency: str,
    now_ts: int,
    max_age_seconds: int = 86_400,
    min_observations: int = 30,
) -> BaseCurrencyReturnPanel:
    """Align all series exactly and convert local returns to base-currency returns.

    For foreign assets: (1 + local asset return) * (1 + FX return) - 1.
    FX return is the return of one unit of quote currency measured in base currency.
    """
    if not isinstance(base_currency, str) or not _CURRENCY.fullmatch(base_currency):
        raise ValueError("base_currency must be a three-letter uppercase code")
    if isinstance(now_ts, bool) or not isinstance(now_ts, int) or now_ts < 0:
        raise ValueError("now_ts must be a non-negative integer")
    if isinstance(max_age_seconds, bool) or not isinstance(max_age_seconds, int) or max_age_seconds < 1:
        raise ValueError("max_age_seconds must be a positive integer")
    if isinstance(min_observations, bool) or not isinstance(min_observations, int) or min_observations < 3:
        raise ValueError("min_observations must be an integer of at least three")
    if not isinstance(local_returns, Mapping) or not local_returns:
        raise ValueError("local_returns must be a non-empty mapping")
    if not isinstance(quote_currencies, Mapping) or set(local_returns) != set(quote_currencies):
        raise ValueError("quote_currencies must identify every and only portfolio asset")
    if not isinstance(fx_returns, Mapping):
        raise ValueError("fx_returns must be a mapping")

    local = {asset: _validate_series(f"asset {asset}", series)
             for asset, series in local_returns.items()}
    currencies: dict[str, str] = {}
    for asset, currency in quote_currencies.items():
        if not isinstance(asset, str) or not asset.strip():
            raise ValueError("asset identifiers must be non-empty strings")
        if not isinstance(currency, str) or not _CURRENCY.fullmatch(currency):
            raise ValueError(f"quote currency for {asset} is invalid")
        currencies[asset] = currency

    expected_timestamps = set(item.timestamp for item in next(iter(local.values())))
    if len(expected_timestamps) < min_observations:
        raise ValueError("insufficient aligned observations")
    for asset, observations in local.items():
        if set(item.timestamp for item in observations) != expected_timestamps:
            raise ValueError(f"asset {asset} timestamps are not exactly aligned")

    required_fx = {currency for currency in currencies.values() if currency != base_currency}
    if set(fx_returns) != required_fx:
        raise ValueError("FX return series must exist for every foreign quote currency and no others")
    fx = {currency: _validate_series(f"FX {currency}/{base_currency}", series)
          for currency, series in fx_returns.items()}
    for currency, observations in fx.items():
        if set(item.timestamp for item in observations) != expected_timestamps:
            raise ValueError(f"FX {currency}/{base_currency} timestamps are not exactly aligned")

    timestamps = tuple(sorted(expected_timestamps))
    if timestamps[-1] > now_ts:
        raise ValueError("return panel contains future-dated observations")
    if now_ts - timestamps[-1] > max_age_seconds:
        raise ValueError("return panel latest observation is stale")

    fx_by_currency = {
        currency: {item.timestamp: float(item.value) for item in observations}
        for currency, observations in fx.items()
    }
    output: dict[str, tuple[float, ...]] = {}
    for asset, observations in local.items():
        currency = currencies[asset]
        if currency == base_currency:
            values = tuple(float(item.value) for item in observations)
        else:
            fx_values = fx_by_currency[currency]
            values = tuple(
                (1.0 + float(item.value)) * (1.0 + fx_values[item.timestamp]) - 1.0
                for item in observations
            )
        if any(not math.isfinite(value) or value <= -1.0 for value in values):
            raise ValueError(f"base-currency return conversion invalid for {asset}")
        output[asset] = values
    return BaseCurrencyReturnPanel(base_currency, timestamps, output, dict(currencies))


def assess_multi_asset_portfolio_risk(
    local_returns: Mapping[str, Sequence[ReturnObservation]],
    quote_currencies: Mapping[str, str],
    fx_returns: Mapping[str, Sequence[ReturnObservation]],
    weights: Mapping[str, float],
    *,
    base_currency: str,
    now_ts: int,
    max_age_seconds: int = 86_400,
    min_observations: int = 30,
) -> MultiAssetRiskResult:
    """Build a strict base-currency panel and calculate covariance-based portfolio risk."""
    if set(weights) != set(local_returns):
        raise ValueError("portfolio weights must identify every and only return-series asset")
    panel = build_base_currency_return_panel(
        local_returns, quote_currencies, fx_returns, base_currency=base_currency,
        now_ts=now_ts, max_age_seconds=max_age_seconds,
        min_observations=min_observations,
    )
    risk = assess_portfolio_risk(panel.returns, weights)
    return MultiAssetRiskResult(panel, risk)


def aggregate_overlapping_exposures(
    weights: Mapping[str, float],
    classifications: Mapping[str, Mapping[str, str]],
    *,
    required_dimensions: Sequence[str] = (),
    max_exposure_by_dimension: Mapping[str, float] | None = None,
) -> Mapping[str, Mapping[str, float]]:
    """Aggregate normalized weights across overlapping classification dimensions."""
    if not isinstance(weights, Mapping) or not weights or set(weights) != set(classifications):
        raise ValueError("weights and classifications must identify the same non-empty asset set")
    clean_weights: dict[str, float] = {}
    for asset, weight in weights.items():
        if (not isinstance(asset, str) or not asset.strip()
                or isinstance(weight, bool) or not isinstance(weight, (int, float))
                or not math.isfinite(float(weight)) or weight < 0):
            raise ValueError("asset identifiers and weights must be valid")
        clean_weights[asset] = float(weight)
    if not math.isclose(sum(clean_weights.values()), 1.0, rel_tol=1e-9, abs_tol=1e-9):
        raise ValueError("portfolio weights must sum to one")

    required = tuple(required_dimensions)
    if len(set(required)) != len(required) or any(
        not isinstance(item, str) or not item.strip() for item in required
    ):
        raise ValueError("required dimensions must be unique non-empty strings")
    exposure: dict[str, dict[str, float]] = {}
    for asset, dimensions in classifications.items():
        if not isinstance(dimensions, Mapping):
            raise ValueError(f"classifications for {asset} must be a mapping")
        if any(dim not in dimensions for dim in required):
            raise ValueError(f"asset {asset} is missing a required exposure dimension")
        for dimension, category in dimensions.items():
            if (not isinstance(dimension, str) or not dimension.strip()
                    or not isinstance(category, str) or not category.strip()):
                raise ValueError("exposure dimensions and categories must be non-empty strings")
            bucket = exposure.setdefault(dimension, {})
            bucket[category] = bucket.get(category, 0.0) + clean_weights[asset]

    limits = max_exposure_by_dimension or {}
    if not isinstance(limits, Mapping):
        raise ValueError("exposure limits must be a mapping")
    for dimension, limit in limits.items():
        if (dimension not in exposure or isinstance(limit, bool)
                or not isinstance(limit, (int, float))
                or not math.isfinite(float(limit)) or not 0 < limit <= 1):
            raise ValueError(f"invalid concentration limit for dimension {dimension}")
        if any(value > float(limit) + 1e-12 for value in exposure[dimension].values()):
            raise ValueError(f"concentration limit breached for dimension {dimension}")
    return {dimension: dict(sorted(buckets.items()))
            for dimension, buckets in sorted(exposure.items())}
