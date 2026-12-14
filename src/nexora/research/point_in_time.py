"""Point-in-time dataset snapshots, universe membership and corporate-action controls.

All timestamps are Unix seconds. This module rejects future-known revisions rather
than attempting to repair data. Snapshot hashes are deterministic content identities,
not signatures or proof of a vendor's truthfulness.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import math
from typing import Iterable, Sequence


def _text(name: str, value: object) -> None:
    if not isinstance(value, str) or not value.strip() or value != value.strip():
        raise ValueError(f"{name} must be a normalized non-empty string")


def _ts(name: str, value: object) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{name} must be a non-negative integer")


@dataclass(frozen=True, slots=True)
class PITObservation:
    observation_id: str
    instrument_id: str
    field_id: str
    event_ts: int
    available_ts: int
    revision_ts: int
    revision_id: str
    source_id: str
    value: float | int | str | None

    def __post_init__(self) -> None:
        for name in ("observation_id", "instrument_id", "field_id", "revision_id", "source_id"):
            _text(name, getattr(self, name))
        for name in ("event_ts", "available_ts", "revision_ts"):
            _ts(name, getattr(self, name))
        if self.event_ts > self.available_ts or self.available_ts > self.revision_ts:
            raise ValueError("event, availability and revision timestamps are inconsistent")
        if isinstance(self.value, bool) or (
            isinstance(self.value, float) and not math.isfinite(self.value)
        ):
            raise ValueError("observation value must be finite, non-boolean or missing")
        if not (self.value is None or isinstance(self.value, (int, float, str))):
            raise TypeError("observation value must be a JSON scalar or missing")


@dataclass(frozen=True, slots=True)
class DatasetSnapshot:
    dataset_id: str
    as_of_ts: int
    source_ids: tuple[str, ...]
    instruments: tuple[str, ...]
    observations: tuple[PITObservation, ...]
    snapshot_sha256: str

    def verify(self) -> bool:
        return self.snapshot_sha256 == _snapshot_hash(
            self.dataset_id, self.as_of_ts, self.source_ids, self.instruments, self.observations
        )


def _snapshot_hash(dataset_id: str, as_of_ts: int, sources: Sequence[str],
                   instruments: Sequence[str], observations: Sequence[PITObservation]) -> str:
    payload = {
        "dataset_id": dataset_id, "as_of_ts": as_of_ts,
        "source_ids": list(sources), "instruments": list(instruments),
        "observations": [
            [o.observation_id, o.instrument_id, o.field_id, o.event_ts, o.available_ts,
             o.revision_ts, o.revision_id, o.source_id, o.value]
            for o in observations
        ],
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def build_dataset_snapshot(dataset_id: str, observations: Iterable[PITObservation], *,
                           as_of_ts: int) -> DatasetSnapshot:
    """Select the latest revision knowable at as_of_ts and hash the exact snapshot."""
    _text("dataset_id", dataset_id)
    _ts("as_of_ts", as_of_ts)
    rows = tuple(observations)
    if any(not isinstance(row, PITObservation) for row in rows):
        raise TypeError("snapshot input must contain PITObservation records")
    if len({row.observation_id for row in rows}) != len(rows):
        raise ValueError("observation_id values must be unique")
    visible = [row for row in rows
               if row.event_ts <= as_of_ts and row.available_ts <= as_of_ts
               and row.revision_ts <= as_of_ts]
    # Revision streams are source-specific: two vendors may legitimately publish
    # the same instrument/field/event with identical revision labels. Preserve
    # both streams in the snapshot rather than silently selecting one vendor.
    latest: dict[tuple[str, str, int, str], PITObservation] = {}
    revision_keys: set[tuple[str, str, int, str, str]] = set()
    for row in visible:
        key = (row.instrument_id, row.field_id, row.event_ts, row.source_id)
        revision_key = (*key, row.revision_id)
        if revision_key in revision_keys:
            raise ValueError("duplicate revision identity for one observation")
        revision_keys.add(revision_key)
        old = latest.get(key)
        if old is None or (row.revision_ts, row.available_ts, row.revision_id) > (
            old.revision_ts, old.available_ts, old.revision_id
        ):
            latest[key] = row
    selected = tuple(sorted(latest.values(), key=lambda o: (
        o.instrument_id, o.field_id, o.event_ts, o.source_id, o.revision_ts, o.observation_id
    )))
    if not selected:
        raise ValueError("no point-in-time observations are available for this snapshot")
    sources = tuple(sorted({o.source_id for o in selected}))
    instruments = tuple(sorted({o.instrument_id for o in selected}))
    digest = _snapshot_hash(dataset_id, as_of_ts, sources, instruments, selected)
    return DatasetSnapshot(dataset_id, as_of_ts, sources, instruments, selected, digest)


@dataclass(frozen=True, slots=True)
class UniverseMembership:
    instrument_id: str
    valid_from_ts: int
    valid_to_ts: int | None
    known_at_ts: int
    source_id: str

    def __post_init__(self) -> None:
        _text("instrument_id", self.instrument_id)
        _text("source_id", self.source_id)
        _ts("valid_from_ts", self.valid_from_ts)
        _ts("known_at_ts", self.known_at_ts)
        if self.valid_to_ts is not None:
            _ts("valid_to_ts", self.valid_to_ts)
            if self.valid_to_ts <= self.valid_from_ts:
                raise ValueError("valid_to_ts must follow valid_from_ts")


def point_in_time_universe(memberships: Sequence[UniverseMembership], *,
                           as_of_ts: int) -> tuple[str, ...]:
    """Return membership actually valid and knowable at the requested historical time."""
    _ts("as_of_ts", as_of_ts)
    if isinstance(memberships, (str, bytes)) or not isinstance(memberships, Sequence):
        raise TypeError("memberships must be a finite sequence of UniverseMembership records")
    items = tuple(memberships)
    if any(not isinstance(item, UniverseMembership) for item in items):
        raise TypeError("memberships must contain only UniverseMembership records")
    active = {
        item.instrument_id for item in items
        if item.known_at_ts <= as_of_ts
        and item.valid_from_ts <= as_of_ts
        and (item.valid_to_ts is None or as_of_ts < item.valid_to_ts)
    }
    return tuple(sorted(active))


@dataclass(frozen=True, slots=True)
class FeatureLabelTiming:
    feature_available_ts: int
    decision_ts: int
    label_start_ts: int
    label_end_ts: int

    def __post_init__(self) -> None:
        for name in ("feature_available_ts", "decision_ts", "label_start_ts", "label_end_ts"):
            _ts(name, getattr(self, name))
        if self.feature_available_ts > self.decision_ts:
            raise ValueError("look-ahead detected: feature was unavailable at decision time")
        if self.label_start_ts <= self.decision_ts:
            raise ValueError("label window must begin strictly after the decision timestamp")
        if self.label_end_ts < self.label_start_ts:
            raise ValueError("label_end_ts must not precede label_start_ts")


@dataclass(frozen=True, slots=True)
class CorporateAction:
    instrument_id: str
    action_id: str
    action_type: str
    announced_ts: int
    effective_ts: int
    revision_ts: int
    adjustment_factor: float
    source_id: str
    revision_id: str = "r1"

    def __post_init__(self) -> None:
        for name in ("instrument_id", "action_id", "source_id", "revision_id"):
            _text(name, getattr(self, name))
        if self.action_type not in {"split", "cash_dividend"}:
            raise ValueError("unsupported corporate action type")
        for name in ("announced_ts", "effective_ts", "revision_ts"):
            _ts(name, getattr(self, name))
        if self.announced_ts > self.revision_ts:
            raise ValueError("action revision cannot predate its announcement")
        if (isinstance(self.adjustment_factor, bool)
                or not isinstance(self.adjustment_factor, (int, float))
                or not math.isfinite(float(self.adjustment_factor))
                or self.adjustment_factor <= 0):
            raise ValueError("adjustment_factor must be finite and positive")


def adjust_historical_price(*, instrument_id: str, price_ts: int, raw_price: float,
                            actions: Sequence[CorporateAction], as_of_ts: int) -> float:
    """Apply only actions effective after price_ts and publicly known by as_of_ts.

    The provider-normalized adjustment_factor is multiplied into the historical
    price. The factor convention must be documented and independently checked
    per vendor/action type before production use.
    """
    _text("instrument_id", instrument_id)
    _ts("price_ts", price_ts)
    _ts("as_of_ts", as_of_ts)
    if (isinstance(raw_price, bool) or not isinstance(raw_price, (int, float))
            or not math.isfinite(float(raw_price)) or raw_price <= 0):
        raise ValueError("raw_price must be finite and positive")
    # Select exactly one latest knowable revision per action. Multiplying
    # every revision would double-apply corrected split/dividend factors.
    latest: dict[tuple[str, str], CorporateAction] = {}
    seen_revisions: set[tuple[str, str, str]] = set()
    for action in actions:
        if not isinstance(action, CorporateAction):
            raise TypeError("actions must contain CorporateAction records")
        if action.instrument_id != instrument_id:
            continue
        if action.announced_ts > as_of_ts or action.revision_ts > as_of_ts:
            continue
        revision_key = (action.instrument_id, action.action_id, action.revision_id)
        if revision_key in seen_revisions:
            raise ValueError("duplicate corporate-action revision identity")
        seen_revisions.add(revision_key)
        key = (action.instrument_id, action.action_id)
        old = latest.get(key)
        if old is None or (action.revision_ts, action.revision_id) > (old.revision_ts, old.revision_id):
            latest[key] = action

    factor = 1.0
    for action in latest.values():
        if price_ts < action.effective_ts <= as_of_ts:
            factor *= action.adjustment_factor
    adjusted = float(raw_price) * factor
    if not math.isfinite(adjusted) or adjusted <= 0:
        raise ValueError("corporate-action adjustment produced an invalid price")
    return adjusted
