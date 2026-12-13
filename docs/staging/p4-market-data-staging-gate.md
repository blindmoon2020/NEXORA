# P4 — Market Data and Staging Readiness Gate

**Status date:** 2026-12-13  
**Decision:** NOT READY for real-market-data Staging acceptance.

## Verified engineering foundations

- DataGateway validates source identity, timestamp order, freshness, range, duplicates, and observation quality.
- Data entitlements are tenant-, provider-, territory-, instrument-, purpose-, and time-scoped.
- Storage, display, redistribution, external-AI use, and retention are separate rights.
- PostgreSQL market observations preserve Decimal values and use tenant-scoped reads.
- The system fails closed when a matching entitlement is absent or invalid.

## Open blockers

1. No commercial market-price data provider has been approved for client-facing NEXORA use.
2. Free official macro/statistical sources (Eurostat and ECB/ESCB statistics) are not a substitute for a licensed real-time or historical OHLCV feed.
3. No Staging market-price feed or provider credentials have been provisioned.
4. Instrument-master and market-calendar sources still require authoritative provenance and versioning.
5. External Quant sign-off remains outstanding; repository reference tests are not independent third-party validation.

## Staging admission rule

Staging may run synthetic fixtures for engineering tests, but synthetic records must be explicitly labelled and must not be used to claim market-data readiness, trading readiness, or performance. Real provider integration remains disabled until legal rights and operational controls are approved and a versioned entitlement record is loaded.

## Required evidence before acceptance

- Signed commercial or official open-reuse rights covering the exact dataset and intended use.
- Provider/series/instrument/territory/purpose and retention scope.
- Source timestamps, timezone, session calendar, correction and corporate-action semantics.
- Instrument-master provenance, mapping version, and effective dates.
- Data-quality and reconciliation results against an independent source.
- Provider outage, rate-limit, stale-data, duplicate, out-of-order, and correction tests.
- External Quant review of model outputs using the same immutable dataset snapshot.
- Security, Risk, Data Governance, and Operations approval records.

**No real market data has been connected or represented as verified by this readiness record.**
