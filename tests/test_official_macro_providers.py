from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

import pytest

from nexora.data.official_macro_providers import (
    OfficialMacroDataClient,
    parse_ecb_sdmx_json,
    parse_eurostat_jsonstat,
    parse_world_bank_json,
)
from nexora.data.provider_contracts import ProviderContractError, ProviderContractPolicy, ProviderContractRunner


FETCHED = datetime(2026, 12, 30, tzinfo=timezone.utc)


def ecb_payload():
    return {
        "dataSets": [{"series": {"0:0:0:0:0": {
                # Measure, DECIMALS attribute index, OBS_STATUS attribute index.
                "observations": {"0": [1.17, 0, 0], "1": [None], "2": [1.18]}
            }}}],
            "structure": {
                "dimensions": {"observation": [{
                    "id": "TIME_PERIOD",
                    "values": [{"id": "2026-12-28"}, {"id": "2026-12-29"}, {"id": "2026-12-30"}],
                }]},
                "measures": {"observation": [{"id": "OBS_VALUE"}]},
                "attributes": {"observation": [
                    {"id": "DECIMALS", "values": [{"id": "2"}, {"id": "4"}]},
                    {"id": "OBS_STATUS", "values": [
                        {"id": "A", "name": "Normal value"},
                        {"id": "E", "name": "Estimated value"},
                    ]},
                ]},
            }
    }


def eurostat_payload():
    ids = ["freq", "unit", "geo", "coicop18", "time"]
    codes = {
        "freq": ["M"], "unit": ["I15"], "geo": ["DE"],
        "coicop18": ["TOTAL"], "time": ["2026-10", "2026-11"],
    }
    return {
        "version": "2.0", "class": "dataset", "id": ids, "size": [1, 1, 1, 1, 2],
        "dimension": {
            key: {"category": {"index": {code: index for index, code in enumerate(values)}}}
            for key, values in codes.items()
        },
        "value": [100.1, 101.2],
        "status": {"1": "p"},
    }


def wb_payload(page=1, pages=2, rows=None):
    if rows is None:
        rows = [{
            "country": {"id": "US", "value": "United States"}, "countryiso3code": "USA",
            "indicator": {"id": "NY.GDP.MKTP.CD", "value": "GDP"},
            "date": "2025", "value": 30500000000000, "obs_status": "",
        }]
    return [{"page": page, "pages": pages, "per_page": 1, "total": 2}, rows]


def test_ecb_sdmx_parser_resolves_coded_status_and_omits_missing_values():
    result = parse_ecb_sdmx_json(ecb_payload(), retrieved_at=FETCHED)
    assert len(result) == 2
    assert result[0].value == Decimal("1.17")
    # OBS_STATUS is the second observation attribute, not raw_value[1].
    assert result[0].status == "A"
    assert result[1].period == "2026-12-30"
    assert result[1].status is None
    assert result[0].retrieved_at == FETCHED
    assert result[0].identity.startswith("ecb:EXR:")


def test_ecb_parser_accepts_nested_data_envelope_variant():
    payload = {"data": ecb_payload()}
    result = parse_ecb_sdmx_json(payload, retrieved_at=FETCHED)
    assert len(result) == 2


def test_ecb_parser_supports_implicit_single_obs_value_measure():
    payload = ecb_payload()
    del payload["structure"]["measures"]
    result = parse_ecb_sdmx_json(payload, retrieved_at=FETCHED)
    assert result[0].value == Decimal("1.17")
    assert result[0].status == "A"


def test_ecb_parser_rejects_out_of_range_observation_status_index():
    payload = ecb_payload()
    payload["dataSets"][0]["series"]["0:0:0:0:0"]["observations"]["0"] = [1.17, 0, 99]
    with pytest.raises(ProviderContractError, match="OBS_STATUS index"):
        parse_ecb_sdmx_json(payload)


