"""Correlation-aware equal-risk-contribution allocation.

The coordinate update is adapted from aurora-quant-platform's ERC allocator,
but is wrapped in NEXORA covariance validation and convergence checks.
It is an allocation primitive, not an investment recommendation.
"""
from __future__ import annotations

import math
from typing import Mapping

from .risk_budget import validate_covariance_matrix


def equal_risk_weights(
    covariance: Mapping[str, Mapping[str, float]],
    *,
    max_iterations: int = 2_000,
    tolerance: float = 1e-10,
) -> dict[str, float]:
    """Return long-only weights with approximately equal risk contribution.

    Zero-variance sleeves are excluded because their risk cannot be budgeted.
    A non-convergent or invalid matrix is rejected rather than returning a
    plausible-looking allocation.
    """
    validate_covariance_matrix(covariance)
    if isinstance(max_iterations, bool) or not isinstance(max_iterations, int) or max_iterations < 1:
        raise ValueError("max_iterations must be a positive integer")
    if isinstance(tolerance, bool) or not math.isfinite(float(tolerance)) or tolerance <= 0:
        raise ValueError("tolerance must be finite and positive")

    names = tuple(name for name in covariance if float(covariance[name][name]) > 0.0)
    if not names:
        return {}
    if len(names) == 1:
        return {names[0]: 1.0}

    budget = 1.0 / len(names)
    weights = {name: 1.0 / len(names) for name in names}
    converged = False
    for _ in range(max_iterations):
        largest_change = 0.0
        for name in names:
            diagonal = float(covariance[name][name])
            cross = sum(float(covariance[name][other]) * weights[other]
                        for other in names if other != name)
            discriminant = cross * cross + 4.0 * diagonal * budget
            if discriminant < 0 or not math.isfinite(discriminant):
                raise ValueError("invalid covariance produced an invalid ERC update")
            updated = (-cross + math.sqrt(discriminant)) / (2.0 * diagonal)
            if not math.isfinite(updated) or updated <= 0:
                raise ValueError("ERC update did not produce a positive finite weight")
            largest_change = max(largest_change, abs(updated - weights[name]))
            weights[name] = updated
        if largest_change <= tolerance:
            converged = True
            break
    if not converged:
        raise RuntimeError("equal-risk allocation did not converge within max_iterations")

    total = sum(weights.values())
    if not math.isfinite(total) or total <= 0:
        raise ValueError("ERC normalization failed")
    normalized = {name: weight / total for name, weight in weights.items()}
    # Verify the defining ERC property after normalization.
    variance = sum(
        normalized[a] * normalized[b] * float(covariance[a][b])
        for a in names for b in names
    )
    if not math.isfinite(variance) or variance <= 0:
        raise ValueError("ERC portfolio variance must be positive")
    contributions = {
        a: normalized[a] * sum(float(covariance[a][b]) * normalized[b] for b in names) / variance
        for a in names
    }
    if any(not math.isfinite(value) or value <= 0 for value in contributions.values()):
        raise ValueError("ERC produced a non-positive risk contribution")
    if max(contributions.values()) - min(contributions.values()) > max(1e-6, tolerance * 100):
        raise RuntimeError("ERC convergence check failed: risk contributions are not balanced")
    return normalized
