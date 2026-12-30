# NEXORA — P4 Provider Onboarding and Data Rights Status

**Assessment date:** 2026-12-30  
**Branch:** `feat/p4-provider-source-rights-onboarding-2026-12-30`  
**Parent work:** PR #420 — provider-neutral contract foundation  
**Status:** SOURCE DISCOVERY STARTED — SERIES-LEVEL APPROVAL PENDING  
**Purpose:** Record observed access, official documentation, candidate series, and outstanding rights evidence. This is an engineering assessment, not legal advice or a licence grant.

## 1. Owner-reported readiness and independent smoke evidence

| Provider | Owner-reported status | Evidence available in this work item | Current disposition |
|---|---|---|---|
| ECB | Website/API marked working | Official series catalogue identifies `EXR.D.USD.EUR.SP00.A`; current public reuse policy reviewed | Candidate for reference-rate research; no adapter or production use approved |
| Eurostat | Website/API marked working | Official API documentation and current HICP dataset metadata reviewed | Candidate for macro research; use current dataset `prc_hicp_minr`, not retired `prc_hicp_midx` |
| World Bank | Owner confirmed API JSON displayed successfully in browser | Public API endpoint returned JSON for US GDP in both the research environment and the owner's browser | Owner-side browser smoke check passed; automated adapter/CI connectivity remains untested |
| FRED | Account registration reported complete | Official API and general terms reviewed; API key value/status not inspected | Registered only; key not verified; not admitted for NEXORA pending rights and eligibility review |

A browser/API result from the research environment does not prove availability from the owner's computer, GitHub Actions, or a future NEXORA deployment. No credentials were requested, collected, or stored.

## 2. Candidate datasets and official endpoints

### 2.1 ECB — daily USD/EUR reference rate

- Provider: European Central Bank / ESCB statistics.
- Candidate series: `EXR.D.USD.EUR.SP00.A`.
- Meaning: daily average reference rate, US dollar against euro; not an executable bid/ask quote.
- Official series catalogue: https://data.ecb.europa.eu/data/datasets/EXR
- API base: https://data-api.ecb.europa.eu/service
- Candidate request: `GET /data/EXR/D.USD.EUR.SP00.A?format=csvdata`
- Official reuse policy: https://www.ecb.europa.eu/stats/ecb_statistics/governance_and_quality_framework/html/usage_policy.en.html

**Rights notes:** ECB states that publicly available ESCB statistics may be reused free of charge with source attribution and without modifying statistics or metadata. The reuse policy excludes third-party data unless the originator has granted permission. Revisions may occur and continuity of every series is not guaranteed. Preserve the source value/metadata and revision history; exclude any series identified as third-party until separately cleared.

**Proposed attribution:** `Source: ECB statistics` plus the exact series identifier, access date and source link in NEXORA provenance.

**Engineering boundary:** Research/reference-rate use only. Never treat this daily reference rate as executable FX pricing or as a substitute for bid/ask, market session, latency or broker quotes.

### 2.2 Eurostat — HICP monthly inflation

- Provider: Eurostat.
- Current candidate dataset: `prc_hicp_minr` (HICP ECOICOP ver. 2, monthly indices and rates of change).
- Dataset catalogue: https://ec.europa.eu/eurostat/databrowser/product/page/PRC_HICP_MINR
- API guide: https://ec.europa.eu/eurostat/en/web/user-guides/data-browser/api-data-access/api-getting-started/api
- API base: https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/
- Candidate request base: `GET /prc_hicp_minr?lang=EN` with explicitly selected dimension filters.
- Reuse policy: https://ec.europa.eu/eurostat/help/copyright-notice

**Dataset correction:** the older `prc_hicp_midx` series page says that dataset is no longer updated and is replaced by `prc_hicp_minr`. Do not onboard the retired code for new ingestion.

**Rights notes:** Eurostat authorizes commercial and non-commercial reuse of its statistical data, metadata and publications with source acknowledgement, subject to individual copyright notices and third-party-content exceptions. The dataset/series metadata must be checked before approval; third-party-owned material is not automatically covered.

**Proposed attribution:** use the Eurostat dataset DOI/datacode and access date as required by its reuse guidance. Preserve flags, unit, frequency, geography, classification, time period and dataset structure/version.

**Open specification:** select exact geography, unit/base year and COICOP 2018 category (`coicop18`) before creating a series-level entitlement record. Do not treat the whole dataset as one approved series.

### 2.3 World Bank — GDP current US dollars

- Provider: World Bank.
- Candidate indicator: `NY.GDP.MKTP.CD` — GDP (current US$).
- Candidate country: `USA`.
- Official API request tested: https://api.worldbank.org/v2/country/USA/indicator/NY.GDP.MKTP.CD?format=json
- API documentation: https://datahelpdesk.worldbank.org/knowledgebase/articles/889392-about-the-indicators-api-documentation
- Dataset licence information: https://datacatalog.worldbank.org/public-licenses
- Summary terms: https://data.worldbank.org/summary-terms-of-use

**Access evidence:** the API request returned JSON from the research environment on 2026-12-30. This is a public endpoint smoke check, not an adapter test and not proof of access from the owner's machine.

**Rights notes:** World Bank states that its own open datasets are generally provided under CC BY 4.0, which permits commercial reuse with attribution and indication of changes. Some datasets/indicators are supplied by third parties and may have separate restrictions or no redistribution rights. Check the indicator metadata and upstream source before admission.

**Proposed attribution:** `The World Bank: GDP (current US$): World Development Indicators` with source URL, access date and any upstream provider attribution required by metadata.

**Engineering boundary:** annual macroeconomic indicator for research/context only; not a market price or execution input.

## 3. FRED — registration is not data-use approval

