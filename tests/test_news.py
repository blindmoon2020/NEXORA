from datetime import datetime, timezone

import pytest

from nexora.data.news import (
    CalendarCoverage, CalendarEvent, CalendarSnapshot, EventImpact,
    evaluate_event_risk, parse_feed,
)


RSS = """<rss version="2.0"><channel>
<item><title>Central bank decision</title><link>https://example.test/a</link>
<pubDate>Sat, 14 Nov 2026 09:00:00 GMT</pubDate></item>
</channel></rss>"""
ATOM = """<feed xmlns="http://www.w3.org/2005/Atom"><entry>
<title>Inflation release</title><link href="https://example.test/b"/>
<published>2026-11-14T09:00:00Z</published></entry></feed>"""


def snapshot(*, coverage=CalendarCoverage.COMPLETE, events=(), valid_until=2000, generated_at=900):
    return CalendarSnapshot(tuple(events), coverage, generated_at, valid_until, ("official-calendar",))


def event(event_id="cpi", ts=1100, impact=EventImpact.HIGH, currency="USD"):
    return CalendarEvent(event_id, "CPI release", ts, impact, currency, "official-calendar")


def test_parse_rss_and_atom_dates_are_normalized_to_utc_epoch():
    rss = parse_feed(RSS, source_id="central-bank")
    atom = parse_feed(ATOM, source_id="statistics-office")
    expected = int(datetime(2026, 11, 14, 9, tzinfo=timezone.utc).timestamp())
    assert rss[0].published_ts == expected
    assert atom[0].published_ts == expected
    assert rss[0].link == "https://example.test/a"


def test_parse_feed_rejects_malformed_and_entity_declarations():
    with pytest.raises(ValueError):
        parse_feed("<rss><channel>", source_id="feed")
    with pytest.raises(ValueError):
        parse_feed('<!DOCTYPE x [<!ENTITY e "boom">]><rss/>', source_id="feed")


def test_parse_feed_enforces_size_limit_and_required_source():
    with pytest.raises(ValueError):
        parse_feed("<rss/>" + (" " * 100), source_id="feed", max_bytes=10)
    with pytest.raises(ValueError):
        parse_feed("<rss/>", source_id="")


def test_unknown_or_partial_calendar_fails_closed():
    for coverage in (CalendarCoverage.UNKNOWN, CalendarCoverage.PARTIAL):
        decision = evaluate_event_risk(snapshot(coverage=coverage), now_ts=1000)
        assert not decision.allowed
        assert decision.reason == "calendar_coverage_not_complete"


def test_expired_or_future_calendar_fails_closed():
    assert not evaluate_event_risk(snapshot(valid_until=999), now_ts=1000).allowed
    assert not evaluate_event_risk(snapshot(generated_at=1001), now_ts=1000).allowed


def test_complete_current_calendar_blocks_high_impact_pre_and_post_window():
    before = evaluate_event_risk(snapshot(events=(event(ts=1100),)), now_ts=1000)
    after = evaluate_event_risk(snapshot(events=(event(ts=950),)), now_ts=1000)
    assert not before.allowed and before.blocking_event_ids == ("cpi",)
    assert not after.allowed and after.blocking_event_ids == ("cpi",)


def test_complete_calendar_allows_only_when_no_matching_blocking_event():
    low = event(impact=EventImpact.LOW)
    other_currency = event(event_id="nfp", currency="EUR")
    decision = evaluate_event_risk(snapshot(events=(low, other_currency)), now_ts=1000, currencies=("USD",))
    assert decision.allowed
    assert decision.reason == "calendar_complete_no_blocking_event"


def test_calendar_requires_a_source_even_when_marked_complete():
    empty_source = CalendarSnapshot((), CalendarCoverage.COMPLETE, 900, 2000, ())
    decision = evaluate_event_risk(empty_source, now_ts=1000)
    assert not decision.allowed
    assert decision.reason == "calendar_has_no_verified_sources"
