# NEXORA — Seven Parallel Workstreams Delivery Plan
Version: 0.8.2 baseline / Phase 2 engineering branch
Date: 2026-12-07

## Reporting rule
The percentages below measure completion of the **software foundation / engineering package** for each workstream. They do not measure production readiness, regulatory compliance, customer deployment, or investment performance. A workstream is not production-ready until its external dependencies, independent tests and operational evidence are complete.

## Workstream status

| # | Workstream | Foundation progress estimate | Evidence already present | Phase 2 evidence added | Remaining critical gates |
|---|---|---:|---|---|---|
| 1 | Security P0 | 65% | OIDC/tenant contracts, approval contracts, egress gateway, storage contracts, CI/SAST/SBOM | Durable tenant-scoped SQLite approval nonce store; WSGI authentication boundary; API cross-tenant tests | Real IdP/JWKS, production signer/KMS, managed tenant store, encrypted DB/backups, append-only audit, independent penetration test |
| 2 | Data Gateway | 70% | Provider registry/router, candle gateway, freshness and provenance, quality inspection, SQLite candle store, macro/news ingestion | Strict type validation for provider, timestamps, intervals and observation types; regression tests | Licensed providers, entitlement enforcement, corporate actions/reference data, durable production store, vendor failover and operational monitoring |
| 3 | Quant Research + Portfolio | 70% | Research registration/hash, walk-forward/embargo, cost assumptions, PBO/DSR, risk allocation, profiles, optimizer and stress scenarios | Strict validation for stress thresholds and data quality; expanded negative-input tests | Point-in-time licensed datasets, independent quant replication, transaction-cost calibration, liquidity/correlation regimes, crisis validation and model governance |
| 4 | AI Intelligence | 60% | Specialist provider contracts, model registry, multi-model orchestration, classification policy, egress authorization and safe error diagnostics | Mandatory correlation ID before external model call; audit attribution regression test | Real provider adapters, vendor DPA/retention verification, model evaluation, correlated-evidence analysis, prompt-injection testing, cost/latency budgets and fallback controls |
| 5 | Paper Execution + Reconciliation | 65% | Risk-gated workflow, paper ledger, fills, accounting ledger, reconciliation, approval contracts and live-mode rejection | Durable replay store for approval nonces; persistence/replay tests | Atomic approval/order transaction, production signature service, multi-currency accounting, corporate actions, reconciliation breaks workflow, disaster recovery and broker-free operational drills |
| 6 | Web + API | 60% | Persian RTL responsive static workspace, six functional navigation sections, accessible shell and local assets | Minimal WSGI API boundary with bearer auth, tenant membership resolution, safe health endpoint, cross-tenant rejection tests and local Risk Gate simulation | Production ASGI/WSGI deployment, real OIDC/JWKS, CSRF/CORS/rate limits, CSP/TLS, role-based screens, API contracts for product services, accessibility and browser E2E tests |
| 7 | Controlled Pilot Readiness | 55% | Product charter, eight-stage roadmap, security runbook, data governance and paper-first policy | Acceptance and stop-condition matrix below | Named design partner, jurisdiction-specific legal review, licensed data, approved DPA, staging environment, independent security/quant review, customer consent and actual pilot evidence |

## Workstream 7 — controlled pilot acceptance gates

A limited pilot must remain paper-only and use synthetic or explicitly authorized data until all applicable approvals are documented.

### Entry criteria
- A named institutional design partner and signed pilot scope.
- Jurisdiction and service classification reviewed by qualified counsel for the launch market.
- Data-provider licences and redistribution/display permissions documented.
- DPA, retention, deletion, subprocessor and processing-location terms approved.
- OIDC, MFA, tenant isolation, least privilege and incident contacts verified.
- Staging environment isolated from production; no live broker credentials.
- Security and quantitative reviewers assigned independently of the implementation author.
- Customer suitability and loss-cap methodology approved before any portfolio output is presented as actionable.

