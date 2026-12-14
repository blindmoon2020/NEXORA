"""Opt-in live-data smoke test against the official ECB daily reference series.

This is public statistical reference data, not an executable FX quote. The test
does not persist or redistribute observations and is disabled unless explicitly
enabled in a dedicated GitHub Actions workflow.
"""
from __future__ import annotations

import csv
import io
import math
import os
import time
from urllib.error import HTTPError, URLError
from datetime import date, timedelta
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import pytest


pytestmark = pytest.mark.skipif(
    os.environ.get("NEXORA_ECB_LIVE_TEST") != "1",
    reason="live ECB data test is opt-in",
)

ECB_SERIES = "D.USD.EUR.SP00.A"
ECB_URL = (
    "https://data-api.ecb.europa.eu/service/data/EXR/"
    + ECB_SERIES
    + "?"
    + urlencode({"format": "csvdata", "lastNObservations": "5"})
)


def test_live_ecb_usd_per_eur_reference_series_is_well_formed_and_fresh():
    request = Request(
        ECB_URL,
        headers={
            "Accept": "text/csv",
            "User-Agent": "NEXORA-P4-DataRights-Validation/1.0",
        },
    )
    payload = None
    last_network_error = None
    for attempt in range(3):
        try:
            with urlopen(request, timeout=15) as response:
                assert response.status == 200
                assert "text/csv" in response.headers.get("Content-Type", "").lower()
                payload = response.read(1_000_001)
            break
        except HTTPError as exc:
            if exc.code not in {429, 500, 502, 503, 504}:
                raise
            last_network_error = exc
        except (TimeoutError, URLError, OSError) as exc:
            last_network_error = exc
        if attempt < 2:
            time.sleep(2 ** attempt)
    if payload is None:
        raise AssertionError("ECB request failed after three bounded attempts") from last_network_error
    assert payload and len(payload) <= 1_000_000

    rows = list(csv.DictReader(io.StringIO(payload.decode("utf-8-sig"))))
    assert rows, "ECB returned no observations"
    required = {"KEY", "TIME_PERIOD", "OBS_VALUE", "CURRENCY", "CURRENCY_DENOM"}
    assert required.issubset(rows[0]), f"ECB CSV schema changed: {sorted(rows[0])}"

    dates = []
    values = []
    for row in rows:
        assert row["KEY"] == f"EXR.{ECB_SERIES}"
        assert row["CURRENCY"] == "USD"
        assert row["CURRENCY_DENOM"] == "EUR"
        dates.append(date.fromisoformat(row["TIME_PERIOD"]))
        value = float(row["OBS_VALUE"])
        assert math.isfinite(value) and value > 0
        values.append(value)

    assert dates == sorted(set(dates)), "ECB observations must be unique and ascending"
    today = date.today()
    assert dates[-1] <= today + timedelta(days=1), "ECB observation is future-dated"
    assert today - dates[-1] <= timedelta(days=7), "latest ECB reference rate is stale"
    assert len(values) >= 1
