# P3 and Core Investment Services — Implementation Plan

**Date:** 2026-12-30  
**Branch:** `feat/p3-service-boundaries-2026-12-30`  
**Status:** Engineering plan and source audit baseline; no production enablement  
**Primary repository:** `blindmoon2020/NEXORA`

## 1. Executive decision

Continue P3 in the isolated synthetic engineering lane already accepted by `docs/P3_SYNTHETIC_ENGINEERING_ACCEPTANCE_2026-12-26.md`. Do not reinterpret that acceptance as production suitability approval.

P2 Issue #337 remains OPEN / NOT ACCEPTED FOR PRODUCTION. Until independent P2 Security and qualified Legal/Compliance approval, production identity trust and operational evidence are accepted, the following remain disabled: real investor data, production suitability persistence, customer-facing suitability outcomes, live identity-provider onboarding, and suitability-driven portfolio or execution decisions.

The implementation sequence is:

1. P3 synthetic domain hardening and integration contract.
2. Data Gateway and data-rights/provenance boundary.
3. Portfolio construction and independent Risk Gate.
4. Paper Execution, reconciliation and accounting.
5. Dashboard/API integration with synthetic/test fixtures first.
6. Independent validation and acceptance per service; no stage is closed by code presence or green CI alone.

## 2. Current source inventory

### P3 Suitability

Existing modules:
- `src/nexora/suitability/governance.py`: immutable policy version metadata, policy selection, consent and evidence validation.
- `src/nexora/suitability/assessment.py`: fail-closed assessment orchestration and hard-false investment/allocation/execution authority flags.
- `src/nexora/suitability/contradictions.py`: evidence assertion conflict detection.
- `src/nexora/suitability/review.py`: human review, appeal and linked re-review state transitions.
- `src/nexora/suitability/audit_chain.py`: deterministic in-memory tenant-scoped SHA-256 linked events.

Existing tests:
- `tests/test_suitability_assessment.py`
- `tests/test_suitability_governance.py`
- `tests/test_suitability_lifecycle_integration.py`
- `tests/test_suitability_properties_and_audit.py`

Boundaries observed in source:
- Reviewer identity and role are caller-supplied metadata, not authenticated authority.
- Policy approval metadata is not a cryptographic signature or independent approval evidence.
- Audit events are in-memory and not durably anchored.
- No production API, durable P3 repository, customer data or downstream allocation/execution authority exists.
- Automated assessment can only block or open human review; it cannot approve investment recommendations or authorize execution.

### Data

Existing modules include:
- `src/nexora/data/gateway.py`, `quality.py`, `models.py`, `providers.py`
- `entitlements.py`, `public_series_rights.py`, `public_series_gateway.py`, `public_series_store.py`
- `temporal_integrity.py`, `postgres_store.py`, `sqlite_store.py`, `fx.py`, `macro.py`, `news.py`

Existing design strengths:
- Provider boundary validates timestamps, freshness and quality without silently sorting or repairing observations.
- Public-series access is gated by a versioned rights manifest, purpose, territory, validity and storage permissions.
- Temporal provenance records event/published/revision/received/ingested chronology and content digests.
- Missing/invalid rights or provenance fail closed.

Open validation:
- Rights evidence must be reviewed per exact dataset/series, territory, purpose and storage/display/redistribution/AI use.
- Provider authenticity, source licensing and execution-grade price suitability are not established by content hashes or public accessibility.
- Historical research FX and macro data must not be silently promoted to executable pricing.
- Independent Quant/Data review and provider contract tests are still required.

### Portfolio and Risk

Existing modules include:
- `src/nexora/portfolio/optimizer.py`, `factor_model.py`, `lookthrough.py`, `market_calendar.py`
- `multi_asset_risk.py`, `risk_budget.py`, `risk_allocation.py`, `scenarios.py`, `stress_engine.py`, `risk_gate.py`
- `src/nexora/risk/gate.py`, `models.py`, `evidence.py`, `postgres_state.py`, `sqlite_state.py`

Known review boundary from `docs/audits/PORTFOLIO_RISK_MODULE_REVIEW_2026-12-14.md`:
- The source review is static and is not independent Quant acceptance.
- Numerical stability of near-singular covariance/PSD checks requires independent adversarial cross-check.
- Factor loadings, calendars, FX conventions, stress severity and customer constraints need governed provenance and validation.
- Linear stress primitives do not model all nonlinear repricing, liquidity, market impact or path dependence.
- Independent Risk Gate must remain able to reject an optimizer proposal.

### Execution and Accounting

Existing modules include:
- `src/nexora/execution/orders.py`, `policy.py`, `workflow.py`, `accounting.py`, `reconcile.py`
- `postgres_store.py`, `postgres_approval.py`, `postgres_outbox.py`, `postgres_reconciliation.py`
- `sqlite_ledger.py`, `sqlite_accounting.py`

This is a Paper Execution / reconciliation path. Before acceptance, verify atomic transaction boundaries, idempotency, tenant scope, immutable fill evidence, outbox/inbox replay, duplicate suppression, fee/FX calculations, ledger balance, correction handling and reconciliation breaks. Live trading remains disabled.

### Dashboard

Current web assets:
- `web/index.html`
- `web/app.js`
- `web/styles.css`
- `tests/test_web_dashboard.py`

The dashboard must not be treated as production-ready solely because the visual prototype or Browser E2E passes. API authentication, tenant-scoped authorization, server-derived portfolio/risk data, safe empty/error states, audit visibility and real API contract tests are separate acceptance requirements.

## 3. P3 work packages and acceptance criteria

