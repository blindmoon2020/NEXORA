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
            row.revision_ts, row.received_ts, row.revision_id
        ) > (
            previous.revision_ts, previous.received_ts, previous.revision_id
        ):
            latest[key] = row
    return tuple(sorted(latest.values(), key=lambda row: (
        row.source_id, row.series_id, row.event_ts
    )))
