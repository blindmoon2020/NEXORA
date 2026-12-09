"""Factor-model risk decomposition for long-only institutional portfolios."""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Mapping

from .risk_budget import validate_covariance_matrix


@dataclass(frozen=True, slots=True)
class FactorRiskReport:
    factor_exposure: Mapping[str, float]
    factor_covariance: Mapping[str, Mapping[str, float]]
    factor_variance: float
    specific_variance: float
    total_variance: float
    factor_risk_contribution: Mapping[str, float]
    specific_risk_contribution: Mapping[str, float]
    factor_volatility: float
    specific_volatility: float
    total_volatility: float


def assess_factor_risk(
    weights: Mapping[str, float],
    factor_loadings: Mapping[str, Mapping[str, float]],
    factor_covariance: Mapping[str, Mapping[str, float]],
    specific_variances: Mapping[str, float],
) -> FactorRiskReport:
    """Decompose portfolio variance into systematic factor and specific risk.

    Factor loadings are linear sensitivities; factor covariance and specific
    variances must use the same return horizon and currency convention.
    """
    if not isinstance(weights, Mapping) or not weights:
        raise ValueError("weights must be a non-empty mapping")
    assets = set(weights)
    if not isinstance(factor_loadings, Mapping) or set(factor_loadings) != assets:
        raise ValueError("factor loadings must identify every and only portfolio asset")
    if not isinstance(specific_variances, Mapping) or set(specific_variances) != assets:
        raise ValueError("specific variances must identify every and only portfolio asset")

    clean_weights: dict[str, float] = {}
    for asset, weight in weights.items():
        if (not isinstance(asset, str) or not asset.strip()
                or isinstance(weight, bool) or not isinstance(weight, (int, float))
                or not math.isfinite(float(weight)) or weight < 0):
            raise ValueError("asset identifiers and weights must be valid")
        clean_weights[asset] = float(weight)
    if not math.isclose(sum(clean_weights.values()), 1.0, rel_tol=1e-9, abs_tol=1e-9):
        raise ValueError("portfolio weights must sum to one")

    factors: set[str] | None = None
    clean_loadings: dict[str, dict[str, float]] = {}
    for asset, loadings in factor_loadings.items():
        if not isinstance(loadings, Mapping) or not loadings:
            raise ValueError(f"factor loadings for {asset} must be a non-empty mapping")
        current_factors = set(loadings)
        if factors is None:
            factors = current_factors
        elif current_factors != factors:
            raise ValueError("every asset must have the same explicit factor set")
        clean_loadings[asset] = {}
        for factor, beta in loadings.items():
            if not isinstance(factor, str) or not factor.strip():
                raise ValueError("factor identifiers must be non-empty strings")
            if (isinstance(beta, bool) or not isinstance(beta, (int, float))
                    or not math.isfinite(float(beta))):
                raise ValueError("factor loadings must be finite numeric values")
            clean_loadings[asset][factor] = float(beta)

    assert factors is not None
    if not isinstance(factor_covariance, Mapping) or set(factor_covariance) != factors:
        raise ValueError("factor covariance must identify every and only configured factor")
    validate_covariance_matrix(factor_covariance)

    clean_specific: dict[str, float] = {}
    for asset, variance in specific_variances.items():
        if (isinstance(variance, bool) or not isinstance(variance, (int, float))
                or not math.isfinite(float(variance)) or variance < 0):
            raise ValueError("specific variances must be finite and non-negative")
        clean_specific[asset] = float(variance)

    ordered_factors = tuple(factor_covariance)
    exposure = {
        factor: sum(clean_weights[asset] * clean_loadings[asset][factor] for asset in assets)
        for factor in ordered_factors
    }
    covariance_times_exposure = {
        factor: sum(float(factor_covariance[factor][other]) * exposure[other]
                    for other in ordered_factors)
        for factor in ordered_factors
    }
    factor_variance = sum(exposure[factor] * covariance_times_exposure[factor]
                          for factor in ordered_factors)
    specific_variance = sum(clean_weights[asset] ** 2 * clean_specific[asset]
                            for asset in assets)
    if (not math.isfinite(factor_variance) or factor_variance < -1e-12
            or not math.isfinite(specific_variance)):
        raise ValueError("factor model produced invalid portfolio variance")
    factor_variance = max(0.0, factor_variance)
    total_variance = factor_variance + specific_variance
    if not math.isfinite(total_variance) or total_variance < 0:
        raise ValueError("total factor-model variance is invalid")

    if total_variance > 0:
        factor_contribution = {
            factor: exposure[factor] * covariance_times_exposure[factor] / total_variance
            for factor in ordered_factors
        }
        specific_contribution = {
            asset: clean_weights[asset] ** 2 * clean_specific[asset] / total_variance
            for asset in assets
        }
    else:
        factor_contribution = {factor: 0.0 for factor in ordered_factors}
        specific_contribution = {asset: 0.0 for asset in assets}

    if any(not math.isfinite(value) for value in (
        *factor_contribution.values(), *specific_contribution.values()
    )):
        raise ValueError("factor risk contributions are non-finite")
    return FactorRiskReport(
        dict(exposure),
        {factor: dict(factor_covariance[factor]) for factor in ordered_factors},
        factor_variance,
        specific_variance,
        total_variance,
        dict(factor_contribution),
        dict(specific_contribution),
        math.sqrt(factor_variance),
        math.sqrt(specific_variance),
        math.sqrt(total_variance),
    )
