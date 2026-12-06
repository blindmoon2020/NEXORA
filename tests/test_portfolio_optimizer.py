import importlib.util
import pytest

from nexora.portfolio.optimizer import (
    ConstructionStatus, PortfolioConstructionRequest,
    construct_minimum_variance_portfolio,
)


def request(**overrides):
    values = dict(
        profile_id="balanced",
        instrument_ids=("LOW_RISK", "HIGH_RISK"),
        covariance_matrix=((0.04, 0.0), (0.0, 0.01)),
        max_weights=(0.8, 0.8),
        liquidity_max_weights=(0.8, 0.8),
        transaction_cost_bps=(5.0, 10.0),
        current_weights=(0.5, 0.5),
        jurisdiction_approved=True,
        data_complete=True,
        instrument_eligible=(True, True),
    )
    values.update(overrides)
    return PortfolioConstructionRequest(**values)


def test_missing_legal_or_data_approval_returns_unassessed_without_weights():
    result = construct_minimum_variance_portfolio(request(jurisdiction_approved=None))
    assert result.status is ConstructionStatus.UNASSESSED
    assert result.weights == ()
    assert not result.execution_authorized


def test_explicit_legal_or_instrument_disapproval_blocks_optimizer():
    for req in (request(jurisdiction_approved=False), request(instrument_eligible=(True, False))):
        result = construct_minimum_variance_portfolio(req)
        assert result.status is ConstructionStatus.INFEASIBLE
        assert result.weights == ()


def test_invalid_covariance_and_infeasible_caps_fail_closed():
    invalid = construct_minimum_variance_portfolio(
        request(covariance_matrix=((0.01, 0.03), (0.03, 0.01)))
    )
    infeasible = construct_minimum_variance_portfolio(
        request(liquidity_max_weights=(0.3, 0.4))
    )
    assert invalid.status is ConstructionStatus.INFEASIBLE
    assert invalid.weights == ()
    assert infeasible.status is ConstructionStatus.INFEASIBLE
    assert infeasible.weights == ()


def test_invalid_numbers_and_asset_group_constraints_fail_closed():
    bad = construct_minimum_variance_portfolio(
        request(transaction_cost_bps=(5.0, float("nan")))
    )
    unknown_group = construct_minimum_variance_portfolio(
        request(asset_groups=("equity", "bond"), asset_group_caps=(("crypto", 0.1),))
    )
    assert bad.status is ConstructionStatus.INFEASIBLE
    assert unknown_group.status is ConstructionStatus.INFEASIBLE


@pytest.mark.skipif(importlib.util.find_spec("cvxpy") is None, reason="optional CVXPY extra not installed")
def test_optimizer_returns_candidate_only_for_human_review_and_preserves_constraints():
    result = construct_minimum_variance_portfolio(request())
    assert result.status is ConstructionStatus.FEASIBLE_FOR_HUMAN_REVIEW
    assert sum(result.weights) == pytest.approx(1.0, abs=1e-6)
    assert max(result.weights) <= 0.800001
    assert min(result.weights) >= -1e-6
    assert result.estimated_annualized_volatility_pct < result.no_action_annualized_volatility_pct
    assert not result.is_investment_recommendation
    assert result.requires_authorized_human_decision
    assert not result.execution_authorized


@pytest.mark.skipif(importlib.util.find_spec("cvxpy") is None, reason="optional CVXPY extra not installed")
def test_optimizer_respects_group_cap_turnover_and_cost_constraints():
    result = construct_minimum_variance_portfolio(request(
        asset_groups=("equity", "bond"), asset_group_caps=(("bond", 0.6),),
        max_gross_turnover=0.0, max_transaction_cost_pct=0.0,
    ))
    assert result.status is ConstructionStatus.FEASIBLE_FOR_HUMAN_REVIEW
    assert result.gross_turnover == pytest.approx(0.0, abs=1e-5)
    assert result.estimated_transaction_cost_pct == pytest.approx(0.0, abs=1e-5)
    assert result.weights[1] <= 0.600001
