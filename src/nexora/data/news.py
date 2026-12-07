"""Pure news parsing and fail-closed economic-event risk decisions.

Adapted from the official RSS/Atom and event-risk concepts in
aurora-quant-platform. Network fetching is intentionally excluded: feed URLs
must pass a separate SSRF-safe, allow-listed ingestion service.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from enum import Enum
import re
from defusedxml import ElementTree


_MAX_FEED_BYTES = 1_000_000
_MAX_FEED_ITEMS = 2_000
_FORBIDDEN_XML = re.compile(r"<!\s*(?:DOCTYPE|ENTITY)", re.IGNORECASE)
_TAG_NAMESPACE = re.compile(r"\{[^}]*\}")
_CURRENCY_CODE = re.compile(r"^[A-Z]{3}$")


class EventImpact(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class CalendarCoverage(str, Enum):
    COMPLETE = "complete"
    PARTIAL = "partial"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class NewsItem:
    title: str
    link: str
    published_ts: int | None
    source_id: str


@dataclass(frozen=True, slots=True)
class CalendarEvent:
    event_id: str
    title: str
    event_ts: int
    impact: EventImpact
    currency: str
    source_id: str

    def __post_init__(self) -> None:
        for name, value in (("event_id", self.event_id), ("title", self.title),
                            ("source_id", self.source_id)):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} is required")
        if isinstance(self.event_ts, bool) or not isinstance(self.event_ts, int) or self.event_ts < 0:
            raise ValueError("event_ts must be a non-negative UTC epoch")
        if not isinstance(self.impact, EventImpact):
            raise TypeError("impact must be EventImpact")
        if not isinstance(self.currency, str):
            raise TypeError("currency must be a string")
        if self.currency and not _CURRENCY_CODE.fullmatch(self.currency):
            raise ValueError("currency must be empty or a three-letter uppercase code")


@dataclass(frozen=True, slots=True)
class CalendarSnapshot:
    events: tuple[CalendarEvent, ...]
    coverage: CalendarCoverage
    generated_at: int
    valid_until: int
    source_ids: tuple[str, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.coverage, CalendarCoverage):
            raise TypeError("coverage must be CalendarCoverage")
        for name, value in (("generated_at", self.generated_at), ("valid_until", self.valid_until)):
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{name} must be a non-negative UTC epoch")
        if self.valid_until < self.generated_at:
            raise ValueError("valid_until cannot precede generated_at")
        if not isinstance(self.source_ids, tuple) or any(
            not isinstance(source, str) or not source.strip() for source in self.source_ids
        ):
            raise ValueError("source_ids must be an immutable tuple of non-empty identifiers")
        if len(set(self.source_ids)) != len(self.source_ids):
            raise ValueError("source_ids must be unique")
        if not isinstance(self.events, tuple) or any(not isinstance(event, CalendarEvent) for event in self.events):
            raise ValueError("events must be an immutable tuple of CalendarEvent values")
        ids = [event.event_id for event in self.events]
        if len(ids) != len(set(ids)):
            raise ValueError("calendar event identifiers must be unique")
        if any(event.source_id not in self.source_ids for event in self.events):
            raise ValueError("every calendar event source must be declared in source_ids")


@dataclass(frozen=True, slots=True)
class EventRiskDecision:
    allowed: bool
    reason: str
    blocking_event_ids: tuple[str, ...] = ()


def _local_name(tag: str) -> str:
    return _TAG_NAMESPACE.sub("", tag).lower()


def _parse_timestamp(value: str | None) -> int | None:
    if not value:
        return None
    try:
        parsed = parsedate_to_datetime(value.strip())
    except (TypeError, ValueError):
        try:
            parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return int(parsed.astimezone(timezone.utc).timestamp())


def parse_feed(xml_text: str, *, source_id: str, max_bytes: int = _MAX_FEED_BYTES) -> tuple[NewsItem, ...]:
    """Parse RSS 2.0 or Atom without network access or external entity processing."""
    if not isinstance(source_id, str) or not source_id.strip():
        raise ValueError("source_id is required")
    if not isinstance(xml_text, str):
        raise TypeError("xml_text must be a string")
    if isinstance(max_bytes, bool) or not isinstance(max_bytes, int) or max_bytes <= 0:
        raise ValueError("max_bytes must be a positive integer")
    encoded = xml_text.encode("utf-8")
    if len(encoded) > max_bytes:
        raise ValueError("feed exceeds configured size limit")
    if _FORBIDDEN_XML.search(xml_text):
        raise ValueError("DTD and entity declarations are not accepted")
    if not xml_text.strip():
        return ()
    try:
        root = ElementTree.fromstring(xml_text)
    except ElementTree.ParseError as exc:
        raise ValueError("feed XML is malformed") from exc

    items: list[NewsItem] = []
    for node in root.iter():
        if _local_name(node.tag) not in ("item", "entry"):
            continue
        if len(items) >= _MAX_FEED_ITEMS:
            raise ValueError("feed exceeds configured item limit")
        fields: dict[str, str] = {}
        for child in node:
            name = _local_name(child.tag)
            if name == "link" and child.text is None:
                href = child.attrib.get("href", "").strip()
                if href:
                    fields.setdefault("link", href)
            elif name in ("title", "link", "pubdate", "published", "updated", "date"):
                value = (child.text or "").strip()
                if value:
                    fields.setdefault(name, value)
        title = fields.get("title", "")
        if not title:
            continue
        timestamp = _parse_timestamp(fields.get("pubdate") or fields.get("published")
                                      or fields.get("updated") or fields.get("date"))
        items.append(NewsItem(title, fields.get("link", ""), timestamp, source_id))
    items.sort(key=lambda item: item.published_ts if item.published_ts is not None else -1,
               reverse=True)
    return tuple(items)


_IMPACT_RANK = {EventImpact.LOW: 1, EventImpact.MEDIUM: 2, EventImpact.HIGH: 3}


def evaluate_event_risk(
    snapshot: CalendarSnapshot,
    *,
    now_ts: int,
    currencies: tuple[str, ...] = (),
    block_before_seconds: int = 43_200,
    block_after_seconds: int = 7_200,
    minimum_impact: EventImpact = EventImpact.HIGH,
) -> EventRiskDecision:
    """Allow new risk only when calendar coverage is complete and current."""
    if not isinstance(snapshot, CalendarSnapshot):
        raise TypeError("snapshot must be CalendarSnapshot")
    if isinstance(now_ts, bool) or not isinstance(now_ts, int) or now_ts < 0:
        raise ValueError("now_ts must be a non-negative UTC epoch")
    for name, value in (("block_before_seconds", block_before_seconds),
                        ("block_after_seconds", block_after_seconds)):
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(f"{name} must be a non-negative integer")
    if not isinstance(minimum_impact, EventImpact):
        raise TypeError("minimum_impact must be EventImpact")
    if not isinstance(currencies, (tuple, list)) or any(
        not isinstance(code, str) or (code and not _CURRENCY_CODE.fullmatch(code))
        for code in currencies
    ):
        raise ValueError("currencies must contain uppercase three-letter codes")

    if snapshot.coverage is not CalendarCoverage.COMPLETE:
        return EventRiskDecision(False, "calendar_coverage_not_complete")
    if not snapshot.source_ids:
        return EventRiskDecision(False, "calendar_has_no_verified_sources")
    if snapshot.generated_at > now_ts or snapshot.valid_until < now_ts:
        return EventRiskDecision(False, "calendar_snapshot_not_current")

    tracked = set(currencies)
    hits = tuple(sorted(
        (event for event in snapshot.events
         if _IMPACT_RANK[event.impact] >= _IMPACT_RANK[minimum_impact]
         and (not tracked or not event.currency or event.currency in tracked)
         and -block_after_seconds <= event.event_ts - now_ts <= block_before_seconds),
        key=lambda event: (abs(event.event_ts - now_ts), event.event_ts, event.event_id),
    ))
    if hits:
        return EventRiskDecision(False, "high_impact_event_window", tuple(e.event_id for e in hits))
    return EventRiskDecision(True, "calendar_complete_no_blocking_event")
