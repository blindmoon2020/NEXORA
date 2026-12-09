from __future__ import annotations

import pytest

from nexora.portfolio.market_calendar import (
    CalendarReturnObservation,
    normalize_calendar_aligned_returns,
)
from nexora.portfolio.multi_asset_risk import build_base_currency_return_panel


GRID = (1_700_000_000, 1_700_086_400, 1_700_172_800)


def calendar_series(values, *, source_lag, calendar_id):
    return tuple(
        CalendarReturnObservation(
            valuation_timestamp=timestamp,
            source_timestamp=timestamp - source_lag,
            value=value,
            calendar_id=calendar_id,
        )
        for timestamp, value in zip(GRID, values)
    )


def test_different_market_close_times_normalize_to_explicit_valuation_grid():
    normalized = normalize_calendar_aligned_returns(
        {
            "US_EQ": calendar_series([0.01, 0.02, -0.01], source_lag=60, calendar_id="XNYS-v1"),
            "JP_EQ": calendar_series([0.02, -0.01, 0.03], source_lag=8 * 3600, calendar_id="XTKS-v3"),
            "FX:JPY": calendar_series([0.005, 0.0, -0.01], source_lag=120, calendar_id="FX-UTC-v2"),
        },
        expected_valuation_timestamps=GRID,
        now_ts=GRID[-1],
        max_source_age_seconds=10 * 3600,
        max_valuation_age_seconds=60,
        min_observations=3,
    )
    assert normalized.valuation_timestamps == GRID
    assert tuple(item.timestamp for item in normalized.returns["JP_EQ"]) == GRID
    assert normalized.source_timestamps["JP_EQ"] == tuple(ts - 8 * 3600 for ts in GRID)
    assert normalized.calendar_ids == {
        "US_EQ": "XNYS-v1", "JP_EQ": "XTKS-v3", "FX:JPY": "FX-UTC-v2",
    }

    panel = build_base_currency_return_panel(
        {
            "US_EQ": normalized.returns["US_EQ"],
            "JP_EQ": normalized.returns["JP_EQ"],
        },
        {"US_EQ": "USD", "JP_EQ": "JPY"},
        {"JPY": normalized.returns["FX:JPY"]},
        base_currency="USD",
        now_ts=GRID[-1],
        max_age_seconds=60,
        min_observations=3,
    )
    assert panel.timestamps == GRID
    assert panel.returns["JP_EQ"][0] == pytest.approx((1.02 * 1.005) - 1)


def test_calendar_alignment_rejects_missing_or_mismatched_sessions():
    incomplete = calendar_series([0.01, 0.02, 0.03], source_lag=60, calendar_id="X-v1")[:2]
    with pytest.raises(ValueError, match="expected valuation grid"):
        normalize_calendar_aligned_returns(
            {"A": incomplete}, expected_valuation_timestamps=GRID,
            now_ts=GRID[-1], max_source_age_seconds=100,
            max_valuation_age_seconds=60,
        )


def test_calendar_alignment_rejects_stale_source_observations():
    with pytest.raises(ValueError, match="stale source data"):
        normalize_calendar_aligned_returns(
            {"JP_EQ": calendar_series([0.01, 0.02, 0.03], source_lag=12 * 3600, calendar_id="XTKS-v1")},
            expected_valuation_timestamps=GRID,
            now_ts=GRID[-1],
            max_source_age_seconds=8 * 3600,
            max_valuation_age_seconds=60,
        )


def test_calendar_alignment_rejects_stale_valuation_grid():
    with pytest.raises(ValueError, match="latest valuation timestamp is stale"):
        normalize_calendar_aligned_returns(
            {"A": calendar_series([0.01, 0.02, 0.03], source_lag=60, calendar_id="X-v1")},
            expected_valuation_timestamps=GRID,
            now_ts=GRID[-1] + 120,
            max_source_age_seconds=100,
            max_valuation_age_seconds=60,
        )


def test_calendar_alignment_rejects_duplicate_grid_and_calendar_version_drift():
    with pytest.raises(ValueError, match="unique and strictly increasing"):
        normalize_calendar_aligned_returns(
            {"A": calendar_series([0.01, 0.02, 0.03], source_lag=60, calendar_id="X-v1")},
            expected_valuation_timestamps=(GRID[0], GRID[1], GRID[1]),
            now_ts=GRID[-1], max_source_age_seconds=100,
            max_valuation_age_seconds=60,
        )
    drifting = (
        CalendarReturnObservation(GRID[0], GRID[0] - 60, 0.01, "X-v1"),
        CalendarReturnObservation(GRID[1], GRID[1] - 60, 0.02, "X-v2"),
        CalendarReturnObservation(GRID[2], GRID[2] - 60, 0.03, "X-v2"),
    )
    with pytest.raises(ValueError, match="changes calendar_id"):
        normalize_calendar_aligned_returns(
            {"A": drifting}, expected_valuation_timestamps=GRID,
            now_ts=GRID[-1], max_source_age_seconds=100,
            max_valuation_age_seconds=60,
        )


def test_calendar_observation_rejects_future_source_and_invalid_returns():
    with pytest.raises(ValueError, match="later than valuation"):
        CalendarReturnObservation(GRID[0], GRID[0] + 1, 0.01, "X-v1")
    with pytest.raises(ValueError, match="greater than -100%"):
        CalendarReturnObservation(GRID[0], GRID[0], -1.0, "X-v1")


def test_calendar_alignment_rejects_non_monotonic_source_timestamps():
    out_of_order_sources = (
        CalendarReturnObservation(GRID[0], GRID[0] - 60, 0.01, "X-v1"),
        CalendarReturnObservation(GRID[1], GRID[1] - 120, 0.02, "X-v1"),
        CalendarReturnObservation(GRID[2], GRID[2] - 60, 0.03, "X-v1"),
    )
    with pytest.raises(ValueError, match="source timestamps must be unique and strictly increasing"):
        normalize_calendar_aligned_returns(
            {"A": out_of_order_sources},
            expected_valuation_timestamps=GRID,
            now_ts=GRID[-1],
            max_source_age_seconds=300,
            max_valuation_age_seconds=60,
        )


def test_calendar_alignment_rejects_reused_source_timestamp():
    repeated_source = (
        CalendarReturnObservation(GRID[0], GRID[0] - 60, 0.01, "X-v1"),
        CalendarReturnObservation(GRID[1], GRID[0] - 60, 0.02, "X-v1"),
        CalendarReturnObservation(GRID[2], GRID[2] - 60, 0.03, "X-v1"),
    )
    with pytest.raises(ValueError, match="source timestamps must be unique and strictly increasing"):
        normalize_calendar_aligned_returns(
            {"A": repeated_source},
            expected_valuation_timestamps=GRID,
            now_ts=GRID[-1],
            max_source_age_seconds=300,
            max_valuation_age_seconds=60,
        )
