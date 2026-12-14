"""Standalone Quant reference reproduction.

This module deliberately imports no NEXORA production package. It uses only
Python's standard library and explicit benchmark inputs so a reviewer can run
it in a clean Python environment independent of the application code.
"""
from __future__ import annotations

import math


def sample_covariance(left: tuple[float, ...], right: tuple[float, ...]) -> float:
    if len(left) != len(right) or len(left) < 2:
        raise ValueError("paired series of length >= 2 are required")
    mean_left = sum(left) / len(left)
    mean_right = sum(right) / len(right)
    return sum(
        (x - mean_left) * (y - mean_right)
        for x, y in zip(left, right, strict=True)
    ) / (len(left) - 1)


def reproduce() -> dict[str, float]:
    # Two-asset sample covariance / portfolio risk benchmark.
    a = (0.10, 0.20, 0.00, -0.10)
    b = (0.05, 0.10, 0.05, 0.00)
    w_a, w_b = 0.60, 0.40
    cov_aa = sample_covariance(a, a)
    cov_bb = sample_covariance(b, b)
    cov_ab = sample_covariance(a, b)
    variance = (
        w_a * w_a * cov_aa
        + 2.0 * w_a * w_b * cov_ab
        + w_b * w_b * cov_bb
    )
    volatility = math.sqrt(variance)
    rc_a = w_a * (w_a * cov_aa + w_b * cov_ab) / variance
    rc_b = w_b * (w_a * cov_ab + w_b * cov_bb) / variance

    # Three assets with two independently specified FX return series.
    us = (0.02, -0.01, 0.03, 0.0)
    eu_local = (0.01, 0.02, -0.02, 0.01)
    uk_local = (-0.01, 0.03, 0.01, -0.02)
    eur_fx = (0.005, -0.01, 0.015, 0.0)
    gbp_fx = (-0.005, 0.01, 0.0, 0.02)
    eu = tuple((1.0 + r) * (1.0 + f) - 1.0 for r, f in zip(eu_local, eur_fx, strict=True))
    uk = tuple((1.0 + r) * (1.0 + f) - 1.0 for r, f in zip(uk_local, gbp_fx, strict=True))
    series = {"US_EQ": us, "EU_EQ": eu, "UK_BOND": uk}
    weights = {"US_EQ": 0.5, "EU_EQ": 0.3, "UK_BOND": 0.2}
    covariance = {
        x: {y: sample_covariance(series[x], series[y]) for y in series}
        for x in series
    }
    variance_3 = sum(
        weights[x] * weights[y] * covariance[x][y]
        for x in series for y in series
    )
    volatility_3 = math.sqrt(variance_3)
    contributions = {
        x: weights[x] * sum(covariance[x][y] * weights[y] for y in series) / variance_3
        for x in series
    }

    output = {
        "two_asset_cov_aa": cov_aa,
        "two_asset_cov_bb": cov_bb,
        "two_asset_cov_ab": cov_ab,
        "two_asset_volatility": volatility,
        "two_asset_rc_a": rc_a,
        "two_asset_rc_b": rc_b,
        "three_asset_volatility": volatility_3,
        "three_asset_rc_us": contributions["US_EQ"],
        "three_asset_rc_eu": contributions["EU_EQ"],
        "three_asset_rc_uk": contributions["UK_BOND"],
        "three_asset_eu_first_return": eu[0],
        "three_asset_uk_first_return": uk[0],
    }
    expected = {
        "two_asset_cov_aa": 1.0 / 60.0,
        "two_asset_cov_bb": 1.0 / 600.0,
        "two_asset_cov_ab": 0.005,
        "two_asset_volatility": 0.09309493362512627,
        "two_asset_rc_a": 0.8307692307692308,
        "two_asset_rc_b": 0.16923076923076927,
        "three_asset_volatility": 0.005580467983661091,
        "three_asset_rc_us": 1.4677569456044897,
        "three_asset_rc_eu": -0.27326951690258844,
        "three_asset_rc_uk": -0.1944874287019014,
        "three_asset_eu_first_return": 0.01505,
        "three_asset_uk_first_return": -0.01495,
    }
    for key, target in expected.items():
        if not math.isclose(output[key], target, rel_tol=1e-10, abs_tol=1e-12):
            raise AssertionError(f"{key}: {output[key]!r} != {target!r}")
    if not math.isclose(rc_a + rc_b, 1.0, abs_tol=1e-12):
        raise AssertionError("two-asset risk contributions do not sum to one")
    if not math.isclose(sum(contributions.values()), 1.0, abs_tol=1e-10):
        raise AssertionError("three-asset risk contributions do not sum to one")
    return output


if __name__ == "__main__":
    for key, value in reproduce().items():
        print(f"{key}={value:.15g}")
