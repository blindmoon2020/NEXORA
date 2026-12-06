"""Multiple-testing and backtest-overfitting diagnostics.

Adapted from AURORA_PROJECT's CSCV/PBO and Deflated Sharpe methodology.
Inputs must be aligned out-of-sample return series; these diagnostics do not
prove a strategy has an edge and do not replace independent model validation.
"""
from __future__ import annotations

from dataclasses import dataclass
import itertools
import math
from statistics import NormalDist, median, stdev
from typing import Sequence


_NORMAL = NormalDist()
_EULER_GAMMA = 0.5772156649015329


@dataclass(frozen=True, slots=True)
class PBOReport:
    probability_of_backtest_overfitting: float
    combinations_evaluated: int
    configurations: int
    median_logit: float
    median_oos_rank: float


@dataclass(frozen=True, slots=True)
class DeflatedSharpeReport:
    observed_per_period_sharpe: float
    expected_maximum_sharpe: float
    deflated_sharpe_probability: float
    observations: int
    trials: int


def _validate_return_rows(returns_matrix: Sequence[Sequence[float]]) -> tuple[tuple[float, ...], ...]:
    if not isinstance(returns_matrix, (tuple, list)) or not returns_matrix:
        raise ValueError("at least two configuration return rows are required")
    rows = tuple(tuple(row) for row in returns_matrix)
    if len(rows) < 2:
        raise ValueError("PBO requires at least two configurations")
    width = len(rows[0])
    if width == 0 or any(len(row) != width for row in rows):
        raise ValueError("all configurations must contain the same non-empty observations")
    for row in rows:
        for value in row:
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
                raise ValueError("returns must be finite numeric values")
            if value <= -1.0:
                raise ValueError("simple returns must be greater than -100%")
    return rows


def _sharpe(values: Sequence[float]) -> float:
    deviation = stdev(values) if len(values) >= 2 else 0.0
    return (sum(values) / len(values)) / deviation if deviation > 0 else 0.0


def cscv_pbo(
    returns_matrix: Sequence[Sequence[float]],
    *,
    n_splits: int = 8,
    max_combinations: int = 200,
) -> PBOReport:
    """Estimate PBO using combinatorially symmetric cross-validation.

    Each row is one strategy/configuration and each column is the same time
    observation. The input should be a common, aligned return history.
    Combinations are not silently subsampled: excessive combinatorial work is
    rejected and must be explicitly configured by the caller.
    """
    rows = _validate_return_rows(returns_matrix)
    if isinstance(n_splits, bool) or not isinstance(n_splits, int) or n_splits < 4 or n_splits % 2:
        raise ValueError("n_splits must be an even integer >= 4")
    if isinstance(max_combinations, bool) or not isinstance(max_combinations, int) or max_combinations < 1:
        raise ValueError("max_combinations must be a positive integer")
    observations = len(rows[0])
    if observations < 2 * n_splits:
        raise ValueError("at least two observations per CSCV block are required")

    combination_count = math.comb(n_splits, n_splits // 2)
    if combination_count > max_combinations:
        raise ValueError("CSCV combination count exceeds max_combinations")

    blocks = [
        tuple(range(index * observations // n_splits,
                    (index + 1) * observations // n_splits))
        for index in range(n_splits)
    ]
    logits: list[float] = []
    ranks: list[float] = []
    overfit_count = 0
    epsilon = 1e-12

    for in_sample_blocks in itertools.combinations(range(n_splits), n_splits // 2):
        in_sample_set = set(in_sample_blocks)
        in_sample_indices = tuple(i for block in in_sample_blocks for i in blocks[block])
        out_sample_indices = tuple(
            i for block in range(n_splits) if block not in in_sample_set for i in blocks[block]
        )
        in_sample_scores = tuple(_sharpe(tuple(row[i] for i in in_sample_indices)) for row in rows)
        selected = max(range(len(rows)), key=lambda index: in_sample_scores[index])
        out_scores = tuple(_sharpe(tuple(row[i] for i in out_sample_indices)) for row in rows)
        selected_score = out_scores[selected]
        less = sum(score < selected_score for score in out_scores)
        equal = sum(score == selected_score for score in out_scores)
        omega = (less + 0.5 * equal) / len(rows)
        omega = min(max(omega, epsilon), 1.0 - epsilon)
        logit = math.log(omega / (1.0 - omega))
        logits.append(logit)
        ranks.append(omega)
        if omega < 0.5:
            overfit_count += 1

    return PBOReport(
        probability_of_backtest_overfitting=overfit_count / len(logits),
        combinations_evaluated=len(logits),
        configurations=len(rows),
        median_logit=float(median(logits)),
        median_oos_rank=float(median(ranks)),
    )


def _moments(values: Sequence[float]) -> tuple[float, float, float, float]:
    count = len(values)
    mean_value = sum(values) / count
    deviation = stdev(values)
    if deviation == 0:
        return mean_value, 0.0, 0.0, 3.0
    skew = count / ((count - 1) * (count - 2)) * sum(
        ((value - mean_value) / deviation) ** 3 for value in values
    ) if count >= 3 else 0.0
    kurtosis = sum(((value - mean_value) / deviation) ** 4 for value in values) / count if count >= 4 else 3.0
    return mean_value, deviation, skew, kurtosis


def deflated_sharpe_ratio(
    returns: Sequence[float],
    trial_sharpes: Sequence[float],
) -> DeflatedSharpeReport:
    """Return DSR probability after accounting for the dispersion of tried Sharpe ratios.

    Both observed Sharpe and trial_sharpes are per-period, not annualized.
    Supply every pre-registered configuration trial, not only the winner.
    """
    if not isinstance(returns, (tuple, list)) or len(returns) < 3:
        raise ValueError("at least three return observations are required")
    if not isinstance(trial_sharpes, (tuple, list)) or len(trial_sharpes) < 2:
        raise ValueError("at least two configuration Sharpe ratios are required")
    for value in returns:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)) or value <= -1:
            raise ValueError("returns must be finite numeric values greater than -100%")
    for value in trial_sharpes:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
            raise ValueError("trial Sharpes must be finite numeric values")

    mean_value, deviation, skew, kurtosis = _moments(returns)
    if deviation == 0:
        return DeflatedSharpeReport(0.0, 0.0, 0.0, len(returns), len(trial_sharpes))
    observed = mean_value / deviation
    trial_deviation = stdev(trial_sharpes)
    trial_variance = trial_deviation * trial_deviation
    count = len(trial_sharpes)
    if trial_variance == 0:
        expected_max = 0.0
    else:
        first = _NORMAL.inv_cdf(1.0 - 1.0 / count)
        second = _NORMAL.inv_cdf(1.0 - 1.0 / (count * math.e))
        expected_max = math.sqrt(trial_variance) * (
            (1.0 - _EULER_GAMMA) * first + _EULER_GAMMA * second
        )
    denominator = 1.0 - skew * observed + ((kurtosis - 1.0) / 4.0) * observed * observed
    if denominator <= 0 or not math.isfinite(denominator):
        probability = 0.0
    else:
        z_score = (observed - expected_max) * math.sqrt(len(returns) - 1) / math.sqrt(denominator)
        probability = _NORMAL.cdf(z_score)
    return DeflatedSharpeReport(observed, expected_max, probability, len(returns), count)
