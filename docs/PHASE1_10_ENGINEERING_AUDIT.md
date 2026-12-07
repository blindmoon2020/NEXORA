# NEXORA — Engineering Audit: Phases 1–10

**Audit baseline:** `main` after PR #41 merge  
**Baseline commit:** `d2775e4b9db1ff81ada094e0b366e748e8fe313d`  
**Audit date:** 2026-12-07  
**Status:** in progress; this document records verified repository evidence and open engineering gates. It is not a production certification.

## 1. Audit rules

A phase may be reported at 98% only when its scoped implementation, negative-path tests, integration tests, security checks, documentation and exact-head CI evidence are reproducible. External licensing, legal approval, live vendor credentials, KMS/HSM provisioning, staging operations and independent review are tracked separately and must never be disguised as completed software work.

A green unit-test workflow alone is insufficient. A code foundation score is not a production-readiness, regulatory-compliance or investment-performance score.

## 2. Phase lineage and repository evidence

| Phase | Main implementation lineage | Current repository evidence | Audit status |
|---|---|---|---|
| 1 — bootstrap and NEXORA-native core | PRs #1–#6; v0.1.0 bootstrap through v0.1.3 hardening | Data, Risk, Portfolio, paper execution, accounting and core schema modules are present | Requires file-by-file revalidation against current main; original local 47/47 result is not accepted as official CI evidence |
| 2 — seven workstreams and security/data hardening | PR #30 and earlier capability PRs #7–#24 | Workstream plan, identity/egress/approval contracts, API boundary and expanded validation tests | Implemented foundation; real IdP, durable production stores and external integrations remain open |
| 3 — PostgreSQL scale foundation | PRs #31–#32 | PostgreSQL core schema, tenant-scoped stores, RLS, keyset indexes and migration tests | Requires complete runtime-role and migration lifecycle acceptance |
| 4 — PostgreSQL runtime guardrails | PR #33 | Transaction-local timeouts, bounded pool and TLS-oriented DSN configuration | Code and integration evidence exist; actual deployment configuration remains unverified |
| 5 — entitlement-aware market-data API | PRs #34–#35 | Authenticated read endpoints, entitlement resolver, pagination and PostgreSQL stores | Code foundation present; live provider licensing and staging integration remain external |
| 6 — quantitative input validation | PR #36 | Strict research/cost/return validation and phase report | Historical exact-head CI evidence documented; current regression must be rerun after cross-phase changes |
| 7 — AI evaluation regression | PR #37 | Specialist evaluation policy and regression tests | Test foundation present; independent labeled corpus, prompt-injection red-team and provider governance remain open |
| 8 — API security and reliability | PR #39 | WSGI boundary, shared PostgreSQL quota backend, request bounds and browser tests | Merged; documentation was stale and is corrected in this branch |
| 9 — operational resilience | PR #40 | KMS/HSM contracts, atomic approval-to-paper-order transaction, kill switch, reconciliation and recovery evidence | Software foundation documented at 98%; staging, non-owner runtime grants, provider provisioning and witnessed restore remain open |
| 10 — point-in-time quantitative data validation | PR #41 | PIT snapshots, temporal controls, research manifests, costs, stress metrics and migration 0007 | Merged; 478 unit tests and 20 skips plus optimizer 6 passed on reviewed PR head; exact main CI/Security also passed after merge |

## 3. Verified cross-phase findings

### P0 — Workflow coverage
- `.github/workflows/oidc-verification.yml` was active but only triggered on phase3b through phase7 pushes.
- It did not trigger on `main`, Phase 8–10 or pull requests targeting `main`.
- Phase 11 adds main/current-phase push and main-targeted pull-request coverage. The new workflow run must pass before this remediation is accepted.

### P0 — PostgreSQL runtime-role evidence
- The existing PostgreSQL integration fixture creates a non-login, non-superuser, `NOBYPASSRLS` role.
- Its fixture grants `SELECT, INSERT, UPDATE, DELETE` across all tables, which is broader than an append-only runtime posture.
- The existing test suite checks several RLS cases, but there was no single dynamic assertion that every tenant-owned relation has both RLS enabled and forced and is not owned by the runtime role.
- Phase 11 adds a separate runtime-role acceptance suite with no DELETE grant, explicit non-owner / NOBYPASSRLS assertions and dynamic forced-RLS inventory. The PostgreSQL 16 workflow passed on Phase 11 head `7a44cd6de67adff258586faa22d729a9db16ec85`.

### P1 — Documentation drift
- Phase 8 documentation still stated that PR #39 had not been merged, although PR #39 is merged at `613eb3e077bbe7fcbb2c8efe734a8820dfc0a987`.
- Phase 10 documentation still stated PR #41 was open and unmerged, although it is merged at `d2775e4b9db1ff81ada094e0b366e748e8fe313d`.
- Phase 8 and Phase 10 status records are corrected in the Phase 11 branch.

