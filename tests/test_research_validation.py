from __future__ import annotations
import pytest
from nexora.research.validation import (
    ResearchRegistration, build_walk_forward_splits, ExecutionCostAssumptions, summarize_returns,
)


def registration():
    return ResearchRegistration("reg-1","trend persists",("EURUSD","GBPUSD"),"1h",100,1000,
        (("lookback",(10.0,20.0)),("threshold",(0.5,1.0))),"net_return",
        "positive out-of-sample net return after costs",50)


def test_preregistration_hash_is_deterministic_and_sensitive_to_inputs():
    a=registration()
    assert a.registration_hash == registration().registration_hash
    assert a.verify_hash(a.registration_hash)
    changed=ResearchRegistration("reg-1","trend persists",("EURUSD",),"1h",100,1000,
        (("lookback",(10.0,20.0)),("threshold",(0.5,1.0))),"net_return",
        "positive out-of-sample net return after costs",50)
    assert not changed.verify_hash(a.registration_hash)


def test_preregistration_rejects_duplicate_universe_and_nonfinite_grid():
    with pytest.raises(ValueError):
        ResearchRegistration("r","hypothesis",("EURUSD","EURUSD"),"1h",1,10,
            (("p",(1.0,)),),"metric","rule",1)
    with pytest.raises(ValueError):
        ResearchRegistration("r","hypothesis",("EURUSD",),"1h",1,10,
            (("p",(float("nan"),)),),"metric","rule",1)


def test_walk_forward_splits_preserve_embargo_and_no_test_overlap():
    splits=build_walk_forward_splits(observation_count=100,initial_train_size=40,test_size=20,embargo_size=5)
    assert splits[0].train_end == 40
    assert splits[0].test_start == 45
    assert splits[0].test_end == 65
    for previous,current in zip(splits,splits[1:]):
        assert current.train_end >= previous.test_end
        assert current.test_start-current.train_end == 5
    assert all(s.test_start >= s.train_end+s.embargo_observations for s in splits)


def test_walk_forward_rejects_insufficient_history():
    with pytest.raises(ValueError):
        build_walk_forward_splits(observation_count=10,initial_train_size=9,test_size=2,embargo_size=1)


def test_cost_model_charges_spread_slippage_commission_and_financing():
    costs=ExecutionCostAssumptions(1.0,2.0,1.0,0.5)
    assert costs.net_return(gross_return=.01,turnover=2,holding_periods=4) == pytest.approx(.0084)
    with pytest.raises(ValueError):
        ExecutionCostAssumptions(-1,0,0)


def test_return_metrics_report_drawdown_and_profit_factor_without_claiming_edge():
    result=summarize_returns((.10,-.20,.05))
    assert result.observations == 3
    assert result.max_drawdown > 0.19
    assert result.profit_factor == pytest.approx(.75)
    with pytest.raises(ValueError):
        summarize_returns((float("nan"),))
