# Free Data Source Rights Review — 2026-12-14

**Purpose:** identify zero-cost sources that may be usable in a commercial NEXORA service without confusing technical access with redistribution, storage, display, or AI-processing rights.

**Decision:** two public-statistics sources are viable candidates for bounded research ingestion after dataset-level provenance checks. No real-time market-price feed is approved by this review. No source is activated by this document.

## Source decisions

| Source | Cost / access | Rights position | NEXORA decision |
|---|---|---|---|
| European Central Bank / ESCB public statistics | Public SDMX API; public statistics are free to access and reuse | ECB/ESCB states public statistics may be reused commercially free of charge if source is quoted and statistics/metadata are not modified; third-party data is excluded unless separately permitted; continuity is not guaranteed. | **Candidate — approve for a controlled daily reference-data pilot** after confirming each series is ECB/ESCB-owned, recording dataset metadata and attribution, and retaining the raw source response. Do not treat daily reference rates as executable bid/ask or intraday FX. |
| OECD public datasets | Public data and APIs | OECD permits commercial use of data by default with citation, but explicitly requires checking dataset metadata for third-party ownership and extra restrictions. | **Candidate — per-series approval only** after recording source ownership, dataset citation, revisions/vintages, and metadata. No blanket approval for all OECD datasets. |
| FRED / ALFRED | API key required; no-cost access | FRED API terms say series may be third-party owned and permissions remain the user's responsibility; FRED services terms generally limit ordinary use to personal/non-commercial contexts and prohibit use of FRED services/content to develop or train AI systems. | **Not approved for NEXORA commercial client use or AI training** without written, series-specific permission and legal review. Do not infer commercial rights from an available API key. |
| fawazahmed0/exchange-api | Free daily static JSON, broad currency coverage | Repository LICENSE is CC0 1.0 for the licensed work. That alone does not establish provenance, accuracy, or third-party rights for every upstream rate. The project states daily updates; public issue history contains accuracy complaints, including an IRR-rate complaint. | **Not an institutional source of record.** May be used only as a non-authoritative comparison/diagnostic after independent validation; never as sole source for risk, valuation, execution, or client reporting. |

## Technical and quantitative limitations

1. **ECB reference rates are not executable quotes.** They are daily reference statistics. Do not fabricate bid/ask, intraday timestamps, or liquidity. Do not feed them into a risk-sizing path that requires conservative executable FX quotes.
2. **OECD data is not uniformly unrestricted.** A dataset can include third-party contributions. Check metadata and source ownership per series before activation.
3. **FRED is not a general commercial market-data licence.** The API is a transport/access mechanism, not a blanket grant over every series.
4. **CC0 does not prove data quality.** The exchange-api project's repository license does not certify upstream market-source accuracy, methodology, update time, or completeness.
5. **No free, verified, commercially cleared real-time global equities/futures/commodities feed is approved here.** Keep synthetic data for deterministic engineering tests; label it synthetic and never present it as market data.

## Activation checklist

A candidate may move to ACTIVE only when all of the following are recorded:

- exact provider, dataset/series ID, source owner and jurisdiction;
- archived applicable licence/terms version and retrieval date;
- explicit rights for commercial analysis, storage, client display, redistribution and external AI as separate flags;
- source timestamp, publication/revision timestamp, frequency, timezone, units, currency and methodology;
- documented coverage, update schedule, corrections/revisions and outage behavior;
- attribution text and client-facing source disclosure;
- Data Quality and independent Quant validation against a second source or authoritative reference;
- signed legal/data-rights approval and a tenant-scoped entitlement record.

Until then, the Data Entitlement resolver must deny the use. No provider API key or secret belongs in source control or chat.

## Official references

- ECB policy on reuse of ESCB statistics: https://www.ecb.europa.eu/stats/ecb_statistics/governance_and_quality_framework/html/usage_policy.en.html
- ECB SDMX web services: https://data.ecb.europa.eu/help/getting-data-web-services-sdmx-0
- ECB SDMX data API syntax and revision history: https://data.ecb.europa.eu/help/api/data
- OECD Terms & Conditions (Data section): https://www.oecd.org/en/about/terms-conditions.html
- FRED API Terms of Use: https://fred.stlouisfed.org/docs/api/terms_of_use.html
- FRED Legal Terms: https://fred.stlouisfed.org/legal/
- fawazahmed0/exchange-api README: https://github.com/fawazahmed0/exchange-api
- fawazahmed0/exchange-api LICENSE (CC0 1.0): https://github.com/fawazahmed0/exchange-api/blob/main/LICENSE
- fawazahmed0/exchange-api issue list (source-quality caveats): https://github.com/fawazahmed0/exchange-api/issues

## Acceptance

- This is a source-rights screening record, not legal advice or a blanket licence.
- ECB daily reference statistics and selected OECD datasets are candidates only; they are not yet activated in NEXORA.
- No intraday or executable market data readiness is claimed.
- Priority 4 remains open until approved data is actually ingested, validated and independently reproduced in Staging.
