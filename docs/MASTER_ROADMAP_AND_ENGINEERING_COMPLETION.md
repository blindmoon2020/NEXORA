# NEXORA Master Roadmap and Completion Register

**Repository:** `blindmoon2020/NEXORA`  
**Status date:** 2026-12-13 (P1–P4 remediation and Stage 6 audit refresh)  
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


## 2026-12-13 — P1–P4 remediation and Stage 6 acceptance boundary

### Verified implementation work

| Priority | Merged PRs | Verified engineering change | Remaining acceptance boundary |
|---:|---|---|---|
| P1 — Data protection and egress | #223, #224, #225, #226 | PostgreSQL append-only egress audit table with RLS; real PostgreSQL 16 tenant-isolation and mutation tests; request-scoped AI composition that persists audit before adapter invocation; missing/rejected trusted approval verifier fails closed | No production vendor-approval registry or legal DPA/retention evidence is provisioned. Non-public external processing remains denied; public external AI also remains denied unless a trusted server-side verifier is configured. |
| P2 — Identity and access revocation | #227, #228 | PostgreSQL membership store under signed tenant RLS context; issuer/JTI-hash revocation ledger; fail-closed authentication when revocation lookup is missing/unavailable; API/database constructors require revocation enforcement; HTTPS JWKS host policy; action-specific recent-MFA step-up helper | No production IdP/issuer/JWKS configuration, KYC/KYB provider, or deployed MFA/step-up route has been independently verified. |
| P3 — Liquidity and suitability | #229 | Liquidity need is mandatory; missing value produces UNASSESSED; supplied horizon is preserved and requires human review; no unsupported numeric liquidity cutoff; outputs explicitly disclaim psychometric validation, suitability approval, investment recommendation and execution authorization | No expert-validated psychometric/behavioral assessment, consent/versioning workflow, bias/locale validation, or approved Risk Governance liquidity thresholds. |
| P4 — Data rights and independent Quant | #230 | Official free-source rights assessment; independent Decimal principal-minor covariance reference; independent FX stress reference; Staging admission gates; README links | No free commercial multi-asset market-price feed has been approved or connected. Eurostat/ECB are macro/statistical candidates only after series-level rights checks. External Quant sign-off, authoritative calendar/instrument-master provenance and real-data Staging remain open. |

All listed PRs were merged only after the required exact-head CI workflows succeeded. This is evidence of repository-level engineering checks, not production certification or independent third-party sign-off.

### Stage 6 — file inventory versus actual audit

See [PostgreSQL Migration and RLS Sweep](audits/POSTGRESQL_MIGRATION_RLS_SWEEP_2026-12-13.md) for the 27-migration static RLS review (37 forced-RLS tenant tables; live role grants remain unverified).

- The original Stage 6 matrix contained 331 baseline files. The current matrix records focused review evidence for 75 of those baseline files; the remaining 256 baseline files remain NOT_REVIEWED.
- The current repository tree contains 345 tracked files, including the matrix itself. The matrix now tracks 344 files (excluding itself), including 10 new P1–P4 files, one P5–P8 verification report, the P6 worker-scope migration, and the PostgreSQL RLS sweep report.
- In total, 88 rows have focused review evidence (75 baseline files plus 13 new files). These are focused priority reviews, not a complete cross-dependency review of every file.
- Stage 6 is **NOT COMPLETE**. No 99% engineering-completion percentage is claimed.

### P5–P8 final verification gates

See [P5–P8 Final Verification](audits/P5_P8_FINAL_VERIFICATION_2026-12-13.md) for the focused source review and operational blockers.

- **P5 — Tenant isolation/runtime:** the 27-migration sweep found no missing forced-RLS tenant table among the 37 tenant-owned tables. PR #232 closes pool-allocation leakage on invalid configuration, PR #235 closes P5-F-004 by verifying stored RiskState digests before read, and PR #237 closes P5-F-005 by rejecting future-dated risk snapshots; production HMAC key custody in KMS/HSM, complete service grants, actual deployed role/pooler configuration, rotation/revocation drills, and off-database immutable audit anchoring remain unverified.
- **P6 — Paper execution/accounting:** PR #233 closes P6-F-004 by enforcing signed worker subject/scope at Python and PostgreSQL trigger boundaries. Still prove deployed API/worker composition cannot instantiate legacy SQLite execution; complete immutable correction/reversal lifecycle and independent reconciliation evidence.
- **P7 — Risk Gate/human approval:** independent Risk/Security sign-off and signed/versioned risk-policy governance remain open. Paper-only; live trading stays disabled.
- **P8 — Backup/recovery/security operations:** production KMS/HSM, offsite immutable backup, measured RPO/RTO, independent restore witness, worker supervision, TLS/network controls, monitoring and incident-response exercise remain open.

