from __future__ import annotations

import pytest

from nexora.research.point_in_time import (
    PITObservation, build_dataset_snapshot, UniverseMembership, point_in_time_universe,
    FeatureLabelTiming, CorporateAction, adjust_historical_price,
)
from nexora.research.portfolio_validation import (
    assess_portfolio_structure, estimate_liquidation_days,
)


def observation(oid, *, value, available=10, revision=10, rev="r1", event=5, source="vendor-a"):
    return PITObservation(oid, "ABC", "close", event, available, revision, rev, source, value)


def test_snapshot_selects_latest_revision_known_at_asof_and_hashes_manifest():
    rows = (observation("o1", value=100, rev="r1"),
            observation("o2", value=101, available=20, revision=20, rev="r2"),
            observation("future", value=999, available=40, revision=40, rev="r3", event=30))
    early = build_dataset_snapshot("prices-v1", rows, as_of_ts=15)
    late = build_dataset_snapshot("prices-v1", rows, as_of_ts=25)
    assert early.observations[0].value == 100
    assert late.observations[0].value == 101
    assert early.verify() and late.verify()
    assert early.snapshot_sha256 != late.snapshot_sha256


def test_snapshot_rejects_duplicate_ids_and_duplicate_revision_identity():
    with pytest.raises(ValueError):
        build_dataset_snapshot("d", (observation("same", value=1), observation("same", value=2)), as_of_ts=20)
    duplicate_revision = (
        observation("a", value=1, rev="r1"),
        observation("b", value=2, rev="r1"),
    )
    with pytest.raises(ValueError):
        build_dataset_snapshot("d", duplicate_revision, as_of_ts=20)


def test_snapshot_excludes_future_published_or_future_event_rows():
    rows = (observation("a", value=1),
            observation("b", value=2, available=30, revision=30, event=5),
            observation("c", value=3, available=30, revision=30, event=25))
    snap = build_dataset_snapshot("d", rows, as_of_ts=20)
    assert [item.observation_id for item in snap.observations] == ["a"]


def test_snapshot_rejects_nonfinite_values_and_future_revision_metadata():
    with pytest.raises(ValueError):
        observation("nan", value=float("nan"))
    with pytest.raises(ValueError):
        PITObservation("a", "ABC", "close", 5, 10, 9, "r1", "vendor", 10)


def test_point_in_time_universe_avoids_survivorship_lookahead():
    memberships = (
        UniverseMembership("ACTIVE", 1, None, 1, "index-provider"),
        UniverseMembership("DELISTED", 1, 50, 1, "index-provider"),
        UniverseMembership("LATER_ADDITION", 40, None, 40, "index-provider"),
    )
    assert point_in_time_universe(memberships, as_of_ts=20) == ("ACTIVE", "DELISTED")
    assert point_in_time_universe(memberships, as_of_ts=60) == ("ACTIVE", "LATER_ADDITION")


def test_feature_label_timing_rejects_lookahead_and_overlapping_label():
    FeatureLabelTiming(10, 12, 13, 20)
    with pytest.raises(ValueError):
        FeatureLabelTiming(13, 12, 14, 20)
    with pytest.raises(ValueError):
        FeatureLabelTiming(10, 12, 12, 20)


def test_corporate_action_adjustment_is_point_in_time_and_vendor_factor_based():
    action = CorporateAction("ABC", "split-1", "split", 20, 30, 20, 0.5, "vendor")
    assert adjust_historical_price(
        instrument_id="ABC", price_ts=10, raw_price=100, actions=(action,), as_of_ts=25
    ) == 100
    assert adjust_historical_price(
        instrument_id="ABC", price_ts=10, raw_price=100, actions=(action,), as_of_ts=40
    ) == 50


def test_portfolio_structure_stresses_correlation_breakdown_and_concentration():
    base = assess_portfolio_structure(
        {"A": 0.5, "B": 0.5}, {"A": 0.2, "B": 0.2},
        ((1.0, 0.0), (0.0, 1.0)), correlation_shock=0.0,
    )
    stressed = assess_portfolio_structure(
        {"A": 0.5, "B": 0.5}, {"A": 0.2, "B": 0.2},
        ((1.0, 0.0), (0.0, 1.0)), correlation_shock=1.0,
    )
    assert stressed.stressed_volatility > base.stressed_volatility
    assert stressed.herfindahl_index == pytest.approx(0.5)
    assert stressed.effective_positions == pytest.approx(2.0)


