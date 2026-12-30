# P3 and Core Investment Services — Source Audit

**Date:** 2026-12-30  
**Base reviewed:** `main` at `aec7392cd9d9d7de43ff2cbaa9e51ae52b884d77`  
**Review type:** targeted static source and test inspection; not an independent certification  
**Decision:** continue synthetic engineering; keep all production and live-execution gates closed

## 1. P3 Suitability

### Inspected
- `src/nexora/suitability/assessment.py`
- `governance.py`
- `review.py`
- `audit_chain.py`
- `contradictions.py`
- `tests/test_suitability_assessment.py`
- `tests/test_suitability_governance.py`
- `tests/test_suitability_lifecycle_integration.py`
- `tests/test_suitability_properties_and_audit.py`

### Strengths observed
- Exact policy ID/version and jurisdiction selection; no silent fallback.
- Consent bound to tenant, subject, purpose and policy version; revocation checks.
- Evidence provenance, verification, freshness and scope validation.
- Contradictions route to review rather than averaging or selecting a favorable assertion.
- Review/appeal/re-review are immutable state transitions with reviewer exclusion metadata.
- Assessment result validates its audit chain and exact tenant/aggregate/status/payload binding.
- Recommendation, allocation and execution authority fields are hard-false.

### Gaps / risks
- Approval and reviewer identities are descriptive caller-supplied metadata, not authenticated identities or proven entitlements.
- Audit chain is in-memory; no durable transaction, retention, external anchoring or trusted timestamp.
- No production API/DTO, authenticated queue, database repository, privacy/retention implementation or tenant authorization boundary.
- Current code cannot establish legal suitability, psychometric validity or suitable thresholds.

### Required next tests
- Property-based cross-tenant/replay tests across every P3 aggregate and event path.
- Verify all mutation functions reject reused event IDs and mismatched parent/case references.
- Contract tests for future repository adapter: optimistic concurrency, idempotency, append-only audit and atomic commit/rollback.
- Test that no DTO or event can contain raw evidence documents or unnecessary sensitive attributes.

**New defect found and patched on this branch:** `assess_suitability` previously allowed `max_evidence_age=None`, which disabled the stale-evidence check. The orchestrator now returns `BLOCKED_EVIDENCE_INVALID` with reason `evidence_freshness_policy_missing` when no explicit freshness limit is supplied, and rejects invalid negative/non-`timedelta` values. A regression test uses one-year-old synthetic evidence and verifies the blocked outcome and all authority flags remain false. Exact-head CI is pending; this patch is not yet accepted.

**Disposition:** synthetic P3 domain scope remains accepted under the prior exact-main acceptance record. Production P3 is not accepted.

## 2. Data Gateway

### Inspected
- `src/nexora/data/gateway.py`
- `quality.py`
- `public_series_gateway.py`
- `public_series_rights.py`
- `public_series_store.py`
- `temporal_integrity.py`
- `tests/test_data_gateway_security_probes.py`

### Strengths observed
- Rejects empty, out-of-range, stale and future observations.
- Preserves provider order and rejects duplicate/out-of-order observations instead of silently repairing them.
- Public series authorization is scoped to provider, dataset, series, territory, purpose, validity and storage permission.
- Temporal records validate event/published/revision/received/ingested chronology and content digest.

### Gaps / risks
- Content hashes prove byte consistency, not provider authenticity or source ownership.
- Every production series still needs a reviewed rights manifest for exact use, territory and permitted storage/display/redistribution/AI processing.
- Research FX/macro observations are not automatically execution-grade prices.
- Provider adapters need contract tests for pagination, rate limits, retries, schema drift, partial responses and provider outage behavior.

**Disposition:** core boundary exists; independent data-rights and Quant acceptance remains open.

## 3. Portfolio and Risk

### Inspected
- `src/nexora/portfolio/optimizer.py`
- `risk_gate.py`
- `multi_asset_risk.py`
- `risk_budget.py`
- `risk_allocation.py`
- `scenarios.py`
- `stress_engine.py`
- `src/nexora/risk/gate.py`
- `risk/postgres_state.py`
- `tests/test_portfolio_risk_gate.py`
- `tests/test_portfolio_execution.py`
- `tests/test_risk_state_store.py`

