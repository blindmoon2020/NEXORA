# NEXORA Master Roadmap and Completion Register

**Repository:** `blindmoon2020/NEXORA`  
**Status date:** 2026-12-10 (PR #153 verification)  
**Product mode:** research and decision support; paper execution only  
**Cost policy:** GitHub Free and zero-cost data access for current development; no paid subscription or paid API is assumed.

## 1. Two different roadmaps — do not conflate them

NEXORA tracks (A) eight product/operational stages and (B) eight engineering priorities. A passing engineering suite does not complete an operational stage, and an operational dependency such as a licensed data contract cannot be declared complete merely because its adapter interface exists.

### A. Eight product and operational stages

| Stage | Name | Required work to complete | Current completion boundary |
|---:|---|---|---|
| 1 | Cybersecurity and Data Protection | Threat model; identity/MFA; tenant isolation; RBAC/ABAC; KMS/secrets; encryption; rotation/revocation; immutable audit; egress/DLP; SIEM; backup/restore; incident response; independent penetration test | Foundations and automated checks exist; production IdP/KMS, managed backups, operational SIEM and independent penetration test remain |
| 2 | Identity, KYC/KYB and Jurisdiction Compliance | Jurisdiction legal map; individual/entity/UBO verification; sanctions/PEP/adverse media; ongoing screening; case management; consent; retention/deletion; provider contracts; manual escalation | Contracts/foundations only; real provider and qualified legal approval remain |
| 3 | Investor Suitability and Behavioral Profiling | Expert-validated questionnaire; capacity vs tolerance; knowledge/experience; objectives/horizon/liquidity; contradictions; consent/versioning; periodic reassessment; independent review | Initial assessment foundations exist; expert validation and approved policy integration remain |
| 4 | Data Gateway and Data Quality | Provider entitlement matrix; raw/normalized separation; replaceable adapters; provenance; freshness; corporate actions/calendars; macro vintages; durable ingestion/replay; retry/backoff/circuit breaker; reconciliation and monitoring | Engineering foundations exist; zero-cost sources may be used only within their actual terms; broad licensed coverage and operational service levels remain |
| 5 | Research and AI Intelligence | Approved model/news/event APIs; provider privacy/retention review; registry/routing; prompt-injection defenses; lineage; evaluation/drift; cost/latency budgets; safe fallback; independent quant validation | Orchestration foundations exist; live model/data providers and independent evaluations remain |
| 6 | Portfolio Construction and Independent Risk | Multi-asset optimizer; liquidity/concentration/turnover/currency/fee/tax/access constraints; nonlinear repricing; stress scenarios; suitability coupling; independent model validation | Core portfolio and Priority 4 work exist; 99% Priority 4 acceptance remains open pending independent and staging evidence |
| 7 | Decision, Paper Execution and Accounting | Authenticated approval; transactional order/fill/ledger/risk/audit; multi-account/currency; settlement/financing/fees/tax; partial fill/cancel/replace/reject/restart; reconciliation; disaster recovery; live mode denied | PostgreSQL paper order/fill/accounting and atomic outbox foundations exist; full lifecycle, reconciliation, recovery drills and independent reviews remain; live mode denied |
| 8 | Web, API, Mobile and Localization | Production API/auth; tenant authorization; versioning; real backend; role-specific views; mobile; accessibility; privacy-safe telemetry; ten-language localization and expert review | Prototype and API foundations exist; production deployment, complete role workflows, mobile and localization acceptance remain |

### B. Eight engineering priorities

The engineering sequence is an implementation backlog. Current status is based on verified repository evidence available for this session; it is not a production-readiness percentage.

| Priority | Engineering scope | Status at 2026-12-09 | Evidence / remaining work |
|---:|---|---|---|
| 1 | Instrument Master | Foundation present; final audit status to be verified | Canonical instrument identifiers, exchange/venue, currency, multiplier, tick/lot, calendars, lifecycle and corporate actions; missing/ambiguous instrument fail-closed tests |
| 2 | FX Conversion | Direct-pair foundations and edge tests present | Inverse and synthetic cross-rate routing, triangulation consistency, spread/age/future quote, source conflicts and independent FX benchmarks remain |
| 3 | Independent Risk State | PostgreSQL versioned store merged | Concurrency/version conflicts, restore/replay and runtime-role/RLS operational drills remain |
| 4 | Multi-Asset Portfolio Risk | Advanced foundations and tests merged; NOT accepted at 99% | Independent Quant review, authorized free-data Staging, Risk Policy/Suitability integration and independent Security/Operations review remain |
| 5 | Concurrency and Crash Recovery | **Core engineering scope accepted (PR #114/#116; decision recorded in PR #130)** | PostgreSQL 16.16 outbox/lease integration, independent connections, lease renew/reclaim, tenant RLS/audit, worker subprocess crash/restart and stale-token rejection tested. Priority 8 still owns backup/restore, measured RPO/RTO, worker supervision and independent runtime/Security review |
| 6 | Paper Execution and Reconciliation | **PostgreSQL backend core accepted (PR #124/#133–#136/#138)** | Atomic fill/accounting/outbox; accepted/partial/filled/cancelled/rejected lifecycle; durable consumer inbox; Decimal reconciliation with FX, fees, long/short crossing, missing-fill and position/cash breaks; tenant RLS; fill/cancel and fill/reject races; concurrent lifecycle idempotency. Application orchestration is Priority 7; linked correction/reversal remains a separately gated accounting extension; paper-only |
| 7 | Kill Switch and Human Approval | **PR #148, #151 and #153 merged; internal composition/worker implementation and exact-head CI passed; external acceptance remains open** | Portfolio-bound signed approval, expiry/revocation, kill-switch admission interlock, approval replay controls and PostgreSQL workflow are implemented. PR #153 wires all PostgreSQL paper services through one authenticated database boundary and adds a per-tenant outbox worker with DB-local inbox idempotency, ack/retry/dead-letter, stop-event polling and NOBYPASSRLS/NOINHERIT/no-membership/no-ownership checks. DataGateway fail-closed probes cover stale/future/range/order/empty responses. PR #153 exact-head: NEXORA CI 852 passed / 86 skipped; optimizer 6 passed; PostgreSQL Integration, PostgreSQL 16, Security, Browser E2E and OIDC/JWT passed. Existing tests cover approval expiry/revocation, revoke-consume race, tenant RLS, halt/order races and subprocess crash/restart lease reclaim. Remaining: independent Security/Risk/Database review, deployed gateway/TLS probes, actual staging runtime grants, provider-backed backup/restore and measured RPO/RTO. Paper-only; no Live Trading |
| 8 | Runtime and Security | **Foundations exist; operational acceptance remains open** | Production deployment model, managed KMS/HSM, TLS/edge, secret rotation, encrypted immutable backup, witnessed restore, measured RPO/RTO, worker supervision, observability, failover/load and independent penetration/operational sign-off |

**Priority 5 core engineering acceptance decision (2026-12-09): ACCEPTED for the defined concurrency/crash-recovery foundation.** PRs #114 and #116 are merged. Evidence recorded in PR #130 includes PostgreSQL 16.16 integration 8/8, independent-connection claims, lease renewal/reclaim, tenant RLS and append-only audit, abrupt worker subprocess termination/restart, new-worker reclaim and stale-token rejection; exact-head required workflows passed. PR #124 subsequently integrated paper-fill outbox emission atomically with the PostgreSQL accounting transaction. This is not production certification: backup/restore, measured RPO/RTO, worker supervision and independent runtime/Security review remain Priority 8 gates. Delivery is at-least-once; consumers must be idempotent; no exactly-once external delivery is claimed.

## Engineering acceptance audit — 2026-12-10\n\nSee [Engineering Acceptance Audit — Priorities 1–8](ENGINEERING_ACCEPTANCE_AUDIT_P1_P8_2026-12-10.md) for the evidence matrix, measurable pass conditions, Priority 7 Staging test plan and current acceptance decision. The audit is a repository-evidence review, not independent certification or a complete line-by-line source audit.\n\n## 2. What is required to call the engineering package complete?

A component is engineering-complete only when all applicable items are demonstrated in code and CI:

1. Requirements and threat/failure model are explicit.
2. Implementation is merged through a reviewed PR; no unreviewed direct-main edits.
3. Unit, integration, regression, property/known-answer and negative tests cover boundaries.
4. Real persistence integration is tested against supported database versions (not mocks alone).
5. Concurrency tests exercise independent connections/processes, race windows and unique constraints.
6. Crash tests inject failures before/after each durable write/commit boundary; restart/replay is deterministic and idempotent.
7. Security tests cover tenant isolation, least privilege, secret handling, authorization and audit integrity.
8. CI succeeds on the exact PR head and post-merge main commit.
9. Documentation, migration/rollback notes, operational runbooks and traceability are current.
10. Independent Quant/Security/Operations review is complete for safety-critical components.

A synthetic test, a mock database, a passing unit test, or a code-completion estimate alone does not establish operational readiness. The engineering package can be complete for the supported and explicitly bounded scope while paid/live integrations remain disabled; those integrations must be recorded as external operational dependencies, not silently marked complete.

## 3. Remaining non-engineering work after engineering completion

These work packages remain separate from software engineering and must be planned and evidenced:

1. **Legal and regulatory:** jurisdiction-by-jurisdiction service classification, entity/licensing obligations, AML/KYC duties, client asset/custody boundaries, marketing/performance restrictions, data residency and customer disclosures, reviewed by qualified counsel.
2. **Data rights and vendor governance:** free vs paid access, personal vs commercial use, display/redistribution rights, derived-data/model use, retention, attribution, SLA and termination rights.
3. **Identity and onboarding operations:** approved identity/KYC/KYB/sanctions providers, reviewer staffing, false-positive escalation, customer consent and complaint handling.
4. **Quantitative governance:** independent model validation, methodology approval, limits calibration, crisis behavior, benchmark sign-off and ongoing drift monitoring.
5. **Security assurance:** independent threat review, penetration test, vulnerability remediation, incident response exercise and recovery certification.
6. **Infrastructure and operations:** controlled Staging/production environments, monitoring/on-call, backup custody, restore drills, capacity/load tests, RPO/RTO and change/release management.
7. **Business and customer validation:** design partners, customer interviews, pilot contracts/DPA, workflows, pricing/unit economics, support model and customer acceptance.
8. **Controlled pilot:** paper-only pilot entry gates, approved data, customer suitability, signed limitations, success/stop metrics, evidence pack and sponsor sign-off.
9. **Commercial launch:** only after legal, data, security, quantitative and operational gates; no unsupported profitability claims.
10. **Ongoing governance:** audit, model/data/vendor reviews, incident and complaint handling, periodic suitability, retention/deletion and regulatory change monitoring.

## 4. Free-data policy for the current development period

- Default spend for data access is **zero**. Do not subscribe to paid APIs, exchanges, terminals, data plans or cloud services.
- Free access does not automatically mean free commercial use, redistribution, caching, model training/inference, or multi-customer display.
- Every provider adapter must have a per-dataset entitlement record: provider, dataset, asset/currency coverage, endpoint, delay, rate limit, API-key requirement, attribution, permitted purpose, storage/cache rule, redistribution/display rule, expiry/review date and evidence URL.
- If the provider terms do not clearly permit the intended use, mark the dataset `UNAPPROVED` and block production/pilot ingestion. Do not infer permission from a free API key.
- Use deterministic synthetic fixtures for engineering tests when no suitable free source is permitted. Label them synthetic and never present them as real market evidence.
- Build replaceable provider interfaces and offline fixtures now; connect free public sources only after terms and actual endpoints are verified. No paid dependency is required to continue engineering.

See [FREE_DATA_ACCESS_POLICY.md](FREE_DATA_ACCESS_POLICY.md).

## 5. Immediate sequence — refreshed 2026-12-09

1. **Priority 5:** the defined PostgreSQL concurrency/crash-recovery core is accepted (PR #114/#116; decision recorded in #130). Do not extend that acceptance to backup/restore or production operations.
2. **Priority 6:** PostgreSQL paper-execution backend core is accepted through PR #138: lifecycle, accounting, outbox, consumer idempotency, reconciliation, FX, long/short crossing and independent-connection races are covered. Linked correction/reversal remains a separately gated accounting extension; it must not mutate immutable fills. No broker dispatch.
3. **Priority 7 (now started):** integrate the application workflow with the PostgreSQL order store, durable kill switch and verified human-approval path; test halt/order races across independent PostgreSQL connections, dual control, approval expiry/revocation and bypass resistance.
4. **Priority 8:** execute backup/restore and failover drills, measure RPO/RTO, supervise workers, validate runtime grants/RLS, KMS/HSM, TLS, secrets, monitoring, incident response and independent penetration/security review.
5. **Priority 4 (parallel validation gate):** keep NOT ACCEPTED until an authorized zero-cost dataset with documented rights is used in controlled Staging, independent Quant reproduces the key calculations, Risk Policy/Suitability owners approve thresholds, and independent Security/Operations review is recorded. If no suitable free data is permitted, keep provider adapters and fixtures ready; do not substitute synthetic data for real-data acceptance.
6. Open each implementation in a dedicated branch and PR. Merge only after all required workflows are green on the exact PR head; failed, pending or unknown checks block merge.
7. Preserve paper-only mode. Engineering completion does not authorize live trading, regulated services or customer asset handling.

## 6. Governance

- NEXORA is the sole primary source of truth for NEXORA code.
- Original AURORA repositories remain unchanged; AURORA-CEO remains the education source of truth.
- Use GitHub Free assumptions; no plan upgrade is presumed.
- Never commit API keys, customer data, KYC records, restricted data or credentials.
- PRs with all required checks successful may be merged automatically under the user's standing instruction. Failed, pending or unknown required checks are blockers.
- Paper Trading only. Live execution remains disabled.


## 2026-12-10 — PR #153 runtime composition and worker verification

- PR #153 exact tested head: `e045fec6e595b89ad25ce3a5dc4cde00da5b3af9`; merged commit: `e9cb7c5b9c7eef2a060410b9b3ee93a5cbd5f2cf`.
- Added `build_paper_execution_runtime`, wiring approval issuance/revocation, PostgreSQL order admission, durable kill switch, reconciliation and `PostgresPaperExecutionWorkflow` through one authenticated `PostgresTenantDatabase`. It does not apply migrations, provision grants or create live/broker adapters.
- Added `PostgresOutboxWorker` for per-tenant lease claim, DB-local idempotent inbox processing, atomic handler/inbox transaction, acknowledgement, bounded retry/dead-letter and stop-event polling. It validates the connected database identity is non-superuser, NOBYPASSRLS, NOINHERIT, has no role memberships and owns no tenant tables. Bootstrap role changes are committed before worker transactions.
- Added DataGateway fail-closed probes for fresh/in-range observations, empty/out-of-range/stale/future observations, duplicate/out-of-order rows and invalid bounds.
- Added PostgreSQL 16 tests for DB-local worker effect exactly-once within the local transaction/inbox boundary, repeat-poll suppression, handler-write rollback and retry. Existing subprocess crash/restart lease reclaim and stale-token tests remain in the same PostgreSQL 16 suite.
- Existing PostgreSQL integration tests continue to cover signed approval expiry, revocation, audit, atomic revoke-vs-consume race, portfolio/instrument binding, kill-switch/order races and rollback.
- Exact-head PR checks: NEXORA CI **852 passed / 86 skipped**; Portfolio Optimizer **6 passed**; PostgreSQL Integration, PostgreSQL 16 Integration, Security, Browser E2E and OIDC/JWT all succeeded.

**Acceptance boundary:** this completes the new internal composition/worker implementation and its CI evidence, not deployment acceptance. Gateway probes are in-process DataGateway tests, not a probe of a deployed public/staging gateway. Production worker supervision, actual staging runtime grants/TLS/network, external backup/restore and measured RPO/RTO, and independent Security/Risk/Database reviews remain outstanding. Priority 7 and Issue #147 remain open. Paper Trading only; no broker dispatch or Live Trading.
