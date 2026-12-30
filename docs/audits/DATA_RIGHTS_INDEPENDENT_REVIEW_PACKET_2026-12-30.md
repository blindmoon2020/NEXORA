# NEXORA — Data Rights Independent Review Packet

**Prepared:** 2026-12-30  
**Status:** PREPARED — NOT REVIEWED — NOT APPROVED  
**Related work:** Data Gateway audit and PR #420  
**Purpose:** Give an independent Data, Security and qualified Legal/Compliance reviewer a reproducible evidence checklist. This document is not a legal opinion, licence grant or approval.

## 1. Scope and decision boundary

Review each exact provider/dataset/series/territory/use combination. Do not approve a provider or dataset generically when the licence is series-, purpose-, territory- or user-specific.

The review must separately decide:
- collection and access;
- internal research and portfolio analysis;
- persistent storage, caching and backups;
- display to internal users and external customers;
- redistribution, API access, exports and derived-data delivery;
- processing by external AI/model providers;
- retention, deletion, archival and disaster-recovery copies;
- attribution, source notices and downstream restrictions.

A permission for one purpose does not imply permission for another. Public accessibility, an HTTPS endpoint, a hash, a test fixture, or a provider metadata flag is not a licence.

## 2. Evidence required for each series

| Evidence field | Required reviewer evidence |
|---|---|
| Provider and legal source owner | Legal entity, official domain, ownership chain and contact |
| Dataset and exact series | Provider-native identifiers, description, units, frequency and geography |
| Source endpoint | Official endpoint and access method; API documentation/version |
| Governing terms | Exact terms URL, captured copy, effective date and version |
| Licence | Licence identifier/text, grantor, scope, restrictions and precedence |
| Third-party rights | Source owner authority, upstream datasets and restrictions |
| Territory | Exact countries/regions permitted and any cross-border limitations |
| Purpose | Research, portfolio analysis, display, redistribution, external AI — each separately |
| Storage and retention | Caching, backups, retention period, deletion and archival permissions |
| Attribution | Exact wording, placement, link and downstream notice obligations |
| Technical limits | Rate limits, pagination, API keys, robots/acceptable-use terms and quotas |
| Revalidation | Expiry, change notification, review cadence and revocation procedure |
| Provenance | Retrieval time, source response, content hash, schema version and transformation history |

## 3. Reviewer independence and attestation

The review record must identify:
- reviewer full name and organization;
- role and competence relevant to the decision;
- authority/delegation to approve the stated use;
- conflict-of-interest declaration;
- exact evidence versions and SHA-256 digests reviewed;
- decision date and timezone;
- per-purpose decision and conditions;
- review reference or ticket;
- authenticated signature or approval in the organization's controlled workflow.

A free-text reviewer name, a boolean such as third_party_rights_verified, or a self-entered "approved" field is not an authenticated independent review. The current manifest boolean is treated as supplied metadata only. It must not be used as proof that a reviewer or legal rights holder approved the data.

## 4. Decision worksheet — complete one per series/use

| Field | Reviewer entry |
|---|---|
| Provider / source owner | NOT ASSIGNED |
| Dataset / series identifier | NOT ASSIGNED |
| Territory | NOT ASSIGNED |
| Intended user group | NOT ASSIGNED |
| Purpose | NOT ASSIGNED |
| Terms URL and captured version | NOT ASSIGNED |
| Terms SHA-256 | NOT ASSIGNED |
| Metadata SHA-256 | NOT ASSIGNED |
| Licence / grant basis | NOT ASSIGNED |
| Storage permission and retention | NOT ASSIGNED |
| Display permission | NOT ASSIGNED |
| Redistribution permission | NOT ASSIGNED |
| External-AI permission | NOT ASSIGNED |
| Attribution requirement | NOT ASSIGNED |
| Third-party rights evidence | NOT ASSIGNED |
| Expiry / revalidation date | NOT ASSIGNED |
| Reviewer identity and authority | NOT ASSIGNED |
| Decision and conditions | NOT ASSIGNED |
| Signed approval reference | NOT ASSIGNED |

