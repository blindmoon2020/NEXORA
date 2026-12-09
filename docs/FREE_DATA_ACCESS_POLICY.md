# NEXORA — Free Data Access and Provider-Neutral Engineering Policy

**Effective for current development:** zero-cost only  
**Applies to:** market prices, FX, macroeconomic data, fundamentals, filings, news and event calendars  
**Status:** provider-neutral foundation; no free source is yet approved for unrestricted commercial multi-tenant use.

## 1. Non-negotiable cost rule

Until the product owner changes this instruction, NEXORA engineering must not require a paid data subscription, paid API plan, exchange terminal, paid cloud service or GitHub plan upgrade. The default data-access budget is zero.

This is a cost constraint, not a relaxation of quality, security or licensing. A dataset is usable only for the specific purpose permitted by its provider and underlying rights holders.

## 2. Important distinction

The following permissions are separate and must not be conflated:

- Free to view or download.
- Free API access and rate limits.
- Personal/non-commercial research.
- Internal company research.
- Commercial use by an investment firm.
- Display/redistribution to customers.
- Persistent storage, caching and historical archiving.
- Derived data, model input, AI inference or model training.

A free endpoint or key does not grant every permission above.

## 3. Publicly documented examples reviewed on 2026-12-09

| Source | What can be useful | Free-access condition / limitation | NEXORA current decision |
|---|---|---|---|
| Alpha Vantage | Global equity daily/weekly/monthly, FX, crypto, commodities and economic endpoints | Official support states 25 requests/day for the free service; real-time and 15-minute delayed US market data are premium. Commercial use requires separate review/contact; do not assume the free personal tier covers an institutional product. | Candidate for personal engineering experiments only after terms review; not approved for customer/commercial use |
| FRED API | US macroeconomic time series and release data | API key required. FRED terms state personal, non-commercial use under its general license; third-party series can have separate rights. The terms also restrict storage/caching/archiving and certain AI/software uses. | Do not connect to production/customer workflows or AI pipelines without written permission and series-level rights review |
| SEC EDGAR | Public company filings and XBRL disclosures | Public regulatory source; observe SEC fair-access policy, identify the application with a proper User-Agent, and review applicable terms and rate guidance. | Candidate for a narrow filings adapter after compliance review; not a price feed |
| World Bank Open Data | Country and development indicators | Public macro/development indicators; each dataset's license/attribution and update cadence must be checked. | Candidate for non-market macro research after dataset-level review |
| Exchange/central-bank public datasets | Official reference, statistics or selected historical data | Coverage, frequency, delayed/reference-only status, reuse and commercial display rights vary by institution and dataset. | Candidate only after dataset-level terms and actual API behavior are verified |

### Official references

- Alpha Vantage support and free request limit: https://www.alphavantage.co/support/
- Alpha Vantage API documentation and premium real-time/delayed endpoint notes: https://www.alphavantage.co/documentation/
- FRED legal terms and series-owner restrictions: https://fred.stlouisfed.org/legal/terms/
- FRED API terms: https://fred.stlouisfed.org/docs/api/terms_of_use.html
- FRED API rate-limit/error documentation: https://fred.stlouisfed.org/docs/api/fred/errors.html
- SEC EDGAR developer resources: https://www.sec.gov/search-filings/edgar-application-programming-interfaces

This is an engineering source register, not legal advice or a blanket provider approval. Terms and limits must be rechecked before activation.

## 4. Free-data adapter architecture to build now

Implement a provider-neutral interface; provider implementations must not leak provider-specific payloads into portfolio/risk code.

Each provider adapter must:
1. Declare provider ID, dataset ID, asset class, instruments/currencies and supported intervals.
2. Declare authentication mode and read-only scopes.
3. Declare request budget, rate limit, retry policy and backoff.
4. Preserve raw payload hash and immutable source reference where permitted.
5. Normalize event time, publication time and ingestion time separately in UTC.
6. Attach provider, endpoint, dataset version, entitlement decision and attribution metadata.
7. Reject missing, stale, future-dated, duplicate, reordered, malformed and conflicting observations.
8. Enforce maximum age, calendar and session boundaries.
9. Never silently substitute a different provider or currency pair.
10. Support deterministic offline fixtures with explicit `synthetic=true` labeling.
11. Provide a provider health/circuit-breaker status and fail closed when rights, credentials or data validity are unknown.
12. Keep API keys outside GitHub; use local environment variables or protected secret stores only.

## 5. No-cost development mode

Until a dataset is approved:
- Use deterministic synthetic fixtures for unit, property, integration and failure tests.
- Use public documents or downloadable datasets only when their explicit license permits the intended use.
- Do not claim that synthetic prices are real market observations.
- Do not calculate performance, VaR, stress outcomes or customer recommendations from synthetic fixtures and present them as market-validated.
- Keep provider interfaces injectable so a future approved provider can be connected without changing Quant or Portfolio domain logic.
- Keep live execution disabled and paper execution isolated from external brokers.

## 6. Dataset entitlement record

Every provider/dataset must have a reviewed record containing:

```yaml
provider_id: example-provider
dataset_id: example-dataset
asset_classes: []
instruments_or_currencies: []
endpoint: ""
authentication: none
free_tier: true
rate_limit: ""
latency_or_delay: ""
permitted_purposes: []
commercial_use: unknown
display_to_customers: unknown
redistribution: unknown
persistent_storage: unknown
cache_policy: unknown
ai_inference: unknown
ai_training: prohibited_or_unknown
attribution: ""
license_url: ""
terms_reviewed_at: ""
reviewed_by: ""
approval_status: UNAPPROVED
```

Unknown permissions mean **deny by default** for the relevant use.

## 7. Free access is not enough for full multi-asset production

Free public datasets can support engineering, education, macro research, selected historical analysis and narrow paper experiments. They do not automatically provide:
- consolidated, exchange-authorized real-time equity/index/derivative quotes;
- complete global FX tick/depth data;
- institutional-grade point-in-time corporate actions and reference data;
- broad fixed-income evaluated pricing;
- complete futures/options contract specifications and settlement feeds;
- redistribution rights for a commercial multi-tenant service;
- contractual uptime, support or SLA.

Therefore the immediate objective is **free-data-compatible engineering**, not a claim that the full institutional dataset problem has been solved at zero cost.
