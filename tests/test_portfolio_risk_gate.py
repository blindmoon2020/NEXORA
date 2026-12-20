from __future__ import annotations

from dataclasses import replace

import pytest

from nexora.portfolio.multi_asset_risk import (
    BaseCurrencyReturnPanel,
    MultiAssetRiskResult,
    ReturnObservation,
    assess_multi_asset_portfolio_risk,
)
from nexora.portfolio.risk_gate import PortfolioRiskGate, PortfolioRiskPolicy
from nexora.portfolio.factor_model import assess_factor_risk
from nexora.portfolio.lookthrough import aggregate_lookthrough_exposures


def observations(values, start=1_700_000_000, step=86_400):
    return tuple(ReturnObservation(start + i * step, value) for i, value in enumerate(values))


def result(now_ts=1_700_172_800, start=1_700_000_000):
    local = {
        "A": observations([0.01, -0.02, 0.03], start=start),
        "B": observations([-0.01, 0.02, -0.01], start=start),
    }
    return assess_multi_asset_portfolio_risk(
        local, {"A": "USD", "B": "USD"}, {}, {"A": 0.5, "B": 0.5},
        base_currency="USD", now_ts=now_ts, min_observations=3,
    )


def policy(**overrides):
    values = dict(
        policy_id="institutional-balanced",
        version="1.0",
        max_portfolio_volatility=1.0,
        max_data_age_seconds=86_400,
        minimum_observations=3,
        required_exposure_dimensions=("asset_class", "currency"),
        max_concentration_by_dimension={"asset_class": 0.8, "currency": 1.0},
    )
    values.update(overrides)
    return PortfolioRiskPolicy(**values)


def exposures():
    return {
        "asset_class": {"equity": 0.5, "fixed_income": 0.5},
        "currency": {"USD": 1.0},
    }


def test_portfolio_risk_gate_accepts_valid_evidence_without_authorizing_execution():
    decision = PortfolioRiskGate().evaluate(
        result=result(), exposures=exposures(), policy=policy(), now_ts=1_700_172_800,
    )
    assert decision.accepted
    assert decision.reasons == ()
    assert decision.requires_authorized_human_decision
    assert not decision.execution_authorized
    assert decision.policy_id == "institutional-balanced"
    assert decision.observation_count == 3


def test_portfolio_risk_gate_rejects_stale_or_future_dated_data():
    stale = PortfolioRiskGate().evaluate(
        result=result(), exposures=exposures(), policy=policy(max_data_age_seconds=60),
        now_ts=1_700_172_861,
    )
    assert not stale.accepted
    assert "portfolio_risk_data_is_stale" in stale.reasons

    future_result = result(now_ts=1_700_259_200, start=1_700_086_400)
    future = PortfolioRiskGate().evaluate(
        result=future_result, exposures=exposures(), policy=policy(),
        now_ts=1_700_172_800,
    )
    assert not future.accepted
    assert "portfolio_risk_data_is_future_dated" in future.reasons


def test_portfolio_risk_gate_rejects_insufficient_observations():
    decision = PortfolioRiskGate().evaluate(
        result=result(), exposures=exposures(),
        policy=policy(minimum_observations=4), now_ts=1_700_172_800,
    )
    assert not decision.accepted
    assert "insufficient_portfolio_risk_observations" in decision.reasons


def test_portfolio_risk_gate_rejects_volatility_above_policy():
    decision = PortfolioRiskGate().evaluate(
        result=result(), exposures=exposures(),
        policy=policy(max_portfolio_volatility=0.000001), now_ts=1_700_172_800,
    )
    assert not decision.accepted
    assert "portfolio_volatility_exceeds_policy_limit" in decision.reasons


def test_portfolio_risk_gate_rejects_missing_or_invalid_required_exposure():
    missing = PortfolioRiskGate().evaluate(
        result=result(), exposures={"asset_class": exposures()["asset_class"]},
        policy=policy(), now_ts=1_700_172_800,
    )
    assert not missing.accepted
    assert "required_exposure_dimension_missing:currency" in missing.reasons

    invalid = PortfolioRiskGate().evaluate(
        result=result(),
        exposures={"asset_class": {"equity": 0.5}, "currency": {"USD": 0.7}},
        policy=policy(), now_ts=1_700_172_800,
    )
    assert not invalid.accepted
    assert "required_exposure_dimension_invalid:currency" in invalid.reasons


def test_portfolio_risk_gate_rejects_concentration_limit_breach():
    high_concentration = {
        "asset_class": {"equity": 0.9, "fixed_income": 0.1},
        "currency": {"USD": 1.0},
    }
    decision = PortfolioRiskGate().evaluate(
        result=result(), exposures=high_concentration,
        policy=policy(), now_ts=1_700_172_800,
    )
    assert not decision.accepted
    assert "concentration_limit_exceeded:asset_class" in decision.reasons

    currency_breach = PortfolioRiskGate().evaluate(
        result=result(), exposures=exposures(),
        policy=policy(max_concentration_by_dimension={"asset_class": 0.8, "currency": 0.9}),
        now_ts=1_700_172_800,
    )
    assert not currency_breach.accepted
    assert "concentration_limit_exceeded:currency" in currency_breach.reasons