### Strengths observed
- Optimizer output is explicitly a human-review candidate, not an investment recommendation or execution instruction.
- Portfolio Risk Gate is separate from construction and sets execution authorization false.
- Data freshness, observation sufficiency, exposure dimensions and concentration controls are checked.
- Pre-trade Risk Gate rejects missing/stale state, kill-switch activation, invalid sizing inputs and risk-limit breaches.
- PostgreSQL risk-state store uses tenant transactions, scopes, optimistic versions, snapshot history and hash-linked audit.

### Gaps / risks
- Prior portfolio audit already records a numerical watch item: near-singular/ill-conditioned covariance and PSD tolerance require independent adversarial numerical cross-check.
- Factor loadings, calendars, FX conventions, stress severity and portfolio constraints require governed source provenance and expert approval.
- Risk policy values must be approved and versioned; test fixture thresholds are not production policy.
- Risk Gate state and policy changes require PostgreSQL 16 concurrency, rollback, replay, stale-state and tenant-isolation validation on exact current heads.

**Disposition:** useful research and control primitives exist; independent Quant/Risk approval and production policy provenance remain open.

## 4. Paper Execution and Accounting

### Inspected
- `src/nexora/execution/workflow.py`
- `orders.py`
- `policy.py`
- `accounting.py`
- `reconcile.py`
- `postgres_store.py`
- `postgres_approval.py`
- `postgres_outbox.py`
- `postgres_reconciliation.py`
- `tests/test_portfolio_execution.py`

### Strengths observed
- Workflow is documented as Paper-only and has no broker connectivity.
- Risk gate precedes paper submission; sensitive action approval is digest-bound.
- PostgreSQL outbox and reconciliation paths exist; reconciliation recomputes expected balances from fill facts and records break codes.
- Basic order/fill tests cover idempotent duplicate fill handling, overfill rejection and non-monotonic timestamps.

### Gaps / risks
- The focused unit test file is not sufficient to certify the full PostgreSQL transaction/recovery path.
- Need exact-head PG16 tests for concurrent duplicate submissions, replay after commit-before-ACK, rollback, lease fencing, fill idempotency, accounting FX/fees and immutable correction/reversal.
- Need ledger invariants for cash + positions + realized/unrealized P&L + fees, plus deterministic reconciliation break handling.
- No broker or live trading path is authorized.

**Disposition:** continue Paper-only. No live execution.

## 5. Dashboard

### Inspected
- `web/index.html`
- `web/app.js`
- `web/styles.css`
- `tests/test_web_dashboard.py`

### Strengths observed
- Persian RTL base layout, semantic main/heading structure, skip link and basic keyboard/accessibility checks.
- Local assets only in the inspected static page.
- UI clearly discloses no live prices and disabled live execution.
- Risk demonstration is local-only and explicitly does not create or transmit an order.

### Gaps / risks
- `web/app.js` contains local navigation and a local risk demo only; it has no API fetch or authenticated session integration.
- Portfolio/Risk cards must not display fixture values as real account data.
- API authentication, tenant-scoped server authorization, safe DTOs, CSRF/session protections, audit display and server-derived data are not yet integrated in this static app.
- Responsive, mobile, localization and browser E2E against a real authenticated synthetic API contract remain separate work.

**Disposition:** static prototype only; API-connected dashboard not accepted.

## 6. Ordered engineering backlog

| Order | Work package | First implementation/test target | Exit evidence |
|---:|---|---|---|
| 1 | P3 synthetic hardening | P3 replay, tenant-boundary, audit and DTO minimization tests | Exact-head CI + review |
| 2 | P3 repository contract | repository interfaces, transaction/version/idempotency contract | concurrency and rollback tests; P2 gate unchanged |
| 3 | Data Gateway | provider contract, rights manifest and temporal provenance regression | exact-series rights review + source integrity tests |
| 4 | Portfolio | numerical reference tests, near-singular covariance and optimizer post-checks | independent Quant report |
| 5 | Risk | independent gate bypass, policy version and PostgreSQL state concurrency tests | independent Risk approval |
| 6 | Paper Execution | duplicate/replay/crash/rollback and fill idempotency tests | PG16 evidence and zero duplicate financial effects |
| 7 | Accounting | ledger balance, FX/fee, reconciliation and correction tests | independent accounting review |
| 8 | Dashboard | authenticated synthetic API, tenant isolation and Browser E2E | API + browser artifacts and Security review |

## 7. Closure rule

This review is not a full line-by-line audit and does not close P3 production, Data, Portfolio, Risk, Execution, Accounting or Dashboard. A work package closes only after the exact source diff, focused and full CI, artifact integrity, independent domain review and roadmap evidence are recorded. No production data or live trading is enabled by this document.
