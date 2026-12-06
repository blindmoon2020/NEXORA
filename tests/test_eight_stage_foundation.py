from __future__ import annotations

import pytest

from nexora.security import AccessDenied, AccessPolicy, Principal, Resource
from nexora.onboarding import OnboardingCase, OnboardingStatus, InvestorProfile, assess_suitability
from nexora.onboarding.suitability import SuitabilityStatus
from nexora.data.controls import DataEntitlement, validate_observation_timing, SlidingWindowLimiter, CircuitState
from nexora.research import ResearchInput, build_research_report
from nexora.portfolio.constraints import validate_portfolio_weights
from nexora.governance.decision_control import control_decision, DecisionStatus
from nexora.governance.decision_ledger import SQLiteDecisionLedger
from nexora.execution.policy import ExecutionMode, validate_execution_mode
from nexora.interfaces import ApiEnvelope, Pagination


def make_principal(**overrides):
    values = dict(subject_id="u1", tenant_id="t1", roles=frozenset({"analyst"}),
                  scopes=frozenset({"portfolio:read"}), authenticated=True,
                  mfa_verified=True, session_expires_at=200)
    values.update(overrides)
    return Principal(**values)


def test_tenant_isolation_and_sensitive_mfa_are_fail_closed():
    policy = AccessPolicy()
    resource = Resource("t1", frozenset({"analyst"}), frozenset({"portfolio:read"}), True)
    policy.authorize(make_principal(), resource, now_ts=100)
    with pytest.raises(AccessDenied):
        policy.authorize(make_principal(tenant_id="t2"), resource, now_ts=100)
    with pytest.raises(AccessDenied):
        policy.authorize(make_principal(mfa_verified=False), resource, now_ts=100)
    with pytest.raises(AccessDenied):
        policy.authorize(make_principal(session_expires_at=100), resource, now_ts=100)


def test_onboarding_requires_all_checks_and_named_human_approval():
    case = OnboardingCase("c1", "cust1", "ME")
    with pytest.raises(ValueError):
        case.approve(reviewer_id="reviewer")
    ready = OnboardingCase("c1", "cust1", "ME", True, True, True, True,
                           OnboardingStatus.READY_FOR_REVIEW)
    approved = ready.approve(reviewer_id="human-reviewer")
    assert approved.status == OnboardingStatus.APPROVED
    assert approved.reviewer_id == "human-reviewer"


def make_profile(**overrides):
    values = dict(customer_id="cust1", questionnaire_version="v1",
                  risk_capacity_pct=10, risk_tolerance_pct=8,
                  investment_horizon_months=36, knowledge_level=3,
                  experience_years=4, objectives=("growth",),
                  liquidity_need_within_12m=False, answers_confirmed=True)
    values.update(overrides)
    return InvestorProfile(**values)


def test_suitability_uses_lower_capacity_or_tolerance_ceiling():
    ok = assess_suitability(make_profile(), proposed_stress_loss_pct=7)
    assert ok.status == SuitabilityStatus.SUITABLE
    blocked = assess_suitability(make_profile(), proposed_stress_loss_pct=9)
    assert blocked.status == SuitabilityStatus.RESTRICTED
    assert "proposed_stress_loss_exceeds_customer_risk_ceiling" in blocked.reasons


def test_unconfirmed_profile_is_not_suitable():
    result = assess_suitability(make_profile(answers_confirmed=False), proposed_stress_loss_pct=1)
    assert result.status == SuitabilityStatus.INSUFFICIENT_DATA


def test_data_entitlement_is_scoped_and_time_bounded():
    entitlement = DataEntitlement("feed-a", frozenset({"EURUSD"}),
                                  frozenset({"research"}), 10, 20)
    assert entitlement.permits(provider_id="feed-a", instrument="EURUSD", purpose="research", now_ts=10)
    assert not entitlement.permits(provider_id="feed-a", instrument="EURUSD", purpose="redistribution", now_ts=10)
    assert not entitlement.permits(provider_id="feed-a", instrument="EURUSD", purpose="research", now_ts=20)


def test_release_time_and_freshness_fail_closed():
    validate_observation_timing(event_ts=10, published_ts=12, observed_ts=13, now_ts=14, max_age_seconds=5)
    with pytest.raises(ValueError):
        validate_observation_timing(event_ts=10, published_ts=9, observed_ts=13, now_ts=14, max_age_seconds=5)
    with pytest.raises(ValueError):
        validate_observation_timing(event_ts=1, published_ts=1, observed_ts=1, now_ts=100, max_age_seconds=5)


