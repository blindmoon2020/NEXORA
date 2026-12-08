# NEXORA — Data Entitlement and Licensing Controls v0.9.0

## Objective
NEXORA must not treat a technically accessible market-data feed as automatically licensed for storage, analysis, display, redistribution or external AI processing. Access rights are tenant-, provider-, instrument-, purpose-, territory- and time-scoped.

## Implemented foundation
- `db/postgresql/0002_data_entitlements.sql` defines tenant-scoped `data_entitlements` with provider, instrument scope, permitted purposes, storage/display/redistribution/external-AI flags, territory, validity window, retention limit, agreement hash and status.
- The entitlement table is protected by forced tenant Row-Level Security.
- Migration `0008_entitlement_territory_retention.sql` adds the authoritative tenant territory field and makes `retention_until` NOT NULL. The resolver joins the tenant registry and requires exact equality between tenant territory and licence territory; missing tenant territory fails closed.
- The Python entitlement model requires a normalized ISO-3166 alpha-2 territory and a finite retention deadline strictly after `valid_from` and no later than `valid_until`.
- `src/nexora/data/entitlements.py` defines strict entitlement value objects, fail-closed authorization and `EntitlementAwareDataGateway`.
- Provider fetch is not invoked when no matching entitlement exists or tenant/provider/instrument/purpose/time/storage rights do not match.
- External-AI use requires an explicit external-AI entitlement in addition to the independent Data Egress Gateway authorization.

## Purpose model
- `research`: internal quantitative or qualitative research.
- `portfolio_analysis`: analysis for an authorized tenant portfolio.
- `display`: showing licensed observations or derived information to permitted users.
- `redistribution`: onward transfer to another party; default denied.
- `external_ai`: sending permitted data to an external AI provider; requires a separate explicit right and Egress Gateway approval.

## Fail-closed rules
1. No matching entitlement means deny.
2. Suspended, expired or revoked entitlement means deny.
3. Wrong tenant, provider or instrument means deny.
4. Purpose absent from the licence means deny.
5. Storage without storage permission means deny.
6. Display, redistribution and external-AI use each require their own explicit permission.
7. A missing retention deadline is invalid; storage at or after the explicit retention deadline is denied.
8. A tenant without an authoritative territory, or an entitlement whose territory differs from the tenant registry, is denied.
9. The agreement is referenced by a SHA-256 hash; the actual contract remains in controlled legal storage, not in this source repository.

## Integration status and remaining work
The Python policy is an enforceable service boundary when callers use `EntitlementAwareDataGateway`; existing raw `DataGateway` remains a low-level adapter for controlled tests and ingestion internals. Production services must use the entitlement-aware wrapper. The PostgreSQL-backed resolver now authenticates the tenant, enforces `market_data:read`, queries only matching provider/instrument/purpose/storage rights under RLS, and has passed an isolated PostgreSQL 16 integration test. Contract-document workflow, vendor licence evidence, automated expiry/renewal alerts and jurisdiction-specific redistribution review remain open. No vendor licence is assumed to exist merely because an adapter is configured.


## Migration 0008 rollout requirements

- Existing entitlement rows with NULL retention deadlines cause migration 0008 to stop with an explicit exception. Operators must obtain the contract-backed retention deadline and remediate those rows before retrying; no date is guessed or backfilled.
- Existing tenants may have NULL territory after the migration. They remain unable to resolve entitlements until an authorized administrator provisions the tenant's actual legal/contract territory.
- Entitlement territory must match the tenant registry territory exactly. A client-supplied territory is never trusted.
- PostgreSQL integration tests exercise the migration, tenant-territory join, forced RLS context, and explicit retention deadlines.

## Mandatory tenant territory — migration 0011

Migration `0011_tenant_territory_required.sql` changes the tenant registry territory from fail-closed optional provisioning to a required database field. The migration stops if any existing tenant lacks a territory; operators must provision each value from approved legal/contract evidence before retrying. No territory is inferred or defaulted. Entitlement resolution still requires exact equality between tenant territory and licence territory.

## Verified implementation and acceptance — PR #67

- PR #67 merged as `50cb560bcaa6e45d5ba8ad47b51e69f9b00844c8`.
- Exact PR head: `70846417089ff0c2a85e3486e3534193863702f5`.
- NEXORA CI: 597 passed, 36 skipped.
- NEXORA Security, PostgreSQL Integration, Browser E2E and OIDC/JWT: all successful on the exact PR head.
- PostgreSQL integration exercises tenant territory matching, entitlement resolver context and mandatory retention.
- Migration 0011, merged in PR #70, makes tenant territory NOT NULL and blocks if existing tenants lack contract-backed territory. Migration 0011 exact-head PostgreSQL acceptance passed in PR #70.

Engineering implementation is assessed at 99%; independent legal/data-licensing review and vendor feed verification remain external gates.
