"""Dependency-free portfolio covariance and risk contribution analysis."""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Mapping, Sequence


@dataclass(frozen=True, slots=True)
class PortfolioRiskReport:
    volatility: float
    marginal_risk: Mapping[str, float]
    risk_contribution: Mapping[str, float]
    covariance: Mapping[str, Mapping[str, float]]


def assess_portfolio_risk(returns: Mapping[str, Sequence[float]],
                          weights: Mapping[str, float]) -> PortfolioRiskReport:
    names = tuple(weights)
    if not names or set(names) != set(returns):
        raise ValueError("returns and weights must contain the same non-empty asset set")
    if any(not math.isfinite(float(w)) or w < 0 for w in weights.values()):
        raise ValueError("weights must be finite and non-negative")
    if not math.isclose(sum(weights.values()), 1.0, rel_tol=1e-9, abs_tol=1e-9):
        raise ValueError("portfolio weights must sum to 1")
    lengths = {len(returns[name]) for name in names}
    if len(lengths) != 1 or next(iter(lengths)) < 3:
        raise ValueError("each asset requires the same number of at least three returns")
    for name in names:
        if not all(math.isfinite(float(x)) for x in returns[name]):
            raise ValueError(f"returns for {name} contain non-finite values")
    n = len(returns[names[0]])
    means = {name: sum(returns[name]) / n for name in names}
    centered = {name: [x - means[name] for x in returns[name]] for name in names}
    cov: dict[str, dict[str, float]] = {a: {} for a in names}
    for a in names:
        for b in names:
            cov[a][b] = sum(x*y for x, y in zip(centered[a], centered[b])) / (n - 1)
    cw = {a: sum(cov[a][b] * weights[b] for b in names) for a in names}
    variance = sum(weights[a] * cw[a] for a in names)
    if not math.isfinite(variance) or variance < -1e-12:
        raise ValueError("invalid portfolio variance")
    variance = max(0.0, variance)
    volatility = math.sqrt(variance)
    marginal = {a: (cw[a] / volatility if volatility > 0 else 0.0) for a in names}
    contributions = {a: (weights[a] * cw[a] / variance if variance > 0 else 0.0) for a in names}
    return PortfolioRiskReport(volatility, marginal, contributions, cov)


def stress_correlations(covariance: Mapping[str, Mapping[str, float]],
                        crisis_correlation: float = 0.85) -> dict[str, dict[str, float]]:
    """Blend pairwise correlations toward a crisis level while preserving volatilities."""
    if not math.isfinite(crisis_correlation) or not -1 <= crisis_correlation <= 1:
        raise ValueError("crisis_correlation must be finite and in [-1, 1]")
    names = tuple(covariance)
    vols: dict[str, float] = {}
    for a in names:
        diagonal = float(covariance[a][a])
        if not math.isfinite(diagonal) or diagonal < 0:
            raise ValueError("covariance diagonal must be finite and non-negative")
        vols[a] = math.sqrt(diagonal)
    out = {a: {} for a in names}
    for a in names:
        for b in names:
            value = float(covariance[a][b])
            if not math.isfinite(value):
                raise ValueError("covariance values must be finite")
            if a == b:
                out[a][b] = value
            else:
                denom = vols[a] * vols[b]
                corr = max(-1.0, min(1.0, value / denom)) if denom else 0.0
                out[a][b] = vols[a] * vols[b] * (0.5 * corr + 0.5 * crisis_correlation)
    return out