def test_portfolio_risk_gate_rejects_corrupted_risk_evidence():
    valid = result()
    corrupted = replace(valid, panel=replace(valid.panel, returns={"A": (0.01,)}))
    decision = PortfolioRiskGate().evaluate(
        result=corrupted, exposures=exposures(),
        policy=policy(), now_ts=1_700_172_800,
    )
    assert not decision.accepted
    assert "portfolio_risk_evidence_integrity_invalid" in decision.reasons


def test_portfolio_risk_gate_rejects_missing_result_and_invalid_policy_input():
    decision = PortfolioRiskGate().evaluate(
        result=None, exposures=exposures(), policy=policy(), now_ts=1_700_172_800,
    )
    assert not decision.accepted
    assert decision.reasons == ("portfolio_risk_result_missing_or_invalid",)

    with pytest.raises(ValueError):
        policy(max_data_age_seconds=True)



def factor_report():
    return assess_factor_risk(
        {"A": 0.5, "B": 0.5},
        {"A": {"market": 1.2}, "B": {"market": 0.8}},
        {"market": {"market": 0.04}},
        {"A": 0.01, "B": 0.01},
    )


def test_portfolio_risk_gate_enforces_factor_exposure_limits():
    decision = PortfolioRiskGate().evaluate(
        result=result(), exposures=exposures(),
        policy=policy(max_abs_factor_exposure={"market": 1.1}),
        now_ts=1_700_172_800, factor_risk=factor_report(),
    )
    assert decision.accepted
    assert decision.factor_exposure["market"] == pytest.approx(1.0)

    breach = PortfolioRiskGate().evaluate(
        result=result(), exposures=exposures(),
        policy=policy(max_abs_factor_exposure={"market": 0.9}),
        now_ts=1_700_172_800, factor_risk=factor_report(),
    )
    assert not breach.accepted
    assert "factor_exposure_exceeds_policy_limit:market" in breach.reasons


def test_portfolio_risk_gate_rejects_missing_or_corrupted_factor_evidence():
    missing = PortfolioRiskGate().evaluate(
        result=result(), exposures=exposures(),
        policy=policy(max_abs_factor_exposure={"market": 1.1}),
        now_ts=1_700_172_800,
    )
    assert not missing.accepted
    assert "factor_risk_evidence_missing_or_invalid" in missing.reasons

    corrupted_report = replace(factor_report(), factor_exposure={"market": float("nan")})
    corrupted = PortfolioRiskGate().evaluate(
        result=result(), exposures=exposures(),
        policy=policy(max_abs_factor_exposure={"market": 1.1}),
        now_ts=1_700_172_800, factor_risk=corrupted_report,
    )
    assert not corrupted.accepted
    assert "factor_risk_evidence_integrity_invalid" in corrupted.reasons


def test_portfolio_risk_policy_rejects_invalid_factor_limit():
    with pytest.raises(ValueError, match="factor exposure limits"):
        policy(max_abs_factor_exposure={"market": float("inf")})



def test_portfolio_risk_gate_accepts_fractional_lookthrough_exposure_evidence():
    lookthrough = aggregate_lookthrough_exposures(
        {"A": 0.5, "B": 0.5},
        {
            "A": {"sector": {"technology": 0.6, "healthcare": 0.4},
                 "currency": {"USD": 1.0}},
            "B": {"sector": {"technology": 1.0},
                 "currency": {"EUR": 1.0}},
        },
        required_dimensions=("sector", "currency"),
    )
    decision = PortfolioRiskGate().evaluate(
        result=result(),
        exposures=lookthrough,
        policy=policy(
            required_exposure_dimensions=("sector", "currency"),
            max_concentration_by_dimension={"sector": 0.8, "currency": 0.6},
        ),
        now_ts=1_700_172_800,
    )
    assert decision.accepted
    assert decision.reasons == ()



def test_portfolio_risk_gate_rejects_non_reconciling_component_risk():
    valid = result()
    corrupted_risk = replace(valid.risk, risk_contribution={"A": 0.2, "B": 0.2})
    corrupted = replace(valid, risk=corrupted_risk)
    decision = PortfolioRiskGate().evaluate(
        result=corrupted, exposures=exposures(), policy=policy(),
        now_ts=1_700_172_800,
    )
    assert not decision.accepted
    assert "portfolio_risk_evidence_integrity_invalid" in decision.reasons