Permitted decision values: APPROVED, CONDITIONAL, REJECTED, INSUFFICIENT_EVIDENCE. Conditional approval must not be treated as approval by the ingestion gate.

## 5. Required review sequence

1. Data reviewer validates source identity, series semantics, provenance and completeness.
2. Security reviewer validates endpoint, credentials, tenant boundaries, logging, storage, deletion and external transfer paths.
3. Qualified Legal/Compliance reviewer interprets the governing terms and applicable rights for each intended purpose and territory.
4. Quant/Risk reviewer confirms whether the series is suitable for the intended research or valuation purpose; this is not a data-rights decision.
5. The authorized owner records the decision, conditions, evidence hashes, reviewer identity and authenticated approval.
6. Engineering maps only approved decisions into versioned rights policy and automated tests. Changes to terms, provider, series, territory, purpose or user group trigger revalidation.

## 6. Current NEXORA disposition

- No independent reviewer has been assigned in this workstream.
- No exact production provider/dataset/series has been approved.
- The OECD-like identifiers and terms references in test fixtures are synthetic test values and are not legal evidence or a conclusion about OECD licensing.
- The current PublicSeriesRightsManifest fields and third_party_rights_verified flag are not a cryptographically authenticated reviewer attestation.
- No live provider ingestion, customer display, redistribution, external-AI processing or production storage is approved.
- Keep all contract tests synthetic. Do not add credentials or ingest real provider data while this review is outstanding.

## 7. Preliminary exact-series public terms evidence — accessed 2026-12-30

This section records public-source evidence to make the review concrete. It is an engineering evidence summary, not a legal opinion, not a captured/licensed terms archive, and not approval for any NEXORA use. The reviewer must verify the live terms, dataset/indicator metadata and intended uses independently.

### 7.1 ECB — daily USD per EUR reference rate

- Provider / owner: European Central Bank (ECB) / ESCB statistics.
- Exact series: dataflow `EXR`, key `D.USD.EUR.SP00.A`; NEXORA endpoint `https://data-api.ecb.europa.eu/service/data/EXR/D.USD.EUR.SP00.A`.
- Public reuse baseline: the ESCB policy states that publicly available ESCB statistics may be reused free of charge if the source is quoted and statistics (including metadata) are not modified; the policy does not cover third-party data without prior permission.
- Exact source: https://www.ecb.europa.eu/stats/ecb_statistics/governance_and_quality_framework/html/usage_policy.en.html
- Series-specific use warning: ECB reference rates are published for information only; use for transaction purposes is strongly discouraged.
- Exact series page: https://www.ecb.europa.eu/stats/policy_and_exchange_rates/euro_reference_exchange_rates/html/index.en.html
- Required attribution candidate: `Source: ECB statistics.`
- NEXORA restriction: research/reference use only. It must not be used as an executable bid/ask, transaction price, broker quote or live trading price.
- Pending reviewer decisions: whether NEXORA's normalization/transformations comply with the "not modified" condition; permitted persistence/caching, internal/customer display, redistribution/API access, external-AI processing and backups.

### 7.2 Eurostat — Germany HICP annual rate of change, all items

- Provider / owner: Eurostat / European Commission.
- Exact dataset: `prc_hicp_minr`; DOI: `10.2908/prc_hicp_minr`.
- Exact selection: `geo=DE`, `unit=RCH_A`, `coicop18=TOTAL`; monthly frequency.
- Official dataset page: https://ec.europa.eu/eurostat/databrowser/view/prc_hicp_minr/default/table
- General reuse baseline: Eurostat states that reuse of its statistical data, metadata and publications for commercial or non-commercial purposes is authorised with source acknowledgement. It identifies exceptions, including third-party-owned data and certain data for countries outside the EU/EFTA/acceding/candidate group. It also requires changes to be clearly stated.
- Exact terms page: https://ec.europa.eu/eurostat/help/copyright-notice
- Required citation candidate: `Source: Eurostat, dataset DOI 10.2908/prc_hicp_minr, accessed 2026-12-30.`
- Preliminary scope note: Germany is an EU Member State, so the general geographic exception for non-EU countries does not appear to apply to this selected geography. The exact dataset metadata and any third-party ownership notice still require reviewer verification.
- Pending reviewer decisions: whether the exact selected series has any specific rights notice; permitted persistence/caching, internal/customer display, redistribution/API access, external-AI processing and backups.