def test_ecb_parser_rejects_unexpected_multiple_series_and_invalid_period():
    payload = ecb_payload()
    payload["dataSets"][0]["series"]["second"] = {"observations": {"0": [1.0]}}
    with pytest.raises(ProviderContractError, match="exactly one"):
        parse_ecb_sdmx_json(payload)
    with pytest.raises(ProviderContractError):
        parse_ecb_sdmx_json({"data": {"dataSets": [{}], "structure": {}}})


def test_eurostat_jsonstat_parser_maps_flat_dimensions_and_status():
    result = parse_eurostat_jsonstat(
        eurostat_payload(), filters={"geo": "DE", "unit": "I15", "coicop18": "TOTAL"},
        retrieved_at=FETCHED,
    )
    assert [item.period for item in result] == ["2026-10", "2026-11"]
    assert [item.value for item in result] == [Decimal("100.1"), Decimal("101.2")]
    assert result[1].status == "p"
    assert result[0].provider_id == "eurostat"
    assert result[0].unit == "I15"


def test_eurostat_parser_rejects_invalid_dimensions_and_unknown_filter():
    with pytest.raises(ProviderContractError):
        parse_eurostat_jsonstat({"version": "1.0"})
    with pytest.raises(ProviderContractError, match="filter"):
        parse_eurostat_jsonstat(eurostat_payload(), filters={"geo": "FR"})


def test_eurostat_parser_supports_sparse_values_and_omits_nulls():
    payload = eurostat_payload()
    payload["value"] = {"0": 100.1}
    result = parse_eurostat_jsonstat(payload, filters={"geo": "DE", "unit": "I15", "coicop18": "TOTAL"})
    assert len(result) == 1
    assert result[0].period == "2026-10"


def test_world_bank_parser_returns_bounded_page_for_contract_runner():
    first = parse_world_bank_json(
        wb_payload(), country_code="USA", indicator_code="NY.GDP.MKTP.CD",
        retrieved_at=FETCHED, source_url="https://api.worldbank.org/test?page=1",
    )
    second = parse_world_bank_json(
        wb_payload(page=2, pages=2, rows=[]), country_code="USA",
        indicator_code="NY.GDP.MKTP.CD", retrieved_at=FETCHED,
        source_url="https://api.worldbank.org/test?page=2",
    )
    runner = ProviderContractRunner(ProviderContractPolicy(
        supported_schema_versions=frozenset({"world-bank-v2-json-v1"}),
        max_pages=3,
    ))
    def fetch(cursor):
        return first if cursor is None else second
    result = runner.fetch_all(fetch, identity=lambda item: item.identity)
    assert len(result) == 1
    assert result[0].value == Decimal("30500000000000")
    assert result[0].period == "2025"


def test_world_bank_parser_rejects_wrong_country_indicator_and_pagination():
    row = wb_payload()[1][0].copy()
    row["countryiso3code"] = "DEU"
    with pytest.raises(ProviderContractError, match="country"):
        parse_world_bank_json(wb_payload(rows=[row]), country_code="USA",
                              indicator_code="NY.GDP.MKTP.CD", source_url="https://example.test")
    row["countryiso3code"] = "USA"
    row["indicator"] = {"id": "SP.POP.TOTL"}
    with pytest.raises(ProviderContractError, match="indicator"):
        parse_world_bank_json(wb_payload(rows=[row]), country_code="USA",
                              indicator_code="NY.GDP.MKTP.CD", source_url="https://example.test")
    with pytest.raises(ProviderContractError, match="pagination"):
        parse_world_bank_json([{"page": 0, "pages": 1, "total": 1, "per_page": 1}, []],
                              country_code="USA", indicator_code="NY.GDP.MKTP.CD",
                              source_url="https://example.test")