### Required pilot test groups
1. Data: stale, missing, duplicated, reordered, conflicting, unlicensed and future-dated observations.
2. Identity: invalid/expired token, wrong issuer/audience, disabled membership, cross-tenant read/write.
3. AI egress: classification mismatch, missing consent/contract, audit outage, provider failure and prompt-injection payload.
4. Quant: walk-forward leakage, embargo boundary, survivorship bias, overfit parameters, fees, spread, slippage and financing.
5. Portfolio: concentration, currency/sector exposure, covariance instability, liquidity stress and customer loss ceiling.
6. Risk Gate: daily loss, drawdown, leverage, position/trade caps, missing baseline, kill switch and corrupted state.
7. Execution: approval missing/expired/replayed, decision mutation, duplicate order/fill, overfill, ledger restart and reconciliation break.
8. Operations: backup restore, key rotation/revocation, alerting, incident response, audit integrity and kill switch.

### Stop conditions
- Any cross-tenant data access or unauthorized egress.
- Any invalid/stale/unlicensed input silently entering a decision.
- Any Risk Gate bypass or live execution path reachable.
- Any approval replay, signature failure accepted, or decision hash mismatch accepted.
- Any unreconciled ledger/cash/position break without a controlled halt.
- Any material model disagreement hidden from the report.
- Any breach of customer suitability, loss ceiling, liquidity or mandate limits.
- Any missing audit evidence for a material decision.

### Success evidence
- All critical negative tests pass on the release candidate.
- Independent security review has no unresolved Critical/High findings.
- Independent quant review reproduces methodology and confirms no data leakage.
- Restore drill succeeds within the approved recovery objectives.
- Data lineage and decision-to-ledger trace can be reconstructed for every sample decision.
- Pilot sponsor signs off on limitations, operational controls and measured quality.
- No return/profitability claim is made from a limited paper pilot.

## Delivery sequence and parallelism

The seven workstreams may progress in parallel on isolated branches, but shared interfaces are merged only through reviewed pull requests. Security and Data Gateway are upstream gates for AI, Portfolio and Execution. Web/API consumes only approved service contracts. Pilot readiness is documentation and controlled-test preparation until external legal, data and customer prerequisites exist.

## Current release constraints
- Repository remains private and GitHub Free is the operating assumption.
- Do not store secrets, customer/KYC data or restricted data in GitHub or this development environment.
- External AI processing of non-public data remains disabled.
- Live trading and broker connectivity remain disabled.
- Phase 2 changes are not merged and are not production evidence until CI, review and independent validation complete.


## Progress evidence update — 2026-12-07

This update includes the engineering changes proposed in open PR #31 and open PR #32. These changes are **not yet merged into main**. Percentages are estimates of the software-foundation scope only; they do not represent production readiness, compliance, live customer deployment or investment performance.

| # | Workstream | Updated foundation estimate | Evidence included in the estimate | Critical items still open |
|---|---|---:|---|---|
| 1 | Security P0 | 82% | Identity/tenant boundary contracts, egress enforcement, approval verification contracts, PostgreSQL forced RLS, audit immutability and passing security workflow | Real OIDC/JWKS and MFA, production KMS/signatures, encrypted storage/backups, independent penetration test |
| 2 | Data Gateway | 85% | Strict provider/candle validation, freshness/provenance controls, partitioned PostgreSQL market observations, default-partition RLS and PostgreSQL integration test | Licensed providers, entitlement enforcement, reference data/corporate actions, provider failover and production operations |
| 3 | Quant Research + Portfolio | 78% | Registered research lineage, walk-forward/embargo, cost assumptions, PBO/DSR foundations, optimizer, scenarios, strict input validation and research-run persistence schema | Independent quant replication, licensed point-in-time datasets, calibrated costs and crisis/liquidity validation |
| 4 | AI Intelligence | 80% | Specialist orchestration, mandatory egress authorization, correlation IDs, model input/output hashes and disagreement metadata | Real provider adapters, vendor DPA/retention evidence, model evaluation, prompt-injection testing and production fallback/budget controls |
| 5 | Paper Execution + Reconciliation | 82% | Risk-gated paper workflow, approval/replay controls, durable SQLite foundations, PostgreSQL approval/order/fill schema, atomic approval-to-order service and DB state guards | Production signer/KMS, production multi-instance persistence, complete reconciliation/restore drills and independent operational review |
| 6 | Web + API | 65% | Responsive web shell, authenticated WSGI boundary, restrictive CSP/frame/cross-origin response headers, safe health/session endpoints, tenant authorization tests and local-only Risk Gate interaction | Production API deployment, business endpoints, real OIDC/JWKS, rate limits, CORS/CSRF/CSP policy, accessibility and browser E2E |
| 7 | Controlled Pilot Readiness | 58% | Pilot entry gates, stop conditions, test matrix, paper-only policy, competitor hypotheses and evidence-based acceptance framework | Named design partner, jurisdictional legal review, data licences, DPA, isolated staging and independent customer/security/quant signoff |

