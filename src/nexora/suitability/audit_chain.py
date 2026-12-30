"""Synthetic-only append-only hash-linked suitability audit event chain.

This deterministic in-memory primitive supports domain tests and design validation.
It is not durable storage, a digital signature, trusted timestamping, external
anchoring, or proof against an attacker able to rewrite the complete chain.
Never place raw personal/financial data in events; retain opaque references and
a digest of a separately governed payload only.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import hashlib
import json
import re


_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
GENESIS_HASH = "0" * 64


def _text(value: str, field: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field}_must_be_non_empty")


def _aware(value: datetime, field: str) -> None:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field}_must_be_timezone_aware")


def _digest(value: str, field: str) -> None:
    if not isinstance(value, str) or not _SHA256_RE.fullmatch(value):
        raise ValueError(f"{field}_must_be_lowercase_sha256")


@dataclass(frozen=True, slots=True)
class AuditEvent:
    sequence: int
    event_id: str
    tenant_id: str
    aggregate_id: str
    event_type: str
    actor_ref: str
    occurred_at: datetime
    payload_sha256: str
    previous_hash: str
    event_hash: str

    def __post_init__(self) -> None:
        if type(self.sequence) is not int or self.sequence < 1:
            raise ValueError("sequence_must_be_positive_integer")
        for field in ("event_id", "tenant_id", "aggregate_id", "event_type", "actor_ref"):
            _text(getattr(self, field), field)
        _aware(self.occurred_at, "occurred_at")
        _digest(self.payload_sha256, "payload_sha256")
        _digest(self.previous_hash, "previous_hash")
        _digest(self.event_hash, "event_hash")


def _canonical_event(*, sequence: int, event_id: str, tenant_id: str,
                     aggregate_id: str, event_type: str, actor_ref: str,
                     occurred_at: datetime, payload_sha256: str,
                     previous_hash: str) -> bytes:
    record = {
        "sequence": sequence,
        "event_id": event_id,
        "tenant_id": tenant_id,
        "aggregate_id": aggregate_id,
        "event_type": event_type,
        "actor_ref": actor_ref,
        "occurred_at": occurred_at.isoformat(),
        "payload_sha256": payload_sha256,
        "previous_hash": previous_hash,
    }
    return json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _event_hash(**fields: object) -> str:
    return hashlib.sha256(_canonical_event(**fields)).hexdigest()


def append_audit_event(events: tuple[AuditEvent, ...], *, event_id: str,
                       tenant_id: str, aggregate_id: str, event_type: str,
                       actor_ref: str, occurred_at: datetime,
                       payload_sha256: str) -> tuple[AuditEvent, ...]:
    """Return a new tenant-and-aggregate-scoped chain; never rewrite prior events."""
    if not isinstance(events, tuple) or any(not isinstance(item, AuditEvent) for item in events):
        raise TypeError("events_must_be_immutable_tuple_of_AuditEvent")
    for field, value in (("event_id", event_id), ("tenant_id", tenant_id),
                         ("aggregate_id", aggregate_id), ("event_type", event_type),
                         ("actor_ref", actor_ref)):
        _text(value, field)
    _aware(occurred_at, "occurred_at")
    _digest(payload_sha256, "payload_sha256")
    if events:
        valid, reason = verify_audit_chain(events)
        if not valid:
            raise ValueError(f"cannot_append_to_invalid_audit_chain:{reason}")
    if any(item.event_id == event_id for item in events):
        raise ValueError("duplicate_audit_event_id")
    if events:
        if any(item.tenant_id != tenant_id for item in events):
            raise ValueError("audit_chain_tenant_mismatch")
        if any(item.aggregate_id != aggregate_id for item in events):
            raise ValueError("audit_chain_aggregate_mismatch")
        if occurred_at < events[-1].occurred_at:
            raise ValueError("audit_event_time_must_be_monotonic")
        previous_hash = events[-1].event_hash
    else:
        previous_hash = GENESIS_HASH
    sequence = len(events) + 1
    fields = dict(
        sequence=sequence, event_id=event_id, tenant_id=tenant_id,
        aggregate_id=aggregate_id, event_type=event_type, actor_ref=actor_ref,
        occurred_at=occurred_at, payload_sha256=payload_sha256,
        previous_hash=previous_hash,
    )
    event = AuditEvent(**fields, event_hash=_event_hash(**fields))
    return events + (event,)


def verify_audit_chain(events: tuple[AuditEvent, ...]) -> tuple[bool, str | None]:
    """Verify order, tenant scope, linkage and every event digest."""
    if not isinstance(events, tuple) or any(not isinstance(item, AuditEvent) for item in events):
        return False, "events_must_be_immutable_tuple_of_AuditEvent"
    seen: set[str] = set()
    tenant_id: str | None = None
    aggregate_id: str | None = None
    previous_hash = GENESIS_HASH
    previous_time: datetime | None = None
    for expected_sequence, event in enumerate(events, start=1):
        if event.sequence != expected_sequence:
            return False, "audit_sequence_mismatch"
        if event.event_id in seen:
            return False, "duplicate_audit_event_id"
        seen.add(event.event_id)
        if tenant_id is None:
            tenant_id = event.tenant_id
        elif event.tenant_id != tenant_id:
            return False, "audit_chain_tenant_mismatch"
        if aggregate_id is None:
            aggregate_id = event.aggregate_id
        elif event.aggregate_id != aggregate_id:
            return False, "audit_chain_aggregate_mismatch"
        if event.previous_hash != previous_hash:
            return False, "audit_previous_hash_mismatch"
        if previous_time is not None and event.occurred_at < previous_time:
            return False, "audit_event_time_not_monotonic"
        fields = dict(
            sequence=event.sequence, event_id=event.event_id,
            tenant_id=event.tenant_id, aggregate_id=event.aggregate_id,
            event_type=event.event_type, actor_ref=event.actor_ref,
            occurred_at=event.occurred_at, payload_sha256=event.payload_sha256,
            previous_hash=event.previous_hash,
        )
        if _event_hash(**fields) != event.event_hash:
            return False, "audit_event_hash_mismatch"
        previous_hash = event.event_hash
        previous_time = event.occurred_at
    return True, None
