"""Tests for Phase 6 calendar, currency and corporate-action controls."""
import pytest

from nexora.research.market_alignment import (
    CorporateActionEvidence,
    ResearchPriceObservation,
    convert_return_to_base_currency,
    validate_market_series,
)


def _rows(timestamps=(60, 120), *, currency="EUR", calendar="XETRA", source="licensed-feed"):
    return tuple(
        ResearchPriceObservation(
            instrument_id="SAP.DE",
            timestamp=timestamp,
            price=100.0 + index,
            currency=currency,
            calendar_id=calendar,
            source_id=source,
        )
        for index, timestamp in enumerate(timestamps)
    )


def _evidence(*, through=120, known_at=120, complete=True, instrument="SAP.DE"):
    return CorporateActionEvidence(
        instrument_id=instrument,
        source_id="corporate-actions-feed",
        dataset_version="ca-2026-12-v1",
        adjusted_through_timestamp=through,
        known_at_timestamp=known_at,
        complete=complete,
    )


def test_market_series_accepts_exact_calendar_currency_and_complete_action_coverage():
    report = validate_market_series(
        _rows(), expected_timestamps=(60, 120), as_of_timestamp=120,
        max_age_seconds=60, expected_currency="EUR", expected_calendar_id="XETRA",
        corporate_action_evidence=_evidence(), require_corporate_action_adjustment=True,
    )
    assert report.acceptable
    assert report.expected_count == report.received_count == 2
    assert report.corporate_action_coverage_valid


def test_market_series_reports_missing_calendar_observations():
    report = validate_market_series(
        _rows((60,)), expected_timestamps=(60, 120), as_of_timestamp=120,
        max_age_seconds=60, expected_currency="EUR", expected_calendar_id="XETRA",
    )
    assert not report.acceptable
    assert report.missing_timestamps == (120,)
    assert "missing_expected_calendar_observations" in report.issues


def test_market_series_reports_unexpected_observations():
    report = validate_market_series(
        _rows((60, 120, 180)), expected_timestamps=(60, 120), as_of_timestamp=180,
        max_age_seconds=60, expected_currency="EUR", expected_calendar_id="XETRA",
    )
    assert not report.acceptable
    assert report.unexpected_timestamps == (180,)


def test_market_series_rejects_stale_or_future_observations():
    stale = validate_market_series(
        _rows(), expected_timestamps=(60, 120), as_of_timestamp=500,
        max_age_seconds=60, expected_currency="EUR", expected_calendar_id="XETRA",
    )
    assert stale.stale
    assert "stale_or_future_dated_observations" in stale.issues
    future = validate_market_series(
        _rows((60, 180)), expected_timestamps=(60, 180), as_of_timestamp=120,
        max_age_seconds=60, expected_currency="EUR", expected_calendar_id="XETRA",
    )
    assert future.stale


@pytest.mark.parametrize(
    "kwargs,match",
    [({"expected_currency": "USD"}, "currency"),
     ({"expected_calendar_id": "NYSE"}, "calendar")],
)
def test_market_series_rejects_currency_or_calendar_mismatch(kwargs, match):
    options = dict(expected_timestamps=(60, 120), as_of_timestamp=120,
                   max_age_seconds=60, expected_currency="EUR",
                   expected_calendar_id="XETRA")
    options.update(kwargs)
    with pytest.raises(ValueError, match=match):
        validate_market_series(_rows(), **options)


def test_market_series_rejects_duplicate_or_unsorted_actual_and_expected_timestamps():
    with pytest.raises(ValueError, match="strictly increasing"):
        validate_market_series(
            _rows((60, 60)), expected_timestamps=(60, 120), as_of_timestamp=120,
            max_age_seconds=60, expected_currency="EUR", expected_calendar_id="XETRA",
        )
    with pytest.raises(ValueError, match="strictly increasing"):
        validate_market_series(
            _rows(), expected_timestamps=(120, 60), as_of_timestamp=120,
            max_age_seconds=60, expected_currency="EUR", expected_calendar_id="XETRA",
        )


@pytest.mark.parametrize(
    "evidence",
    [None, _evidence(complete=False), _evidence(through=60), _evidence(instrument="OTHER")],
)
def test_market_series_fails_closed_without_complete_corporate_action_coverage(evidence):
    report = validate_market_series(
        _rows(), expected_timestamps=(60, 120), as_of_timestamp=120,
        max_age_seconds=60, expected_currency="EUR", expected_calendar_id="XETRA",
        corporate_action_evidence=evidence, require_corporate_action_adjustment=True,
    )
    assert not report.acceptable
    assert not report.corporate_action_coverage_valid


def test_market_series_rejects_mixed_source_currency_and_calendar():
    mixed_source = (*_rows()[:1], *_rows((120,), source="other-feed"))
    with pytest.raises(ValueError, match="source identifier"):
        validate_market_series(
            mixed_source, expected_timestamps=(60, 120), as_of_timestamp=120,
            max_age_seconds=60, expected_currency="EUR", expected_calendar_id="XETRA",
        )
    with pytest.raises(ValueError, match="exactly one instrument, currency and calendar"):
        validate_market_series(
            _rows()[:1] + _rows((120,), currency="USD"),
            expected_timestamps=(60, 120), as_of_timestamp=120, max_age_seconds=60,
            expected_currency="EUR", expected_calendar_id="XETRA",
        )


def test_fx_conversion_handles_both_quote_conventions():
    assert convert_return_to_base_currency(
        0.10, 0.05, quote_convention="base_per_local"
    ) == pytest.approx(0.155)
    assert convert_return_to_base_currency(
        0.10, 0.05, quote_convention="local_per_base"
    ) == pytest.approx(1.10 / 1.05 - 1.0)


@pytest.mark.parametrize(
    "asset_return,fx_return,convention",
    [(True, 0.1, "base_per_local"), (0.1, float("nan"), "base_per_local"),
     (0.1, -1.0, "base_per_local"), (0.1, 0.1, "unknown"),
     pytest.param(10**4000, 0.1, "base_per_local", id="unrepresentable-int")],
)
def test_fx_conversion_rejects_invalid_or_unrepresentable_inputs(asset_return, fx_return, convention):
    with pytest.raises(ValueError):
        convert_return_to_base_currency(
            asset_return, fx_return, quote_convention=convention
        )


def test_market_series_rejects_corporate_action_evidence_not_yet_known_as_of_decision():
    report = validate_market_series(
        _rows(), expected_timestamps=(60, 120), as_of_timestamp=120,
        max_age_seconds=60, expected_currency="EUR", expected_calendar_id="XETRA",
        corporate_action_evidence=_evidence(known_at=121),
        require_corporate_action_adjustment=True,
    )
    assert not report.acceptable
    assert not report.corporate_action_coverage_valid
    assert "corporate_action_adjustment_evidence_missing_or_incomplete" in report.issues


@pytest.mark.parametrize("known_at", [True, -1, 1.5])
def test_corporate_action_evidence_rejects_invalid_known_at_timestamp(known_at):
    with pytest.raises(ValueError):
        _evidence(known_at=known_at)
