# NEXORA
## Institutional Portfolio Intelligence

**Evidence before opinion. Risk before return. Decisions with accountability.**

**Turn fragmented financial-market evidence into explainable, risk-aware, auditable investment decisions.**

NEXORA is a research-first, risk-centric, multi-asset portfolio intelligence platform being built for institutional investment teams, investment firms and funds. It connects governed market data, specialist research, investor suitability, portfolio construction, independent risk controls and decision-to-accounting audit trails in one coherent workflow.

> **Development status:** NEXORA v0.8.2 contains research, portfolio, data-governance and Stage 1 security foundations, portfolio and data-governance foundations. It is not a production-certified investment service. External identity/KYC, licensed market-data, AI-model, broker and production API services are not yet connected. The web dashboard remains a prototype. Paper trading is the default; live execution is disabled. No investment return or profitability is promised.

> **P4 Data Gateway update (2026-12-30):** PR #422 now contains read-only adapters for ECB SDMX-JSON, Eurostat JSON-stat 2.0 HICP and World Bank V2 GDP. The live smoke workflow passed on head `42b5219dff68a8e8020725f2d8c5fb976893dd91`: ECB 10 observations (latest 2026-12-29), Eurostat DE / RCH_A / TOTAL 35 observations (latest 2026-11), and World Bank DEU GDP 6 observations (latest 2025). Exact-head CI passed 1,360 tests; 187 skipped; provider contract suite 42/42; PostgreSQL 16 Data Gateway 1/1. This is technical connectivity/parser evidence only. PR #422 remains Draft/unmerged; series-level rights review and independent Security/Data review remain outstanding. FRED is excluded and no key was collected. See the [live smoke evidence](docs/data/PROVIDER_LIVE_SMOKE_2026-12-30.md), [provider adapter CI record](docs/data/PROVIDER_ADAPTER_CI_REMEDIATION_2026-12-30.md), and [exact-series Data Rights review packet](docs/audits/DATA_RIGHTS_INDEPENDENT_REVIEW_PACKET_2026-12-30.md), which remains prepared but not independently reviewed or approved.
>
> **Latest engineering gate (2026-12-20):** The Stage 6 recursive Git inventory now reconciles 384 tracked files: 383 audit targets excluding the matrix itself, with 0 missing and 0 stale paths. All 383 targets have a recorded review disposition (374 focused, 9 prior full reviews). This is file-inventory/disposition coverage only—not source-line coverage, independent certification, or 99% engineering acceptance. The exact-head PR #299 checks passed and the audit refresh was merged at `3660e5dfdf092588dc67f5e16deb2061213000f9`; post-merge main at `3660e5dfdf092588dc67f5e16deb2061213000f9` passed all five push workflows. Stage 6 remains **OPEN** until P1–P8 external and independent gates are evidenced, including production identity/revocation, approved suitability policy, licensed tradable OHLCV and independent Quant review, persistent Staging, KMS/HSM custody, off-database immutable audit anchoring, witnessed offsite restore with measured RPO/RTO, and independent Security/Risk/Database/Operations sign-off.
>
> **Stage 7 Paper execution:** PRs #291–#295 implemented the v1 four-topic Paper event contract, DB-local source validators, real PostgreSQL 16 success tests, cross-tenant forgery quarantine and event-specific crash/replay/idempotency tests. PR #298 tightened the persistent Worker tenant-context configuration: startup now fails closed unless a valid 32-byte-minimum key, key ID, subject matching the worker ID, and only the `outbox:worker` scope are configured. All seven exact-head PR #298 workflows passed; its post-merge main push workflows passed. The ephemeral TLS worker smoke and systemd unit syntax check pass, but **no persistent Linux systemd Staging host or persistent PostgreSQL Staging endpoint is provisioned**. The systemd unit must remain disabled until a disposable host, synthetic-only endpoint, approved host-specific credentials, monitoring/alerts, witnessed restore and independent approvals exist. Paper-only; live execution remains disabled.
>
> The latest base NEXORA CI suite reported **1,048 passed / 149 skipped**; skipped tests are not passed. Dedicated PostgreSQL Integration and PostgreSQL 16 workflows passed separately. No code-coverage percentage or 99% overall acceptance is claimed. See [Stage 6 closeout](docs/audits/STAGE6_IMPLEMENTATION_AUDIT_CLOSEOUT_2026-12-15.md), [Stage 6 focused disposition](docs/audits/STAGE6_105_FILE_FOCUSED_DISPOSITION_2026-12-15.md), [Stage 7 plan](docs/STAGE7_DECISION_PAPER_EXECUTION_ACCOUNTING_PLAN.md), [Stage 7 Paper event contract](docs/STAGE7_PAPER_EVENT_CONTRACT_V1.md), [Master Roadmap](docs/MASTER_ROADMAP_AND_ENGINEERING_COMPLETION.md), and [Stage 6 audit matrix](docs/audits/STAGE6_331_FILE_AUDIT_MATRIX.csv).
> **Engineering update (2026-12-22):** PR #323 is merged at 4f67efd0ea5686779896ff61e4717995f8493955. All six post-merge main workflows passed. The owner-provided Windows SeaweedFS 4.51 local S3 suite passed 14/14 (0 failures, 0 errors, 0 skipped); this is local integration evidence, not a remote cloud restore. PR #324 refreshed the independent Backup/Restore evidence report and merged at 1e3e6212132ef0519b6706d1ffac3c4d3ed9972f after 8/8 exact-head workflows passed. Stage 6 and Priority 8 remain OPEN; live execution remains disabled. See [Project Status and Completion Report](docs/PROJECT_STATUS_AND_COMPLETION_REPORT_2026-12-22.md), [Competitive Benchmark](docs/COMPETITIVE_BENCHMARK_INSTITUTIONAL_WEALTH_PLATFORMS_2026-12-22.md), and [Backup/Restore Review](docs/reports/backup-restore-disaster-recovery-independent-review-2026-12-22.md).