def test_portfolio_risk_gate_rejects_factor_variance_and_component_reconciliation_errors():
    valid = factor_report()
    bad_total = replace(valid, total_variance=valid.total_variance * 1.5)
    decision = PortfolioRiskGate().evaluate(
        result=result(), exposures=exposures(), policy=policy(max_abs_factor_exposure={"market": 1.1}),
        now_ts=1_700_172_800, factor_risk=bad_total,
    )
    assert not decision.accepted
    assert "factor_risk_evidence_integrity_invalid" in decision.reasons

    bad_specific = replace(valid, specific_risk_contribution={"A": 0.1, "B": 0.1})
    decision = PortfolioRiskGate().evaluate(
        result=result(), exposures=exposures(), policy=policy(max_abs_factor_exposure={"market": 1.1}),
        now_ts=1_700_172_800, factor_risk=bad_specific,
    )
    assert not decision.accepted
    assert "factor_risk_evidence_integrity_invalid" in decision.reasons

    missing_asset = replace(valid, specific_risk_contribution={"A": valid.specific_risk_contribution["A"]})
    decision = PortfolioRiskGate().evaluate(
        result=result(), exposures=exposures(), policy=policy(max_abs_factor_exposure={"market": 1.1}),
        now_ts=1_700_172_800, factor_risk=missing_asset,
    )
    assert not decision.accepted
    assert "factor_risk_evidence_integrity_invalid" in decision.reasons


def test_risk_policy_copies_and_freezes_nested_limit_mappings():
    concentration = {"country": 0.5}
    factor_limits = {"market": 0.8}
    item = policy(
        max_concentration_by_dimension=concentration,
        max_abs_factor_exposure=factor_limits,
    )

    concentration["country"] = 1.0
    factor_limits["market"] = 1.0
    assert item.max_concentration_by_dimension["country"] == 0.5
    assert item.max_abs_factor_exposure["market"] == 0.8

    with pytest.raises(TypeError):
        item.max_concentration_by_dimension["country"] = 1.0
    with pytest.raises(TypeError):
        item.max_abs_factor_exposure["market"] = 1.0


def test_portfolio_risk_decision_freezes_factor_exposure_mapping():
    from nexora.portfolio.risk_gate import PortfolioRiskDecision

    exposures = {"market": 0.25}
    decision = PortfolioRiskDecision(
        accepted=True, reasons=(), policy_id="p", policy_version="1",
        portfolio_volatility=0.1, observation_count=10,
        latest_observation_ts=100, base_currency="EUR",
        factor_exposure=exposures,
    )
    exposures["market"] = 0.9
    assert decision.factor_exposure["market"] == 0.25
    with pytest.raises(TypeError):
        decision.factor_exposure["market"] = 0.9

def test_portfolio_risk_gate_rejects_nonzero_contributions_for_zero_volatility_portfolio():
    flat = assess_multi_asset_portfolio_risk(
        {
            "A": observations([0.0, 0.0, 0.0]),
            "B": observations([0.0, 0.0, 0.0]),
        },
        {"A": "USD", "B": "USD"}, {},
        {"A": 0.5, "B": 0.5},
        base_currency="USD", now_ts=1_700_172_800, min_observations=3,
    )
    assert flat.risk.volatility == 0.0
    corrupted_risk = replace(
        flat.risk, risk_contribution={"A": 0.5, "B": 0.5}
    )
    decision = PortfolioRiskGate().evaluate(
        result=replace(flat, risk=corrupted_risk),
        exposures=exposures(), policy=policy(), now_ts=1_700_172_800,
    )
    assert not decision.accepted
    assert "portfolio_risk_evidence_integrity_invalid" in decision.reasons


@pytest.mark.parametrize(
    ("field_name", "multiplier"),
    [
        ("factor_volatility", 1.5),
        ("specific_volatility", 1.5),
        ("total_volatility", 1.5),
    ],
)
def test_portfolio_risk_gate_rejects_factor_volatility_variance_mismatch(field_name, multiplier):
    valid = factor_report()
    corrupted = replace(
        valid,
        **{field_name: getattr(valid, field_name) * multiplier},
    )
    decision = PortfolioRiskGate().evaluate(
        result=result(), exposures=exposures(),
        policy=policy(max_abs_factor_exposure={"market": 1.1}),
        now_ts=1_700_172_800, factor_risk=corrupted,
    )
    assert not decision.accepted
    assert "factor_risk_evidence_integrity_invalid" in decision.reasons


@pytest.mark.parametrize(
    "corrupted_fields",
    [
        {"factor_risk_contribution": {"market": 0.5}},
        {"specific_risk_contribution": {"A": 0.5, "B": 0.5}},
    ],
)
def test_portfolio_risk_gate_rejects_nonzero_factor_contributions_at_zero_total_variance(corrupted_fields):
    from nexora.portfolio.factor_model import assess_factor_risk

    zero_report = assess_factor_risk(
        {"A": 0.5, "B": 0.5},
        {"A": {"market": 0.0}, "B": {"market": 0.0}},
        {"market": {"market": 0.0}},
        {"A": 0.0, "B": 0.0},
    )
    assert zero_report.total_variance == 0.0
    corrupted = replace(zero_report, **corrupted_fields)
    decision = PortfolioRiskGate().evaluate(
        result=result(), exposures=exposures(),
        policy=policy(max_abs_factor_exposure={"market": 1.1}),
        now_ts=1_700_172_800, factor_risk=corrupted,
    )
    assert not decision.accepted
    assert "factor_risk_evidence_integrity_invalid" in decision.reasons
