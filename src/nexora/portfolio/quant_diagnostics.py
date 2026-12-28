"""Numerical conditioning diagnostics and deterministic FX stress helpers.

These diagnostics do not repair covariance matrices or establish model fitness.
They expose near-singularity/conditioning so Risk can apply an approved policy.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Mapping

from .risk_budget import validate_covariance_matrix


@dataclass(frozen=True, slots=True)
class CovarianceConditioning:
    eigenvalues: tuple[float, ...]
    minimum_eigenvalue: float
    maximum_eigenvalue: float
    condition_number: float
    near_singular: bool
    ill_conditioned: bool


def assess_covariance_conditioning(
    covariance: Mapping[str, Mapping[str, float]],
    *,
    near_singular_relative_tolerance: float = 1e-12,
    ill_conditioned_threshold: float = 1e10,
) -> CovarianceConditioning:
    """Estimate symmetric covariance eigenvalues via Jacobi rotations.

    Matrix must already pass finite/symmetric/PSD validation. Thresholds are
    explicit policy inputs; no eigenvalue clipping or matrix regularization occurs.
    """
    for name, value in (
        ("near_singular_relative_tolerance", near_singular_relative_tolerance),
        ("ill_conditioned_threshold", ill_conditioned_threshold),
    ):
        if (isinstance(value, bool) or not isinstance(value, (int, float))
                or not math.isfinite(float(value)) or value <= 0):
            raise ValueError(f"{name} must be finite and positive")
    validate_covariance_matrix(covariance)
    names = tuple(covariance)
    matrix = [[float(covariance[a][b]) for b in names] for a in names]
    scale = max((abs(v) for row in matrix for v in row), default=0.0)
    if scale == 0.0:
        return CovarianceConditioning((0.0,) * len(names), 0.0, 0.0,
                                      math.inf, True, True)
    work = [[v / scale for v in row] for row in matrix]
    n = len(work)
    for _ in range(max(1, 100 * n * n)):
        p, q, largest = 0, 0, 0.0
        for i in range(n):
            for j in range(i + 1, n):
                if abs(work[i][j]) > largest:
                    p, q, largest = i, j, abs(work[i][j])
        if largest <= 1e-15:
            break
        app, aqq, apq = work[p][p], work[q][q], work[p][q]
        tau = (aqq - app) / (2.0 * apq)
        t = math.copysign(1.0, tau) / (abs(tau) + math.sqrt(1.0 + tau * tau))
        cosine = 1.0 / math.sqrt(1.0 + t * t)
        sine = t * cosine
        for k in range(n):
            if k in (p, q):
                continue
            akp, akq = work[k][p], work[k][q]
            work[k][p] = work[p][k] = cosine * akp - sine * akq
            work[k][q] = work[q][k] = sine * akp + cosine * akq
        work[p][p] = app - t * apq
        work[q][q] = aqq + t * apq
        work[p][q] = work[q][p] = 0.0
    eigenvalues = tuple(sorted((work[i][i] * scale for i in range(n))))
    minimum, maximum = eigenvalues[0], eigenvalues[-1]
    tolerance = max(abs(maximum) * near_singular_relative_tolerance, math.ulp(abs(maximum)) * 8)
    near_singular = minimum <= tolerance
    condition = math.inf if near_singular else maximum / minimum
    return CovarianceConditioning(
        eigenvalues=eigenvalues,
        minimum_eigenvalue=minimum,
        maximum_eigenvalue=maximum,
        condition_number=condition,
        near_singular=near_singular,
        ill_conditioned=near_singular or condition >= ill_conditioned_threshold,
    )


def compound_fx_stress(local_return: float, fx_return: float) -> float:
    """Apply local-asset and quote-currency FX simple-return shocks jointly."""
    for name, value in (("local_return", local_return), ("fx_return", fx_return)):
        if (isinstance(value, bool) or not isinstance(value, (int, float))
                or not math.isfinite(float(value)) or value <= -1.0):
            raise ValueError(f"{name} must be finite and greater than -100%")
    combined = (1.0 + float(local_return)) * (1.0 + float(fx_return)) - 1.0
    if not math.isfinite(combined) or combined <= -1.0:
        raise ValueError("combined FX stress is outside the valid return domain")
    return combined