## Why NEXORA

Investment teams often work across fragmented data providers, research tools, risk systems, spreadsheets and operational workflows. NEXORA is designed to make the chain from evidence to decision more coherent and reviewable:

- **Evidence-first intelligence:** preserve source, timestamp, quality, entitlement, assumptions, uncertainty and conflicting observations.
- **Independent Risk Gate:** risk controls can reject an AI or portfolio recommendation; return targets cannot override suitability or risk limits.
- **Suitability-led portfolios:** consider risk capacity and tolerance, objectives, horizon, knowledge, experience and liquidity needs.
- **Governed specialist AI:** route bounded tasks to specialist models with privacy controls, lineage, evaluation, cost/latency budgets and human oversight.
- **Reproducible quantitative research:** pre-registration, point-in-time data, embargoed walk-forward validation, CSCV/PBO, Deflated Sharpe diagnostics and explicit transaction-cost assumptions.
- **Constrained portfolio research:** five visible mandate-aware profile archetypes, equal-risk-contribution allocation and optional minimum-variance optimization for authorized human review.
- **Decision-to-accounting traceability:** connect approvals, paper orders, fills, accounting, reconciliation and audit evidence.
- **Global by design:** architecture planned for Persian, English, Arabic, French, Russian, Turkish, Spanish, Italian, Japanese and Chinese.

## Product workflow

1. **Protect and authorize** — identity, tenant isolation, access controls and data-egress policy.
2. **Onboard responsibly** — KYC/KYB and jurisdiction-aware compliance controls where applicable.
3. **Understand the investor** — suitability, objectives, liquidity and risk profile.
4. **Govern the evidence** — licensed data ingestion, provenance, freshness, instrument metadata and quality.
5. **Research with controls** — specialist analytics, evidence governance, event-risk controls and reproducible research.
6. **Construct and challenge portfolios** — constraints, risk budgets, scenarios and independent Risk Gate.
7. **Approve and reconcile** — human approval, paper execution, accounting and audit.
8. **Explain and report** — institutional web/API/mobile experience and localization.

## Competitive strategy

NEXORA will benchmark leading capabilities across institutional portfolio platforms, investment-management systems, market-data and risk analytics, wealth reporting, advisor workflows and private-market platforms. It will learn from proven strengths rather than copy products wholesale.

Our differentiation hypotheses are:
- transparent, source-linked evidence and explicit data conflicts;
- correlation-aware multi-agent analysis rather than naive model voting;
- suitability as a hard portfolio constraint;
- an independent, explainable Risk Gate;
- reproducible research with realistic costs, PBO/DSR controls and honest negative results;
- end-to-end decision, execution and accounting auditability;
- regional-first delivery with a ten-language architecture.

These are product objectives to validate with customers and independent testing—not claims that NEXORA currently outperforms competitors. See [the competitive differentiation strategy](docs/COMPETITIVE_DIFFERENTIATION_STRATEGY_v0.5.9.md), the [named-platform competitive benchmark (2026-12-22)](docs/COMPETITIVE_BENCHMARK_INSTITUTIONAL_WEALTH_PLATFORMS_2026-12-22.md), and the [R2 Control Plane Adapter design](docs/architecture/r2-control-plane-adapter-design.md).

## Master roadmap and completion status

NEXORA maintains two related but separate roadmaps: **eight product/operational stages** and **eight engineering priorities**. Engineering completion does not mean legal approval, licensed data rights, customer readiness or production certification.