- Official API terms: https://fred.stlouisfed.org/docs/api/terms_of_use.html
- General service terms: https://fred.stlouisfed.org/legal/terms/
- API key management: https://fredaccount.stlouisfed.org/apikeys

FRED requires an API key for API requests. Its general content licence is limited to personal, non-commercial use; third-party series require permission from the series owner for use beyond personal use. API applications for other users have additional notice and user-terms requirements. The API terms also contain export-control/sanctions eligibility representations.

**Disposition:** `REGISTERED / API KEY NOT VERIFIED / SERIES RIGHTS NOT REVIEWED / NOT ADMITTED`. Do not send the key in chat or commit it to Git. Before any NEXORA use, confirm current account/API eligibility and exact series-owner rights, including intended commercial application and customer display/storage. Do not assume that registration or successful API authentication authorizes use in a commercial multi-user product.

## 4. Current admission matrix

| Gate | ECB | Eurostat | World Bank | FRED |
|---|---|---|---|---|
| Public endpoint identified | YES | YES | YES | YES |
| Access smoke from owner's machine | USER-REPORTED WORKING | USER-REPORTED WORKING | CONFIRMED JSON IN BROWSER | NOT TESTED |
| Research-environment endpoint evidence | Catalogue/series identified | API guide + current dataset identified | JSON response received | Terms/API docs reviewed only |
| Exact series selected | Candidate selected | Dataset selected; exact dimensions pending | Candidate selected | No |
| Terms captured and hashed in repository | PENDING | PENDING | PENDING | PENDING |
| Third-party rights checked for exact series | PENDING | PENDING | PENDING | PENDING |
| Commercial use decision | PENDING REVIEW | PENDING REVIEW | PENDING REVIEW | NOT APPROVED |
| Persistent storage/cache permission | PENDING REVIEW | PENDING REVIEW | PENDING REVIEW | NOT APPROVED |
| Customer display permission | PENDING REVIEW | PENDING REVIEW | PENDING REVIEW | NOT APPROVED |
| Redistribution/API/export permission | PENDING REVIEW | PENDING REVIEW | PENDING REVIEW | NOT APPROVED |
| External-AI processing permission | PENDING REVIEW | PENDING REVIEW | PENDING REVIEW | NOT APPROVED |
| Provider adapter and conformance tests | NOT IMPLEMENTED | NOT IMPLEMENTED | NOT IMPLEMENTED | NOT IMPLEMENTED |
| Independent Data/Security/Legal sign-off | NOT ASSIGNED | NOT ASSIGNED | NOT ASSIGNED | NOT ASSIGNED |

## 5. Next engineering actions

1. Preserve official terms pages and dataset metadata as dated evidence files; compute SHA-256 digests and record retrieval timestamps.
2. Confirm exact Eurostat dimensions and series; inspect the World Bank indicator metadata for upstream source and licence exceptions.
3. Implement read-only, provider-specific adapters on top of the provider-neutral contract runner. Keep network smoke checks opt-in and out of deterministic CI.
4. Add deterministic fixtures for response parsing, missing/null observations, flags, revisions, duplicate observations, stale/future timestamps, schema drift, pagination and retry behaviour.
5. Keep credentials outside source control. FRED is excluded from integration until its terms and series-owner permissions are resolved.
6. Obtain independent Data, Security and qualified Legal/Compliance decisions. Owner self-review and AI-generated analysis do not count as independent approval.

## 6. Release boundary

Until the exact series, territory, intended purpose and permissions are approved and recorded:
- no production ingestion or persistent production storage;
- no customer display, export, redistribution or third-party API access;
- no external-AI processing;
- no use as execution-grade pricing;
- no live trading.

Synthetic fixtures remain the default for CI. Public access and successful HTTP responses are not legal approval.

**Overall status:** source onboarding discovery started; no provider/series is approved for production. P4 remains OPEN.

## 7. Provider adapter implementation — 2026-12-30 follow-up

A read-only adapter foundation has now been added in `src/nexora/data/official_macro_providers.py`:

- ECB SDMX-JSON parser for the candidate daily USD/EUR reference series.
- Eurostat JSON-stat 2.0 parser for current HICP dataset `prc_hicp_minr`, requiring explicit `geo`, `unit` and `coicop18` filters.
- World Bank V2 JSON parser for WDI GDP indicator `NY.GDP.MKTP.CD`, with country/indicator validation and pagination metadata mapped to the provider-neutral `ProviderPage`.
- Read-only HTTPS client restricted to the three official provider hosts, using the existing TLS-verifying, redirect-rejecting and response-size-bounded transport.
- Financial/statistical values are normalized to finite `Decimal`; missing values are omitted, not imputed. Provider status flags and retrieval timestamps are preserved.
- The HTTPS transport now accepts standards-based `application/*+json` media types, required for SDMX-JSON responses.

Deterministic fixtures were added in `tests/test_official_macro_providers.py` and wired into the Provider Contract CI step. No live external provider call is part of deterministic CI. Exact-head CI is pending for this branch; implementation is not declared tested until that run completes.

**Important limitations:** this is a parser/client foundation, not a production ingestion workflow. It does not write to PostgreSQL, assign entitlements, prove exact-series third-party rights, or authorize storage, customer display, redistribution, external-AI processing or trading. Eurostat dimension filters must be checked against the live dataset metadata before selecting a concrete series. The ECB series is reference-only, not execution pricing.

**FRED remains excluded.** The owner's statement that an API key is ready does not verify the key or grant commercial rights. Do not request the key in chat, add it to code, or configure a GitHub secret until exact FRED series rights, account/API eligibility and intended product use have been reviewed.

Owner-confirmed World Bank browser JSON smoke check is successful on the owner's machine. It is not a provider adapter integration test or CI connectivity proof.
