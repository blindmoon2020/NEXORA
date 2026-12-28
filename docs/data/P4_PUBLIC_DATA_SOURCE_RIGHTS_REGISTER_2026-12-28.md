# P4 Public Statistical Data Rights Register — 2026-12-28

**Status:** Conditional research-source candidates only; not a blanket licence approval.  
**Permitted engineering mode now:** deterministic synthetic fixtures. Public-series ingestion remains disabled until a dataset/series-level rights manifest is reviewed and approved.  
**No real-time prices, executable FX quotes, broker data, investor data or redistribution entitlement is granted by this register.**

## 1. Candidate source: OECD Data Explorer / SDMX API

Official references:
- API access instructions: https://www.oecd.org/en/data/insights/data-explainers/2024/09/api.html
- OECD Terms & Conditions, Data section: https://www.oecd.org/en/about/terms-conditions.html
- OECD Open Access Policy: https://www.oecd.org/en/about/oecd-open-by-default-policy.html
- API best practices: https://www.oecd.org/en/data/insights/data-explainers/2024/11/Api-best-practices-and-recommendations.html

Current interpretation from the official terms:
- API is free of charge but subject to OECD Terms & Conditions and responsible-use/rate-limiting controls.
- OECD Data may be reused, adapted, distributed and used commercially where no additional restrictions apply, with the required attribution.
- Some series may contain third-party-owned material or additional conditions. Rights must be checked in the exact series metadata/source tab before use; unresolved third-party rights mean reject the series.
- OECD's API is subject to rate limits; the published best-practice page currently states a limit of 60 data downloads per hour. Access may be blocked for VPN/anonymised sources or automated traffic. Do not evade these controls.
- API service availability and query limits may change. Pin API structure and series query metadata, but revalidate current terms and endpoint policy before every deployment.

**Permitted candidate purpose:** macroeconomic/statistical research and synthetic Quant regression after exact series rights review and attribution capture. It is not a market-price feed or executable valuation input.

## 2. Candidate source: ECB / ESCB public statistics

Official references:
- ECB policy regarding reuse of ESCB statistics: https://www.ecb.europa.eu/stats/ecb_statistics/governance_and_quality_framework/html/usage_policy.en.html
- ECB access to data and SDMX API: https://www.ecb.europa.eu/stats/accessing-our-data/html/index.en.html

Current interpretation from the official policy:
- Publicly available ESCB statistics may be reused free of charge with source attribution (for example, “Source: ECB statistics.”).
- The published policy says the statistics, including metadata, must not be modified.
- Third-party data is excluded unless prior permission is obtained.
- Revisions and changes may occur; continuity of all series is not guaranteed.

**Permitted candidate purpose:** research-only display or analysis that preserves source observations and metadata as required by the policy. Any derived transformation, storage, redistribution or use beyond this narrow reading requires legal review first. ECB reference FX rates must not be treated as executable FX prices.

## 3. Mandatory per-series manifest before any public-data fetch

Every enabled series must have a reviewed, immutable manifest with:

1. provider and legal source owner;
2. dataset ID, exact series key and API endpoint/query;
3. metadata/structure version and retrieval timestamp;
4. source event/observation time, publication time, receive time and revision/vintage identifier where available;
5. exact applicable licence/terms URL and captured version/date;
6. third-party ownership/restriction check and reviewer decision;
7. allowed territory, purpose, storage, retention, display, redistribution and external-AI flags;
8. attribution text and required placement;
9. rate-limit and access-policy constraints;
10. approved transformation rules and prohibited transformations;
11. content SHA-256, parser/version digest and source-response evidence location;
12. expiry/revalidation date and revocation procedure.

If any mandatory field is missing, ambiguous or stale, the Data Gateway must reject ingestion.

## 4. Initial NEXORA allowlist decision

| Source | Current decision | Allowed now |
|---|---|---|
| OECD Data Explorer | CONDITIONAL — series-level rights review required | Synthetic fixtures only until approved |
| ECB/ESCB public statistics | CONDITIONAL — preserve data/metadata; no third-party series without permission | Synthetic fixtures only until approved |
| Real-time exchange, broker, crypto or market-price feeds | NOT APPROVED | None |
| Any series with unclear ownership/licence | REJECT | None |

## 5. Engineering acceptance rules

- The source catalogue must distinguish `publicly accessible` from `licensed for intended NEXORA use`.
- HTTP 200, no API key, free-of-charge access, or a public download URL are not licence evidence.
- Every observation carries immutable source identity, series key, event/observation timestamp, publication/revision metadata, receive timestamp and parser digest.
- Do not silently overwrite revised values. Store revision lineage and preserve prior snapshots only where retention rights permit.
- Never forward-fill missing values or silently repair provider rows.
- No raw series may flow to external AI, redistribution, customer display or long-term storage unless the specific entitlement explicitly permits that purpose.
- Public statistical series are not real-time executable market prices; no order pricing, execution, PnL assertion or live risk gate input is enabled.

## 6. Revalidation

Terms, series metadata, endpoint policies and API rate limits may change. The register is a review snapshot, not legal advice. Before enabling a series, capture the current official terms and series-specific metadata and obtain qualified legal/compliance approval for the intended jurisdiction, product use and distribution model.

This register does not close P2 or grant production approval for P4.