- [Master Roadmap and Engineering Completion Register](docs/MASTER_ROADMAP_AND_ENGINEERING_COMPLETION.md) — all eight product stages, all eight engineering priorities, acceptance criteria, remaining non-engineering work and governance.
- [Free and Paid Staging Blueprint](docs/STAGING_BLUEPRINT_FREE_AND_PAID.md) — zero-cost local/CI profile and future managed-cloud architecture.
- [Priority 8 Runtime & Security](docs/PRIORITY8_RUNTIME_SECURITY_PLAN.md) — forced RLS, runtime-role controls, managed signing, backup/restore and independent deployment gates.
- [Priority 7 Kill Switch & Human Approval](docs/PHASE7_KILL_SWITCH_HUMAN_APPROVAL_PLAN.md) — durable PostgreSQL order-admission interlock, approval controls and remaining dual-control gates.
- [Priority 7 Execution Path Audit](docs/PRIORITY7_EXECUTION_PATH_AUDIT_2026-12-09.md) — API entry-point inventory, PostgreSQL workflow controls, legacy SQLite isolation and remaining security acceptance gates.
- [Priority 7 PostgreSQL Approval Implementation Plan](docs/PRIORITY7_POSTGRES_APPROVAL_IMPLEMENTATION_PLAN.md) — signed-evidence persistence, revocation, atomic order admission and acceptance gates.
- [Issue #147 Portfolio-Bound Approval Remediation](docs/ISSUE147_PORTFOLIO_BOUND_APPROVAL_REMEDIATION_PLAN.md) — versioned tenant/portfolio/instrument approval subject, migration 0017 and PostgreSQL 16 regression acceptance.
- [Priority 6 Paper Execution & Reconciliation](docs/PHASE6_PAPER_EXECUTION_RECONCILIATION_PLAN.md) — PostgreSQL fill/accounting/outbox integration plan and acceptance tests.
- [Priority 4 Source Re-audit](docs/PRIORITY4_REAUDIT_2026-12-09.md) — source findings, factor-evidence hardening and remaining independent/staging gates.\n- [Priority 4 Engineering Acceptance Status](docs/PRIORITY4_ENGINEERING_ACCEPTANCE_STATUS_2026-12-09.md) — current Multi-Asset Risk evidence and blockers; Priority 4 is not yet accepted at 99%.
- [Priority 5 Concurrency and Crash Recovery Plan](docs/PHASE5_CONCURRENCY_CRASH_RECOVERY_PLAN.md) — implementation sequence, crash/race tests and exit criteria.
- [Free Data Access Policy](docs/FREE_DATA_ACCESS_POLICY.md) — zero-cost constraint, dataset entitlements and provider-neutral architecture.
- [Production Readiness Plan v0.5.9](docs/PRODUCTION_READINESS_PLAN_v0.5.9.md), [Eight-Stage Backlog v0.5.8](docs/EIGHT_STAGE_PRODUCTION_BACKLOG_v0.5.8.md), [Four-Source Transfer Audit v0.6.0](docs/FOUR_SOURCE_FILE_LEVEL_AUDIT_AND_TRANSFER_v0.6.0.md), and [Seven-Workstream Delivery Plan](docs/SEVEN_WORKSTREAMS_DELIVERY_PLAN_v0.8.2.md).
- [Authorized Free Data Source Assessment](docs/data/authorized-free-data-source-assessment.md) — current commercial reuse findings and data-provider admission rules.
- [Independent Quant Reference Validation](docs/quant/independent-reference-validation.md) — reproducible internal benchmarks and external sign-off gates.
- [P4 Market Data Staging Gate](docs/staging/p4-market-data-staging-gate.md) — explicit blockers before real-market-data Staging acceptance.
- [P5–P8 Final Verification](docs/audits/P5_P8_FINAL_VERIFICATION_2026-12-13.md) — tenant/runtime, paper execution, Risk Gate and backup/recovery operational blockers.
- [PostgreSQL Migration and RLS Sweep](docs/audits/POSTGRESQL_MIGRATION_RLS_SWEEP_2026-12-13.md) — static review of all 27 migrations and the remaining Staging role-grant boundary.

### Engineering priority status (updated 2026-12-10)

| Priority | Scope | Status |
|---:|---|---|
| 1 | Instrument Master | Foundation exists; final audit/acceptance remains |
| 2 | FX Conversion | Direct-pair foundations; inverse/cross-rate and independent benchmarks remain |
| 3 | Independent Risk State | PostgreSQL versioned store merged; runtime/recovery validation remains |
| 4 | Multi-Asset Portfolio Risk | Advanced internal tests merged; **not 99% accepted** pending free-data Staging and independent reviews |
| 5 | Concurrency and Crash Recovery | **Core engineering scope accepted** by merged PRs #114/#116 and recorded in PR #130: PostgreSQL 16.16 integration 8/8, abrupt worker-process crash/restart, lease reclaim and stale-token rejection; exact-head workflows passed. Remaining operational hardening is tracked under Priority 8: backup/restore, measured RPO/RTO, worker supervision and independent runtime/Security review |
| 6 | Paper Execution and Reconciliation | **PostgreSQL backend core accepted (PR #124, #133–#136, #138).** Covers atomic fill/accounting/outbox, accepted/partial/filled/cancelled/rejected states, idempotent consumer inbox, independent Decimal reconciliation, FX/fees, long/short crossing, cash/position/missing-fill breaks, tenant RLS, fill/cancel and fill/reject races, and concurrent lifecycle idempotency. PR #138 exact-head six workflows passed; full PostgreSQL integration showed 67 passing dots and PostgreSQL 16 outbox suite 9. Application orchestration moves to Priority 7; linked correction/reversal remains a separately gated accounting extension |
| 7 | Kill Switch and Human Approval | **Implementation and PR #151 remediation merged; exact-head CI passed; Priority 7 remains NOT accepted.** PR #148 binds approval to tenant/portfolio/instrument/risk digest/action scope; PR #151 removes a redundant trigger, aligns the PostgreSQL exception assertion with the authoritative guard, and adds different-idempotency-key replay rejection. Six exact-head workflows passed; PR UI also showed Portfolio Optimizer successful. Post-merge main CI, Security and OIDC passed. Remaining: independent Security/Risk/Database review, deployed gateway/runtime-role probes, external deployment inventory and operational Worker/composition design. Paper-only; no Live Trading |
| 8 | Runtime and Security | Foundations exist; production operations and independent security assurance remain |

### Latest verified engineering evidence (updated 2026-12-10)

- PR #110 merged: factor-evidence integrity checks in the independent Portfolio Risk Gate; exact-head NEXORA CI **830 passed, 53 skipped**, with all five required workflows successful.
- PR #114/#116 and PR #130: Priority 5 defined PostgreSQL concurrency/crash-recovery core accepted; backup/restore, measured RPO/RTO and independent runtime/Security review remain Priority 8 gates.
- PR #124: PostgreSQL paper-fill/accounting transaction emits its outbox event atomically.
- PR #133: migration 0014, append-only accepted/cancel/reject lifecycle, lifecycle outbox, consumer inbox and Decimal reconciliation.
- PR #134: multi-fill weighted-average/realized-P&L known answer and independent-connection fill/cancel race.
- PR #135: non-identity FX/fee reconciliation, missing-accounting-fill detection and tenant RLS evidence.
- PR #136: explicit pending → accepted → partial/filled/cancelled/rejected lifecycle coverage and migration 0015.
- PR #138: short-to-long crossing reconciliation, position-only breaks, fill/reject race and concurrent same-key lifecycle idempotency/conflict tests. Exact-head full PostgreSQL integration displayed **67 passing dots**; all six required workflows passed.
- PR #140: Priority 7 independent-connection concurrency tests for kill-switch generation CAS, halt/order admission linearizability and approval single-use consumption. Exact-head full PostgreSQL integration displayed **70 passing dots**; all six required workflows passed.
- On PR #136 exact head, all six required workflows succeeded: NEXORA CI, PostgreSQL 16 Integration, NEXORA PostgreSQL Integration, Security Checks, Browser E2E and OIDC/JWT. PostgreSQL integration emitted 62 passing dots; the PostgreSQL 16 outbox suite emitted 9 passing dots. These are engineering test results, not production certification.

### Free-data and production boundary

Current development must use zero-cost data access only. Free access is not automatically permission for commercial use, customer display, redistribution, caching or AI processing. If dataset rights are unclear, mark it unapproved and use deterministic synthetic fixtures for engineering tests. Synthetic data must never be represented as real market evidence. No paid API or GitHub upgrade is assumed.

Paper Trading remains the only execution mode. Live execution is disabled.

## Languages

The platform architecture is required to support:

| Language | Locale | Layout |
|---|---|---|
| فارسی | `fa-IR` | RTL |
| English | `en` | LTR |
| العربية | `ar` | RTL |
| Français | `fr` | LTR |
| Русский | `ru` | LTR |
| Türkçe | `tr` | LTR |
| Español | `es` | LTR |
| Italiano | `it` | LTR |
| 日本語 | `ja` | LTR |
| 中文 | `zh-Hans` / `zh-Hant` | LTR |

Localization includes more than translated menus: dates, numbers, currencies, calendars, fonts, search, charts, PDFs, accessibility, RTL/LTR behavior and specialist-reviewed financial/legal terminology. Chinese simplified and traditional variants must be configurable. Locale support does not imply that every translation is already complete.

## Who we are building for

**Initial design-partner focus:** small and medium-sized investment firms and funds in the Middle East, followed by a controlled expansion toward Europe subject to jurisdiction-specific legal, data and operational review.

We are looking for institutional design partners willing to participate in a limited, paper-only pilot. The pilot will assess data quality, suitability, risk controls, explainability, security, operational reliability and workflow value. No customer assets will be traded live as part of this development-stage pilot.

## Roadmap principles

- Security and customer-data protection first.
- Risk management before return optimization.
- AI may recommend; the independent Risk Gate may reject.
- Sensitive actions require authenticated human approval.
- Paper trading is the default; live execution remains disabled until independent approval.
- No unsupported profitability, performance or regulatory-compliance claims.
- Original AURORA repositories remain separate and unchanged; NEXORA is the product source of truth.
- Material decisions must be auditable and reproducible.

## Current status

- Product version: **0.8.2** (PR #23 merged; see changelog for scope and limitations).
- Four-source capability-file review and selective transfer are closed in PR #21. Post-merge CI run #47643836393 passed: 165 base tests passed, 2 optional tests skipped in the base job, and 6 optimizer tests passed in the optional job.
- Instrument registry, RSS/Atom parser, event-risk gate, ERC allocation, five profile assessment, optional constrained optimizer and overfitting diagnostics are implemented in main.
- External identity/KYC, licensed data, AI providers, broker and production API services are not connected.
- The dashboard remains a prototype; live execution is disabled.
- Test counts are published only against the exact successful GitHub Actions run and commit; no unverified test result is claimed here.

## Repository map

- `src/nexora/` — NEXORA application packages.
- `tests/` — automated tests.
- `docs/` — architecture, audit, governance, production readiness and release records.
- `education/` — only approved/finalized education material mirrored from AURORA-CEO under its separate governance process.

## Build and test

Requires Python 3.10+.

```bash
python -m pip install -e ".[dev]"
pytest
```

The optional constrained optimizer can be installed with:

```bash
python -m pip install -e ".[dev,portfolio]"
pytest tests/test_portfolio_optimizer.py
```

## Customer and contributor engagement

Institutional investment firms and funds interested in a controlled design-partner discussion can open a GitHub Discussion/Issue describing their workflow, asset coverage, data constraints, reporting needs and security requirements. Do not post confidential customer data, credentials, personal information or account identifiers in public issues.

## Disclaimer

NEXORA is a software development project and decision-support platform in development. It is not a guarantee of investment performance, a substitute for regulated professional advice, or authorization to execute transactions. Availability, regulatory status, data rights and investment suitability must be assessed for each jurisdiction and use case.


## 2026-12-10 — PR #153 runtime composition and worker verification

- PR #153 exact tested head: `e045fec6e595b89ad25ce3a5dc4cde00da5b3af9`; merged commit: `e9cb7c5b9c7eef2a060410b9b3ee93a5cbd5f2cf`.
- Added `build_paper_execution_runtime`, wiring approval issuance/revocation, PostgreSQL order admission, durable kill switch, reconciliation and `PostgresPaperExecutionWorkflow` through one authenticated `PostgresTenantDatabase`. It does not apply migrations, provision grants or create live/broker adapters.
- Added `PostgresOutboxWorker` for per-tenant lease claim, DB-local idempotent inbox processing, atomic handler/inbox transaction, acknowledgement, bounded retry/dead-letter and stop-event polling. It validates the connected database identity is non-superuser, NOBYPASSRLS, NOINHERIT, has no role memberships and owns no tenant tables. Bootstrap role changes are committed before worker transactions.
- Added DataGateway fail-closed probes for fresh/in-range observations, empty/out-of-range/stale/future observations, duplicate/out-of-order rows and invalid bounds.
- Added PostgreSQL 16 tests for DB-local worker effect exactly-once within the local transaction/inbox boundary, repeat-poll suppression, handler-write rollback and retry. Existing subprocess crash/restart lease reclaim and stale-token tests remain in the same PostgreSQL 16 suite.
- Existing PostgreSQL integration tests continue to cover signed approval expiry, revocation, audit, atomic revoke-vs-consume race, portfolio/instrument binding, kill-switch/order races and rollback.
- Exact-head PR checks: NEXORA CI **852 passed / 86 skipped**; Portfolio Optimizer **6 passed**; PostgreSQL Integration, PostgreSQL 16 Integration, Security, Browser E2E and OIDC/JWT all succeeded.

**Acceptance boundary:** this completes the new internal composition/worker implementation and its CI evidence, not deployment acceptance. Gateway probes are in-process DataGateway tests, not a probe of a deployed public/staging gateway. Production worker supervision, actual staging runtime grants/TLS/network, external backup/restore and measured RPO/RTO, and independent Security/Risk/Database reviews remain outstanding. Priority 7 and Issue #147 remain open. Paper Trading only; no broker dispatch or Live Trading.


## 2026-12-12 — Backup/Recovery Stage 4: Worker Supervision and Recovery

- Merged PRs #201, #202 and #203 add bounded worker supervision, exponential restart/event retry, durable tenant quarantine, one-time evidence-bound release, stale-lease fencing, PostgreSQL connection-loss and service-restart recovery, and a fail-closed worker CLI.
- Worker and operations database roles are separate. The worker can INSERT quarantine records but cannot modify or release them. Release requires the `outbox:quarantine:release` scope and a SHA-256 evidence reference bound into the outbox audit hash chain.
- The encrypted PostgreSQL 16 backup/restore reconciliation now includes `transactional_outbox` and `outbox_quarantine`; WAL/PITR integration remains part of the regression workflow.
- PR #203 exact-head CI: all six required workflows succeeded. NEXORA CI reported **924 passed / 93 skipped**; skipped tests are not counted as passed. PostgreSQL 16 Integration performed a real service-container restart while a worker lease was committed.
- Post-merge CI on main commit `6f255395e2ad39c1a28a309b147e4ce74b9ca00d` succeeded for NEXORA CI, PostgreSQL Integration, PostgreSQL 16 Integration, Security and OIDC/JWT.

**Deployment boundary:** `nexora-worker`, the hardened systemd unit and role provisioning SQL are repository artifacts only. The sample handler factory is a placeholder and must be replaced with reviewed application-specific DB-local handlers. No Linux host, systemd service, LOGIN role membership, persistent Staging, TLS ingress, KMS/HSM, remote immutable backup, metrics backend or alert routing has been provisioned. Paper Trading only; Live Trading remains disabled.


## 2026-12-13 — Stage 5: Tenant Isolation, Runtime Permissions and Audit Integrity

- PR #205 and PR #207 are merged into main. They revoke PUBLIC execution on SECURITY DEFINER routines, narrow worker/operations column grants, replace mutable tenant-GUC identity with signed backend/transaction-bound context, and move outbox state/audit creation into PostgreSQL-enforced transitions.
- Migration 0023 hardens read-only signed contexts, adds forced RLS to the tenant registry, checks remaining routines for legacy tenant-GUC trust and expands the RLS/view/runtime-role inventory.
- Current Stage 5 adversarial branch adds real PostgreSQL 16 checks for all three runtime roles: no private context-key access, no audit INSERT/UPDATE/DELETE/TRUNCATE, no audit sequence advancement, and no escalation to the security-owner role.
- The API integration test now exercises PostgresTenantDatabase through a distinct non-superuser LOGIN (nexora_api_ci) with SET ROLE nexora_api_runtime, verifies tenant-scoped reads and cross-tenant write denial, and attempts signed tenant/subject/scope/signature tampering.
- This is still CI evidence, not a deployed Staging identity. The HMAC key is synthetic; production KMS/HSM custody, real IAM/LOGIN grants, TLS/network controls, external immutable audit anchoring and independent Security/Database/Risk sign-off remain outstanding.

**Historical checkpoint:** Stage 5 was still in progress at this point. Final closure and exact CI evidence are recorded below.


## 2026-12-13 — Stage 5 tenant isolation and audit hardening update

- PR #210 merged migration 0024: a transaction-level PostgreSQL advisory lock makes signed tenant context one-shot even in READ ONLY transactions after caller-controlled GUCs are cleared.
- PostgreSQL 16 integration verified that a second signed tenant/scope assertion in the same READ ONLY transaction is rejected with SQLSTATE 25001 and the original context can be restored.
- Runtime LOGIN identities for API, Worker and Operations were tested against role escalation to nexora_security_owner; all relevant CI checks passed on the exact PR head.
- PR #211 adds a read-only operator audit for live PostgreSQL catalog/ACL state and a drift-injection test; exact-head CI remains pending.
- The operator audit checks forced RLS, signed-context policies, role flags/membership options, SECURITY DEFINER ownership/search_path/PUBLIC grants, private context storage, append-only evidence and sequences, and exact worker/operations column grants.

**Final boundary:** Stage 5 repository/CI engineering is complete; production KMS/HSM custody, external immutable audit anchoring, deployed Staging, TLS/network controls, monitoring, and independent Security/Database/Risk approval remain external gates. Paper Trading only; Live Trading remains disabled.


## 2026-12-13 — Stage 5 closed for repository/CI engineering

- Merged PRs #205, #207, #210 and #211 complete the repository implementation for Tenant Isolation, Runtime Permissions and Audit Integrity.
- All **9 repository acceptance groups** have implementation and CI evidence: complete forced RLS inventory, signed backend/transaction-bound context, one-shot READ ONLY context, separate least-privilege roles, database-enforced outbox transitions, append-only audit/evidence ACLs, restore reconciliation, and a read-only operator catalog audit.
- Migration 0024 uses a PostgreSQL transaction-level advisory lock to prevent a second tenant/scope context in the same READ ONLY transaction even if caller-controlled GUCs are cleared.
- PR #211 exact head 476fbbfbe74ae93477e2ca944e793913efe5b9fe passed all seven required checks. NEXORA CI reported **934 passed / 131 skipped**; skipped tests are not counted as passed. PostgreSQL Integration, PostgreSQL 16 Integration, Security, OIDC/JWT and Browser E2E all succeeded.
- Post-merge main commit b88447c6bcb09f5bb1333c658a6932c02bb634f7 passed all five post-merge workflows.
- Operator audit: ops/staging/free/audit-runtime-security.sql. Run instructions: ops/staging/free/runtime-security-audit.md.

**Production boundary:** this closure is not a 99% source-line coverage claim (coverage was not measured), Production Readiness, regulatory approval, or Live Trading authorization. Production KMS/HSM, independent signer custody, off-database immutable audit anchoring, real IAM/LOGIN management, TLS/ingress, persistent Staging, monitoring/incident response and independent Security/Database/Risk sign-off remain outstanding. Paper Trading only; Live Trading remains disabled.


## Stage 7 — Paper event contract

The approved v1 database-emitted paper topics and strict DB-local source-verification handlers are documented in [the Paper Event Contract](docs/STAGE7_PAPER_EVENT_CONTRACT_V1.md). The worker remains fail-closed; explicit payload schema-version metadata, PostgreSQL 16 exact-head tests, Staging and independent operational approvals remain gates. Paper-only; live execution is disabled.


## Stage 6 audit closeout (2026-12-15)

The 375-file Stage 6 inventory and focused review pass is closed: 366 focused reviews, 9 full reviews, and zero unreviewed paths. This is **not** Stage 6 formal acceptance: independent Quant, authorized tradable OHLCV/Staging, production security controls, recovery evidence and independent sign-offs remain release gates. See [Stage 6 closeout](docs/audits/STAGE6_IMPLEMENTATION_AUDIT_CLOSEOUT_2026-12-15.md) and [the audit register](docs/STAGE6_PRIORITY1_8_FILE_AUDIT_REGISTER.md).


### Stage 7 implementation status — PR #291

The Paper Event Contract v1 now defines four database-emitted topics, and migration `0031` persists explicit `schema_version: 1`. DB-local handlers validate source rows under signed tenant context; they do not perform external side effects. Exact-head CI at `71d8eafc6b0ff16a187d3f8da33307de2f2e8b6a` passed all seven workflows (base suite: 1,045 passed / 149 skipped). Full PostgreSQL 16 success-path tests for all four paper topics and a persistent TLS-enabled synthetic Staging host remain open. The worker remains disabled and Stage 6 external/independent gates remain mandatory. See [Stage 7 plan](docs/STAGE7_DECISION_PAPER_EXECUTION_ACCOUNTING_PLAN.md) and [Paper Event Contract](docs/STAGE7_PAPER_EVENT_CONTRACT_V1.md).


### Stage 7 ephemeral worker smoke

PR #293 adds a disposable PostgreSQL 16 TLS smoke using a generated test CA, synthetic tenant/key and the actual `nexora-worker` CLI with the real paper handler factory. Exact workflow run `49571893037` passed: `sslmode=verify-full`, worker startup, empty-queue polling and graceful SIGTERM shutdown. This is not a persistent Staging deployment or systemd/production approval. See [Stage 7 plan](docs/STAGE7_DECISION_PAPER_EXECUTION_ACCOUNTING_PLAN.md) and [secret-free worker environment template](ops/systemd/nexora-worker.env.example).


### Stage 7 latest verification — 2026-12-15

PR #292 is merged: PostgreSQL 16 successfully produced and delivered all four versioned paper topics through the real worker, with four durable inbox receipts and zero retries/dead letters. Existing PostgreSQL 16 outbox tests cover tenant RLS isolation, duplicate/idempotent delivery, rollback, lease reclaim after crash, retry and dead-letter. PR #293 is merged: ephemeral TLS `verify-full` worker CLI smoke passed with a synthetic tenant and graceful SIGTERM. Post-merge `main` head `f465716cd81b733940f39186fb51e2d4cef4c3fb` passed all seven push workflows; base suite 1,045 passed / 149 skipped. Remaining: explicit paper-topic cross-tenant forgery and event-specific crash/replay tests, persistent systemd Staging and independent approvals. Stage 6 gates remain mandatory; no 99% coverage or production acceptance is claimed.

### Stage 7 latest verification — 2026-12-16 (PR #295)

PR #295 is merged. PostgreSQL 16 now exercises all four Paper topics against real synthetic source rows for two distinct tenants: forged Tenant A events that reference Tenant B source rows are rejected and quarantined under forced RLS. A real child-process crash after handler validation and durable inbox commit but before ACK is also tested for all four topics; lease reclaim and replay are verified to reuse the inbox receipt without repeating the handler effect. PR #295 exact-head CI passed all seven workflows. Post-merge `main` at `5bc596646590aa6e3acd0fab0c4c53532fec5a99` passed six push workflows; base suite remained 1,045 passed / 149 skipped. Persistent Linux/systemd Staging is still not provisioned: the Free track is local/ephemeral only. Stage 7 remains IN PROGRESS until a real disposable host, persistent synthetic-only DB endpoint, operational monitoring and independent sign-offs are evidenced. Stage 6's independent Quant, licensed-data, KMS/HSM, immutable audit-anchor and witnessed recovery gates remain open. Paper-only; live execution disabled.


## Project status and competitor benchmark (2026-12-22)

- [Complete project status, historical milestones, product stages, P1–P8, pilot gates and production-release gates](docs/PROJECT_STATUS_AND_COMPLETION_REPORT_2026-12-22.md).
- [Institutional investment and wealth-platform competitive benchmark](docs/COMPETITIVE_BENCHMARK_INSTITUTIONAL_WEALTH_PLATFORMS_2026-12-22.md).
- [Master Roadmap and Engineering Completion Register](docs/MASTER_ROADMAP_AND_ENGINEERING_COMPLETION.md).

These documents distinguish repository engineering from independent operational acceptance, legal/data rights and commercial readiness. They do not claim a fabricated completion percentage or competitor superiority.

- [Cloudflare R2 Control Plane Adapter design and safety contract](docs/architecture/r2-control-plane-adapter-design.md).

- [PostgreSQL 16 independent restore drill and RPO/RTO evidence contract](docs/runbooks/postgres16-independent-restore-rpo-rto-drill.md).


## Product and architecture decisions

- [NEXORA Product and Architecture Decision Register](docs/architecture/PRODUCT_AND_ARCHITECTURE_DECISIONS_2026-12-22.md)
- The authoritative remaining-work sequence and acceptance gates are in the [Master Roadmap](docs/MASTER_ROADMAP_AND_ENGINEERING_COMPLETION.md).

## P4 provider onboarding — 2026-12-30

Owner-reported access: ECB and Eurostat working; World Bank not yet tested by the owner; FRED registration complete. A public World Bank GDP API request was independently observed returning JSON from the research environment, but owner-machine and CI access are not yet established. The current Eurostat HICP dataset is `prc_hicp_minr`; the older `prc_hicp_midx` dataset is marked no longer updated. ECB and Eurostat reuse policies have dataset/third-party exceptions; World Bank datasets may also have upstream restrictions. FRED is not admitted for NEXORA pending exact series-owner rights and terms review. No source is approved for production, customer display, redistribution, external-AI processing or execution pricing.

See [P4 Provider Onboarding and Data Rights Status](docs/data/P4_PROVIDER_ONBOARDING_AND_DATA_RIGHTS_STATUS_2026-12-30.md). P4 remains OPEN; provider adapters, exact series entitlement records and independent Data/Security/Legal review remain outstanding.

### Official macro provider adapter work — 2026-12-30

A read-only adapter/parser foundation is under validation for ECB SDMX-JSON, Eurostat JSON-stat 2.0 (current HICP dataset), and World Bank V2 JSON (WDI GDP). Deterministic parser fixtures are included in the Provider Contract CI step. Owner-side World Bank JSON smoke check is confirmed. FRED remains excluded: API-key readiness is not proof of series rights or commercial-use permission. No provider is approved for production storage, customer display, redistribution, external-AI processing or execution pricing. Exact-head CI is pending; P4 remains OPEN.
See [provider onboarding and rights status](docs/data/P4_PROVIDER_ONBOARDING_AND_DATA_RIGHTS_STATUS_2026-12-30.md).

Owner-side World Bank access is now confirmed by the user: the GDP API endpoint displayed JSON in their browser. The official-provider adapter PR #422 is Draft; its first CI attempt found one test-double mismatch (1,352 passed / 1 failed / 187 skipped). The test double and Eurostat `coicop18` dimension were corrected. Fresh exact-head CI for corrected head `50a1040078dc42f85270f5a940cf0d45bc760297` is not yet available; no passing result is claimed.


### Latest P4 authenticated rights gate status — 2026-12-30

PR #422 now contains a tested reference implementation of the authenticated data-rights gate:
- Canonical manifest SHA-256 and detached Ed25519 attestation verification.
- Trust-key reviewer identity/role/independence/validity checks; key and approval revocation; active revision and supersession/replay rejection.
- Exact provider/dataset/series/territory authorization before the generic public-series fetch and persistence wrappers.
- ECB, Eurostat and World Bank client GET requests fail closed unless an authenticated rights gate is supplied.
- Storage retention and separate backup permission/retention are part of the signed manifest.
- Automatic live-provider smoke is paused (manual/opt-in only) until a real independently reviewed signed rights context exists.

Exact-head PR CI [run 52754285428](https://github.com/blindmoon2020/NEXORA/actions/runs/52754285428), head `f877b852089adfa48fb2f4da712933d8fb859954`: full suite **1,374 passed / 188 skipped / 2 warnings**; focused P4 **70 passed**; provider contract **43 passed**; PostgreSQL 16 `160016` **2 passed**, including a real storage-boundary test proving invalid signatures and revoked keys do not write to PostgreSQL. See the [authenticated rights gate ADR](docs/architecture/P4_AUTHENTICATED_DATA_RIGHTS_GATE_ADR_2026-12-30.md) and [Data Rights review packet](docs/audits/DATA_RIGHTS_INDEPENDENT_REVIEW_PACKET_2026-12-30.md).

**Important limitation:** the current Trust Registry is an in-memory reference implementation, not durable production trust storage. Atomic revocation with database writes, durable audit events, production key custody and independent Data/Security/Legal review remain outstanding. No production data rights are approved. PR #422 remains Draft/open/unmerged; P4 remains OPEN / NOT ACCEPTED. No production ingestion, customer display, redistribution, external-AI processing, backup retention or execution-price use is enabled.