def test_official_client_validates_input_before_network():
    from nexora.data.https_transport import HttpsJsonTransport

    class NeverTransport(HttpsJsonTransport):
        def get_json(self, *_args, **_kwargs):
            raise AssertionError("network must not be called for invalid input")
    client = OfficialMacroDataClient(NeverTransport.__new__(NeverTransport))
    with pytest.raises(ValueError, match="last_n"):
        client.fetch_ecb_usd_eur(last_n=0)
    with pytest.raises(ValueError, match="geo"):
        client.fetch_eurostat_hicp(geo="", unit="I15", coicop18="CP00")
    with pytest.raises(ValueError, match="country_code"):
        client.fetch_world_bank_gdp(country_code="US")


def test_official_client_denies_every_valid_series_fetch_without_signed_rights_gate():
    from nexora.data.https_transport import HttpsJsonTransport

    class NeverTransport(HttpsJsonTransport):
        calls = 0
        def get_json(self, *_args, **_kwargs):
            self.calls += 1
            raise AssertionError("provider I/O must not occur without a verified rights approval")

    transport = NeverTransport.__new__(NeverTransport)
    transport.calls = 0
    client = OfficialMacroDataClient(transport)
    with pytest.raises(PermissionError, match="authenticated_data_rights_gate_required"):
        client.fetch_ecb_usd_eur(last_n=10)
    with pytest.raises(PermissionError, match="authenticated_data_rights_gate_required"):
        client.fetch_eurostat_hicp(geo="DE", unit="RCH_A", coicop18="TOTAL")
    with pytest.raises(PermissionError, match="authenticated_data_rights_gate_required"):
        client.fetch_world_bank_gdp(country_code="DEU")
    assert transport.calls == 0


def test_official_client_accepts_only_concrete_exact_series_signed_gate():
    from nexora.data.https_transport import HttpsJsonTransport
    from nexora.data.public_series_rights import PublicSeriesRightsManifest, RightsDecision
    from nexora.data.rights_attestation import (
        AuthenticatedRightsGate, RightsApprovalBinding,
    )
    from rights_attestation_support import signed_fixture

    item = PublicSeriesRightsManifest(
        provider_id="ecb", dataset_id="EXR", series_key="D.USD.EUR.SP00.A",
        source_owner="European Central Bank",
        source_url="https://data-api.ecb.europa.eu/service/data/EXR/D.USD.EUR.SP00.A",
        terms_url="https://www.ecb.europa.eu/stats/ecb_statistics/governance_and_quality_framework/html/usage_policy.en.html",
        licence_id="SYNTHETIC-TEST-ONLY", licence_version="test-v1",
        terms_sha256="a" * 64, metadata_sha256="b" * 64,
        attribution_text="Synthetic test fixture; not a rights approval.",
        allowed_territories=frozenset({"DE"}),
        purpose_scope=frozenset({__import__("nexora.data.entitlements", fromlist=["DataUsePurpose"]).DataUsePurpose.RESEARCH}),
        valid_from_ts=100, valid_until_ts=1000, revalidate_at_ts=900,
        third_party_rights_verified=True, decision=RightsDecision.APPROVED,
    )
    attestation, registry, _ = signed_fixture(item)
    gate = AuthenticatedRightsGate({
        ("ecb", "EXR", "D.USD.EUR.SP00.A", "DE"):
            RightsApprovalBinding(item, attestation, "DE")
    }, registry)

    class FixtureTransport(HttpsJsonTransport):
        def __init__(self):
            self.calls = 0
        def get_json(self, *_args, **_kwargs):
            self.calls += 1
            return ecb_payload()

    transport = FixtureTransport()
    client = OfficialMacroDataClient(
        transport, rights_gate=gate, territory="DE", clock=lambda: 300
    )
    assert client.fetch_ecb_usd_eur(last_n=1)
    assert transport.calls == 1

    class PermissiveCallback:
        def authorize(self, **_kwargs):
            return None

    with pytest.raises(TypeError, match="AuthenticatedRightsGate"):
        OfficialMacroDataClient(transport, rights_gate=PermissiveCallback(), territory="DE")
