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


def validate_covariance_matrix(covariance: Mapping[str, Mapping[str, float]]) -> None:
    """Fail closed unless covariance is finite, square, symmetric and PSD."""
    if not isinstance(covariance, Mapping) or not covariance:
        raise ValueError("covariance must be a non-empty mapping")
    names = tuple(covariance)
    if any(not isinstance(name, str) or not name.strip() for name in names):
        raise ValueError("covariance must contain named assets")
    for name in names:
        row = covariance[name]
        if not isinstance(row, Mapping) or set(row) != set(names):
            raise ValueError("covariance matrix must be square with matching asset keys")
    raw_values = [covariance[a][b] for a in names for b in names]
    if any(isinstance(value, bool) or not isinstance(value, (int, float)) for value in raw_values):
        raise ValueError("covariance values must be numeric and not boolean")
    matrix = [[float(covariance[a][b]) for b in names] for a in names]
    if not all(math.isfinite(value) for row in matrix for value in row):
        raise ValueError("covariance values must be finite")
    scale = max(abs(value) for row in matrix for value in row)
    tolerance = max(scale * 1e-10, math.ulp(scale) * len(names) * 8)
    size = len(names)
    for i in range(size):
        if matrix[i][i] < -tolerance:
            raise ValueError("covariance diagonal must be non-negative")
        for j in range(i + 1, size):
            if abs(matrix[i][j] - matrix[j][i]) > tolerance:
                raise ValueError("covariance matrix must be symmetric")

    # Semidefinite Schur-complement check. A zero pivot in a PSD matrix
    # requires all remaining entries in that pivot column to be zero.
    work = [row[:] for row in matrix]
    for pivot_index in range(size):
        pivot = work[pivot_index][pivot_index]
        if pivot < -tolerance:
            raise ValueError("covariance matrix must be positive semidefinite")
        if pivot <= tolerance:
            if any(abs(work[row][pivot_index]) > tolerance
                   for row in range(pivot_index + 1, size)):
                raise ValueError("covariance matrix must be positive semidefinite")
            continue
        for row in range(pivot_index + 1, size):
            for col in range(row, size):
                updated = work[col][row] - (
                    work[row][pivot_index] * work[col][pivot_index] / pivot
                )
                work[col][row] = updated
                work[row][col] = updated


def assess_portfolio_risk(returns: Mapping[str, Sequence[float]],
                          weights: Mapping[str, float]) -> PortfolioRiskReport:
    if not isinstance(returns, Mapping) or not isinstance(weights, Mapping):
        raise ValueError("returns and weights must be mappings")
    names = tuple(weights)
    if not names or set(names) != set(returns):
        raise ValueError("returns and weights must contain the same non-empty asset set")
    if any(isinstance(w, bool) or not isinstance(w, (int, float))
           or not math.isfinite(float(w)) or w < 0 for w in weights.values()):
        raise ValueError("weights must be finite numeric values and non-negative")
    if not math.isclose(sum(weights.values()), 1.0, rel_tol=1e-9, abs_tol=1e-9):
        raise ValueError("portfolio weights must sum to 1")
    for name in names:
        if not isinstance(returns[name], Sequence) or isinstance(returns[name], (str, bytes)):
            raise ValueError(f"returns for {name} must be a numeric sequence")
    lengths = {len(returns[name]) for name in names}
    if len(lengths) != 1 or next(iter(lengths)) < 3:
        raise ValueError("each asset requires the same number of at least three returns")
    for name in names:
        if any(isinstance(x, bool) or not isinstance(x, (int, float))
               or not math.isfinite(float(x)) for x in returns[name]):
            raise ValueError(f"returns for {name} contain invalid numeric values")
    n = len(returns[names[0]])
    means = {name: sum(returns[name]) / n for name in names}
    centered = {name: [x - means[name] for x in returns[name]] for name in names}
    cov: dict[str, dict[str, float]] = {a: {} for a in names}
    for a in names:
        for b in names:
            cov[a][b] = sum(x*y for x, y in zip(centered[a], centered[b])) / (n - 1)
    validate_covariance_matrix(cov)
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
    """Blend pairwise correlations toward a crisis level; reject non-PSD results."""
    if (isinstance(crisis_correlation, bool)
            or not isinstance(crisis_correlation, (int, float))
            or not math.isfinite(float(crisis_correlation))
            or not -1 <= crisis_correlation <= 1):
        raise ValueError("crisis_correlation must be finite numeric and in [-1, 1]")
    validate_covariance_matrix(covariance)
    names = tuple(covariance)
    vols = {a: math.sqrt(float(covariance[a][a])) for a in names}
    out = {a: {} for a in names}
    for a in names:
        for b in names:
            value = float(covariance[a][b])
            if a == b:
                out[a][b] = value
            else:
                denom = vols[a] * vols[b]
                corr = max(-1.0, min(1.0, value / denom)) if denom else 0.0
                out[a][b] = vols[a] * vols[b] * (0.5 * corr + 0.5 * crisis_correlation)
    validate_covariance_matrix(out)
    return out
