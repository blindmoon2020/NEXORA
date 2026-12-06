from __future__ import annotations
import pytest
from nexora.data.macro import MacroObservation, macro_snapshot_as_of, ProviderRetryPolicy


def obs(period,value,published,vintage,revision):
    return MacroObservation("CPI",period,value,published-10,published,vintage,"official-statistics",revision)


def test_macro_snapshot_never_uses_future_release_or_revision():
    data=(obs("2026-01",2.1,100,100,"r1"),
          obs("2026-01",2.3,200,200,"r2"),
          obs("2026-02",None,220,220,"r3"))
    early=macro_snapshot_as_of(data,series_id="CPI",as_of_ts=150)
    assert len(early.observations)==1 and early.observations[0].value==2.1
    late=macro_snapshot_as_of(data,series_id="CPI",as_of_ts=250)
    assert late.observations[0].value==2.3
    assert late.missing_periods==("2026-02",)


def test_macro_missing_values_are_not_replaced_with_zero():
    snapshot=macro_snapshot_as_of((obs("2026-01",None,100,100,"r1"),),series_id="CPI",as_of_ts=120)
    assert snapshot.observations[0].value is None
    assert snapshot.missing_periods==("2026-01",)


def test_macro_rejects_invalid_timestamps_and_nonfinite_values():
    with pytest.raises(ValueError):
        MacroObservation("CPI","2026-01",1.0,100,90,110,"src","r1")
    with pytest.raises(ValueError):
        MacroObservation("CPI","2026-01",float("nan"),10,20,20,"src","r1")


def test_retry_policy_is_bounded_and_honors_retry_after():
    policy=ProviderRetryPolicy(max_attempts=4,base_delay_seconds=.5,max_delay_seconds=4)
    assert policy.delay_before_attempt(1)==.5
    assert policy.delay_before_attempt(2)==1
    assert policy.delay_before_attempt(3,retry_after_seconds=3)==3
    assert policy.delay_before_attempt(4) is None
    assert policy.delay_before_attempt(2,retry_after_seconds=10)==4


def test_retry_policy_rejects_invalid_delay():
    with pytest.raises(ValueError):
        ProviderRetryPolicy(base_delay_seconds=5,max_delay_seconds=1)
    with pytest.raises(ValueError):
        ProviderRetryPolicy().delay_before_attempt(1,retry_after_seconds=-1)