### P0 — Paper order and accounting are not yet one end-to-end ledger
- The original Phase 1 source audit explicitly described itself as a static inspection, not a full line-by-line or runtime audit.
- `src/nexora/execution/accounting.py` contains deterministic accounting calculations and `src/nexora/execution/sqlite_accounting.py` persists accounting state/fills atomically in its own SQLite ledger.
- The active `PaperExecutionWorkflow` imports and writes only to `SQLitePaperLedger`; it creates the order but does not call `SQLiteAccountingLedger`. The paper accounting tests validate the accounting primitive separately, not the combined order → fill → cash/position accounting → reconciliation transaction.
- Phase 9's `PostgresPaperOrderStore` atomically consumes approval and creates a paper order, but the reviewed implementation does not establish a complete PostgreSQL fill/accounting/reconciliation transaction across the full paper workflow.
- This is a material engineering gap. Do not describe the current paper execution path as a fully integrated institutional accounting ledger. A dedicated remediation phase must bind fill idempotency, accounting snapshots, fees/FX, order state and reconciliation evidence in one durable transaction boundary, with rollback/restart/concurrency tests.

### P1 — CI evidence boundaries
- On the Phase 10 merge commit, NEXORA CI and Security Checks both completed successfully.
- PostgreSQL Integration and Browser E2E passed on the exact reviewed Phase 10 PR code head before merge. Their push triggers are not configured for main, so they were not rerun by the main push event.
- The OIDC workflow now runs on main, Phase 8–11 pushes and pull requests targeting main. It passed on Phase 11 head `7a44cd6de67adff258586faa22d729a9db16ec85`.

## 4. Additional Phase 1–5 audit findings

The Phase 1–5 code is present and has regression coverage, but historical source-review documents explicitly preserve several incomplete boundaries:

- **Data ingestion:** the provider-neutral gateway validates and preserves observations, but real provider authentication, exchange calendars, timezone/DST behavior, vendor failover, source quorum and licensed feeds remain unimplemented or deployment-dependent.
- **Paper accounting:** the standalone SQLite accounting ledger is not wired into the order/fill workflow as one atomic ledger (see P0 finding above).
- **Portfolio risk:** covariance and stress primitives have tests, but representative institutional data, numerical conditioning at scale, multi-asset constraints and independent model validation remain open.
- **API/product:** the current WSGI surface is intentionally read-only; the dashboard is a prototype, not a deployed institutional application.
- **Identity/approval:** cryptographic and PostgreSQL contracts exist, but real IdP/JWKS, production signer, runtime IAM and staging identities are not provisioned.

## 5. Cross-cutting acceptance gaps

| Domain | Implemented evidence | Remaining acceptance gates |
|---|---|---|
| Security / Identity | Authentication boundary, JWT/JWKS verifier, egress gate, approval evidence, security CI | Live IdP and tenant directory, role/MFA policy, independent penetration test, KMS/HSM and secret provisioning |
| Data Gateway | Provider contracts, quality checks, entitlements, PostgreSQL persistence, PIT primitives | Licensed feeds, reference/security master, corporate actions from vendors, failover and freshness monitoring |
| Quant / Portfolio | Registration, walk-forward/embargo, PBO/DSR, PIT snapshots, cost and stress primitives | Independent replication, representative multi-asset data, calibrated venue costs, crisis/liquidity validation and optimizer robustness review |
| AI Intelligence | Specialist orchestration, egress controls and evaluation contracts | Real provider review, DPA/retention evidence, labeled evaluation corpus, prompt-injection red-team, correlated-evidence and drift/fallback review |
| Execution / Accounting | Paper workflow, authenticated approval, PostgreSQL atomic approval/order path, reconciliation contracts | Production KMS, staging kill-switch proof, multi-currency/settlement acceptance, recovery drills; live mode remains disabled |
| Web / API | Read-only WSGI boundary, quota backend, prototype dashboard, browser tests | Production hosting/reverse proxy, full role views, API contracts, accessibility/localization and operational monitoring |
| Governance / Pilot | Audit lineage, data policy, workstream backlog and stop conditions | Legal/jurisdiction review, data rights, DPA, named design partner and independently accepted paper pilot |

## 6. Scoring decision

No new blanket 98% score is assigned to Phases 1–10 by this audit. Phase 9 and Phase 10 retain their documented **engineering-foundation estimates** only; external deployment and independent acceptance gates remain open. Phases 1–8 require per-phase evidence reconciliation before a defensible revised score can be published. Phase 11's five exact-head workflows passed; this does not retroactively certify Phases 1–10 at 98%.

The next audit pass must inspect each critical module and migration, map tests to safety requirements, identify untested branches and failure modes, and run the complete CI matrix on the exact resulting commit. Any score must cite the exact commit and test run.

## 7. Safety posture

- Paper execution only.
- Broker connectivity and live trading remain disabled.
- No profitability or investment-edge claim.
- No external customer data may be transmitted without approved contracts, consent and technical egress controls.
- No original AURORA repository is modified by this audit.