### 7.3 World Bank — Germany GDP (current US$)

- Provider: World Bank, World Development Indicators (WDI).
- Exact indicator: `NY.GDP.MKTP.CD`; geography `DEU`; annual GDP in current US dollars.
- Indicator page: https://data.worldbank.org/indicator/NY.GDP.MKTP.CD?locations=DEU
- Indicator metadata glossary: https://databank.worldbank.org/metadataglossary/world-development-indicators/series/NY.GDP.MKTP.CD/
- Metadata source field: country official statistics / national statistical organizations and central banks; OECD National Accounts data files; World Bank staff estimates.
- Public terms baseline: the World Bank Data Catalog says CC BY 4.0 is the default for World Bank-produced datasets unless specifically labeled otherwise, but some third-party datasets/indicators may not be redistributed or reused without the original provider's consent or may carry additional terms.
- Exact terms: https://www.worldbank.org/ext/en/legal/terms-conditions/datasets
- The indicator page currently displays `CC BY-4.0`; the mixed upstream source metadata still requires review to confirm the applicable rights for the Germany series and its observations.
- Required attribution candidate: `The World Bank: World Development Indicators, GDP (current US$), data source as identified in indicator metadata.` Include the applicable terms URL and indicate changes; do not imply World Bank endorsement.
- Pending reviewer decisions: confirm the displayed CC BY 4.0 grant applies to the selected Germany series and upstream inputs; permitted persistence/caching, internal/customer display, redistribution/API access, external-AI processing and backups.

### 7.4 Common outstanding controls

No permission is inferred for external-AI processing, customer redistribution, sublicensing, long-term retention, backup retention or production ingestion merely from the public endpoint or the general reuse baseline. The review must make a separate decision for each use and territory, capture the exact terms/metadata versions and hashes, and identify an authorized independent reviewer.

FRED remains excluded. API-key possession or registration is not a licence determination.

## 8. Sign-off

| Function | Reviewer | Decision | Date | Authenticated reference |
|---|---|---|---|---|
| Data / Provenance | NOT ASSIGNED | PENDING | — | — |
| Security / Privacy | NOT ASSIGNED | PENDING | — | — |
| Legal / Compliance | NOT ASSIGNED | PENDING | — | — |
| Quant / Risk suitability | NOT ASSIGNED | PENDING | — | — |
| Product owner | PENDING | PENDING | — | — |

**Release rule:** Until the required independent sign-offs are recorded, rights status remains unapproved for production use. This packet prepares the review; it does not complete or substitute for it.


## 9. Engineering control gap and proposed authenticated gate — 2026-12-30

The current `PublicSeriesRightsManifest` is an immutable in-memory policy object, but its `decision` enum and `third_party_rights_verified` boolean are caller-supplied. They do not authenticate the reviewer, prove delegated authority, or prove that the reviewer signed the exact terms and metadata digests. The current gateway/store wrappers therefore provide a useful policy check, but **must not be treated as an authenticated independent approval control**.

A separate architecture decision record now specifies the required control:
[Authenticated Data Rights Gate ADR](../architecture/P4_AUTHENTICATED_DATA_RIGHTS_GATE_ADR_2026-12-30.md).

Proposed enforcement requires a detached Ed25519 signature over a canonical approval record, verified against a separately administered trust registry. The signed record must bind the exact provider/dataset/series, terms and metadata hashes, territory, reviewer authority, per-purpose permissions, storage/backup permissions, retention limits, validity, revalidation and revocation state. The verifier must be mandatory at fetch and persistence boundaries; missing or unverifiable attestations must deny.

**Implementation status:** PROPOSED — NOT IMPLEMENTED. No production trust key, reviewer attestation or independent approval exists. Synthetic ephemeral signing keys may be used for tests only. Until the verifier is implemented and independently reviewed, the existing manifest's approval fields remain non-authoritative metadata and all real-provider rights remain unapproved.
