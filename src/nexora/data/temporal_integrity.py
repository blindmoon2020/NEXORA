"""Temporal provenance envelope and point-in-time revision selection.

Timestamps are Unix seconds. This module records chronology without repairing
provider data. It does not prove source authenticity; payload digests are
content-integrity identifiers only.
"""
from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Iterable

_SHA256 = re.compile(r"^[0-9a-f]{64}$")


@dataclass(frozen=True, slots=True)
class TemporalObservation:
    source_id: str
    series_id: str
    instrument_id: str
    event_ts: int
    published_ts: int
    revision_ts: int
    received_ts: int
    ingested_ts: int
    valuation_ts: int
    revision_id: str
    payload_sha256: str

    def __post_init__(self) -> None:
        for name in ("source_id", "series_id", "instrument_id", "revision_id"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip() or value != value.strip():
                raise ValueError(f"{name} must be a normalized non-empty string")
        for name in ("event_ts", "published_ts", "revision_ts", "received_ts",
                     "ingested_ts", "valuation_ts"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{name} must be a non-negative integer")
        if not (self.event_ts <= self.published_ts <= self.revision_ts
                <= self.received_ts <= self.ingested_ts):
            raise ValueError("source chronology must satisfy event <= published <= revision <= received <= ingested")
        if not self.event_ts <= self.valuation_ts <= self.ingested_ts:
            raise ValueError("valuation_ts must lie between event and ingestion timestamps")
        if not isinstance(self.payload_sha256, str) or not _SHA256.fullmatch(self.payload_sha256):
            raise ValueError("payload_sha256 must be a lowercase SHA-256 digest")

    @property
    def point_in_time_key(self) -> tuple[str, str, int]:
        return (self.source_id, self.series_id, self.event_ts)


def select_latest_visible_revisions(
    observations: Iterable[TemporalObservation], *, as_of_ts: int
) -> tuple[TemporalObservation, ...]:
    """Select one latest revision per source/series/event known by as_of_ts.

    Future-published, future-revised, not-yet-received, or not-yet-ingested rows are excluded.
    Duplicate revision identity within a stream is rejected rather than guessed.
    """
    if isinstance(as_of_ts, bool) or not isinstance(as_of_ts, int) or as_of_ts < 0:
        raise ValueError("as_of_ts must be a non-negative integer")
    rows = tuple(observations)
    if any(not isinstance(row, TemporalObservation) for row in rows):
        raise TypeError("observations must contain only TemporalObservation values")
    identities: set[tuple[str, str, int, str]] = set()
    latest: dict[tuple[str, str, int], TemporalObservation] = {}
    for row in rows:
        key = row.point_in_time_key
        revision_identity = (*key, row.revision_id)
        if revision_identity in identities:
            raise ValueError("duplicate temporal revision identity")
        identities.add(revision_identity)
        if max(row.event_ts, row.published_ts, row.revision_ts, row.received_ts, row.ingested_ts) > as_of_ts:
            continue
        previous = latest.get(key)
        if previous is None or (
            row.revision_ts, row.received_ts
        ) > (
            previous.revision_ts, previous.received_ts
        ):
            latest[key] = row
        elif (row.revision_ts, row.received_ts) == (
            previous.revision_ts, previous.received_ts
        ) and row.revision_id != previous.revision_id:
            raise ValueError("ambiguous temporal revision ordering")
    return tuple(sorted(latest.values(), key=lambda row: (
        row.source_id, row.series_id, row.event_ts
    )))


@dataclass(frozen=True, slots=True)
class TemporalCandleRecord:
    """One candle plus provider-origin temporal metadata for a trusted adapter."""
    candle: object
    observation: TemporalObservation


def candle_payload_sha256(candle: object) -> str:
    """Hash canonical validated OHLCV content; does not authenticate its provider."""
    from .models import Candle
    import hashlib
    import json

    if not isinstance(candle, Candle):
        raise TypeError("candle must be a validated Candle")
    payload = {
        "timestamp": candle.timestamp,
        "open": float(candle.open),
        "high": float(candle.high),
        "low": float(candle.low),
        "close": float(candle.close),
        "volume": float(candle.volume),
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def validate_temporal_candle_records(
    records: Iterable[TemporalCandleRecord],
    *,
    source_id: str,
    series_id: str,
    instrument_id: str,
    as_of_ts: int,
) -> tuple[tuple[object, ...], tuple[TemporalObservation, ...]]:
    """Validate exact row/metadata identity and content before returning a batch."""
    if isinstance(as_of_ts, bool) or not isinstance(as_of_ts, int) or as_of_ts < 0:
        raise ValueError("as_of_ts must be a non-negative integer")
    rows = tuple(records)
    if not rows:
        raise ValueError("temporal provider returned no observations")
    if any(not isinstance(item, TemporalCandleRecord) for item in rows):
        raise TypeError("provider must return TemporalCandleRecord values")
    from .models import Candle
    candles: list[Candle] = []
    observations: list[TemporalObservation] = []
    for item in rows:
        if not isinstance(item.candle, Candle):
            raise TypeError("temporal record candle must be validated Candle")
        meta = item.observation
        if not isinstance(meta, TemporalObservation):
            raise TypeError("temporal record observation must be TemporalObservation")
        if (meta.source_id, meta.series_id, meta.instrument_id) != (
            source_id, series_id, instrument_id
        ):
            raise ValueError("temporal provenance identity does not match provider request")
        if meta.event_ts != item.candle.timestamp:
            raise ValueError("temporal event timestamp does not match candle timestamp")
        if max(meta.event_ts, meta.published_ts, meta.revision_ts,
               meta.received_ts, meta.ingested_ts) > as_of_ts:
            raise ValueError("temporal observation was not visible at the ingestion cutoff")
        if meta.payload_sha256 != candle_payload_sha256(item.candle):
            raise ValueError("temporal payload digest does not match candle content")
        candles.append(item.candle)
        observations.append(meta)
    if tuple(item.timestamp for item in candles) != tuple(sorted(set(item.timestamp for item in candles))):
        raise ValueError("temporal candle batch must be strictly increasing and unique")
    return tuple(candles), tuple(observations)
