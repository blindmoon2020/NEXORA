"""Bounded read-only smoke checks for approved public macro-data endpoints.

This script makes three GET requests, parses responses through the production
adapters, checks non-empty observations and coarse freshness bounds, and writes
a sanitized evidence summary. It never persists source payloads or observation
values and does not write to PostgreSQL.
"""
from __future__ import annotations

import argparse
from datetime import date, datetime, timezone
import json
from pathlib import Path
import sys
from typing import Iterable

from nexora.data.official_macro_providers import OfficialMacroDataClient, ProviderObservation


def _period_date(period: str, *, frequency: str) -> date:
    if frequency == "daily":
        return date.fromisoformat(period)
    if frequency == "monthly":
        year, month = period.split("-", 1)
        return date(int(year), int(month), 1)
    if frequency == "annual":
        return date(int(period), 12, 31)
    raise ValueError("unsupported period frequency")


def validate_latest_observations(
    observations: Iterable[ProviderObservation],
    *,
    frequency: str,
    today: date,
    max_age_days: int,
) -> tuple[int, str]:
    items = tuple(observations)
    if not items:
        raise ValueError("provider returned no non-null observations")
    latest = max(items, key=lambda item: item.period)
    observed_date = _period_date(latest.period, frequency=frequency)
    age_days = (today - observed_date).days
    if age_days < 0:
        raise ValueError("provider returned a future observation period")
    if age_days > max_age_days:
        raise ValueError(f"latest observation is stale: age_days={age_days}")
    return len(items), latest.period


def _check_provider(
    provider_id: str,
    observations: Iterable[ProviderObservation],
    *,
    frequency: str,
    max_age_days: int,
    today: date,
) -> dict[str, object]:
    count, latest_period = validate_latest_observations(
        observations, frequency=frequency, today=today, max_age_days=max_age_days,
    )
    return {
        "provider_id": provider_id,
        "status": "pass",
        "observation_count": count,
        "latest_period": latest_period,
    }


def run_smoke(*, client: OfficialMacroDataClient | None = None,
              today: date | None = None) -> dict[str, object]:
    client = client or OfficialMacroDataClient.create(timeout_seconds=20.0, max_response_bytes=5_000_000)
    today = today or datetime.now(timezone.utc).date()
    results: list[dict[str, object]] = []

    checks = (
        ("ecb", lambda: client.fetch_ecb_usd_eur(last_n=10), "daily", 14),
        ("eurostat", lambda: client.fetch_eurostat_hicp(
            geo="DE", unit="RCH_A", coicop18="TOTAL", since="2024-01",
        ), "monthly", 180),
        ("world_bank", lambda: client.fetch_world_bank_gdp(
            country_code="DEU", start_year=2020, end_year=today.year, page=1, per_page=20,
        ).records, "annual", 5 * 366),
    )
    for provider_id, fetch, frequency, max_age_days in checks:
        try:
            observations = fetch()
            results.append(_check_provider(
                provider_id, observations, frequency=frequency,
                max_age_days=max_age_days, today=today,
            ))
        except Exception as exc:  # noqa: BLE001 - record sanitized failure and continue other providers
            failure: dict[str, object] = {
                "provider_id": provider_id,
                "status": "fail",
                "error_type": type(exc).__name__,
            }
            if isinstance(exc, ValueError):
                failure["error_detail"] = str(exc)[:200]
            cause = exc.__cause__
            if cause is not None:
                failure["cause_type"] = type(cause).__name__
            results.append(failure)

    return {
        "schema_version": "nexora-provider-live-smoke-v1",
        "mode": "read-only",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source_payloads_persisted": False,
        "database_writes": False,
        "observation_values_in_report": False,
        "providers": results,
        "overall_status": "pass" if all(item["status"] == "pass" for item in results) else "fail",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", default="artifacts/provider-live-smoke.json")
    args = parser.parse_args()
    report = run_smoke()
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["overall_status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
