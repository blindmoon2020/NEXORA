from __future__ import annotations

import pytest

from nexora.intelligence import (
    EvidenceDirection, EvidenceDisposition, EvidenceFreshnessPolicy,
    EvidenceGovernanceEngine, EvidenceRecord, FreshnessStatus, build_consensus,
)


def make_evidence(evidence_id, source, direction, *, event=990, observed=995, deps=(), confidence=1.0):
    return EvidenceRecord(
        evidence_id=evidence_id, source_id=source, capability="market_direction",
        subject_id="EURUSD", direction=direction, confidence=confidence,
        reliability=1.0, weight=1.0, event_ts=event, observed_ts=observed,
        dependency_keys=tuple(deps), provider_version="test-v1",
    )


def engine():
    return EvidenceGovernanceEngine(EvidenceFreshnessPolicy(
        fresh_for_seconds=20, expire_after_seconds=100,
        stale_weight_factor=0.25, future_tolerance_seconds=0,
    ))


def test_fresh_evidence_is_accepted_at_full_weight():
    item = engine().evaluate_one(make_evidence("e1", "feed-a", EvidenceDirection.BULLISH), now_ts=1000)
    assert item.freshness == FreshnessStatus.FRESH
    assert item.disposition == EvidenceDisposition.ACCEPT
    assert item.freshness_factor == 1.0


def test_stale_evidence_is_accepted_with_deterministic_discount():
    item = engine().evaluate_one(make_evidence("e1", "feed-a", EvidenceDirection.BULLISH, event=950), now_ts=1000)
    assert item.freshness == FreshnessStatus.STALE
    assert item.disposition == EvidenceDisposition.ACCEPT_WITH_WARNING
    assert item.freshness_factor == 0.25


@pytest.mark.parametrize("event,observed", [(1001, 1001), (990, 1001)])
def test_future_dated_event_or_observation_is_rejected(event, observed):
    item = engine().evaluate_one(make_evidence("e1", "feed-a", EvidenceDirection.BULLISH, event=event, observed=observed), now_ts=1000)
    assert item.freshness == FreshnessStatus.FUTURE_DATED
    assert item.disposition == EvidenceDisposition.REJECT
    assert item.freshness_factor == 0.0


def test_expired_evidence_is_rejected_and_retained():
    item = engine().evaluate_one(make_evidence("e1", "feed-a", EvidenceDirection.BULLISH, event=800), now_ts=1000)
    result = build_consensus([item], subject_id="EURUSD", capability="market_direction")
    assert result.rejected == (item,)
    assert result.accepted == ()


def test_correlated_evidence_does_not_get_counted_as_independent_votes():
    records = [
        make_evidence("e1", "provider-a", EvidenceDirection.BULLISH, deps=("raw-feed-1",)),
        make_evidence("e2", "model-a", EvidenceDirection.BULLISH, deps=("raw-feed-1",)),
        make_evidence("e3", "provider-b", EvidenceDirection.BEARISH, deps=("raw-feed-2",)),
    ]
    governed = engine().evaluate(records, now_ts=1000)
    result = build_consensus(governed, subject_id="EURUSD", capability="market_direction")
    assert result.independent_cluster_count == 2
    assert len(result.clusters[0].evidence_ids) in (1, 2)
    assert result.adjusted_effective_weight == pytest.approx(2.0)
    assert result.raw_effective_weight == pytest.approx(3.0)


def test_dependency_graph_clusters_transitively():
    records = [
        make_evidence("e1", "a", EvidenceDirection.BULLISH, deps=("x",)),
        make_evidence("e2", "b", EvidenceDirection.BULLISH, deps=("x", "y")),
        make_evidence("e3", "c", EvidenceDirection.BEARISH, deps=("y",)),
    ]
    result = build_consensus(engine().evaluate(records, now_ts=1000), subject_id="EURUSD", capability="market_direction")
    assert result.independent_cluster_count == 1
    assert result.clusters[0].correlated


def test_duplicate_ids_and_mixed_subjects_are_rejected():
    record = make_evidence("e1", "a", EvidenceDirection.BULLISH)
    with pytest.raises(ValueError):
        engine().evaluate([record, record], now_ts=1000)
    other = EvidenceRecord(
        evidence_id="e2", source_id="b", capability="market_direction", subject_id="GBPUSD",
        direction=EvidenceDirection.BEARISH, confidence=1, reliability=1, weight=1,
        event_ts=990, observed_ts=995,
    )
    with pytest.raises(ValueError):
        build_consensus(engine().evaluate([record, other], now_ts=1000), subject_id="EURUSD", capability="market_direction")


def test_invalid_non_finite_evidence_is_rejected():
    with pytest.raises(ValueError):
        make_evidence("e1", "a", EvidenceDirection.BULLISH, confidence=float("nan"))


def test_unknown_evidence_is_not_directional():
    item = make_evidence("e1", "a", EvidenceDirection.UNKNOWN)
    result = build_consensus(engine().evaluate([item], now_ts=1000), subject_id="EURUSD", capability="market_direction")
    assert result.unknown_weight == pytest.approx(1.0)
    assert result.direction_score == 0.0
