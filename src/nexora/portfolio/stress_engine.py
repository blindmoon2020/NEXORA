"""Multi-asset correlation and FX stress analytics.

The functions are deterministic research/risk analytics only. They do not
generate orders or authorize execution. All returns are simple returns.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Mapping, Sequence

from .risk_budget import validate_covariance_matrix


@dataclass(frozen=True, slots=True)
class MultiAssetStressScenario:
    scenario_id: str
    description: str
    asset_shocks: Mapping[str, float]
    fx_shocks: Mapping[str, float]

    def __post_init__(self) -> None:
        if (not isinstance(self.scenario_id, str) or not self.scenario_id.strip()
                or not isinstance(self.description, str) or not self.description.strip()):
            raise ValueError("scenario id and description are required")
        if not isinstance(self.asset_shocks, Mapping) or not self.asset_shocks:
            raise ValueError("asset shocks must be a non-empty mapping")
        if not isinstance(self.fx_shocks, Mapping):
            raise ValueError("FX shocks must be a mapping")
        for label, shocks in (("asset", self.asset_shocks), ("FX", self.fx_shocks)):
            for key, value in shocks.items():
                if not isinstance(key, str) or not key.strip():
                    raise ValueError(f"{label} shock keys must be non-empty strings")
                if (isinstance(value, bool) or not isinstance(value, (int, float))
                        or not math.isfinite(float(value)) or value <= -1.0):
                    raise ValueError(f"{label} shocks must be finite and greater than -100%")


@dataclass(frozen=True, slots=True)
class MultiAssetStressResult:
    scenario_id: str
    asset_base_currency_returns: Mapping[str, float]
    portfolio_return: float
    portfolio_loss_pct: float
    breached_policy: bool
    breached_suitability: bool


@dataclass(frozen=True, slots=True)
class MultiAssetStressAssessment:
    accepted: bool
    results: tuple[MultiAssetStressResult, ...]
    maximum_stress_loss_pct: float
    reasons: tuple[str, ...]


def stress_covariance_toward_equicorrelation(
    covariance: Mapping[str, Mapping[str, float]],
    *,
    target_correlation: float = 0.85,
    blend: float = 1.0,
) -> dict[str, dict[str, float]]:
    """Blend a valid correlation matrix toward a PSD equicorrelation matrix.

    A convex combination of two PSD correlation matrices remains PSD. The
    equicorrelation target is therefore constrained to [-1/(n-1), 1] for n
    positive-volatility assets. Asset variances are preserved.
    """
    validate_covariance_matrix(covariance)
    if (isinstance(target_correlation, bool)
            or not isinstance(target_correlation, (int, float))
            or not math.isfinite(float(target_correlation))
            or not -1.0 <= target_correlation <= 1.0):
        raise ValueError("target_correlation must be finite and in [-1, 1]")
    if (isinstance(blend, bool) or not isinstance(blend, (int, float))
            or not math.isfinite(float(blend)) or not 0.0 <= blend <= 1.0):
        raise ValueError("blend must be finite and in [0, 1]")

    names = tuple(covariance)
    vol = {name: math.sqrt(max(0.0, float(covariance[name][name]))) for name in names}
    active = tuple(name for name in names if vol[name] > 0.0)
    count = len(active)
    if count > 1:
        lower_bound = -1.0 / (count - 1)
        if target_correlation < lower_bound - 1e-12:
            raise ValueError("target_correlation would create a non-PSD equicorrelation matrix")

    result = {name: {other: 0.0 for other in names} for name in names}
    for name in names:
        result[name][name] = float(covariance[name][name])
    for i, left in enumerate(active):
        for right in active[i + 1:]:
            original = float(covariance[left][right]) / (vol[left] * vol[right])
            original = max(-1.0, min(1.0, original))
            stressed = (1.0 - float(blend)) * original + float(blend) * float(target_correlation)
            value = vol[left] * vol[right] * stressed
            result[left][right] = value
            result[right][left] = value
    validate_covariance_matrix(result)
    return result


def assess_multi_asset_stress(
    weights: Mapping[str, float],
    quote_currencies: Mapping[str, str],
    scenarios: Sequence[MultiAssetStressScenario],
    *,
    base_currency: str,
    max_stress_loss_pct: float,
    customer_loss_ceiling_pct: float | None = None,
) -> MultiAssetStressAssessment:
    """Apply simultaneous local-asset and FX shocks in the portfolio base currency.

    FX shocks represent the percentage return of one unit of each foreign
    quote currency measured in the portfolio base currency.
    """
    if not isinstance(weights, Mapping) or not weights:
        raise ValueError("portfolio weights must be a non-empty mapping")
    assets = set(weights)
    if not isinstance(quote_currencies, Mapping) or set(quote_currencies) != assets:
        raise ValueError("quote currencies must identify every and only portfolio asset")
    if not isinstance(base_currency, str) or len(base_currency) != 3 or not base_currency.isascii() or not base_currency.isalpha() or base_currency.upper() != base_currency:
        raise ValueError("base_currency must be a three-letter uppercase code")
    if (isinstance(max_stress_loss_pct, bool)
            or not isinstance(max_stress_loss_pct, (int, float))
            or not math.isfinite(float(max_stress_loss_pct)) or max_stress_loss_pct < 0):
        raise ValueError("max_stress_loss_pct must be finite and non-negative")
    if customer_loss_ceiling_pct is not None and (
        isinstance(customer_loss_ceiling_pct, bool)
        or not isinstance(customer_loss_ceiling_pct, (int, float))
        or not math.isfinite(float(customer_loss_ceiling_pct))
        or customer_loss_ceiling_pct < 0
    ):
        raise ValueError("customer_loss_ceiling_pct must be finite and non-negative")
    if any(isinstance(value, bool) or not isinstance(value, (int, float))
           or not math.isfinite(float(value)) or value < 0 for value in weights.values()):
        raise ValueError("weights must be finite and non-negative")
    if not math.isclose(sum(weights.values()), 1.0, rel_tol=1e-9, abs_tol=1e-9):
        raise ValueError("weights must sum to one")
    for asset, currency in quote_currencies.items():
        if (not isinstance(asset, str) or not asset.strip()
                or not isinstance(currency, str) or len(currency) != 3
                or not currency.isascii() or not currency.isalpha()
                or currency.upper() != currency):
            raise ValueError(f"invalid quote currency for {asset}")

    required_fx = {currency for currency in quote_currencies.values() if currency != base_currency}
    if not isinstance(scenarios, Sequence) or isinstance(scenarios, (str, bytes)) or not scenarios:
        raise ValueError("at least one stress scenario is required")
    if any(not isinstance(item, MultiAssetStressScenario) for item in scenarios):
        raise TypeError("scenarios must contain MultiAssetStressScenario values")
    if len({item.scenario_id for item in scenarios}) != len(scenarios):
        raise ValueError("scenario ids must be unique")

    results: list[MultiAssetStressResult] = []
    for scenario in scenarios:
        if set(scenario.asset_shocks) != assets:
            raise ValueError("each scenario must provide an explicit shock for every asset")
        if set(scenario.fx_shocks) != required_fx:
            raise ValueError("each scenario must provide FX shocks for every foreign currency and no others")
        base_returns: dict[str, float] = {}
        for asset in assets:
            local_shock = float(scenario.asset_shocks[asset])
            fx_shock = float(scenario.fx_shocks[quote_currencies[asset]]) if quote_currencies[asset] != base_currency else 0.0
            combined = (1.0 + local_shock) * (1.0 + fx_shock) - 1.0
            if not math.isfinite(combined) or combined <= -1.0:
                raise ValueError("combined base-currency stress return is invalid")
            base_returns[asset] = combined
        portfolio_return = sum(float(weights[asset]) * base_returns[asset] for asset in assets)
        if not math.isfinite(portfolio_return):
            raise ValueError("portfolio stress return is non-finite")
        loss_pct = max(0.0, -portfolio_return * 100.0)
        results.append(MultiAssetStressResult(
            scenario.scenario_id,
            dict(base_returns),
            portfolio_return,
            loss_pct,
            loss_pct > max_stress_loss_pct,
            customer_loss_ceiling_pct is not None and loss_pct > customer_loss_ceiling_pct,
        ))

    maximum = max(item.portfolio_loss_pct for item in results)
    reasons: list[str] = []
    if maximum > max_stress_loss_pct:
        reasons.append("portfolio_stress_loss_exceeds_policy_limit")
    if customer_loss_ceiling_pct is not None and maximum > customer_loss_ceiling_pct:
        reasons.append("portfolio_stress_loss_exceeds_customer_suitability_ceiling")
    return MultiAssetStressAssessment(not reasons, tuple(results), maximum, tuple(reasons))