**Equal-weight average: 75.7% (reported as 76%).**

### Verified CI evidence on the PR #32 branch head
- Main test job: **287 passed, 8 skipped**.
- Optional portfolio optimizer: **6 passed**.
- Security Checks: **success**.
- PostgreSQL 16 integration: **success**, including ordered migrations 0001/0002, tenant RLS isolation, missing-context fail-closed behavior, market-data parent/default-partition isolation, tenant-scoped data entitlements, authenticated PostgreSQL entitlement resolver and append-only audit behavior.
- PR #31 CI and Security Checks: **success**.
- Latest PR #32 head: main CI, optimizer, Security Checks and PostgreSQL 16 integration all **success**.
- PR #30 is merged. PR #31 and PR #32 remain open and must not be represented as merged into main.

### 85% target rule
The 85% target remains the next engineering milestone. A workstream reaches it only after its code deliverables and negative-path tests are complete on the exact commit. Critical external dependencies are tracked separately and cannot be hidden to inflate the score. No workstream is labelled production-ready until its independent, legal, data-rights and operational gates are satisfied.


## Phase 4 engineering evidence — 2026-12-07
The following estimates include the Phase 4 runtime guardrails and entitlement-aware PostgreSQL market-data read path. They remain estimates of software foundation only.

| # | Workstream | Updated foundation estimate | New evidence included | Remaining critical gates |
|---|---|---:|---|---|
| 1 | Security P0 | 84% | Transaction-local statement/lock/idle timeouts; bounded PostgreSQL pool; TLS verify-full default; MFA freshness enforcement; security workflow passed | Production IdP/tenant directory, KMS and signed approvals, encrypted backups, independent penetration test |
| 2 | Data Gateway | 87% | Tenant-scoped PostgreSQL keyset reads; active provider/instrument/purpose entitlement and retention checks; accepted-only data; Decimal preservation; matching composite index; real PostgreSQL RLS integration | Licensed provider contracts, territory/redistribution legal evidence, reference data/corporate actions, representative load tests and partition automation |
| 3 | Quant Research + Portfolio | 78% | Existing research lineage, walk-forward/embargo, cost assumptions, optimizer and stress foundations | Independent quant replication, licensed point-in-time datasets, calibrated costs and crisis/liquidity validation |
| 4 | AI Intelligence | 80% | Specialist orchestration, egress controls, model evaluation and OIDC-backed service foundations | Live provider DPA/retention evidence, independently labeled evaluation corpus, prompt-injection red-team and drift/fallback operations |
| 5 | Paper Execution + Reconciliation | 85% | Atomic approval/order transaction tested on PostgreSQL; idempotent retry; rollback after forced insert failure; stale/future/naive MFA evidence rejection | Production approval signer/KMS, multi-instance production database, full reconciliation and restore drills |
| 6 | Web + API | 78% | Authenticated API boundary and restrictive response headers remain implemented | Production deployment, service endpoints, rate limits, CSRF/CORS, accessibility and browser E2E |
| 7 | Controlled Pilot Readiness | 58% | Pilot gates, stop conditions, legal/data requirements and paper-only policy documented | Named design partner, jurisdictional legal signoff, licensed data, DPA, staging and independent customer/security/quant acceptance |

**Equal-weight engineering-foundation average: 76.7%.** This score is not a production-readiness or regulatory-compliance score. Workstreams 6 and 7 remain below 85% because required product endpoints and external pilot evidence are not yet present.

