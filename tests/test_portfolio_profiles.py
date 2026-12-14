import pytest

from nexora.portfolio.profiles import (
    ClientMandate,
    PROFILES,
    SUITABILITY_POLICY_APPROVED,
    SUITABILITY_POLICY_VERSION,
    ProfileSuitabilityStatus,
    assess_profiles,
    build_profile_comparison_payload,
)


def mandate(**overrides):
    values = dict(
        jurisdiction_approved=True,
        data_complete=True,
        capacity_drawdown_pct=20,
        tolerance_drawdown_pct=12,
        horizon_months=36,
        liquidity_need_days=90,
    )
    values.update(overrides)
    return ClientMandate(**values)


def test_all_five_profiles_are_returned_and_unknown_facts_fail_closed():
    result = assess_profiles(None)
    assert len(result) == 5
    assert all(item.status is ProfileSuitabilityStatus.UNASSESSED for item in result)


def test_provisional_drawdown_and_horizon_thresholds_are_not_used_as_approval():
    result = assess_profiles(mandate())
    assert len(result) == 5
    assert all(item.status is ProfileSuitabilityStatus.UNASSESSED for item in result)
    assert all(item.effective_drawdown_budget_pct == 12 for item in result)
    assert all("suitability_policy_not_approved" in item.reasons for item in result)
    assert all("provisional_profile_thresholds_not_applied" in item.reasons for item in result)
    assert SUITABILITY_POLICY_APPROVED is False


def test_jurisdiction_and_data_are_non_compensable_hard_gates():
    for kwargs in ({"jurisdiction_approved": False}, {"data_complete": False}):
        assert all(
            item.status is ProfileSuitabilityStatus.NOT_ELIGIBLE
            for item in assess_profiles(mandate(**kwargs))
        )


def test_profile_comparison_keeps_all_rows_visible_and_non_executable():
    payload = build_profile_comparison_payload(mandate(allowed_profile_ids=("balanced",)))
    assert payload["profile_count"] == 5
    assert all(row["visible"] for row in payload["profiles"])
    assert payload["execution_authorized"] is False
    assert payload["is_investment_recommendation"] is False
    assert payload["suitability_approved"] is False
    assert payload["suitability_policy_approved"] is False
    assert payload["provisional_profile_thresholds_applied"] is False
    assert payload["suitability_policy_version"] == SUITABILITY_POLICY_VERSION
    assert all(row["status"] in {"unassessed", "not_eligible"} for row in payload["profiles"])


def test_profile_policy_rejects_unknown_ids_and_invalid_numeric_inputs():
    with pytest.raises(ValueError):
        assess_profiles(mandate(allowed_profile_ids=("made_up",)))
    with pytest.raises(ValueError):
        assess_profiles(mandate(capacity_drawdown_pct=float("nan")))
    with pytest.raises(ValueError):
        assess_profiles(mandate(tolerance_drawdown_pct=float("inf")))
    with pytest.raises(ValueError):
        assess_profiles(mandate(capacity_drawdown_pct=-0.01))
    with pytest.raises(ValueError):
        assess_profiles(mandate(capacity_drawdown_pct=10**1000))
    with pytest.raises(ValueError):
        assess_profiles(mandate(horizon_months=-1))
    with pytest.raises(ValueError):
        assess_profiles(mandate(liquidity_need_days=-1))


def test_boolean_is_not_accepted_as_numeric_risk_or_time_input():
    for kwargs in (
        {"capacity_drawdown_pct": True},
        {"tolerance_drawdown_pct": False},
        {"horizon_months": True},
        {"liquidity_need_days": False},
    ):
        with pytest.raises(ValueError):
            assess_profiles(mandate(**kwargs))


def test_mandate_boolean_fields_and_container_types_are_validated():
    with pytest.raises(ValueError):
        assess_profiles(mandate(jurisdiction_approved=1))
    with pytest.raises(ValueError):
        assess_profiles(mandate(data_complete="true"))
    with pytest.raises(ValueError):
        assess_profiles(mandate(allowed_profile_ids=["balanced"]))
    with pytest.raises(ValueError):
        assess_profiles(mandate(allowed_profile_ids=("balanced", "balanced")))
    with pytest.raises(TypeError):
        assess_profiles({"jurisdiction_approved": True})


def test_liquidity_need_is_mandatory_and_never_uses_unapproved_numeric_cutoffs():
    missing = assess_profiles(
        mandate(
            liquidity_need_days=None,
            capacity_drawdown_pct=40,
            tolerance_drawdown_pct=40,
            horizon_months=60,
        )
    )
    assert all(item.status is ProfileSuitabilityStatus.UNASSESSED for item in missing)
    assert all(any("liquidity_need" in reason for reason in item.reasons) for item in missing)

    extreme = assess_profiles(
        mandate(
            liquidity_need_days=36500,
            capacity_drawdown_pct=40,
            tolerance_drawdown_pct=40,
            horizon_months=60,
        )
    )
    assert all(item.status is ProfileSuitabilityStatus.UNASSESSED for item in extreme)
    assert all(
        "liquidity_requirement_requires_approved_policy_and_human_review" in item.reasons
        for item in extreme
    )
    assert all("provisional_profile_thresholds_not_applied" in item.reasons for item in extreme)


def test_zero_liquidity_need_is_preserved_without_inventing_a_cutoff():
    result = assess_profiles(mandate(liquidity_need_days=0))
    assert all(item.status is ProfileSuitabilityStatus.UNASSESSED for item in result)
    payload = build_profile_comparison_payload(mandate(liquidity_need_days=0))
    assert payload["client_liquidity_need_days"] == 0


def test_profile_payload_discloses_nonvalidated_scope_and_never_approves_suitability():
    payload = build_profile_comparison_payload(mandate())
    assert payload["client_liquidity_need_days"] == 90
    assert payload["assessment_scope"] == "portfolio_profile_comparison_only"
    assert payload["psychometric_assessment_validated"] is False
    assert payload["suitability_approved"] is False
    assert payload["is_investment_recommendation"] is False
    assert payload["execution_authorized"] is False
    assert all(profile.policy_status == "PROVISIONAL_NOT_APPROVED" for profile in PROFILES)
