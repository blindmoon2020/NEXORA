from __future__ import annotations

import math

import pytest

from nexora.portfolio.quant_diagnostics import (
    assess_covariance_conditioning,
    compound_fx_stress,
)


def test_conditioning_reports_near_singular_without_silent_regularization():
    report = assess_covariance_conditioning({
        "A": {"A": 1.0, "B": 1.0},
        "B": {"A": 1.0, "B": 1.0 + 1e-14},
    })
    assert report.near_singular
    assert report.ill_conditioned
    assert math.isinf(report.condition_number)


def test_conditioning_reports_finite_ill_conditioned_matrix():
    report = assess_covariance_conditioning({
        "A": {"A": 1.0, "B": 0.0},
        "B": {"A": 0.0, "B": 1e-11},
    }, near_singular_relative_tolerance=1e-14, ill_conditioned_threshold=1e9)
    assert not report.near_singular
    assert report.ill_conditioned
    assert report.condition_number == pytest.approx(1e11, rel=1e-6)


def test_conditioning_rejects_indefinite_or_asymmetric_input():
    with pytest.raises(ValueError, match="positive semidefinite"):
        assess_covariance_conditioning({
            "A": {"A": 1.0, "B": 2.0},
            "B": {"A": 2.0, "B": 1.0},
        })
    with pytest.raises(ValueError, match="symmetric"):
        assess_covariance_conditioning({
            "A": {"A": 1.0, "B": 0.1},
            "B": {"A": 0.2, "B": 1.0},
        })


@pytest.mark.parametrize("local,fx,expected", [
    (-0.20, -0.05, -0.24),
    (-0.10, 0.08, -0.028),
    (0.12, -0.15, -0.048),
])
def test_joint_fx_stress_compounds_not_adds(local, fx, expected):
    assert compound_fx_stress(local, fx) == pytest.approx(expected, abs=1e-12)


@pytest.mark.parametrize("value", [True, float("nan"), float("inf"), -1.0, -1.01])
def test_joint_fx_stress_rejects_invalid_returns(value):
    with pytest.raises(ValueError):
        compound_fx_stress(value, 0.01)
