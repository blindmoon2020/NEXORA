from datetime import date
from decimal import Decimal

import pytest

from nexora.data.official_macro_providers import ProviderObservation
from scripts.provider_live_smoke import run_smoke, validate_latest_observations


def observation(period: str) -> ProviderObservation:
    from datetime import datetime, timezone
    return ProviderObservation(
        "test", "dataset", "series", period, Decimal("1.0"), "unit",
        "https://example.test/data", datetime(2026, 12, 30, tzinfo=timezone.utc),
    )


def test_latest_observation_is_selected_and_freshness_is_checked():
    count, latest = validate_latest_observations(
        [observation("2026-12-28"), observation("2026-12-29")],
        frequency="daily", today=date(2026, 12, 30), max_age_days=3,
    )
    assert count == 2
    assert latest == "2026-12-29"


def test_empty_future_and_stale_observations_fail_closed():
    with pytest.raises(ValueError, match="no non-null"):
        validate_latest_observations([], frequency="daily", today=date(2026, 12, 30), max_age_days=3)
    with pytest.raises(ValueError, match="future"):
        validate_latest_observations([observation("2026-12-31")], frequency="daily",
                                     today=date(2026, 12, 30), max_age_days=3)
    with pytest.raises(ValueError, match="stale"):
        validate_latest_observations([observation("2026-12-01")], frequency="daily",
                                     today=date(2026, 12, 30), max_age_days=3)


def test_period_frequencies_are_parsed_explicitly():
    assert validate_latest_observations(
        [observation("2026-11")], frequency="monthly",
        today=date(2026, 12, 30), max_age_days=60,
    ) == (1, "2026-11")
    assert validate_latest_observations(
        [observation("2025")], frequency="annual",
        today=date(2026, 12, 30), max_age_days=800,
    ) == (1, "2025")


def test_smoke_continues_across_provider_failures_and_sanitizes_report():
    class FakeClient:
        def fetch_ecb_usd_eur(self, *, last_n):
            return (observation("2026-12-29"),)
        def fetch_eurostat_hicp(self, **kwargs):
            raise RuntimeError("sensitive provider response body must not leak")
        def fetch_world_bank_gdp(self, **kwargs):
            class Page:
                records = (observation("2025"),)
            return Page()

    report = run_smoke(client=FakeClient(), today=date(2026, 12, 30))
    assert report["overall_status"] == "fail"
    assert [item["status"] for item in report["providers"]] == ["pass", "fail", "pass"]
    assert report["providers"][1] == {"provider_id": "eurostat", "status": "fail",
                                      "error_type": "RuntimeError"}
    assert "sensitive provider response body" not in str(report)
    assert report["database_writes"] is False
    assert report["observation_values_in_report"] is False