### Exact CI evidence on code head `383acf57fd5cf389d07994d5271cfc641b8f688f`
- NEXORA CI: **309 passed, 12 skipped**.
- Optional portfolio optimizer: **6 passed**.
- NEXORA Security Checks: **success**.
- PostgreSQL 16 integration: **success**, including migrations 0001–0003, tenant RLS, real paper-order approval consumption/idempotency/rollback, accepted-only market reads, entitlement-purpose enforcement and keyset pagination index.
- OIDC/JWKS verification: **success**.
- This is an isolated ephemeral CI database and test suite, not a representative production load test or independent third-party audit.

### Phase 4 code scope
- PostgreSQL transaction-local resource budgets and secure pool defaults.
- Fresh MFA evidence enforcement for new paper-order actions, while exact idempotent retries remain safe.
- Tenant-authorized, entitlement-aware keyset pagination for accepted market observations.
- Decimal-preserving financial data records and migration 0003 composite index.
- Unit and real PostgreSQL integration tests for the above controls.


## Phase 5 API delivery evidence — 2026-12-07
The market-data display endpoint is now implemented and exercised end-to-end against PostgreSQL using the non-owner runtime role.

| # | Workstream | Updated foundation estimate | New evidence included | Remaining critical gates |
|---|---|---:|---|---|
| 1 | Security P0 | 84% | Transaction-local resource budgets, bounded pool, TLS verify-full default, MFA freshness and successful security workflow | Production IdP/tenant directory, KMS approval signer, encrypted backups, independent penetration test |
| 2 | Data Gateway | 87% | Entitlement-aware PostgreSQL reads, provider/instrument/purpose/retention checks, accepted-only records, Decimal preservation and keyset index | Licensed provider contracts, legal territory/redistribution evidence, reference data/corporate actions, representative load tests and partition automation |
| 3 | Quant Research + Portfolio | 78% | Research lineage, walk-forward/embargo, cost assumptions, optimizer and stress foundations | Independent quant replication, licensed point-in-time datasets, calibrated costs and crisis/liquidity validation |
| 4 | AI Intelligence | 80% | Specialist orchestration, egress controls, model evaluation and OIDC adapter | Live provider DPA/retention evidence, independently labeled evaluation corpus, prompt-injection red-team and drift/fallback operations |
| 5 | Paper Execution + Reconciliation | 85% | Atomic approval/order transaction tested on PostgreSQL, idempotent retry, rollback and MFA freshness enforcement | Production approval signer/KMS, production multi-instance database, full reconciliation and restore drills |
| 6 | Web + API | 72% | Configurable `GET /v1/market-data/observations` and read-only `GET /v1/portfolios`; tenant authentication, scoped RLS, display-specific licence checks, strict bounded query parsing, keyset pagination, Decimal-safe JSON and real PostgreSQL end-to-end tests | Production deployment, distributed rate limiting/tenant quotas, reverse proxy/TLS/HSTS, portfolio mutation/reporting APIs, browser E2E and accessibility |
| 7 | Controlled Pilot Readiness | 58% | Pilot gates, stop conditions, legal/data requirements and paper-only policy documented | Named design partner, jurisdictional legal signoff, licensed data, DPA, staging and independent customer/security/quant acceptance |

**Equal-weight engineering-foundation average: 78.6%.** This remains a software-foundation estimate, not production readiness, compliance or investment performance. The API endpoint covers licensed market-data display only; no portfolio mutation or trading endpoint is exposed.

### Exact CI evidence on code head `73ec45eb1c2d17eae098c47e079bb6e42c7c4e2a`
- NEXORA CI: **329 passed, 13 skipped**.
- Optional portfolio optimizer: **6 passed**.
- NEXORA Security Checks: **success**.
- PostgreSQL 16 integration: **success**, including migrations 0001–0004, tenant RLS, approval/order atomicity, entitlement enforcement, market-data display API and tenant-isolated portfolio API with keyset indexes.
- OIDC/JWKS verification: **success**.
- These tests use an ephemeral CI database and do not establish production-scale throughput, uptime or regulatory compliance.


### Portfolio SQL read path
`src/nexora/portfolio/postgres_store.py` adds tenant-scoped portfolio summary reads using `(updated_at, portfolio_id)` keyset pagination, a hard 100-row page cap and `portfolio:read` scope. Migration `0004_portfolio_keyset_index.sql` matches the access pattern. The API intentionally returns no mandate, positions or write operations. Real PostgreSQL integration validates RLS and API response isolation.
