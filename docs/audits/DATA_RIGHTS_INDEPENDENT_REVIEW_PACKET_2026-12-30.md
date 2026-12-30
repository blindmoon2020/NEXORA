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

## 7. Sign-off

| Function | Reviewer | Decision | Date | Authenticated reference |
|---|---|---|---|---|
| Data / Provenance | NOT ASSIGNED | PENDING | — | — |
| Security / Privacy | NOT ASSIGNED | PENDING | — | — |
| Legal / Compliance | NOT ASSIGNED | PENDING | — | — |
| Quant / Risk suitability | NOT ASSIGNED | PENDING | — | — |
| Product owner | PENDING | PENDING | — | — |

**Release rule:** Until the required independent sign-offs are recorded, rights status remains unapproved for production use. This packet prepares the review; it does not complete or substitute for it.
