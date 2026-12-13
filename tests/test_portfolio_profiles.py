import pytest

from nexora.portfolio.profiles import (
    ClientMandate, PROFILES, ProfileSuitabilityStatus, assess_profiles,
    build_profile_comparison_payload,
)


def mandate(**overrides):
    values = dict(jurisdiction_approved=True, data_complete=True,
                  capacity_drawdown_pct=20, tolerance_drawdown_pct=12,
                  horizon_months=36, liquidity_need_days=90)
    values.update(overrides)
    return ClientMandate(**values)


def test_all_five_profiles_are_returned_and_unknown_facts_fail_closed():
    result = assess_profiles(None)
    assert len(result) == 5
    assert all(item.status is ProfileSuitabilityStatus.UNASSESSED for item in result)


def test_capacity_and_tolerance_are_separate_and_lower_budget_binds():
    result = assess_profiles(mandate())
    assert result[0].status is ProfileSuitabilityStatus.ELIGIBLE_FOR_HUMAN_REVIEW
    assert result[2].status is ProfileSuitabilityStatus.NOT_ELIGIBLE
    assert result[2].effective_drawdown_budget_pct == 12


def test_jurisdiction_and_data_are_non_compensable_hard_gates():
    for kwargs in ({"jurisdiction_approved": False}, {"data_complete": False}):
        assert all(item.status is ProfileSuitabilityStatus.NOT_ELIGIBLE
                   for item in assess_profiles(mandate(**kwargs)))


def test_profile_comparison_keeps_unsuitable_profiles_visible_and_non_executable():
    payload = build_profile_comparison_payload(mandate(allowed_profile_ids=("balanced",)))
    assert payload["profile_count"] == 5
    assert all(row["visible"] for row in payload["profiles"])
    assert payload["execution_authorized"] is False
    assert payload["is_investment_recommendation"] is False


def test_profile_policy_rejects_unknown_ids_and_invalid_numeric_inputs():
    with pytest.raises(ValueError):
        assess_profiles(mandate(allowed_profile_ids=("made_up",)))
    with pytest.raises(ValueError):
        assess_profiles(mandate(capacity_drawdown_pct=float("nan")))



def test_liquidity_need_is_mandatory_and_never_uses_unapproved_numeric_cutoffs():
    missing = assess_profiles(mandate(
        liquidity_need_days=None, capacity_drawdown_pct=40,
        tolerance_drawdown_pct=40, horizon_months=60,
    ))
    assert all(item.status is ProfileSuitabilityStatus.UNASSESSED for item in missing)
    assert all(any("liquidity_need" in reason for reason in item.reasons) for item in missing)

    extreme = assess_profiles(mandate(
        liquidity_need_days=36500, capacity_drawdown_pct=40,
        tolerance_drawdown_pct=40, horizon_months=60,
    ))
    assert all(item.status is ProfileSuitabilityStatus.ELIGIBLE_FOR_HUMAN_REVIEW
               for item in extreme)
    assert all(
        "liquidity_requirement_requires_approved_policy_and_human_review" in item.reasons
        for item in extreme
    )


def test_profile_payload_discloses_nonvalidated_scope_and_never_approves_suitability():
    payload = build_profile_comparison_payload(mandate())
    assert payload["client_liquidity_need_days"] == 90
    assert payload["assessment_scope"] == "portfolio_profile_comparison_only"
    assert payload["psychometric_assessment_validated"] is False
    assert payload["suitability_approved"] is False
    assert payload["is_investment_recommendation"] is False
    assert payload["execution_authorized"] is False
