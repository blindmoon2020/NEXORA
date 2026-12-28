from __future__ import annotations

import pytest

from nexora.data.temporal_integrity import (
    TemporalCandleRecord,
    TemporalObservation,
    candle_payload_sha256,
    select_latest_visible_revisions,
    validate_temporal_candle_records,
)
from nexora.data.models import Candle


def row(revision="r1", revision_ts=12, received=13, ingested=14, digest="a" * 64):
    return TemporalObservation(
        source_id="licensed-synthetic",
        series_id="SERIES.A",
        instrument_id="ASSET-A",
        event_ts=10,
        published_ts=11,
        revision_ts=revision_ts,
        received_ts=received,
        ingested_ts=ingested,
        valuation_ts=10,
        revision_id=revision,
        payload_sha256=digest,
    )


def test_temporal_envelope_rejects_impossible_source_chronology():
    with pytest.raises(ValueError, match="chronology"):
        row(revision_ts=14, received=13)


def test_temporal_envelope_rejects_invalid_digest_and_boolean_timestamps():
    with pytest.raises(ValueError, match="SHA-256"):
        row(digest="not-a-digest")
    with pytest.raises(ValueError, match="non-negative integer"):
        row(revision_ts=True)


def test_point_in_time_selects_latest_revision_known_at_cutoff():
    first = row()
    revised = row(revision="r2", revision_ts=20, received=21, ingested=22, digest="b" * 64)
    future = row(revision="r3", revision_ts=30, received=31, ingested=32, digest="c" * 64)
    assert select_latest_visible_revisions((first, revised, future), as_of_ts=25) == (revised,)
    assert select_latest_visible_revisions((first, revised, future), as_of_ts=15) == (first,)


def test_point_in_time_excludes_future_published_or_received_observations():
    visible = row()
    future = TemporalObservation(
        source_id="licensed-synthetic", series_id="SERIES.B", instrument_id="ASSET-B",
        event_ts=10, published_ts=11, revision_ts=12, received_ts=30,
        ingested_ts=31, valuation_ts=10, revision_id="r1", payload_sha256="d" * 64,
    )
    assert select_latest_visible_revisions((visible, future), as_of_ts=20) == (visible,)


def test_point_in_time_excludes_rows_received_but_not_yet_ingested():
    late_ingested = row(revision="r2", revision_ts=12, received=13, ingested=30)
    assert select_latest_visible_revisions((row(), late_ingested), as_of_ts=20) == (row(),)


def test_point_in_time_rejects_duplicate_revision_identity():
    with pytest.raises(ValueError, match="duplicate temporal revision"):
        select_latest_visible_revisions((row(), row(digest="b" * 64)), as_of_ts=20)


def test_point_in_time_requires_valid_input_and_cutoff():
    with pytest.raises(TypeError):
        select_latest_visible_revisions((object(),), as_of_ts=20)
    with pytest.raises(ValueError):
        select_latest_visible_revisions((), as_of_ts=True)


def test_point_in_time_rejects_ambiguous_revision_tie():
    first = row(revision="r1", revision_ts=12, received=13)
    second = row(revision="r2", revision_ts=12, received=13, digest="b" * 64)
    with pytest.raises(ValueError, match="ambiguous temporal revision"):
        select_latest_visible_revisions((first, second), as_of_ts=20)


def test_temporal_provider_batch_binds_digest_identity_and_ingestion_cutoff():
    candle = Candle(100, 100, 101, 99, 100)
    observation = TemporalObservation(
        source_id="licensed-synthetic", series_id="dataset:series",
        instrument_id="ASSET-A", event_ts=100, published_ts=100,
        revision_ts=100, received_ts=101, ingested_ts=102, valuation_ts=100,
        revision_id="r1", payload_sha256=candle_payload_sha256(candle),
    )
    records = (TemporalCandleRecord(candle, observation),)
    candles, metadata = validate_temporal_candle_records(
        records, source_id="licensed-synthetic", series_id="dataset:series",
        instrument_id="ASSET-A", as_of_ts=102,
    )
    assert candles == (candle,)
    assert metadata == (observation,)
    with pytest.raises(ValueError, match="not visible"):
        validate_temporal_candle_records(
            records, source_id="licensed-synthetic", series_id="dataset:series",
            instrument_id="ASSET-A", as_of_ts=101,
        )


def test_temporal_provider_batch_rejects_wrong_series_and_digest():
    candle = Candle(100, 100, 101, 99, 100)
    observation = TemporalObservation(
        source_id="licensed-synthetic", series_id="dataset:series",
        instrument_id="ASSET-A", event_ts=100, published_ts=100,
        revision_ts=100, received_ts=101, ingested_ts=102, valuation_ts=100,
        revision_id="r1", payload_sha256="e" * 64,
    )
    with pytest.raises(ValueError, match="payload digest"):
        validate_temporal_candle_records(
            (TemporalCandleRecord(candle, observation),),
            source_id="licensed-synthetic", series_id="dataset:series",
            instrument_id="ASSET-A", as_of_ts=102,
        )