def test_portfolio_structure_rejects_asymmetric_or_invalid_correlations():
    with pytest.raises(ValueError):
        assess_portfolio_structure({"A": 0.5, "B": 0.5}, {"A": .2, "B": .2},
                                    ((1, .2), (.1, 1)))
    with pytest.raises(ValueError):
        assess_portfolio_structure({"A": 1.0}, {"A": .2}, ((.5,),))


def test_liquidity_days_respects_adv_participation_and_rejects_bad_inputs():
    assert estimate_liquidation_days(
        position_value=1_000_000, average_daily_value=500_000, participation_rate=.1
    ) == pytest.approx(20)
    with pytest.raises(ValueError):
        estimate_liquidation_days(position_value=1, average_daily_value=0, participation_rate=.1)


def test_corporate_action_uses_latest_known_revision_once():
    revisions = (
        CorporateAction("ABC", "split-1", "split", 10, 20, 11, 0.5, "vendor-a", "r1"),
        CorporateAction("ABC", "split-1", "split", 10, 20, 15, 0.4, "vendor-a", "r2"),
        CorporateAction("ABC", "split-1", "split", 10, 20, 30, 0.25, "vendor-a", "r3"),
    )
    # At t=25 the action is effective and r2 is the latest known revision; r3 is future-known.
    assert adjust_historical_price(
        instrument_id="ABC", price_ts=5, raw_price=100,
        actions=revisions, as_of_ts=25,
    ) == pytest.approx(40.0)


def test_corporate_action_does_not_double_apply_revisions_or_future_actions():
    revisions = (
        CorporateAction("ABC", "div-1", "cash_dividend", 10, 20, 11, 0.98, "vendor-a", "r1"),
        CorporateAction("ABC", "div-1", "cash_dividend", 10, 20, 12, 0.97, "vendor-a", "r2"),
        CorporateAction("ABC", "div-future", "split", 30, 40, 31, 0.5, "vendor-a", "r1"),
    )
    assert adjust_historical_price(
        instrument_id="ABC", price_ts=5, raw_price=100,
        actions=revisions, as_of_ts=25,
    ) == pytest.approx(97.0)


def test_corporate_action_rejects_duplicate_revision_identity():
    duplicate = CorporateAction("ABC", "split-1", "split", 10, 20, 11, 0.5, "vendor-a", "r1")
    with pytest.raises(ValueError, match="duplicate corporate-action revision"):
        adjust_historical_price(
            instrument_id="ABC", price_ts=5, raw_price=100,
            actions=(duplicate, duplicate), as_of_ts=25,
        )



def test_snapshot_preserves_independent_vendor_revision_streams():
    rows = (
        observation("vendor-a-r1", value=100, rev="r1", source="vendor-a"),
        observation("vendor-a-r2", value=101, revision=20, available=20,
                    rev="r2", source="vendor-a"),
        observation("vendor-b-r1", value=99, rev="r1", source="vendor-b"),
    )
    snapshot = build_dataset_snapshot("multi-source-prices", rows, as_of_ts=25)
    selected = {(row.source_id, row.value) for row in snapshot.observations}
    assert selected == {("vendor-a", 101), ("vendor-b", 99)}
    assert snapshot.source_ids == ("vendor-a", "vendor-b")
    assert snapshot.verify()


def test_snapshot_rejects_duplicate_revision_identity_within_same_source_only():
    rows = (
        observation("a1", value=100, rev="r1", source="vendor-a"),
        observation("a2", value=101, rev="r1", source="vendor-a"),
    )
    with pytest.raises(ValueError, match="duplicate revision identity"):
        build_dataset_snapshot("prices", rows, as_of_ts=20)

    independent_sources = (
        observation("a1", value=100, rev="r1", source="vendor-a"),
        observation("b1", value=99, rev="r1", source="vendor-b"),
    )
    snapshot = build_dataset_snapshot("prices", independent_sources, as_of_ts=20)
    assert len(snapshot.observations) == 2


def test_point_in_time_universe_rejects_invalid_sequence_items_before_filtering():
    valid = UniverseMembership("ACTIVE", 1, None, 1, "index-provider")
    with pytest.raises(TypeError, match="only UniverseMembership"):
        point_in_time_universe((valid, object()), as_of_ts=20)
    with pytest.raises(TypeError, match="finite sequence"):
        point_in_time_universe(iter((valid,)), as_of_ts=20)
