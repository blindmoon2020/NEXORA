# Priority 4 — Controlled Staging Real-Data Validation Plan

**Status:** Preparation only. No external market-data vendor, calendar provider, credentials, license, or Staging deployment has been configured or verified.
**Execution boundary:** Read-only market data and portfolio risk calculation only. Paper Trading remains the only execution mode. No live orders.

## 1. Purpose

Validate the full approved data-to-risk path against licensed, real market and FX observations in an isolated Staging environment. Synthetic CI fixtures remain useful for deterministic tests but are not a substitute for this validation.

## 2. Required approvals and inputs (hard gates)

Before connecting any provider, record and approve:

1. Data owner and Risk Policy owner.
2. Vendor/provider legal entity, product, entitlement and license scope (including derived-data and storage rights).
3. Supported instruments, venues, asset classes, currencies, sampling frequency and valuation cut-off.
4. Approved exchange-calendar provider, calendar identifiers, versioning and holiday/session semantics.
5. FX provider pair conventions, bid/ask semantics, event timestamps, receive timestamps and spread limits.
6. Instrument Master source, contract multipliers, tick/lot sizes, settlement and effective/expiry metadata.
7. Staging data residency, encryption, network allowlist, service identity, least-privilege permissions, secret rotation and audit retention.
8. Data minimization approval: no customer-identifying or restricted customer data in this test unless separately approved.

Missing license, provenance, provider identity, calendar version, or security approval is a hard stop. Do not substitute public web quotes or manually copied prices for a licensed test feed.

## 3. Environment separation

- Use a dedicated Staging environment and non-production credentials.
- Store secrets only in the approved secret manager / protected environment settings; never commit credentials, API keys, tokens, certificates or account identifiers.
- Restrict outbound network access to explicitly approved provider endpoints.
- Use read-only provider credentials wherever supported.
- Keep production and live-broker credentials absent from Staging.
- Record deployment image/commit SHA, dependency lock, configuration version, provider entitlement, and operator approvals.
- Do not enable execution adapters. If an order lifecycle is needed for downstream tests, use a separately isolated paper adapter.

## 4. Ingestion and provenance contract

For every price, return, FX quote, instrument record and calendar session, capture where applicable:

- immutable source/provider identifier and product/entitlement reference;
- instrument/pair identifier and quote convention;
- source event timestamp in UTC and receive timestamp in UTC;
- canonical portfolio valuation timestamp in UTC;
- calendar identifier and version;
- raw value and normalized value, with units and transformation;
- bid/ask/mid semantics, spread, precision and rounding policy;
- source correction/revision indicator and ingestion run identifier;
- validation outcome, rejection reason and content hash/audit reference.

Never silently forward-fill, interpolate, infer holidays, invert an FX pair, or synthesize a missing quote. Existing FX conversion currently accepts explicitly allowlisted direct pairs; inverse/cross-rate construction requires a separately approved and tested implementation.

## 5. Staging test scenarios

### A. Instrument and venue master
- valid, unknown, inactive, unverified, expired and future-effective instruments;
- missing or stale source provenance;
- incorrect venue timezone/calendar mapping;
- invalid contract multiplier, tick value, lot increment and minimum order size;
- symbol collisions across the same venue.

### B. Price and calendar data
- different market close times and holidays;
- daylight-saving transitions and leap-day boundaries;
- missing, duplicated, delayed, stale, future-dated, out-of-order and corrected observations;
- source timestamp regression and repeated source timestamp;
- calendar version changes and unexpected session additions/removals;
- cross-market valuation-grid mismatch.

### C. FX
- direct quote orientation and base/quote semantics;
- stale, future-dated, crossed, inverted, zero/negative and wide-spread quotes;
- provider identity mismatch, provider timeout and failover;
- missing pair and unavailable provider;
- rounding and conversion overflow;
- reconciliation of FX-adjusted asset returns against an independent calculation.

### D. End-to-end risk
- reconcile raw observations to normalized return panel and base-currency returns;
- independently recompute covariance, correlation, volatility and component contributions;
- factor, issuer, country, sector, currency and asset-class exposure aggregation;
- concentration breach and correlated-cluster breach;
- correlation breakdown and joint asset/FX stress;
- Risk Gate rejection for missing/stale/invalid inputs and policy breach;
- confirm no AI/optimizer path can bypass the independent Risk Gate.

## 6. Evidence and acceptance

Every test run must retain:
- exact code commit and deployment digest;
- provider, license and calendar versions;
- sanitized input manifest and source timestamps;
- expected versus observed values and numeric tolerances;
- passed/failed/skipped counts (skipped are not passes);
- rejection logs, audit IDs and reproducible test command;
- reviewer role, findings, severity and closure evidence.

Staging acceptance requires all supported instrument/currency combinations to pass, independent Quant sign-off, Data Owner and Risk Policy approval, and Security review with no unresolved critical/high findings. Any unapproved provider or untraceable input blocks acceptance.

## 7. Current implementation boundary

Implemented foundations include explicit Instrument Registry provenance fields, allowlisted direct-pair FX provider contracts, strict timestamp-aligned base-currency returns, and calendar-grid normalization. The calendar module consumes a caller-supplied approved valuation grid; it does not fetch or certify an exchange calendar itself.

Not yet demonstrated: licensed provider connection, provider entitlement, approved exchange-calendar feed, deployed Staging environment, real-data reconciliation, or independent external Quant review.

## 8. Go / no-go rule

**GO** only after all hard gates and test evidence above are approved and reproducible.

**NO-GO** if licensing, source lineage, freshness, calendar mapping, FX quote semantics, policy limits, tenant isolation or security approval is missing or ambiguous.

This plan does not authorize live trading or production deployment.
