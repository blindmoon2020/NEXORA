# Data Gateway, Entitlement and Reference Data Review — 2026-12-14

**Scope:** 12 data source modules and 10 focused test files inspected on main after PR #243, #244 and #245 merged.
**Review type:** focused static file-by-file review with exact-head CI evidence for the remediation PRs. This is not a licensed vendor feed acceptance.
**Decision:** core data quality, licensing and temporal controls are fail-closed; actual licensed real-time vendor adapters and Staging data remain absent.

## File-by-file results

| File | Result | Evidence / limitation |
|---|---|---|
| src/nexora/data/models.py | PASS — strict immutable Candle | Rejects bool/non-numeric/non-finite/overflowing OHLCV, invalid timestamps and impossible OHLC relationships. |
| src/nexora/data/gateway.py | PASS — source observations fail closed | Rejects empty, stale/future, out-of-range, duplicate, out-of-order and quality-rejected observations; never sorts or repairs. Low-level gateway does not itself enforce licence entitlements. |
| src/nexora/data/quality.py | PASS — non-mutating inspection | Detects duplicate/out-of-order bars, zero-range bars, gaps and extreme returns. Strict zero-range rejection may require a documented instrument-specific policy before use on markets where flat bars are legitimate. |
| src/nexora/data/https_transport.py | PASS — hardened transport | TLS certificate/hostname verification, host allowlist, proxy disabled, redirects rejected, bounded response size and JSON content type. PR #244 now rejects non-finite timeout values. |
| src/nexora/data/providers.py | PASS — explicit provider allowlist | No implicit vendor discovery; priority failover preserves provenance and rejects stale/future/mismatched quotes. PR #244 requires uppercase ASCII currency codes. No concrete institutional market-data vendor adapter is present in this module. |
| src/nexora/data/fx.py | PASS — conservative direct-pair conversion | Direct pairs only, ask-side conversion, freshness/spread/provider identity checks, no synthetic/default rate; missing providers fail closed. A reference/mid rate must not be misrepresented as bid/ask. |
| src/nexora/data/instruments.py | PASS — source-backed instrument readiness | Requires verified active venue/instrument, current source provenance, effective dates, calendar and order-size metadata. PR #245 enforces ISO-3166 alpha-2 venue country codes. |
| src/nexora/data/macro.py | PASS — point-in-time macro snapshots | Preserves publication/vintage and missing values; avoids future revisions; retry policy is bounded. Actual series ownership and provider licensing remain external gates. |
| src/nexora/data/news.py | PASS with source-governance gate | RSS/Atom parsing and event-risk gates reject malformed feeds, entity declarations, partial/unknown/expired calendars and missing sources. Calendar source authority and completeness must be externally established. |
| src/nexora/data/entitlements.py | PASS — tenant/provider/purpose rights | Checks territory, instrument, purpose, validity, storage, display, redistribution, external-AI and retention rights through authenticated PostgreSQL resolver. |
| src/nexora/data/postgres_store.py | PASS after PR #243 | Decimal-only market observation reads, keyset pagination, market-data scope, accepted-quality filter and entitlement checks. PR #243 added a tenant registry join and exact entitlement/tenant territory equality on every read. |
| src/nexora/data/sqlite_store.py | LEGACY / NOT FOR PRODUCTION | Local SQLite store has no tenant RLS or entitlement enforcement and uses INSERT OR IGNORE. Keep it restricted to local/test use; production data paths must use authenticated PostgreSQL services. |
| tests/test_data_gateway_security_probes.py | PASS — provider boundary tests | Covers empty/out-of-range/stale/future/duplicate/out-of-order data and pre-provider request validation. |
| tests/test_https_data_gateway_transport.py | PASS — TLS integration tests | Uses local TLS server; covers CA trust, hostname mismatch, redirects, content type, size limits and insecure contexts. PR #244 adds NaN/infinity timeout cases. |
| tests/test_provider_ai_integration.py | PASS — provider and AI boundary tests | Covers provider failover, quote validation, AI allowlist, audit-before-adapter, denied egress and adapter error redaction. |
| tests/test_postgres_market_store.py | PASS — query contract tests | Covers keyset pagination, Decimal preservation, scope, page limits and entitlement purpose; PR #243 adds explicit territory predicates. |
| tests/test_fx.py | PASS — FX boundaries | Covers ask-side conversion, stale/wide-spread fallback, missing provider, overflow, invalid pair and timestamp order. |
| tests/test_instruments.py | PASS — instrument readiness | Covers source provenance, stale/future/effective/expiry, lot size, duplicate venue symbols and PR #245 country-code cases. |
| tests/test_macro_data.py | PASS — point-in-time tests | Covers publication/vintage revision boundaries, explicit missing values and bounded retry behavior. |
| tests/test_news.py | PASS — calendar/feed security | Covers RSS/Atom parsing, DTD/entity rejection, size/source requirements, incomplete/expired calendars and high-impact event windows. |
| tests/test_phase6_market_data_numeric.py | PASS — numeric regression tests | Covers unrepresentable OHLCV, bools, duplicate order, gap detection, extreme returns and numeric overflow. |
| tests/test_data_entitlements.py | PASS — rights enforcement tests | Covers no-provider-call on denial, tenant/instrument/purpose/storage/retention rights and PostgreSQL resolver context. |

## Findings

1. **DATA-ENT-001 — High, production boundary:** raw DataGateway and SQLiteCandleStore are lower-level/local primitives, not complete tenant entitlement boundaries. Production callers must use EntitlementAwareDataGateway and authenticated PostgreSQL reads/writes. Do not expose the raw SQLite path to deployed services.
2. **DATA-SOURCE-002 — High, provider readiness:** the repository contains provider protocols and HTTPS transport but no verified commercial real-time global equities/futures/commodities vendor adapter. No source key, contract, feed health or vendor Staging data is evidenced.
3. **DATA-LICENCE-003 — High, legal provenance:** technical access to a free API is not a licence. ECB/ESCB and OECD are candidates only for bounded official statistics; per-series source ownership and rights must be recorded before activation. FRED is not approved for commercial client use/AI training absent written series-specific permission. Daily reference FX is not executable bid/ask.
4. **DATA-CALENDAR-004 — High, authoritative calendar:** event-risk code depends on a current, complete, authoritative calendar snapshot. Synthetic or self-declared COMPLETE coverage is not production evidence.
5. **DATA-QUALITY-005 — Medium, strictness policy:** zero-range bars are rejected. Validate whether a flat bar is invalid for each instrument/venue/timeframe rather than weakening the global gate without an approved policy.

## Remediation evidence

- PR #243 merged: a83eabedbd7913418a03d41083f9f00fa6aaeb07; tenant territory is enforced in the PostgreSQL market read authorization predicate. Exact-head core, Security, OIDC, PostgreSQL 16, PostgreSQL integration and Browser E2E checks succeeded.
- PR #244 merged: 42140a5e233b3b817b97236e0b073f90e7b10917; ASCII currency and finite HTTPS timeout validation. All seven exact-head workflows succeeded.
- PR #245 merged: 187aa4fbfba3d998488839dd142cac94aa23e09a; venue country-code validation. All seven exact-head workflows succeeded.

## Acceptance

- This review covers the listed 22 files only; it does not complete the 344-file Stage 6 inventory.
- No free source is activated by this review. Synthetic data remains test-only and must be visibly labelled.
- Priority 4 remains NOT ACCEPTED pending licensed provider selection, real Staging ingestion, independent Quant validation and authoritative calendar/source sign-off.
- Stage 6 remains open; 99% engineering acceptance is not established; Stage 7 remains blocked.