### Stage 7 entry decision

**Stage 7 has NOT started.** Entry remains blocked until Stage 6 is genuinely completed, all Critical/High findings are closed or formally risk-accepted, P1–P8 evidence is independently reviewed, authorized data rights and required Staging evidence exist, and the agreed 99% acceptance criteria are measured and met. Synthetic data, internal CI, or a passing PR cannot substitute for those gates.

Paper Trading remains the only execution mode. No live broker route or client-asset handling is authorized.



## 2026-12-14 — P2 tenant-key boundary remediation and P3 policy gate

### P2 — Tenant-bound context signing keys

- PR #268 merged as commit 988a70a14414f025693599232a3a036bfa9749d8.
- Migration 0028 binds context-signing keys to a tenant UUID and changes the key identity to the composite (key_id, tenant_id).
- Both write-context and read-only assertion verification require the key's tenant binding to match the signed tenant.
- Tenant ID and key ID are immutable after provisioning. Revocation and provisioning are tenant-scoped.
- Active or unrevoked legacy keys block migration. Revoked legacy keys are represented only by SHA-256 retirement evidence; their secret rows are removed rather than silently mapped to a tenant.
- The controlled provisioner supports legacy revocation and tenant-specific provisioning. The operator procedure is in docs/security/TENANT_CONTEXT_KEY_MIGRATION_0028_RUNBOOK.md.
- Exact final PR head c01357642f6f4e7d3da7b1f9b9e21f912f359b67: NEXORA CI, PostgreSQL 16 Integration, full NEXORA PostgreSQL Integration, Security Checks, OIDC/JWT and Browser E2E all passed.

**P2 engineering decision:** ACCEPTED for code, schema migration logic and automated test scope. **Operational deployment remains outstanding:** no Staging/production database was migrated in this work; legacy key revocation, per-tenant secret-manager provisioning, runtime configuration rollout and post-deployment verification must be completed in a controlled maintenance window before declaring operational Tenant Key remediation complete.

### P3 — Suitability and liquidity

- The profile engine now exposes a versioned policy state and defaults to SUITABILITY_POLICY_APPROVED = false.
- The five profile drawdown budgets and minimum horizons remain provisional design references and are not applied as suitability decisions while the policy is unapproved.
- A complete client mandate remains UNASSESSED until an approved policy exists; explicit jurisdiction denial or incomplete required data remain non-compensable NOT_ELIGIBLE gates.
- Liquidity need is mandatory, preserved and surfaced for human review; no unsupported numeric liquidity cutoff is applied.
- The payload explicitly discloses non-validated psychometrics, no suitability approval, no investment recommendation and no execution authority.
- Expanded tests cover malformed types, booleans used as numbers, NaN/infinity, negative boundaries, unknown/duplicate profile IDs, missing liquidity, zero/extreme liquidity and the unapproved-policy fail-closed behavior.
- Governance decisions and remaining approvals are recorded in docs/governance/SUITABILITY_LIQUIDITY_POLICY_DECISIONS.md.

**P3 current decision:** ACCEPT the fail-closed engineering foundation only. Suitability policy remains NOT APPROVED pending independent expert, Risk Governance, legal/jurisdiction and human-review workflow sign-off. No client profile can become eligible while the policy gate remains false. Paper-only mode remains in force.


## 2026-12-14 — P4 independent Quant and data-rights follow-through

- PR #270 merged as `058a682e19ae096c5040fbb4ac921c4c4c1089bc`.
- Exact PR head: `523382a256a0b3849351d589bc46a942e8c80b08`.
- Added entitlement regression cases for suspended/expired/revoked states and separate display, redistribution and external-AI rights.
- Added an opt-in live ECB SDMX smoke test for `EXR/D.USD.EUR.SP00.A`, limited to daily reference-data schema, identity, numeric validity, date ordering and freshness. A dedicated manual/scheduled workflow was added; its live run has not yet been observed.
- Exact PR-head NEXORA CI: **1001 passed, 145 skipped**. PostgreSQL 16 Integration, NEXORA PostgreSQL Integration, Security Checks, Browser E2E and OIDC/JWT all succeeded.
- Post-merge main workflows: NEXORA CI **1001 passed, 145 skipped**; PostgreSQL 16 Integration, NEXORA PostgreSQL Integration, Security Checks and OIDC/JWT all succeeded.
- This is not external Quant sign-off. The live ECB test is not counted as passed because it was skipped in ordinary CI and no dedicated live workflow run has yet been recorded.
- P4 remains **OPEN / NOT 99% ACCEPTED**: external Quant reproduction, approved real market-price feed, authoritative calendar/instrument metadata, downstream egress review and real-price Staging remain outstanding.