def test_sliding_window_limiter_is_deterministic():
    limiter = SlidingWindowLimiter(max_requests=2, window_seconds=10)
    assert limiter.allow(now_ts=1)
    assert limiter.allow(now_ts=2)
    assert not limiter.allow(now_ts=3)
    assert limiter.allow(now_ts=12)


def test_circuit_breaker_requires_cooldown_and_success_to_reset():
    circuit = CircuitState(failure_threshold=2, cooldown_seconds=5)
    circuit.record_failure(now_ts=10)
    assert circuit.permit(now_ts=11)
    circuit.record_failure(now_ts=12)
    assert not circuit.permit(now_ts=16)
    assert circuit.permit(now_ts=17)
    circuit.record_success()
    assert circuit.permit(now_ts=18)
    assert not circuit.is_open


def test_research_report_is_reproducible_and_provenance_preserving():
    source = ResearchInput("EURUSD", ("o1", "o2", "o3"), (1.0, 1.1, 1.05),
                           10, 11, 12, (("pe_ratio", 14.2),), ("macro-1",), ("news-1",))
    first = build_research_report(source)
    assert first == build_research_report(source)
    assert first.provenance_ids == ("o1", "o2", "o3")
    assert first.simple_return == pytest.approx(0.05)
    assert "historical_descriptive_statistics_not_a_forecast" in first.limitations


def test_research_rejects_misaligned_provenance_and_future_publication():
    with pytest.raises(ValueError):
        ResearchInput("EURUSD", ("o1",), (1.0, 1.1), 10, 9, 12)
    with pytest.raises(ValueError):
        ResearchInput("EURUSD", ("o1", "o1"), (1.0, 1.1), 10, 11, 12)


def test_portfolio_weights_enforce_budget_and_concentration():
    good = validate_portfolio_weights({"A": 0.6, "B": 0.4}, max_weight=0.7)
    assert good.accepted
    bad = validate_portfolio_weights({"A": 0.8, "B": 0.2}, max_weight=0.7)
    assert not bad.accepted
    assert "A:above_maximum_weight" in bad.violations
    assert not validate_portfolio_weights({"A": 0.5, "B": 0.2}).accepted


def test_portfolio_rejects_nan_and_negative_weights():
    with pytest.raises(ValueError):
        validate_portfolio_weights({"A": float("nan")})
    with pytest.raises(ValueError):
        validate_portfolio_weights({"A": 1.1, "B": -0.1})


def test_risk_gate_rejection_cannot_be_overridden_by_human():
    result = control_decision(decision_id="d1", risk_approved=False,
                              risk_reason="drawdown_limit", sensitive=True,
                              human_approver="ceo")
    assert result.status == DecisionStatus.REJECTED_BY_RISK


def test_sensitive_decision_waits_for_human_approval():
    pending = control_decision(decision_id="d2", risk_approved=True,
                               risk_reason="risk_checks_passed", sensitive=True)
    assert pending.status == DecisionStatus.PENDING_HUMAN_APPROVAL
    approved = control_decision(decision_id="d3", risk_approved=True,
                                risk_reason="risk_checks_passed", sensitive=True,
                                human_approver="authorized-reviewer")
    assert approved.status == DecisionStatus.APPROVED


def test_decision_control_persists_auditable_outcome(tmp_path):
    ledger = SQLiteDecisionLedger(tmp_path / "decisions.db")
    control_decision(decision_id="d1", risk_approved=True,
                     risk_reason="risk_checks_passed", sensitive=True,
                     ledger=ledger, recorded_at=123)
    assert ledger.count() == 1
    assert ledger.verify()


def test_execution_policy_allows_paper_only():
    validate_execution_mode(ExecutionMode.PAPER)
    with pytest.raises(PermissionError):
        validate_execution_mode(ExecutionMode.LIVE)
    with pytest.raises(PermissionError):
        validate_execution_mode(ExecutionMode.PAPER, live_enablement_approved=True)


def test_api_contracts_reject_ambiguous_responses():
    assert ApiEnvelope("req-1", "ok", data={"x": 1}).status == "ok"
    with pytest.raises(ValueError):
        ApiEnvelope("req-2", "error", data={"x": 1}, error_code="bad")
    assert Pagination(50, 0).limit == 50
    with pytest.raises(ValueError):
        Pagination(501, 0)
