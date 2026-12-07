from __future__ import annotations
import pytest
from nexora.portfolio.scenarios import StressScenario, assess_scenarios, validate_group_exposure


def test_scenario_stress_loss_is_checked_against_policy_and_customer_ceiling():
    weights={"equity":.6,"bonds":.4}
    scenarios=(StressScenario("crisis","risk-off",{"equity":-.30,"bonds":-.10}),
               StressScenario("rates","rate shock",{"equity":-.10,"bonds":-.15}))
    result=assess_scenarios(weights,scenarios,max_stress_loss_pct=20,customer_loss_ceiling_pct=15)
    assert not result.accepted
    assert result.maximum_stress_loss_pct == pytest.approx(22)
    assert "portfolio_stress_loss_exceeds_policy_limit" in result.reasons
    assert "portfolio_stress_loss_exceeds_customer_suitability_ceiling" in result.reasons


def test_scenario_requires_explicit_shock_for_every_asset():
    with pytest.raises(ValueError):
        assess_scenarios({"A":.5,"B":.5},
            (StressScenario("s","incomplete",{"A":-.1}),),max_stress_loss_pct=20)


def test_scenario_rejects_duplicate_ids_and_invalid_shocks():
    with pytest.raises(ValueError):
        StressScenario("s","invalid",{"A":-1.0})
    s=StressScenario("s","ok",{"A":-.1})
    with pytest.raises(ValueError):
        assess_scenarios({"A":1},(s,s),max_stress_loss_pct=20)


def test_group_exposure_enforces_sector_or_currency_concentration():
    exposure=validate_group_exposure({"A":.4,"B":.3,"C":.3},
        {"A":"technology","B":"technology","C":"healthcare"},max_group_weight=.7)
    assert exposure["technology"] == pytest.approx(.7)
    with pytest.raises(ValueError):
        validate_group_exposure({"A":.5,"B":.5},{"A":"USD","B":"USD"},max_group_weight=.8)



@pytest.mark.parametrize("kwargs", [
    {"max_stress_loss_pct": True},
    {"customer_loss_ceiling_pct": False},
])
def test_scenario_rejects_boolean_loss_limits(kwargs):
    values = dict(weights={"A": 1.0}, scenarios=(StressScenario("s", "test", {"A": -0.1}),),
                  max_stress_loss_pct=20)
    values.update(kwargs)
    with pytest.raises(ValueError):
        assess_scenarios(**values)


def test_group_exposure_rejects_boolean_limit():
    with pytest.raises(ValueError):
        validate_group_exposure({"A": 1.0}, {"A": "rates"}, max_group_weight=True)



def test_group_exposure_rejects_boolean_asset_weight():
    with pytest.raises(ValueError):
        validate_group_exposure({"A": True}, {"A": "rates"}, max_group_weight=1.0)



def test_scenario_rejects_string_shocks_and_weights():
    with pytest.raises(ValueError):
        StressScenario("s", "invalid", {"A": "-0.1"})
    with pytest.raises(ValueError):
        assess_scenarios({"A": "1.0"}, (StressScenario("s", "ok", {"A": -0.1}),),
                          max_stress_loss_pct=20)
