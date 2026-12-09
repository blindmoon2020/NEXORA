# NEXORA Master Roadmap and Completion Register

**Repository:** `blindmoon2020/NEXORA`  
**Status date:** 2026-12-09  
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
| 7 | Decision, Paper Execution and Accounting | Authenticated approval; transactional order/fill/ledger/risk/audit; multi-account/currency; settlement/financing/fees/tax; partial fill/cancel/replace/reject/restart; reconciliation; disaster recovery; live mode denied | Paper foundations exist; Priority 5/6/7 engineering, full operational drills and independent review remain |
| 8 | Web, API, Mobile and Localization | Production API/auth; tenant authorization; versioning; real backend; role-specific views; mobile; accessibility; privacy-safe telemetry; ten-language localization and expert review | Prototype and API foundations exist; production deployment, complete role workflows, mobile and localization acceptance remain |

### B. Eight engineering priorities

The engineering sequence is an implementation backlog. Current status is based on verified repository evidence available for this session; it is not a production-readiness percentage.

| Priority | Engineering scope | Status at 2026-12-09 | Evidence / remaining work |
|---:|---|---|---|
| 1 | Instrument Master | Foundation present; final audit status to be verified | Canonical instrument identifiers, exchange/venue, currency, multiplier, tick/lot, calendars, lifecycle and corporate actions; missing/ambiguous instrument fail-closed tests |
| 2 | FX Conversion | Direct-pair foundations and edge tests present | Inverse and synthetic cross-rate routing, triangulation consistency, spread/age/future quote, source conflicts and independent FX benchmarks remain |
| 3 | Independent Risk State | PostgreSQL versioned store merged | Concurrency/version conflicts, restore/replay and runtime-role/RLS operational drills remain |
| 4 | Multi-Asset Portfolio Risk | Advanced foundations and tests merged; NOT accepted at 99% | Independent Quant review, authorized free-data Staging, Risk Policy/Suitability integration and independent Security/Operations review remain |
| 5 | Concurrency and Crash Recovery | **Started in branch** | Duplicate requests, row/transaction locking, idempotency, crash injection, recovery/replay, partial commit and multi-process PostgreSQL tests |
| 6 | Paper Execution and Reconciliation | Existing paper execution foundations | Atomic lifecycle, partial fill/cancel/replace/reject, restart/replay, multi-account/currency, reconciliation breaks and recovery drills |
| 7 | Kill Switch and Human Approval | Existing approval and halt foundations | Concurrent approval consumption, expiry/revocation, authenticated actor/MFA/scope, fail-closed control outage, independent bypass tests |
| 8 | Runtime and Security | Foundations and CI exist | Production deployment model, secret/KMS, TLS, observability, backup/restore, failover, load, RPO/RTO, penetration test and operational sign-off |

**Priority 5 PostgreSQL outbox/lease foundation merged in PR #114**. Exact-head PostgreSQL 16.16 integration passed 8 tests; NEXORA CI passed 833 tests with 54 skipped. Remaining: wire the outbox into real paper order/fill/accounting transactions, backup/restore drills and measured RPO/RTO, worker supervision and independent runtime/security review. This is not full Priority 5 acceptance.

## 2. What is required to call the engineering package complete?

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

## 5. Immediate sequence

1. **Priority 4 independent validation (parallel gate):** arrange independent Quant reproduction, approved free-data entitlement and Staging evidence, Risk Policy/Suitability owner approval, and independent Security review. PR #110 factor-evidence hardening and the source re-audit are merged; Priority 4 is still not 99% accepted.
2. **Priority 5 core foundation:** accepted for its defined engineering scope after PR #114 and #116 merged; PostgreSQL 16.16 integration 8/8 passed, subprocess crash/restart is tested, and all six exact-head workflows passed.
3. **Priority 6 — Paper Execution & Reconciliation:** integrate the accepted outbox/lease APIs into a PostgreSQL-backed paper order/fill/accounting transaction path; add duplicate, conflict, reconciliation, partial fill, cancel/reject and crash-window tests. Paper-only; no broker dispatch.
4. **Priority 7 — Kill Switch & Human Approval:** implement independent kill-switch state, approval challenge/expiry/replay protection, role separation, dual control and tests proving AI/optimizer cannot bypass Risk Gate or human approval.
5. **Priority 8 — Runtime & Security:** complete runtime-role/tenant boundary review, secret handling, TLS, observability, incident response, backup/restore, capacity, measured RPO/RTO and independent penetration/security review.
6. **Close Priority 4 external gates:** do not claim 99% until real approved data rights, Staging evidence, independent Quant and Security reviews, and signed suitability/policy validation exist.
7. Merge each PR only after exact-head required workflows are green; keep live execution disabled until separate legal, quantitative, security and operational authorization.

## 6. Governance

- NEXORA is the sole primary source of truth for NEXORA code.
- Original AURORA repositories remain unchanged; AURORA-CEO remains the education source of truth.
- Use GitHub Free assumptions; no plan upgrade is presumed.
- Never commit API keys, customer data, KYC records, restricted data or credentials.
- PRs with all required checks successful may be merged automatically under the user's standing instruction. Failed, pending or unknown required checks are blockers.
- Paper Trading only. Live execution remains disabled.
