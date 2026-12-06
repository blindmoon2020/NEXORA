from __future__ import annotations
import pytest
from nexora.research.analytics_layers import (
    ema, rsi, atr, macd, FundamentalObservation, fundamentals_as_of, safe_ratio,
)


def test_ema_is_deterministic_and_matches_recursive_definition():
    assert ema((1,2,3),period=2)==pytest.approx((1,1.6666666667,2.5555555556))


def test_rsi_handles_monotonic_and_flat_series():
    assert rsi(tuple(range(1,17)),period=14)[-1] == pytest.approx(100)
    assert rsi((10,)*15,period=14)[-1] == pytest.approx(50)


def test_atr_and_macd_return_finite_reproducible_series():
    closes=tuple(100+i for i in range(30))
    highs=tuple(x+1 for x in closes)
    lows=tuple(x-1 for x in closes)
    assert all(x>0 for x in atr(highs,lows,closes,period=14))
    line,signal,hist=macd(closes,fast_period=3,slow_period=6,signal_period=2)
    assert len(line)==len(signal)==len(hist)==len(closes)
    assert hist[-1]==pytest.approx(line[-1]-signal[-1])


def test_indicators_reject_invalid_or_nonfinite_series():
    with pytest.raises(ValueError): ema((1,float("nan")),period=2)
    with pytest.raises(ValueError): rsi((1,2),period=14)
    with pytest.raises(ValueError): atr((1,),(2,),(1,),period=1)


def fundamental(period,value,published,revision,filing):
    return FundamentalObservation("ACME","revenue",period,published,published,revision,value,"filing-source",filing)


def test_fundamentals_as_of_excludes_unpublished_and_future_revisions():
    data=(fundamental(10,100,20,20,"f1"),fundamental(10,120,40,40,"f2"),
          fundamental(20,150,80,80,"f3"))
    early=fundamentals_as_of(data,entity_id="ACME",as_of_ts=30)
    assert len(early)==1 and early[0].value==100
    later=fundamentals_as_of(data,entity_id="ACME",as_of_ts=50)
    assert len(later)==1 and later[0].value==120


def test_fundamentals_preserve_missing_values_and_validate_revision_order():
    missing=fundamental(10,None,20,20,"f1")
    assert fundamentals_as_of((missing,),entity_id="ACME",as_of_ts=25)[0].value is None
    with pytest.raises(ValueError):
        FundamentalObservation("ACME","revenue",10,20,30,25,100,"src","f2")


def test_safe_ratio_exposes_missing_and_zero_denominator():
    assert safe_ratio(None,10).status=="missing_input"
    assert safe_ratio(10,0).status=="zero_denominator"
    assert safe_ratio(20,10).value==2


def test_one_filing_can_supply_multiple_metrics_for_same_period():
    revenue=fundamental(10,100,20,20,"filing-1")
    earnings=FundamentalObservation("ACME","earnings",10,20,20,20,15,"filing-source","filing-1")
    result=fundamentals_as_of((revenue,earnings),entity_id="ACME",as_of_ts=30)
    assert {item.metric_id for item in result} == {"revenue","earnings"}