## 2026-12-14 — P4 storage/egress follow-through and standalone Quant reproduction

- Added `EntitlementAwareCandleStore` so tenant/provider/instrument research-storage rights and retention are checked before persistence, and `tenant_id` is passed to the delegate. The current raw SQLite adapter is intentionally rejected because its schema is not tenant-isolated; production use requires a tenant-keyed store and complete ingestion wiring.
- Added a standard-library-only independent Quant script at `tools/independent_quant/p4_reference_reproduction.py`; it imports no NEXORA production module and independently reproduces the two-asset covariance/risk and three-asset/two-FX reference values.
- Added tests for storage entitlement denial before adapter invocation and for standalone Quant reproduction. Exact-head CI is pending; no test result is claimed until GitHub Actions completes.
- Egress review confirms external AI remains fail-closed: a trusted production approval verifier is not present in the reviewed source tree. No non-public data may leave NEXORA; external AI must remain disabled until this gap is closed.
- Raw SQLite persistence remains a low-level API; all production ingestion callers must be proven to use the entitlement-aware wrapper. Backup retention/deletion lineage for licensed datasets remains open.
- P4 remains OPEN; external Quant sign-off, live ECB workflow evidence, licensed real-price data, authoritative instrument/calendar metadata and real-data Staging remain outstanding.


