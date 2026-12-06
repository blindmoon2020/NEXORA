from __future__ import annotations
import pytest
from nexora.platform_foundation import (
    AccessDenied, AccessPolicy, Principal, Resource, OnboardingCase, OnboardingStatus,
    InvestorProfile, assess_suitability, SuitabilityStatus, DataEntitlement,
    validate_observation_timing, SlidingWindowLimiter, CircuitState, ResearchInput,
    build_research_report, validate_portfolio_weights, control_decision, DecisionStatus,
    ExecutionMode, validate_execution_mode, ApiEnvelope, Pagination,
)
from nexora.governance.decision_ledger import SQLiteDecisionLedger


def principal(**kw):
    d=dict(subject_id="u1",tenant_id="t1",roles=frozenset({"analyst"}),
           scopes=frozenset({"portfolio:read"}),authenticated=True,mfa_verified=True,session_expires_at=200)
    d.update(kw); return Principal(**d)


def test_stage1_tenant_isolation_mfa_and_session_expiry():
    p=AccessPolicy(); r=Resource("t1",frozenset({"analyst"}),frozenset({"portfolio:read"}),True)
    p.authorize(principal(),r,now_ts=100)
    for bad in (principal(tenant_id="t2"),principal(mfa_verified=False),principal(session_expires_at=100)):
        with pytest.raises(AccessDenied): p.authorize(bad,r,now_ts=100)


def test_stage2_kyc_requires_checklist_and_human_approval():
    case=OnboardingCase("c1","cust1","ME")
    with pytest.raises(ValueError): case.approve(reviewer_id="reviewer")
    ready=OnboardingCase("c1","cust1","ME",True,True,True,True,OnboardingStatus.READY_FOR_REVIEW)
    assert ready.approve(reviewer_id="reviewer").status == OnboardingStatus.APPROVED


def profile(**kw):
    d=dict(customer_id="cust1",questionnaire_version="v1",risk_capacity_pct=10,risk_tolerance_pct=8,
           investment_horizon_months=36,knowledge_level=3,experience_years=4,objectives=("growth",),
           liquidity_need_within_12m=False,answers_confirmed=True)
    d.update(kw); return InvestorProfile(**d)


def test_stage3_suitability_uses_capacity_and_tolerance_and_flags_missing_answers():
    assert assess_suitability(profile(),proposed_stress_loss_pct=7).status == SuitabilityStatus.SUITABLE
    result=assess_suitability(profile(),proposed_stress_loss_pct=9)
    assert result.status == SuitabilityStatus.RESTRICTED
    assert assess_suitability(profile(answers_confirmed=False),proposed_stress_loss_pct=1).status == SuitabilityStatus.INSUFFICIENT_DATA


def test_stage4_data_entitlement_release_time_rate_limit_and_circuit_breaker():
    e=DataEntitlement("feed",frozenset({"EURUSD"}),frozenset({"research"}),10,20)
    assert e.permits(provider_id="feed",instrument="EURUSD",purpose="research",now_ts=10)
    assert not e.permits(provider_id="feed",instrument="EURUSD",purpose="redistribution",now_ts=10)
    validate_observation_timing(event_ts=10,published_ts=12,observed_ts=13,now_ts=14,max_age_seconds=5)
    with pytest.raises(ValueError):
        validate_observation_timing(event_ts=10,published_ts=9,observed_ts=13,now_ts=14,max_age_seconds=5)
    limiter=SlidingWindowLimiter(max_requests=2,window_seconds=10)
    assert limiter.allow(now_ts=1) and limiter.allow(now_ts=2) and not limiter.allow(now_ts=3)
    cb=CircuitState(failure_threshold=2,cooldown_seconds=5)
    cb.record_failure(now_ts=10); cb.record_failure(now_ts=12)
    assert not cb.permit(now_ts=16) and cb.permit(now_ts=17)
    cb.record_success(); assert not cb.is_open


def test_stage5_research_is_reproducible_and_provenance_preserving():
    x=ResearchInput("EURUSD",("o1","o2","o3"),(1.0,1.1,1.05),10,11,12,
                    (("pe_ratio",14.2),),("macro-1",),("news-1",))
    report=build_research_report(x)
    assert report == build_research_report(x)
    assert report.provenance_ids == ("o1","o2","o3")
    assert report.simple_return == pytest.approx(.05)
    assert "historical_descriptive_statistics_not_a_forecast" in report.limitations
    with pytest.raises(ValueError):
        ResearchInput("EURUSD",("o1",),(1.0,1.1),10,9,12)


def test_stage6_portfolio_budget_and_concentration():
    assert validate_portfolio_weights({"A":.6,"B":.4},max_weight=.7).accepted
    bad=validate_portfolio_weights({"A":.8,"B":.2},max_weight=.7)
    assert not bad.accepted and "A:above_maximum_weight" in bad.violations
    with pytest.raises(ValueError): validate_portfolio_weights({"A":float("nan")})


def test_stage7_risk_rejection_final_and_sensitive_action_needs_human():
    denied=control_decision(decision_id="d1",risk_approved=False,risk_reason="limit",sensitive=True,human_approver="ceo")
    assert denied.status == DecisionStatus.REJECTED_BY_RISK
    pending=control_decision(decision_id="d2",risk_approved=True,risk_reason="passed",sensitive=True)
    assert pending.status == DecisionStatus.PENDING_HUMAN_APPROVAL
    assert control_decision(decision_id="d3",risk_approved=True,risk_reason="passed",sensitive=True,human_approver="reviewer").status == DecisionStatus.APPROVED


def test_stage7_decision_audit_and_paper_only(tmp_path):
    ledger=SQLiteDecisionLedger(tmp_path/"decisions.db")
    control_decision(decision_id="d1",risk_approved=True,risk_reason="passed",sensitive=True,
                     ledger=ledger,recorded_at=123)
    assert ledger.count()==1 and ledger.verify()
    validate_execution_mode(ExecutionMode.PAPER)
    with pytest.raises(PermissionError): validate_execution_mode(ExecutionMode.LIVE)


def test_stage8_api_envelope_and_pagination_are_validated():
    assert ApiEnvelope("req-1","ok",data={"x":1}).status=="ok"
    with pytest.raises(ValueError): ApiEnvelope("req-2","error",data={"x":1},error_code="bad")
    assert Pagination(50,0).limit==50
    with pytest.raises(ValueError): Pagination(501,0)
