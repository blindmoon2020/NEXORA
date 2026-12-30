"""Read-only parsers and bounded clients for official macro-data APIs.

These adapters normalize provider payloads only. They do not grant data rights,
persist observations, or authorize customer display/redistribution/external AI.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from itertools import product
from typing import Any, Callable, Mapping

from .entitlements import DataUsePurpose
from .rights_attestation import AuthenticatedRightsGate
from urllib.parse import urlencode

from .https_transport import HttpsJsonTransport
from .provider_contracts import ProviderContractError, ProviderPage


@dataclass(frozen=True, slots=True)
class ProviderObservation:
    provider_id: str
    dataset_id: str
    series_id: str
    period: str
    value: Decimal
    unit: str
    source_url: str
    retrieved_at: datetime
    status: str | None = None

    def __post_init__(self) -> None:
        for name in ("provider_id", "dataset_id", "series_id", "period", "unit", "source_url"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip() or value != value.strip():
                raise ValueError(f"{name} must be a normalized non-empty string")
        if not isinstance(self.value, Decimal) or not self.value.is_finite():
            raise TypeError("value must be a finite Decimal")
        if not isinstance(self.retrieved_at, datetime) or self.retrieved_at.tzinfo is None:
            raise ValueError("retrieved_at must be timezone-aware")
        if self.status is not None and (not isinstance(self.status, str) or not self.status.strip()):
            raise ValueError("status must be None or a non-empty string")

    @property
    def identity(self) -> str:
        return f"{self.provider_id}:{self.dataset_id}:{self.series_id}:{self.period}"


def _decimal(value: Any, *, field: str) -> Decimal:
    if isinstance(value, bool) or value is None:
        raise ProviderContractError(f"{field} must be a numeric observation")
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ProviderContractError(f"{field} must be a numeric observation") from exc
    if not result.is_finite():
        raise ProviderContractError(f"{field} must be finite")
    return result


def _retrieved_at(value: datetime | None) -> datetime:
    result = value or datetime.now(timezone.utc)
    if result.tzinfo is None or result.utcoffset() is None:
        raise ValueError("retrieved_at must be timezone-aware")
    return result.astimezone(timezone.utc)


def parse_ecb_sdmx_json(
    payload: Mapping[str, Any],
    *,
    series_id: str = "EXR.D.USD.EUR.SP00.A",
    retrieved_at: datetime | None = None,
    source_url: str = "https://data-api.ecb.europa.eu/service/data/EXR/D.USD.EUR.SP00.A",
) -> tuple[ProviderObservation, ...]:
    """Parse one ECB SDMX-JSON series and resolve coded observation attributes."""
    try:
        # ECB's current REST response uses top-level dataSets/structure; accept
        # the nested data envelope as well for compatible SDMX message variants.
        message = payload.get("data", payload)
        dataset = message["dataSets"][0]
        structure = message["structure"]
        time_dimension = next(
            item for item in structure["dimensions"]["observation"]
            if item.get("id") in {"TIME_PERIOD", "TIME"}
        )
        periods = time_dimension["values"]
        series_map = dataset["series"]
        if len(series_map) != 1:
            raise ProviderContractError("ECB response must contain exactly one requested series")
        observations = next(iter(series_map.values()))["observations"]

        # SDMX permits the measures object to be omitted for a single implicit OBS_VALUE.
        measures = structure.get("measures")
        if measures is None:
            measure_count = 1
        else:
            measure_components = measures.get("observation") if isinstance(measures, dict) else None
            if not isinstance(measure_components, list) or len(measure_components) != 1:
                raise ProviderContractError("ECB response must define exactly one observation measure")
            measure_count = len(measure_components)

        observation_attributes = structure.get("attributes", {}).get("observation", [])
        if not isinstance(observation_attributes, list):
            raise ProviderContractError("ECB observation attributes metadata is invalid")
        status_attribute_index = next(
            (index for index, item in enumerate(observation_attributes)
             if isinstance(item, dict) and item.get("id") == "OBS_STATUS"),
            None,
        )
        status_component = (
            observation_attributes[status_attribute_index]
            if status_attribute_index is not None else None
        )
        status_codes = status_component.get("values") if status_component else None
        if status_codes is not None and not isinstance(status_codes, list):
            raise ProviderContractError("ECB OBS_STATUS code list is invalid")
    except ProviderContractError:
        raise
    except (KeyError, IndexError, StopIteration, TypeError, AttributeError) as exc:
        raise ProviderContractError("ECB SDMX-JSON structure is unsupported") from exc

    fetched = _retrieved_at(retrieved_at)
    output = []
    for raw_index, raw_value in observations.items():
        try:
            index = int(raw_index)
            period = periods[index]["id"]
            if not isinstance(raw_value, list) or not raw_value:
                raise ValueError("observation must be a non-empty array")
            value = raw_value[0]
            date.fromisoformat(period)
        except (ValueError, TypeError, IndexError, KeyError) as exc:
            raise ProviderContractError("ECB observation has invalid period or value shape") from exc
        if value is None:
            continue

        status = None
        if status_attribute_index is not None:
            value_position = measure_count + status_attribute_index
            if len(raw_value) > value_position and raw_value[value_position] is not None:
                raw_status = raw_value[value_position]
                if status_codes is not None:
                    if (isinstance(raw_status, bool) or not isinstance(raw_status, int)
                            or not 0 <= raw_status < len(status_codes)):
                        raise ProviderContractError("ECB OBS_STATUS index is outside its code list")
                    status_entry = status_codes[raw_status]
                    if not isinstance(status_entry, dict) or not isinstance(status_entry.get("id"), str):
                        raise ProviderContractError("ECB OBS_STATUS code entry is invalid")
                    status = status_entry["id"]
                elif isinstance(raw_status, str):
                    status = raw_status
                else:
                    raise ProviderContractError("ECB OBS_STATUS value is invalid")

        output.append(ProviderObservation(
            "ecb", "EXR", series_id, period, _decimal(value, field="ECB value"),
            "USD per EUR", source_url, fetched, status,
        ))
    return tuple(sorted(output, key=lambda item: item.period))


def parse_eurostat_jsonstat(
    payload: Mapping[str, Any],
    *,
    dataset_id: str = "prc_hicp_minr",
    filters: Mapping[str, str] | None = None,
    retrieved_at: datetime | None = None,
    source_url: str = "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/prc_hicp_minr",
) -> tuple[ProviderObservation, ...]:
    """Parse JSON-stat 2.0 using explicit dimension indexes and sparse values."""
    try:
        if payload.get("version") != "2.0" or payload.get("class") != "dataset":
            raise ProviderContractError("Eurostat response is not JSON-stat 2.0 dataset")
        ids = payload["id"]
        sizes = payload["size"]
        dimensions = payload["dimension"]
        values = payload["value"]
        if not isinstance(ids, list) or not isinstance(sizes, list) or len(ids) != len(sizes):
            raise ProviderContractError("Eurostat dimension metadata is invalid")
        if not isinstance(values, (list, dict)):
            raise ProviderContractError("Eurostat values must be dense list or sparse object")
        indexes = []
        for dimension_id, size in zip(ids, sizes):
            category = dimensions[dimension_id]["category"]["index"]
            if isinstance(category, dict):
                ordered = sorted(category.items(), key=lambda pair: pair[1])
                codes = [code for code, _position in ordered]
            elif isinstance(category, list):
                codes = list(category)
            else:
                raise ProviderContractError("Eurostat category index is unsupported")
            if len(codes) != size:
                raise ProviderContractError("Eurostat category size mismatch")
            indexes.append(codes)
        requested = dict(filters or {})
        for dimension_id, code in requested.items():
            if dimension_id not in ids or code not in indexes[ids.index(dimension_id)]:
                raise ProviderContractError("Eurostat filter is absent from response dimensions")
        time_id = next((name for name in ids if name.lower() in {"time", "time_period"}), None)
        geo_id = next((name for name in ids if name.lower() == "geo"), None)
        if time_id is None:
            raise ProviderContractError("Eurostat response has no time dimension")
        strides = []
        for position in range(len(sizes)):
            stride = 1
            for size in sizes[position + 1:]:
                stride *= size
            strides.append(stride)
        total = 1
        for size in sizes:
            total *= size
        if isinstance(values, list) and len(values) != total:
            raise ProviderContractError("Eurostat dense value count does not match dimensions")
        if isinstance(values, dict) and any(not str(key).isdigit() or int(key) >= total for key in values):
            raise ProviderContractError("Eurostat sparse value index is invalid")
        fetched = _retrieved_at(retrieved_at)
        status_map = payload.get("status", {})
        output = []
        selected_positions = []
        for dim_id, codes in zip(ids, indexes):
            if dim_id == time_id:
                selected_positions.append(range(len(codes)))
            elif dim_id in requested:
                selected_positions.append((codes.index(requested[dim_id]),))
            else:
                selected_positions.append(range(len(codes)))
        for coordinates in product(*selected_positions):
            flat_index = sum(position * stride for position, stride in zip(coordinates, strides))
            raw = values.get(str(flat_index)) if isinstance(values, dict) else values[flat_index]
            if raw is None:
                continue
            dimension_codes = {
                dim_id: indexes[i][coordinates[i]] for i, dim_id in enumerate(ids)
            }
            period = dimension_codes[time_id]
            if not isinstance(period, str) or not period.strip():
                raise ProviderContractError("Eurostat period is invalid")
            unit = dimension_codes.get("unit", "unspecified")
            geo = dimension_codes.get(geo_id, "all") if geo_id else "all"
            series_parts = [f"{key}={dimension_codes[key]}" for key in ids if key != time_id]
            series_id = "|".join(series_parts)
            status = status_map.get(str(flat_index)) if isinstance(status_map, dict) else None
            output.append(ProviderObservation(
                "eurostat", dataset_id, f"{geo}:{series_id}", period,
                _decimal(raw, field="Eurostat value"), str(unit), source_url, fetched,
                str(status) if status is not None else None,
            ))
        return tuple(sorted(output, key=lambda item: (item.series_id, item.period)))
    except ProviderContractError:
        raise
    except (KeyError, IndexError, TypeError, ValueError, OverflowError) as exc:
        raise ProviderContractError("Eurostat JSON-stat payload is malformed") from exc


def parse_world_bank_json(
    payload: Any,
    *,
    country_code: str,
    indicator_code: str,
    retrieved_at: datetime | None = None,
    source_url: str,
) -> ProviderPage[ProviderObservation]:
    """Parse one World Bank V2 indicator page, preserving API pagination metadata."""
    if not isinstance(payload, list) or len(payload) != 2 or not isinstance(payload[0], dict):
        raise ProviderContractError("World Bank response envelope is invalid")
    meta, rows = payload
    if not isinstance(rows, list):
        raise ProviderContractError("World Bank observation page must be a list")
    try:
        page_number = int(meta["page"])
        pages = int(meta["pages"])
        total = int(meta["total"])
        per_page = int(meta["per_page"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ProviderContractError("World Bank pagination metadata is invalid") from exc
    if page_number < 1 or pages < 1 or page_number > pages or total < 0 or per_page < 1:
        raise ProviderContractError("World Bank pagination metadata is out of range")
    fetched = _retrieved_at(retrieved_at)
    output = []
    for row in rows:
        if not isinstance(row, dict):
            raise ProviderContractError("World Bank observation must be an object")
        country = row.get("country")
        indicator = row.get("indicator")
        country_iso3 = row.get("countryiso3code")
        if not isinstance(country, dict) or not isinstance(country.get("id"), str):
            raise ProviderContractError("World Bank country metadata is invalid")
        if not isinstance(country_iso3, str) or country_iso3.upper() != country_code.upper():
            raise ProviderContractError("World Bank returned an unexpected country")
        if not isinstance(indicator, dict) or indicator.get("id") != indicator_code:
            raise ProviderContractError("World Bank returned an unexpected indicator")
        period = row.get("date")
        if not isinstance(period, str) or not period.isdigit() or len(period) != 4:
            raise ProviderContractError("World Bank annual period is invalid")
        raw = row.get("value")
        if raw is None:
            continue
        unit = row.get("unit") or row.get("indicator", {}).get("value") or "unspecified"
        output.append(ProviderObservation(
            "world_bank", "WDI", f"{country_code.upper()}:{indicator_code}", period,
            _decimal(raw, field="World Bank value"), str(unit), source_url, fetched,
            str(row.get("obs_status")) if row.get("obs_status") else None,
        ))
    next_cursor = str(page_number + 1) if page_number < pages else None
    request_id = f"world-bank:{country_code.upper()}:{indicator_code}:page:{page_number}"
    return ProviderPage(tuple(output), "world-bank-v2-json-v1", request_id, next_cursor)


class OfficialMacroDataClient:
    """Read-only allowlisted HTTP client; signed rights are required before every GET."""

    _HOSTS = (
        "data-api.ecb.europa.eu",
        "ec.europa.eu",
        "api.worldbank.org",
    )

    def __init__(
        self, transport: HttpsJsonTransport, *,
        rights_gate: AuthenticatedRightsGate | None = None,
        territory: str | None = None,
        clock: Callable[[], int] | None = None,
    ):
        if not isinstance(transport, HttpsJsonTransport):
            raise TypeError("HttpsJsonTransport is required")
        if rights_gate is not None and type(rights_gate) is not AuthenticatedRightsGate:
            raise TypeError("rights_gate must be an AuthenticatedRightsGate")
        if territory is not None and (
            not isinstance(territory, str) or len(territory) != 2 or not territory.isupper()
        ):
            raise ValueError("territory must be an uppercase ISO alpha-2 code")
        if rights_gate is not None and territory is None:
            raise ValueError("territory is required when a rights gate is configured")
        if clock is not None and not callable(clock):
            raise TypeError("clock must be callable")
        self._transport = transport
        self._rights_gate = rights_gate
        self._territory = territory
        self._clock = clock or (lambda: int(datetime.now(timezone.utc).timestamp()))

    @classmethod
    def create(
        cls, *, timeout_seconds: float = 8.0, max_response_bytes: int = 5_000_000,
        rights_gate: AuthenticatedRightsGate | None = None, territory: str | None = None,
        clock: Callable[[], int] | None = None,
    ):
        return cls(
            HttpsJsonTransport(
                allowed_hosts=cls._HOSTS,
                timeout_seconds=timeout_seconds,
                max_response_bytes=max_response_bytes,
            ),
            rights_gate=rights_gate,
            territory=territory,
            clock=clock,
        )

    def _authorize_fetch(self, *, provider_id: str, dataset_id: str, series_key: str) -> None:
        if self._rights_gate is None or self._territory is None:
            raise PermissionError("authenticated_data_rights_gate_required")
        now_ts = self._clock()
        self._rights_gate.authorize(
            provider_id=provider_id,
            dataset_id=dataset_id,
            series_key=series_key,
            territory=self._territory,
            purpose=DataUsePurpose.RESEARCH,
            will_store=False,
            now_ts=now_ts,
        )

    def fetch_ecb_usd_eur(self, *, last_n: int = 100) -> tuple[ProviderObservation, ...]:
        if isinstance(last_n, bool) or not isinstance(last_n, int) or not 1 <= last_n <= 5000:
            raise ValueError("last_n must be between 1 and 5000")
        self._authorize_fetch(
            provider_id="ecb", dataset_id="EXR", series_key="D.USD.EUR.SP00.A"
        )
        url = (
            "https://data-api.ecb.europa.eu/service/data/EXR/D.USD.EUR.SP00.A?"
            + urlencode({"lastNObservations": last_n, "format": "jsondata"})
        )
        payload = self._transport.get_json(url, headers={
            "Accept": "application/vnd.sdmx.data+json;version=1.0.0-wd",
        })
        return parse_ecb_sdmx_json(payload)

    def fetch_eurostat_hicp(
        self, *, geo: str, unit: str, coicop18: str, since: str | None = None,
    ) -> tuple[ProviderObservation, ...]:
        for name, value in (("geo", geo), ("unit", unit), ("coicop18", coicop18)):
            if not isinstance(value, str) or not value.strip() or value != value.strip():
                raise ValueError(f"{name} must be a normalized non-empty code")
        if since is not None and (not isinstance(since, str) or not since.strip()):
            raise ValueError("since must be a non-empty period")
        self._authorize_fetch(
            provider_id="eurostat", dataset_id="prc_hicp_minr",
            series_key=f"geo={geo};unit={unit};coicop18={coicop18}",
        )
        params = {"lang": "EN", "geo": geo, "unit": unit, "coicop18": coicop18}
        if since:
            params["sinceTimePeriod"] = since
        url = (
            "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/prc_hicp_minr?"
            + urlencode(params)
        )
        payload = self._transport.get_json(url)
        return parse_eurostat_jsonstat(
            payload, filters={"geo": geo, "unit": unit, "coicop18": coicop18}, source_url=url,
        )

    def fetch_world_bank_gdp(
        self, *, country_code: str = "USA", start_year: int | None = None,
        end_year: int | None = None, page: int = 1, per_page: int = 100,
    ) -> ProviderPage[ProviderObservation]:
        country = country_code.upper() if isinstance(country_code, str) else ""
        if len(country) != 3 or not country.isalpha():
            raise ValueError("country_code must be a three-letter ISO code")
        for name, value, minimum, maximum in (
            ("page", page, 1, 100000), ("per_page", per_page, 1, 1000),
        ):
            if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value <= maximum:
                raise ValueError(f"{name} is outside allowed bounds")
        if (start_year is None) != (end_year is None):
            raise ValueError("start_year and end_year must be provided together")
        params = {"format": "json", "page": page, "per_page": per_page}
        if start_year is not None:
            if (isinstance(start_year, bool) or isinstance(end_year, bool)
                    or not isinstance(start_year, int) or not isinstance(end_year, int)
                    or not 1800 <= start_year <= end_year <= 2200):
                raise ValueError("year range is invalid")
            params["date"] = f"{start_year}:{end_year}"
        self._authorize_fetch(
            provider_id="world_bank", dataset_id="WDI",
            series_key=f"country={country};indicator=NY.GDP.MKTP.CD",
        )
        url = (
            f"https://api.worldbank.org/v2/country/{country}/indicator/NY.GDP.MKTP.CD?"
            + urlencode(params)
        )
        payload = self._transport.get_json(url)
        return parse_world_bank_json(
            payload, country_code=country, indicator_code="NY.GDP.MKTP.CD", source_url=url,
        )