- **Live ECB check now evidenced:** workflow run [49235799627](https://github.com/blindmoon2020/NEXORA/actions/runs/49235799627), commit `2dabe280ecd70515cc29a6ae07359f4f48cfd988`, job `151470220177`: **success, 1 passed** after correcting the full SDMX CSV key expectation. This validates only the official daily reference-series response and freshness, not executable FX quotes or commercial rights for other uses.


## 2026-12-14 — PR #272 P4 storage/Quant implementation accepted by CI

- PR #272 merged as `5b80b5d653e4957ffad600bb5acb26fecdbb0f6c`; exact PR head `342cb06fd4871898cf515e32297f27bfebbd8902`.
- Exact PR-head NEXORA CI: **1012 passed, 145 skipped**. Security Checks, PostgreSQL 16 Integration, NEXORA PostgreSQL Integration, Browser E2E and OIDC/JWT succeeded.
- Post-merge main NEXORA CI: **1012 passed, 145 skipped**. Security Checks, PostgreSQL 16 Integration, NEXORA PostgreSQL Integration and OIDC/JWT succeeded; Browser E2E passed on PR head.
- Live ECB validation passed on the PR branch and after merge: [run 49235799627](https://github.com/blindmoon2020/NEXORA/actions/runs/49235799627) and [post-merge run 49236195742](https://github.com/blindmoon2020/NEXORA/actions/runs/49236195742).
- The first live run identified and the second run verified correction of the CSV fully-qualified series-key expectation.
- Independent Quant script reproduces the two-asset and three-asset/two-FX deterministic reference outputs. This remains an internal technical reproduction, not a signed external Quant opinion.
- The entitlement-aware storage boundary is exported through `nexora.data`. It requires a tenant-aware persistence delegate; the raw SQLite adapter remains intentionally incompatible because it has no tenant key.
- P4 remains open for production ingestion wiring, tenant-keyed durable storage, external AI approval verifier, dataset-level backup retention/deletion, licensed market-price feeds, authoritative instrument/calendar metadata and independent Quant sign-off.


## 2026-12-14 — P4 atomic PostgreSQL licensed-ingestion boundary

- Added `PostgresMarketObservationWriter` with authenticated tenant transaction, `market_data:write` permission, active provider/instrument/territory/research/storage entitlement, retention and observation-time checks.
- Entitlement rows are locked `FOR SHARE` in the same transaction as persistence to prevent authorization/write TOCTOU races. A failed row denies the entire bounded batch.
- Stored provenance records entitlement ID and agreement hash; numeric OHLCV remains Decimal.
- Added unit and real PostgreSQL integration coverage for allowed writes, missing rights, scope denial, atomic batch rollback, future timestamps and tenant RLS/provenance.
- Production API/worker composition wiring and role/scope governance remain outstanding. Raw SQLite remains excluded from licensed multi-tenant persistence.


## 2026-12-14 — PR #274 atomic PostgreSQL licensed market ingestion

- PR #274 merged as `d0b8324fb0049628528262cc232c3cc8e58ebefe`; exact PR head `f55feca6fbacc6fc39f7ca59e5b623ed6b2e7d5b`.
- Exact PR-head NEXORA CI: **1018 passed, 146 skipped**. PostgreSQL 16 Integration, NEXORA PostgreSQL Integration, Security Checks, Browser E2E and OIDC/JWT all succeeded.
- Exact PR-head live ECB smoke test succeeded.
- Post-merge main NEXORA CI: **1018 passed, 146 skipped**. PostgreSQL 16 Integration, NEXORA PostgreSQL Integration, Security Checks, OIDC/JWT and live ECB succeeded; Browser E2E passed on the PR head.
- The PostgreSQL market writer checks a tenant/provider/instrument/territory/research/storage entitlement and locks the entitlement row FOR SHARE in the same transaction as the write. It writes provenance with entitlement ID and agreement hash and rejects the whole batch if any observation is not licensed.
- Remaining P4 work: wire the writer to a trusted ingestion worker/API composition, provision the dedicated market_data:write scope through an authorized identity policy, establish licensed real market-price provider(s), and obtain independent Quant/Data Rights sign-off. No Staging acceptance or Live Trading authorization is implied.


- ECB live-test reliability hardened after a post-merge TLS read timeout: three bounded attempts with backoff now handle transient transport/5xx/429 responses. The live workflow runs on P4 branch pushes, manual dispatch and weekday schedule, not every main push. Fresh retry-enabled live success remains pending.


## 2026-12-14 — P4 public market-data provider rights screen

- ECB remains approved only for bounded daily statistical reference-data research with attribution; it is not an executable FX quote feed.
- biquote terms permit some commercial in-product display/storage to the extent it can grant those rights, but underlying third-party feed rights apply; raw-feed redistribution is prohibited and the feed has no SLA/accuracy warranty. Classified as conditional indicative-data candidate, not approved for client/production use pending upstream rights evidence.
- FMP Free/Individual terms are personal-capacity only; organizational/commercial use and display/redistribution require separate commercial/licensing agreements. Free tier rejected for NEXORA institutional use.
- Alpaca default terms are personal/non-commercial; commercial app use requires prior notice and may be restricted. Not approved pending written permission and exchange-level rights.
- Wiener Börse's 2026 agreement requires agreements for redistribution/non-display use and prior written permission for real-time feed/API dissemination.
- **No free multi-asset provider is currently approved for institutional client-facing executable/authoritative prices.** Do not activate a feed until upstream rights, intended purposes, retention, display, derived data, AI and redistribution permissions are documented per tenant and instrument.


## 2026-12-14 — P4 least-privilege PostgreSQL market ingestion

- Added migration 0029 with a fixed SECURITY DEFINER ingestion function and two dedicated NOLOGIN roles.
- `nexora_market_data_runtime` receives EXECUTE-only access and no direct market/entitlement table privileges.
- `nexora_market_data_owner` is non-login/non-superuser/non-BYPASSRLS/non-inheriting, owns no tables, and has only narrow privileges required for the fixed function; UPDATE is limited to the entitlement `created_at` column solely to support `FOR SHARE`.
- The function derives tenant identity from the signed transaction context, checks `market_data:write`, validates timestamps and numeric OHLCV, locks a matching active entitlement and inserts the observation plus rights provenance atomically.
- The API role receives SELECT-only market data/entitlement metadata access under forced RLS.
- Worker-role template and Phase 11 role ACL tests updated. Real PostgreSQL 16 integration test exercises the writer as the execute-only role.
- No Staging LOGIN or secret was provisioned. API/worker composition, scope assignment and licensed provider activation remain outstanding.


## 2026-12-14 — PR #278 least-privilege ingestion acceptance

- PR #278 merged as `77cdd1caae6c0f5a1e5e2d423368e1092dc53009`; exact PR head `4b6de027861439340b58c9740c5e9eecb29fd3cd`.
- Exact-head NEXORA CI: **1018 passed, 148 skipped**; PostgreSQL 16 Integration, NEXORA PostgreSQL Integration, Security Checks, Browser E2E and OIDC/JWT succeeded.
- Post-merge main NEXORA CI: **1018 passed, 148 skipped**; PostgreSQL 16 Integration, NEXORA PostgreSQL Integration, Security Checks and OIDC/JWT succeeded.
- The real PostgreSQL integration test ran the market-data writer as `nexora_market_data_runtime`, proving EXECUTE-only operation without direct SELECT/INSERT/UPDATE/DELETE on market data or entitlement tables. The SECURITY DEFINER function owner is NOLOGIN/NOBYPASSRLS and has only narrow fixed-function privileges.
- Migration lifecycle test now includes migration 0029 and validates repeatable clean install/checksum tracking.
- Retry-enabled ECB live smoke test passed on P4 branch run `49240429137`.
- No Staging LOGIN, secret or scope assignment was provisioned. Production ingestion worker wiring and licensed provider activation remain open.
