"""Portfolio liquidity, concentration and correlation-breakdown stress controls."""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Mapping, Sequence


@dataclass(frozen=True, slots=True)
class PortfolioStressMetrics:
    herfindahl_index: float
    effective_positions: float
    top_position_weight: float
    stressed_volatility: float


def assess_portfolio_structure(weights: Mapping[str, float], volatilities: Mapping[str, float],
                               correlations: Sequence[Sequence[float]], *,
                               correlation_shock: float = 1.0) -> PortfolioStressMetrics:
    """Stress diversification by blending pairwise correlations toward +1."""
    if not isinstance(weights, Mapping) or not weights:
        raise ValueError("weights must be a non-empty mapping")
    assets = tuple(weights)
    if set(volatilities) != set(assets):
        raise ValueError("volatilities must explicitly cover every portfolio asset")
    values = tuple(weights[a] for a in assets)
    if any(isinstance(v, bool) or not isinstance(v, (int, float))
           or not math.isfinite(float(v)) or v < 0 for v in values):
        raise ValueError("weights must be finite and non-negative")
    if not math.isclose(sum(values), 1.0, rel_tol=1e-9, abs_tol=1e-9):
        raise ValueError("weights must sum to one")
    vols = tuple(volatilities[a] for a in assets)
    if any(isinstance(v, bool) or not isinstance(v, (int, float))
           or not math.isfinite(float(v)) or v < 0 for v in vols):
        raise ValueError("volatilities must be finite and non-negative")
    if (isinstance(correlation_shock, bool) or not isinstance(correlation_shock, (int, float))
            or not math.isfinite(float(correlation_shock)) or not 0 <= correlation_shock <= 1):
        raise ValueError("correlation_shock must be within [0, 1]")
    n = len(assets)
    if len(correlations) != n or any(len(row) != n for row in correlations):
        raise ValueError("correlation matrix must be square and match the portfolio")
    matrix = []
    for i, row in enumerate(correlations):
        converted = []
        for j, value in enumerate(row):
            if (isinstance(value, bool) or not isinstance(value, (int, float))
                    or not math.isfinite(float(value)) or not -1 <= value <= 1):
                raise ValueError("correlations must be finite and within [-1, 1]")
            if not math.isclose(float(value), float(correlations[j][i]), abs_tol=1e-9):
                raise ValueError("correlation matrix must be symmetric")
            if i == j and not math.isclose(float(value), 1.0, abs_tol=1e-9):
                raise ValueError("correlation matrix diagonal must equal one")
            stressed = float(value) if i == j else (
                float(value) + float(correlation_shock) * (1.0 - float(value))
            )
            converted.append(stressed)
        matrix.append(converted)
    variance = sum(
        values[i] * values[j] * vols[i] * vols[j] * matrix[i][j]
        for i in range(n) for j in range(n)
    )
    if variance < -1e-12:
        raise ValueError("correlation matrix produces negative portfolio variance")
    hhi = sum(float(w) ** 2 for w in values)
    return PortfolioStressMetrics(
        herfindahl_index=hhi,
        effective_positions=(1.0 / hhi if hhi > 0 else math.inf),
        top_position_weight=max(values),
        stressed_volatility=math.sqrt(max(0.0, variance)),
    )


def estimate_liquidation_days(*, position_value: float, average_daily_value: float,
                              participation_rate: float) -> float:
    """Estimate trading days to liquidate under an explicit ADV participation cap."""
    values = (position_value, average_daily_value, participation_rate)
    if any(isinstance(v, bool) or not isinstance(v, (int, float))
           or not math.isfinite(float(v)) for v in values):
        raise ValueError("liquidity inputs must be finite numeric values")
    if position_value < 0 or average_daily_value <= 0 or not 0 < participation_rate <= 1:
        raise ValueError("position must be non-negative, ADV positive and participation in (0, 1]")
    return float(position_value) / (float(average_daily_value) * float(participation_rate))