### P3-A — Synthetic boundary hardening
- Preserve existing P3 domain behavior and exact policy/version binding.
- Add explicit contract tests that no assessment/review result can grant recommendation, allocation or execution authority.
- Add adversarial tests for cross-tenant references, duplicate/replayed event IDs, invalid event ordering, altered evidence snapshots and review-case mismatch.
- Keep fixtures synthetic and mark all sample IDs as synthetic.
- No policy thresholds or suitability scoring are invented.

Acceptance: focused tests pass; complete suite and security checks pass on exact PR head; no new authority path is introduced.

### P3-B — Service interface and persistence design
- Define repository interfaces for policy versions, consent events, evidence references, assessment results, review cases and audit events.
- Define transaction and concurrency requirements before implementing a production adapter.
- Require authenticated tenant/principal context from the P2 identity boundary; never accept tenant or reviewer authority solely from arbitrary request fields.
- Require append-only audit persistence, idempotency keys, optimistic version checks and replay-safe transitions.
- Keep production adapter disabled until P2 gate and data-protection review are accepted.

Acceptance: interface contracts and synthetic adapter tests pass; production adapter remains unavailable by default; no real investor data.

### P3-C — API and dashboard contract
- Read-only synthetic endpoints first.
- Explicit DTO schemas, request size limits, validation, stable reason codes and pagination.
- No raw evidence payloads in logs or audit events; return opaque references and minimal fields.
- Review/appeal mutation endpoints require authenticated role/scope and independent human authorization.
- Browser tests cover tenant mismatch, unauthorized review, revoked consent, stale evidence and safe error states.

Acceptance: synthetic contract tests and browser E2E pass; production routes are disabled until P2 approvals.

## 4. Core service implementation order

### Data Gateway
1. Freeze provider interfaces and normalized instrument/series identity.
2. Add fixture-driven contract tests for stale/future/duplicate/out-of-order/missing bars, source revision and timezone/market-calendar edge cases.
3. Add explicit data-rights manifest lifecycle and audit evidence.
4. Add FX alignment and multi-currency conversion tests with explicit quote/base convention.
5. Keep research, display and execution price purposes separate.

Acceptance: rights and temporal provenance validated for every series; independent Data/Quant review; no unsupported or stale observation reaches downstream services.

### Portfolio
1. Define canonical portfolio snapshot and valuation timestamp/currency.
2. Validate complete holdings, units, prices, FX and corporate-action inputs.
3. Cross-check optimizer output independently against constraints and numerical reference cases.
4. Test singular/near-singular covariance, ill-conditioning, scaling and PSD boundary behavior.
5. Validate factor, concentration, look-through and liquidity constraints.
6. Produce reproducible allocation proposals with source references and uncertainty.

Acceptance: deterministic reproducibility, independent numerical review and complete data provenance. An optimizer proposal is not an order.

### Risk
1. Define versioned risk policy inputs and explicit risk evidence.
2. Verify independent Risk Gate rejection is authoritative and cannot be bypassed by Portfolio/P3.
3. Test market, FX, rates, credit, concentration and liquidity stress scenarios.
4. Add stale/missing data and corrupted evidence rejection.
5. Verify durable state transitions, audit and tenant isolation on PostgreSQL 16.

Acceptance: independent Risk approval, adversarial bypass tests and reproducible evidence; no unapproved risk limits.

### Paper Execution and Accounting
1. Verify order intent and approval separation.
2. Enforce idempotent order submission and fill ingestion.
3. Verify atomic PostgreSQL transactions and Outbox/Inbox replay.
4. Reconcile positions, cash, realized/unrealized P&L, fees and FX conversions.
5. Preserve immutable correction/reversal evidence and quarantine breaks.
6. Test crash/restart, duplicate delivery, lease fencing and tenant isolation.

Acceptance: Paper-only end-to-end evidence, balanced ledger and no duplicate financial effect. Live execution remains disabled.

### Dashboard
1. Keep the approved design system and responsive layout stable.
2. Connect only to authenticated, tenant-scoped API contracts.
3. Add Portfolio, Risk Center, Investor Profile, Research/Data Provenance, Reports/Audit and user-management views.
4. Provide Persian and English first; expand localization only after translation review and layout tests.
5. Verify keyboard accessibility, loading/empty/error states, browser regression and mobile viewport behavior.

Acceptance: browser E2E against API-backed synthetic fixtures; no mock values presented as live portfolio data.

## 5. Cross-cutting engineering controls

- PostgreSQL 16 is the reference integration database.
- Tenant context must come from verified authentication, not client-controlled identifiers.
- External input validation and fail-closed behavior are mandatory.
- Every material state transition needs idempotency, audit evidence and replay tests.
- CI green is necessary but not sufficient; independent reviewers must sign off.
- No paid market-data/KMS/hosting dependency is introduced without owner approval.
- Do not change original AURORA repositories.
- Do not merge this work until exact-head CI and independent review are complete.

## 6. Immediate implementation sequence

1. Complete P3-A synthetic boundary hardening and source-level test gap review.
2. Produce P3-B service interface contract and transaction model.
3. Audit Data Gateway + rights/provenance contracts and fix only demonstrated defects.
4. Audit Portfolio/Risk numerical and bypass boundaries; add independent reference tests.
5. Audit Paper Execution/Accounting transaction/replay/reconciliation invariants.
6. Connect Dashboard to authenticated API in synthetic mode.
7. Update the master roadmap with exact commits, tests, artifacts and unresolved external gates.

## 7. Definition of done

A work package is complete only when:
- Its source diff has been reviewed.
- Unit, integration, regression and security tests relevant to the change pass on the exact final commit.
- Artifacts are inspected and integrity-verified where produced.
- Independent domain review is recorded for security, data rights, quantitative methods, risk and accounting.
- Documentation and roadmap point to the exact evidence.
- No production claim exceeds the evidence.
