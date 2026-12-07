# NEXORA Engineering Completion Program — Phases 8–12

Status date: 2026-12-07  
Baseline: main after PRs #34–#37  
Repository policy: private GitHub repository; GitHub Free-compatible workflows; no paid services assumed.

## Status and reporting rules

This document is the controlled delivery plan, not evidence that the phases are implemented. A phase is complete only after implementation, independent tests, security checks, documentation, and a reviewed PR are present. No progress percentage may be raised from planned work or documentation alone. External approvals must be reported as blockers, not simulated as completed engineering.

The seven workstream percentages remain the last evidenced estimates until new code and tests pass. Engineering foundation progress is distinct from production readiness, regulatory approval, customer acceptance, and investment performance.

## Phase 8 — API security and reliability

Scope:
- Tenant-aware request throttling with bounded memory and deterministic clock injection for tests; production multi-instance mode must use a shared durable backend and fail closed when unavailable.
- Per-tenant quotas, request-size limits, pagination ceilings, and safe 429 responses with Retry-After.
- Correlation IDs propagated to audit events and error responses; reject malformed caller-supplied IDs and avoid logging credentials or payload secrets.
- API contract tests for authentication, tenant isolation, quota exhaustion, backend failure, and retry behavior.
- Browser end-to-end and accessibility checks for supported user journeys.

Acceptance:
- Cross-tenant quota bypass tests fail closed.
- Concurrent requests cannot exceed configured limits.
- Multi-worker correctness is demonstrated against the shared backend before claiming distributed enforcement.
- 4xx/5xx responses disclose no secrets; rate-limit headers and retry semantics are deterministic.
- E2E and accessibility reports are attached to the PR.

## Phase 9 — security and paper-execution hardening

Scope:
- Production KMS/HSM signer adapter behind a strict protocol; key identifiers, rotation, revocation, signature verification, and fail-closed behavior.
- Atomic approval consumption and paper-order creation under PostgreSQL transactions; idempotency and replay safety.
- Encrypted backup/restore procedures, retention controls, and documented RPO/RTO.
- Reconciliation break states, operator workflow, immutable evidence, and safe halt behavior.
- Kill-switch and recovery tests.

Acceptance:
- No software-only or development signer is represented as production KMS.
- Invalid, revoked, stale, replayed, or mismatched signatures are rejected.
- Failure injection proves approval/order atomicity and safe rollback.
- Restore drill reproduces tenant-scoped data and integrity checks.
- Live trading and broker credentials remain disabled.

## Phase 10 — Quantitative and data validation

Scope:
- Point-in-time dataset snapshots and reproducible lineage.
- Tests for look-ahead bias, survivorship bias, stale/future data, duplicate revisions, and corporate-action handling.
- Walk-forward and out-of-sample evaluation with embargoes and pre-registered experiment configuration.
- Transaction costs including spread, commissions, slippage, financing, borrow and market impact where applicable.
- Liquidity, concentration, correlation instability, currency, sector, and crisis stress tests.
- Independent quantitative replication.

Acceptance:
- Every experiment records immutable dataset/configuration/code hashes.
- No leakage test is skipped for a supported strategy/data path.
- Results include costs and uncertainty; no unsupported return claim.
- Independent reviewer can reproduce the reported methodology and key results.

## Phase 11 — AI evaluation and governance

Scope:
- Versioned, labeled evaluation corpus with provenance and protected test split.
- Prompt-injection, tool misuse, data exfiltration, tenant-boundary, and unsafe-output red-team suites.
- Model disagreement, evidence quality, calibration, fallback, timeout, cost and latency evaluation.
- Drift monitoring and rollback criteria.
- Provider DPA, retention, training-use, region, subprocessor, and deletion verification.
- External AI egress remains denied for restricted data and disabled until approved controls exist.

Acceptance:
- Evaluation results are reproducible by model/provider/version and dataset hash.
- Critical injection and cross-tenant exfiltration tests pass.
- Fallback cannot bypass Risk Gate or human approval.
- Provider contractual controls are evidenced; unverified provider claims remain blockers.

## Phase 12 — Web/API and operational acceptance

Scope:
- Complete role-aware read surfaces and approved workflows without exposing unsupported write/trade actions.
- Browser E2E, keyboard navigation, accessibility checks, localization/RTL, and secure session behavior.
- Representative API and database load tests with declared workload, dataset size, concurrency, latency percentiles and error rates.
- Observability, alerting, incident response, operational runbooks and disaster-recovery rehearsal.
- Deployment/IaC review, TLS, secrets management, environment separation, least-privilege runtime roles, and supply-chain controls.

Acceptance:
- Load-test reports disclose test topology and limits; no scale claim without representative evidence.
- Critical accessibility and browser journeys pass.
- Incident and restore drills are completed and reviewed.
- No live execution route or credential is enabled.

## Required delivery workflow

For each phase:
1. Inspect current main and dependencies.
2. Implement in a dedicated branch.
3. Add unit, integration, security and regression tests.
4. Run CI, security, database integration and optional optimizer checks where relevant.
5. Record exact commit SHAs, test counts, skipped tests, and failure details.
6. Update architecture, changelog, workstream estimates and evidence report.
7. Open a PR; do not merge without explicit owner approval.

## External execution gates after engineering

The following cannot be completed by code changes alone: jurisdiction-specific legal advice and licensing; data-provider contracts and permitted use; signed DPA and subprocessor approval; production IdP/KMS/cloud/database accounts and operational ownership; independent penetration test and quantitative validation; named institutional design partner and signed pilot scope; customer suitability, consent and acceptance; controlled paper pilot and reconciliation evidence.

## Phase exit and overall completion

- 95% gate: every engineering workstream has objective acceptance evidence and no unresolved Critical/High engineering defect; externally blocked work is separately identified.
- 98% gate: all supported paths have independent regression/security/operational evidence, reproducible Quant and AI evaluation, restore and incident drills, and approved architecture records.
- Only after the 98% engineering gate, prepare the next execution roadmap for legal/vendor onboarding, staging, controlled paper pilot, customer acceptance and eventual independent live-trading authorization review. Passing this gate does not itself authorize live trading.
