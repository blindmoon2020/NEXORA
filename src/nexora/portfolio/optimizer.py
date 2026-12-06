"""Constrained minimum-variance portfolio candidate generation.

Adapted from AURORA-CEO's research-only CVXPY prototype with stricter
post-solver constraint verification. Optional CVXPY is never required by the
base NEXORA installation. Results are human-review candidates, not advice or
execution instructions.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import math
from typing import Optional

from .risk_budget import validate_covariance_matrix


class ConstructionStatus(str, Enum):
    FEASIBLE_FOR_HUMAN_REVIEW = "feasible_for_human_review"
    INFEASIBLE = "infeasible"
    UNASSESSED = "unassessed"


@dataclass(frozen=True, slots=True)
class PortfolioConstructionRequest:
    profile_id: str
    instrument_ids: tuple[str, ...]
    covariance_matrix: tuple[tuple[float, ...], ...]
    max_weights: tuple[float, ...]
    liquidity_max_weights: tuple[float, ...]
    transaction_cost_bps: tuple[float, ...]
    current_weights: tuple[float, ...]
    jurisdiction_approved: bool | None
    data_complete: bool | None
    instrument_eligible: tuple[bool, ...]
    max_annualized_volatility_pct: Optional[float] = None
    max_gross_turnover: Optional[float] = None
    max_transaction_cost_pct: Optional[float] = None
    asset_groups: tuple[str, ...] = ()
    asset_group_caps: tuple[tuple[str, float], ...] = ()


@dataclass(frozen=True, slots=True)
class PortfolioConstructionResult:
    status: ConstructionStatus
    reasons: tuple[str, ...]
    weights: tuple[float, ...]
    estimated_annualized_volatility_pct: float | None
    no_action_annualized_volatility_pct: float | None
    gross_turnover: float | None
    estimated_transaction_cost_pct: float | None
    solver_status: str | None
    is_investment_recommendation: bool = False
    requires_authorized_human_decision: bool = True
    execution_authorized: bool = False


_KNOWN_PROFILES = {
    "capital_preservation", "defensive_income", "balanced", "growth", "opportunistic"
}
_TOL = 1e-6


def _finite_vector(values, length: int) -> bool:
    return isinstance(values, (tuple, list)) and len(values) == length and all(
        not isinstance(value, bool) and isinstance(value, (int, float))
        and math.isfinite(float(value)) for value in values
    )


def _result(status: ConstructionStatus, reason: str, solver_status: str | None = None):
    return PortfolioConstructionResult(status, (reason,), (), None, None, None, None, solver_status)


def _validate_request(request: PortfolioConstructionRequest) -> tuple[str, ...]:
    reasons: list[str] = []
    ids_sequence = isinstance(request.instrument_ids, (tuple, list))
    n = len(request.instrument_ids) if ids_sequence else 0
    ids_valid = ids_sequence and all(isinstance(item, str) and item.strip() for item in request.instrument_ids)
    if not isinstance(request.profile_id, str) or request.profile_id not in _KNOWN_PROFILES:
        reasons.append("unknown_profile_id")
    if n < 2 or not ids_valid:
        reasons.append("at_least_two_non_empty_instrument_ids_required")
    if ids_valid and len(set(request.instrument_ids)) != n:
        reasons.append("instrument_ids_must_be_unique")

    for name, values in (
        ("max_weights", request.max_weights),
        ("liquidity_max_weights", request.liquidity_max_weights),
        ("transaction_cost_bps", request.transaction_cost_bps),
        ("current_weights", request.current_weights),
    ):
        if not _finite_vector(values, n):
            reasons.append(f"{name}_must_contain_one_finite_value_per_instrument")

    eligible_valid = (
        isinstance(request.instrument_eligible, (tuple, list))
        and len(request.instrument_eligible) == n
        and all(type(flag) is bool for flag in request.instrument_eligible)
    )
    if not eligible_valid:
        reasons.append("instrument_eligible_must_contain_one_boolean_per_instrument")
    if request.jurisdiction_approved is not None and type(request.jurisdiction_approved) is not bool:
        reasons.append("jurisdiction_approval_type_invalid")
    if request.data_complete is not None and type(request.data_complete) is not bool:
        reasons.append("data_completeness_type_invalid")
    if request.jurisdiction_approved is None or request.data_complete is None:
        reasons.append("mandatory_jurisdiction_or_data_approval_unknown")
    if request.jurisdiction_approved is False:
        reasons.append("jurisdiction_not_approved")
    if request.data_complete is False:
        reasons.append("required_data_incomplete")
    if eligible_valid and any(flag is False for flag in request.instrument_eligible):
        reasons.append("one_or_more_instruments_not_eligible")

    for name, values in (("max_weights", request.max_weights),
                         ("liquidity_max_weights", request.liquidity_max_weights)):
        if _finite_vector(values, n) and any(value < 0 or value > 1 for value in values):
            reasons.append(f"{name}_must_be_between_zero_and_one")
    if _finite_vector(request.transaction_cost_bps, n) and any(value < 0 for value in request.transaction_cost_bps):
        reasons.append("transaction_costs_must_be_non_negative")
    if _finite_vector(request.current_weights, n):
        if any(value < 0 for value in request.current_weights):
            reasons.append("current_weights_must_be_long_only")
        elif abs(sum(request.current_weights) - 1.0) > 1e-8:
            reasons.append("current_weights_must_sum_to_one")

    for name, value, allow_zero in (
        ("max_annualized_volatility_pct", request.max_annualized_volatility_pct, False),
        ("max_gross_turnover", request.max_gross_turnover, True),
        ("max_transaction_cost_pct", request.max_transaction_cost_pct, True),
    ):
        if value is not None and (
            isinstance(value, bool) or not isinstance(value, (int, float))
            or not math.isfinite(float(value)) or (value < 0 if allow_zero else value <= 0)
        ):
            reasons.append(f"{name}_must_be_finite_and_{'non_negative' if allow_zero else 'positive'}")

    groups_valid = isinstance(request.asset_groups, (tuple, list))
    caps_valid = isinstance(request.asset_group_caps, (tuple, list))
    if not groups_valid or not caps_valid:
        reasons.append("asset_group_inputs_must_be_sequences")
    elif request.asset_groups:
        if len(request.asset_groups) != n or any(not isinstance(group, str) or not group.strip() for group in request.asset_groups):
            reasons.append("asset_groups_must_match_instrument_count")
    elif request.asset_group_caps:
        reasons.append("asset_groups_required_when_group_caps_are_supplied")
    if caps_valid:
        seen_caps: set[str] = set()
        for item in request.asset_group_caps:
            if not isinstance(item, (tuple, list)) or len(item) != 2:
                reasons.append("asset_group_cap_entry_must_be_a_pair")
                continue
            group, cap = item
            if not isinstance(group, str) or not group.strip() or group in seen_caps:
                reasons.append("asset_group_caps_must_have_unique_non_empty_group_names")
                continue
            seen_caps.add(group)
            if isinstance(cap, bool) or not isinstance(cap, (int, float)) or not math.isfinite(float(cap)) or not 0 <= cap <= 1:
                reasons.append("asset_group_cap_must_be_finite_between_zero_and_one")
            elif groups_valid and request.asset_groups and group not in request.asset_groups:
                reasons.append("asset_group_cap_references_unknown_group")

    matrix = request.covariance_matrix
    matrix_shape_valid = (
        isinstance(matrix, (tuple, list)) and len(matrix) == n
        and all(isinstance(row, (tuple, list)) and len(row) == n for row in matrix)
    )
    if not matrix_shape_valid:
        reasons.append("covariance_matrix_dimensions_must_match_instruments")
    else:
        matrix_values_valid = all(
            not isinstance(value, bool) and isinstance(value, (int, float))
            and math.isfinite(float(value))
            for row in matrix for value in row
        )
        if not matrix_values_valid:
            reasons.append("covariance_matrix_must_contain_finite_numeric_values")
        elif ids_valid:
            named = {
                request.instrument_ids[i]: {
                    request.instrument_ids[j]: matrix[i][j] for j in range(n)
                } for i in range(n)
            }
            try:
                validate_covariance_matrix(named)
            except (TypeError, ValueError, OverflowError):
                reasons.append("covariance_matrix_invalid_or_not_positive_semidefinite")
    return tuple(dict.fromkeys(reasons))


def construct_minimum_variance_portfolio(
    request: PortfolioConstructionRequest,
) -> PortfolioConstructionResult:
    """Return a constrained candidate only when every hard gate and solver check passes."""
    if not isinstance(request, PortfolioConstructionRequest):
        raise TypeError("request must be PortfolioConstructionRequest")
    reasons = _validate_request(request)
    if reasons:
        status = (
            ConstructionStatus.UNASSESSED
            if "mandatory_jurisdiction_or_data_approval_unknown" in reasons
            else ConstructionStatus.INFEASIBLE
        )
        return PortfolioConstructionResult(status, reasons, (), None, None, None, None, None)

    n = len(request.instrument_ids)
    upper = tuple(min(request.max_weights[i], request.liquidity_max_weights[i]) for i in range(n))
    if sum(upper) < 1.0 - _TOL:
        return _result(ConstructionStatus.INFEASIBLE, "combined_caps_cannot_fund_full_investment", "precheck_infeasible")

    try:
        import cvxpy as cp
        import numpy as np
    except ImportError:
        return _result(ConstructionStatus.UNASSESSED, "optional_cvxpy_dependency_not_installed", "dependency_missing")

    covariance = np.asarray(request.covariance_matrix, dtype=float)
    current = np.asarray(request.current_weights, dtype=float)
    upper_array = np.asarray(upper, dtype=float)
    weights = cp.Variable(n)
    constraints = [cp.sum(weights) == 1, weights >= 0, weights <= upper_array]
    if request.max_annualized_volatility_pct is not None:
        constraints.append(
            cp.quad_form(weights, cp.psd_wrap(covariance))
            <= (request.max_annualized_volatility_pct / 100.0) ** 2
        )
    if request.max_gross_turnover is not None:
        constraints.append(cp.norm1(weights - current) <= request.max_gross_turnover)
    trade_cost = cp.sum(cp.multiply(
        np.asarray(request.transaction_cost_bps, dtype=float) / 100.0,
        cp.abs(weights - current),
    ))
    if request.max_transaction_cost_pct is not None:
        constraints.append(trade_cost <= request.max_transaction_cost_pct)
    for group, cap in request.asset_group_caps:
        indices = [i for i, label in enumerate(request.asset_groups) if label == group]
        constraints.append(cp.sum(weights[indices]) <= cap)

    problem = cp.Problem(cp.Minimize(cp.quad_form(weights, cp.psd_wrap(covariance))), constraints)
    try:
        problem.solve(solver=cp.CLARABEL)
    except Exception as exc:
        return _result(ConstructionStatus.UNASSESSED, f"optimizer_failed:{type(exc).__name__}", "solver_error")

    if problem.status == cp.INFEASIBLE:
        return _result(ConstructionStatus.INFEASIBLE, "no_portfolio_satisfies_all_hard_constraints", str(problem.status))
    if problem.status != cp.OPTIMAL or weights.value is None:
        return _result(ConstructionStatus.UNASSESSED, f"solver_not_strictly_optimal:{problem.status}", str(problem.status))

    raw_candidate = tuple(float(value) for value in np.asarray(weights.value, dtype=float).reshape(-1))
    if len(raw_candidate) != n or any(not math.isfinite(value) for value in raw_candidate):
        return _result(ConstructionStatus.UNASSESSED, "solver_returned_non_finite_or_wrong_shape_weights", str(problem.status))
    if any(value < -1e-8 for value in raw_candidate):
        return _result(ConstructionStatus.UNASSESSED, "solver_output_contains_negative_weights", str(problem.status))
    candidate = tuple(max(value, 0.0) for value in raw_candidate)
    if any(value > upper[i] + _TOL for i, value in enumerate(candidate)):
        return _result(ConstructionStatus.UNASSESSED, "solver_output_violates_instrument_weight_caps", str(problem.status))
    if abs(sum(candidate) - 1.0) > _TOL:
        return _result(ConstructionStatus.UNASSESSED, "solver_output_not_fully_invested", str(problem.status))

    turnover = sum(abs(candidate[i] - float(current[i])) for i in range(n))
    cost_pct = sum(abs(candidate[i] - float(current[i])) * request.transaction_cost_bps[i] / 100.0 for i in range(n))
    variance = sum(candidate[i] * candidate[j] * request.covariance_matrix[i][j]
                   for i in range(n) for j in range(n))
    no_action_variance = sum(float(current[i]) * float(current[j]) * request.covariance_matrix[i][j]
                             for i in range(n) for j in range(n))
    if variance < -_TOL or no_action_variance < -_TOL or not math.isfinite(variance + no_action_variance):
        return _result(ConstructionStatus.UNASSESSED, "computed_portfolio_variance_invalid", str(problem.status))
    if request.max_gross_turnover is not None and turnover > request.max_gross_turnover + _TOL:
        return _result(ConstructionStatus.UNASSESSED, "solver_output_violates_turnover_cap", str(problem.status))
    if request.max_transaction_cost_pct is not None and cost_pct > request.max_transaction_cost_pct + _TOL:
        return _result(ConstructionStatus.UNASSESSED, "solver_output_violates_transaction_cost_cap", str(problem.status))
    if request.max_annualized_volatility_pct is not None and math.sqrt(max(variance, 0.0)) * 100 > request.max_annualized_volatility_pct + _TOL:
        return _result(ConstructionStatus.UNASSESSED, "solver_output_violates_volatility_cap", str(problem.status))
    for group, cap in request.asset_group_caps:
        actual = sum(candidate[i] for i, label in enumerate(request.asset_groups) if label == group)
        if actual > cap + _TOL:
            return _result(ConstructionStatus.UNASSESSED, "solver_output_violates_asset_group_cap", str(problem.status))

    return PortfolioConstructionResult(
        ConstructionStatus.FEASIBLE_FOR_HUMAN_REVIEW,
        ("hard_constraints_passed_authorized_human_review_required",),
        candidate,
        math.sqrt(max(variance, 0.0)) * 100.0,
        math.sqrt(max(no_action_variance, 0.0)) * 100.0,
        turnover,
        cost_pct,
        str(problem.status),
    )
