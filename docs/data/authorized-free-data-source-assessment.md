# Authorized Free Data Sources — Rights Assessment

**Assessment date:** 2026-12-13  
**Scope:** NEXORA commercial research and client-facing investment intelligence.  
**Decision rule:** Free API access is not treated as a commercial, storage, display, redistribution, or external-AI licence. Every dataset must be assessed at series level and bound to tenant, territory, purpose, retention, display, redistribution, and vendor-processing rights.

## Findings

| Source | Official rights summary | NEXORA disposition |
|---|---|---|
| Eurostat statistical data | Eurostat permits commercial and non-commercial reuse of its statistical data, metadata, publications, and dissemination tools with source attribution, subject to individual notices and third-party-content exceptions. | **Candidate for macro/statistical research only.** Check each dataset's copyright notice and source metadata; do not assume third-party data is reusable. |
| ECB / ESCB public statistics | Publicly available ESCB statistics may be reused free of charge with source attribution and without modifying the statistics or metadata. Third-party data is excluded; continuity is not guaranteed. | **Candidate for macro/official statistical research only.** Preserve source values and metadata, record revisions, attribute the source, and exclude third-party series unless separately licensed. |
| Alpha Vantage free API | Its policy describes free access for personal, non-commercial use; commercial/business use requires a separate agreement. The free support tier currently advertises request limits, not commercial redistribution rights. | **Not approved for NEXORA commercial use on the free tier.** Do not connect it to Staging or client-facing services without written commercial terms and applicable exchange rights. |
| FRED | General FRED content terms are limited to personal, non-commercial use; individual series may be owned by third parties with separate restrictions. | **Not approved as a blanket commercial source.** Assess each series owner and obtain permission where required. |

## Decision

1. No free commercial licence has been verified for a client-facing, multi-asset OHLCV feed covering equities, indices, FX, commodities, and rates.
2. Eurostat and ECB official statistics are potential no-cost inputs for macro research, subject to per-series rights checks, attribution, metadata preservation, and any third-party exclusions.
3. No real-time or delayed market-price feed is enabled in NEXORA Staging by this assessment.
4. Synthetic data remains test-only and must never be labelled as live, licensed, or market-observed data.
5. The Data Gateway must reject a missing, expired, ambiguous, or unverified entitlement. A source may be enabled only after a signed rights record specifies provider, series/instrument scope, territory, purpose, storage, retention, display, redistribution, external-AI use, effective dates, and evidence hash.

## Staging admission checklist

- [ ] Provider identity and legal entity verified.
- [ ] Exchange/data-owner redistribution rights documented for every relevant instrument and territory.
- [ ] Commercial use and client display explicitly covered.
- [ ] Storage, cache, retention, deletion, and backup rights explicitly covered.
- [ ] External-AI/vendor processing rights separately covered; default is deny.
- [ ] Attribution and source metadata are preserved.
- [ ] Revision, correction, corporate-action, calendar, and timestamp semantics documented.
- [ ] Provider SLA, outage behaviour, rate limits, and data-quality controls tested.
- [ ] Entitlement rows are loaded through an authorized administrative workflow and independently reviewed.
- [ ] Staging evidence includes raw response hashes, fetch timestamps, provider version, entitlement decision, and reconciliation report.

## Official sources

- Eurostat reuse policy: https://ec.europa.eu/eurostat/help/copyright-notice
- ECB/ESCB statistics reuse policy: https://www.ecb.europa.eu/stats/ecb_statistics/governance_and_quality_framework/html/usage_policy.de.html
- Alpha Vantage market-data policies: https://www.alphavantage.co/realtime_data_policy/
- Alpha Vantage terms: https://www.alphavantage.co/terms_of_service/
- FRED legal terms: https://fred.stlouisfed.org/legal/

**Status:** rights assessment documented; no commercial market-price provider approved; no production/Staging price feed authorized.

## Provider-specific onboarding follow-up — 2026-12-30

The current observed status and candidate series are maintained in [P4 Provider Onboarding and Data Rights Status](P4_PROVIDER_ONBOARDING_AND_DATA_RIGHTS_STATUS_2026-12-30.md).

Important corrections:
- Eurostat's older `prc_hicp_midx` HICP dataset is marked no longer updated and replaced by `prc_hicp_minr`; new integration work must use the current dataset and verify exact dimensions.
- ECB's candidate `EXR.D.USD.EUR.SP00.A` is a daily reference rate, not executable bid/ask pricing.
- World Bank's `NY.GDP.MKTP.CD` endpoint returned JSON in a research-environment smoke check; the owner has not yet tested it locally. World Bank's default CC BY 4.0 position has third-party dataset/indicator exceptions.
- FRED account registration does not authorize commercial NEXORA use. FRED's general content licence is personal/non-commercial, series owners may impose additional restrictions, and API applications for other users have additional terms. Keep FRED unadmitted pending exact series rights and eligibility review.

No provider or series is approved for production by this update. Terms capture/hash, exact series-level decisions, provider adapters and independent Data/Security/Legal sign-off remain open.
