# NEXORA Master Roadmap and Completion Register

**Repository:** `blindmoon2020/NEXORA`  
**Status date:** 2026-12-23 (PR #331 merged; R2 Data Plane adapter under isolated implementation and CI validation)  
**Product mode:** research and decision support; paper execution only  
**Cost policy:** GitHub Free and zero-cost data access for current development; no paid subscription or paid API is assumed.

## 0. Active execution sequence — 2026-12-23

This ordered sequence is the active engineering plan. Each item requires exact-head CI, focused diff review, reproducible evidence and a recorded status update. No stage is declared complete merely because code or a test stub exists.

| Order | Workstream | Acceptance boundary | Current status |
|---:|---|---|---|
| 1 | R2 Data Plane + Control Plane Contract | Separate provider-neutral v2 adapter; Local R2 S3 create-only/upload/download tests; read-only Control Plane contract tests; exact tenant/object/digest/generation checks; prefix-policy evidence must never be represented as object-level WORM or Legal Hold; no remote account/token/bucket/billing | Implementation branch `feature/r2-provider-neutral-adapter-2026-12-23`; CI running; not merged |
| 2 | Recovery / Fault Injection | PostgreSQL 16 crash/replay, claim/consume/ACK/commit faults, Lease Fencing, pool saturation/recovery, duplicate financial-effect prevention; measured throughput, P95/P99, error rate and pool wait in digest-verifiable artifact; synthetic and production RPO/RTO kept distinct | Pending R2 acceptance |
| 3 | Suitability | Versioned policy, explicit consent/revocation, evidence provenance/expiry, contradiction handling, Human Review and immutable decision record; no invented financial thresholds | Pending Recovery acceptance |
| 4 | Data Gateway + Quant | Public sources with verified reuse terms, provenance, timestamps, entitlement and quality gates; ECB historical FX restricted to reference/research, not execution pricing; quantitative regression and independent review | Pending Suitability acceptance |
| 5 | Paper Execution → Reconciliation → Accounting | Atomic PostgreSQL domain transaction, approval binding, idempotency, transactional Outbox/Inbox, crash/replay, reconciliation and recoverable audit; Paper-only, Live disabled | Pending Data/Quant acceptance |
| 6 | Product-wide closeout | Update roadmap/status/architecture evidence, run full regression and security review, record unresolved operational/legal/independent gates; no unsupported production-readiness percentage | After workstreams 1–5 |

**PR #331:** merged to `main` at `492f32be76866a7792abcd9d53a420d27fa0a409`. All six post-merge workflows on that exact commit passed: NEXORA CI, Security, PostgreSQL Integration, PostgreSQL 16 Integration (including the 10-minute worker-pool soak), OIDC/JWT and ephemeral Worker Smoke. This closes the PR #331 code/CI gate only; it does not establish production backup retention, witnessed restore or measured production RPO/RTO.

**Cost and authorization boundary:** Local R2 uses Wrangler/Miniflare and arbitrary local-only S3 credentials. No Cloudflare account, production token, remote bucket, paid activation, or remote API call is authorized by this roadmap.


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

**Priority 5 core engineering acceptance decision (2026-12-09): ACCEPTED only for the defined concurrency/crash-recovery foundation. Full tenant isolation and operational acceptance are NOT ACCEPTED.** PRs #114 and #116 are merged. Evidence recorded in PR #130 includes PostgreSQL 16.16 integration 8/8, independent-connection claims, lease renewal/reclaim, tenant RLS and append-only audit, abrupt worker subprocess termination/restart, new-worker reclaim and stale-token rejection; exact-head required workflows passed. PR #124 subsequently integrated paper-fill outbox emission atomically with the PostgreSQL accounting transaction. This is not production certification: backup/restore, measured RPO/RTO, worker supervision and independent runtime/Security review remain Priority 8 gates. Delivery is at-least-once; consumers must be idempotent; no exactly-once external delivery is claimed.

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

## 5. Immediate sequence — refreshed 2026-12-14

1. **Priority 5:** the PostgreSQL concurrency/crash-recovery core is accepted (PR #114/#116; decision recorded in #130). PR #281 now implements tenant-bound context keys (migrations 0028/0030) and passes exact-head PostgreSQL 16 and PostgreSQL integration checks. PR #282 aligns the administrative provisioner with the application derivation and adds deterministic tests. KMS/HSM custody, rotation/revocation drills, actual Staging migration and independent Security/Database review remain before activation.
2. **Priority 6:** PostgreSQL paper-execution backend core is accepted through PR #138: lifecycle, accounting, outbox, consumer idempotency, reconciliation, FX, long/short crossing and independent-connection races are covered. Linked correction/reversal remains a separately gated accounting extension; it must not mutate immutable fills. No broker dispatch.
3. **Priority 7 (in progress):** PostgreSQL operational actions now fail closed unless an injected OperationalApprovalVerifier validates signed, tenant-bound evidence (PR #263). Implement and independently validate the production verifier; test halt/order races, dual control, approval expiry/revocation and bypass resistance.
4. **Priority 8:** deploy approved KMS/HSM and offsite immutable storage providers, execute witnessed backup/restore and failover drills, measure RPO/RTO, supervise workers, validate runtime grants/RLS, TLS, secrets, monitoring, incident response and independent penetration/security review.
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

- The original Stage 6 baseline contained 331 files. The current repository tree contains 359 tracked files, including this matrix. The matrix covers 358 audit targets (excluding itself to avoid a recursive self-hash).
- The current matrix records 263 focused review records and 95 NOT_REVIEWED targets. By area: source 94/94, tests 87/87, PostgreSQL migrations 27/27, other code/configuration 36/36, and documentation 19/114. These are focused review records, not independent acceptance or engineering-completion percentages.
- Stage 6 is **NOT COMPLETE**. The remaining 95 documentation files require review, cross-dependency analysis and independent acceptance. No 99% engineering-completion percentage is claimed.

### P5–P8 final verification gates

See [P5–P8 Final Verification](audits/P5_P8_FINAL_VERIFICATION_2026-12-13.md) for the focused source review and operational blockers.

- **P5 — Tenant isolation/runtime:** the 27-migration sweep found no missing forced-RLS tenant table among the 37 tenant-owned tables. PR #232 closes pool-allocation leakage on invalid configuration, PR #235 closes P5-F-004 by verifying stored RiskState digests before read, and PR #237 closes P5-F-005 by rejecting future-dated risk snapshots. **TENANT-KEY-001 is Critical:** tenant-context keys are looked up by key_id only and are not bound to a tenant; a process holding the key can sign another tenant context. PR #260 records the migration/provisioning design; implementation requires owner approval. KMS/HSM custody, complete deployed grants, pooler configuration, rotation/revocation drills and off-database immutable audit anchoring remain unverified.
- **P6 — Paper execution/accounting:** PR #233 closes P6-F-004 by enforcing signed worker subject/scope at Python and PostgreSQL trigger boundaries. Still prove deployed API/worker composition cannot instantiate legacy SQLite execution; complete immutable correction/reversal lifecycle and independent reconciliation evidence.
- **P7 — Risk Gate/human approval:** PR #263 adds fail-closed OperationalApprovalVerifier enforcement for kill-switch resume, reconciliation resolution and quarantine release. The production signed-approval verifier, independent Risk/Security sign-off and signed/versioned risk-policy governance remain open. Paper-only; live trading stays disabled.
- **P8 — Backup/recovery/security operations:** PR #256 signs restore-promotion reports and recomputes decision semantics; PR #257 enforces requested retention/legal hold; PR #258 verifies plaintext manifest digest/size before publication; PR #261 requires independent recovery-evidence verification. Production KMS/HSM, offsite immutable backup, measured RPO/RTO, independent restore witness, deployed worker supervision, monitoring and incident-response exercise remain open.

### Stage 7 entry decision

**Stage 7 has NOT started.** Entry remains blocked until Stage 6 is genuinely completed, all Critical/High findings are closed or formally risk-accepted, P1–P8 evidence is independently reviewed, authorized data rights and required Staging evidence exist, and the agreed 99% acceptance criteria are measured and met. Synthetic data, internal CI, or a passing PR cannot substitute for those gates.

Paper Trading remains the only execution mode. No live broker route or client-asset handling is authorized.


## 2026-12-14 — Stage 6 status and newly verified blockers

- Merged #253/#254/#256/#257/#258/#261/#263/#264 with exact-head CI. Worker and administrative provisioning connections require verified TLS; restore promotion uses signed reports; backup retention/legal hold and plaintext manifest integrity are enforced; recovery and sensitive operational actions fail closed without injected verifiers.
- PR #260 records TENANT-KEY-001: the context-key table has no tenant binding and both context establishment/verification functions resolve by key_id only. The migration is not implemented because it invalidates existing keys and requires per-tenant provisioning; explicit owner approval is required.
- PR #259 reviewed storage/backup/restore/runtime controls; PR #262 classified test evidence. Neither report certifies production KMS/HSM, offsite storage, licensed market data, independent Quant or live deployment.
- Current inventory: 359 tracked files; 358 matrix targets excluding the matrix itself; 263 focused review records; 95 NOT_REVIEWED. Stage 6 remains open and Stage 7 has not started.


## 2026-12-15 — PR #281 merged and Stage 6 inventory reconciled

- PR #281 merged at 787e21216aee3a74344363414ba8f473cd96effa after all six exact-head workflows passed: NEXORA CI, Security Checks, PostgreSQL Integration including the isolated PostgreSQL 16 WAL/PITR recovery drill, PostgreSQL 16 Integration, Browser E2E and OIDC/JWT.
- Migrations 0028 and 0030 now enforce the (key_id, tenant_id) binding, UUID tenant FK, immutable tenant identity and unique stored per-tenant signing material. The read-only runtime audit checks these invariants and retains append-only Audit restrictions; Runtime roles still have no direct Audit write or sequence-advance privileges.
- The Stage 6 re-audit identified and PR #282 fixed a provisioning mismatch: the application derives SHA-256(root_secret || canonical tenant UUID), while the old administrative provisioner inserted root bytes. PR #282 now provisions the derived key, guards legacy revocation after migration 0028, adds derivation/UUID tests and updates operator instructions. All six exact-head workflows passed; this is repository-level evidence, not proof of a production key rollout.
- The current repository contains 373 tracked files; the Stage 6 matrix contains 372 audit targets excluding itself. It records 258 REVIEWED_FOCUSED, 9 REVIEWED and 105 NOT_REVIEWED rows (267 focused review records total). These are review counts, not an engineering-completion percentage.
- Stage 6 remains NOT COMPLETE. The 105 NOT_REVIEWED files, independent Quant approval, licensed/authorized market-data Staging, production KMS/HSM custody, independent restore witness, measured RPO/RTO and production approval verifier remain open. Stage 7 remains NOT STARTED; live execution remains disabled.


## 2026-12-15 — Provisioning alignment merged

- PR #282 merged at 4a4713fd01dd242af8f14d3cf810810063a995d0 after all six exact-head workflows passed: NEXORA CI, Security Checks, PostgreSQL Integration, PostgreSQL 16 Integration, Browser E2E and OIDC/JWT.
- NEXORA CI reported 1021 passed and 149 skipped. Skipped tests are not counted as passed.
- The administrative provisioner now derives SHA-256(root secret || canonical tenant UUID) before inserting tenant_context_keys.secret, matching API, PostgreSQL, Outbox and Restore services. The legacy revoke operation refuses to run after migration 0028; tenant-scoped revoke is required thereafter.
- Repository-level provisioning mismatch PROVISIONER-DERIVATION-001 is resolved by PR #282. Production KMS/HSM custody, protected tenant-specific secret injection, rotation/revocation drills and independent Security/Database review remain deployment gates.
- PR #265 was closed as superseded; its useful documentation, education and Stage 6 matrix changes were selectively rebuilt and merged through PR #282.


## 2026-12-15 — Stage 6 105-file focused review and Stage 7 kickoff

- Baseline reviewed: `main` at `a3d0126a64605a32fe1bd62ad1fd3af4510c49aa`.
- Recursive tree: Initial 105-file review baseline: 373 tracked files / 372 audit targets. After Stage 7 PRs #284/#286 added two files, current main is 376 tracked files / 375 audit targets excluding the matrix; both new files were reviewed and added to the matrix.
- All 105 previously NOT_REVIEWED paths received focused dispositions: matrix totals 366 REVIEWED_FOCUSED, 9 REVIEWED, 0 NOT_REVIEWED. See `docs/audits/STAGE6_105_FILE_FOCUSED_DISPOSITION_2026-12-15.md`.
- P3 liquidity implementation gap is closed in current code: liquidity_need_days is mandatory, preserved and flagged; all profiles remain UNASSESSED while policy approval is false. P3 policy itself remains unapproved.
- P2 TENANT-KEY-001 repository defect is closed by merged PRs #281/#282; production IdP/membership/session revocation/KMS and independent review remain open.
- ECB live statistical-reference workflow passed run #49240429137 on its exact code head; this is not a licensed commercial market-price source.
- A separate Python calculation reproduced the standalone synthetic two-asset and three-asset/two-FX Quant known answers. External independent Quant sign-off remains open.
- Migration 0029 provides an EXECUTE-only PostgreSQL market-data writer and passed PostgreSQL 16 integration in PR #278; deployed ingestion composition and approved Staging remain absent.
- Stage 6 remains OPEN; no 99% engineering completion or source-line coverage claim is made. Remaining P1/P2/P3/P4/P5/P6/P7/P8 and production gates are recorded in the focused disposition report.
- Stage 7 (Decision, Paper Execution and Accounting) started on PR #284; PR #286 merged the first PostgreSQL runtime-composition test slice after all six exact-head workflows passed. Stage 6 acceptance remains a hard gate; no live execution is authorized.


### PR #287 exact-head test outcome

PR #287 merged at `7f1dfc321454342d9b752ad094809b2ad1a3ee52` after all six exact-head workflows passed (NEXORA CI, Security, PostgreSQL Integration, PostgreSQL 16 Integration, Browser E2E and OIDC/JWT). NEXORA CI: 1,029 passed / 149 skipped. The PostgreSQL Integration workflow includes `tests/test_postgres_storage.py` so its psycopg/TLS factory case is run with the PostgreSQL dependency installed. Skips remain explicitly separated from passes; no 99% source coverage or Stage 6 acceptance claim is made.


### Stage 7 operational entrypoint decision — PR #289

PR #289 merged at `f2c96f170d9c8318e05ded7c3bd1c2247abf9938`. The repository has a hardened `nexora-worker` CLI and systemd template, but the documented `nexora.handlers.paper:build_handlers` factory is a placeholder and no production handler module exists. This is intentionally fail-closed. Do not start the worker or add a no-op handler. The next Stage 7 package must define approved paper-event topics and payload contracts, then implement only idempotent database-local handlers with PostgreSQL 16 crash/replay tests. No broker or live side-effect handlers are permitted.


## Stage 6 audit closeout — 2026-12-15

The Stage 6 repository inventory/focused file audit is closed as an engineering work package (375 targets reconciled; 366 REVIEWED_FOCUSED, 9 REVIEWED, 0 NOT_REVIEWED). Formal Stage 6 acceptance remains OPEN: independent Quant, authorized tradable OHLCV and Staging, production KMS/HSM and off-database immutable audit anchoring, witnessed restore/RPO/RTO, and independent Security/Risk/Database/Operations sign-offs are still required. See `docs/audits/STAGE6_IMPLEMENTATION_AUDIT_CLOSEOUT_2026-12-15.md`. Stage 7 is active; it does not waive Stage 6 gates.


## 2026-12-22 — Current verified status and next gates

### Current verified engineering state

- Product package metadata remains version 0.8.2; PR #321, #322 and #323 are engineering increments and do not by themselves declare a new product release.
- PR #323 merged at 4f67efd0ea5686779896ff61e4717995f8493955. All six post-merge push workflows passed: NEXORA CI, Security Checks, OIDC/JWT, PostgreSQL Integration, PostgreSQL 16 Integration and Stage 7 Ephemeral Worker Staging Smoke.
- Owner-provided local Windows SeaweedFS 4.51 JUnit XML reports 14 passed, 0 failures, 0 errors, 0 skipped, 5.560 seconds. This is local S3-compatible evidence only.
- The PostgreSQL 16 CI job included a 10-minute worker-pool soak. It is not a multi-hour soak and did not publish throughput or P95/P99 performance measurements.
- PR #324 is a documentation-only refresh of the independent backup/DR review. Its exact-head CI must be completely green before merge; no pending check is considered passed.

### Backup/DR architecture decision

- Keep Backup Core provider-neutral. S3-compatible storage, SeaweedFS/local, SFTP, WebDAV/HTTPS, NAS and future cloud adapters are optional implementations behind the same contract.
- Cloudflare R2 is an optional adapter, not the architecture's single storage dependency.
- R2 bucket lock is a Control Plane policy, not a blind assumption that generic S3 Object Lock headers prove R2 immutability. The R2 lock rules API replaces the complete rule set; any change must preserve all existing rules and must never shorten/remove protection. NEXORA's first adapter slice should be read-only policy verification and fail closed on missing, malformed, conflicting or insufficient rules. Policy mutation remains a separately authorized administrative operation, not an upload-worker side effect.
- R2 pricing currently lists a 10 GB-month Standard storage allowance, 1 million Class A and 10 million Class B requests monthly, with overage charges. Cloudflare's R2 token documentation states R2 must be purchased before an R2 API token can be generated. Therefore free usage does not yet prove no-payment activation for this account; no bucket, token, subscription or billing action is authorized.

### Remaining release gates (not closed)

1. Stage 6: independent Quant, authorized market-data Staging, approved suitability policy, production identity/KMS, immutable audit anchor, persistent Staging and independent Security/Risk/Database/Operations approvals.
2. Priority 8: remote immutable backup, production KMS/HSM, separate writer/restore/admin trust domains, independent restore target and witness, measured representative-volume RPO/RTO, incident/failover exercise.
3. Stage 7/P6/P7: full accounting/ABOR, settlement, fees, financing, tax/corporate actions, immutable correction/reversal, persistent worker supervision and independent operational approval.
4. Stage 8: production web/API/mobile, persona workflows, accessibility and expert-reviewed localization.
5. Business/legal: customer design partners, service classification, licensing, data rights, DPA, KYC/KYB operating model, support and commercial validation.

### Completion reporting rule

No overall percentage is published until a weighted, auditable work breakdown and objective evidence exist. The project is in foundation-to-controlled-paper-pilot engineering, not production release. Stage 6 and Priority 8 remain OPEN. Paper-only; Live Trading disabled.


## 2026-12-22 — R2 Control Plane and competitive benchmark update

- PR #324 merged at 1e3e6212132ef0519b6706d1ffac3c4d3ed9972f after all 8 exact-head workflows passed. It updates the Backup/Restore independent review with #323 post-merge CI and owner-provided local 14/14 SeaweedFS test evidence.
- PR #325 merged a read-only R2 bucket-lock policy verifier after 9/9 exact-head workflows passed. Its scope is GET-only; policy mutation, bucket creation and object operations are excluded. Do not merge until all exact-head workflows pass.
- Cloudflare's S3 compatibility matrix currently marks S3 Object Lock headers and bucket versioning APIs unimplemented. The existing NEXORA S3 provider is not R2-compatible as-is because it requires provider version IDs and Object Lock receipt evidence. A dedicated R2 object adapter plus a generic receipt-contract change is required.
- R2 free allowance does not prove account activation is cost-free; token generation docs state R2 must be purchased first. No purchase, payment method, subscription, bucket or token is authorized.
- See [R2 adapter design](architecture/r2-control-plane-adapter-design.md), [project status report](PROJECT_STATUS_AND_COMPLETION_REPORT_2026-12-22.md), and [competitive benchmark](COMPETITIVE_BENCHMARK_INSTITUTIONAL_WEALTH_PLATFORMS_2026-12-22.md).
- Stage 6 and Priority 8 remain OPEN. Paper-only; Live Trading disabled.


- Independent PostgreSQL 16 restore and RPO/RTO drill runbook: [runbook](runbooks/postgres16-independent-restore-rpo-rto-drill.md). It defines independent trust domains, failure matrix, witness-based RPO and end-to-end RTO evidence. It is design only; no independent Staging restore or production RPO/RTO has been executed.


---

## 2026-12-22 — Authoritative remaining roadmap and product/architecture decisions

**Authority:** This section is the current execution baseline from this date forward. When older dated notes conflict with it, use this section and record a dated amendment rather than silently rewriting history. The roadmap is a gated sequence, not a calendar promise or completion percentage.

### A. Verified repository checkpoint

- PR #325 merged by squash as `29118998e11eaa2ad62e571d8ea92652199347ac`: read-only Cloudflare R2 bucket-lock policy verifier and its tests/design.
- PR #327 merged by squash as `604cf22a4245b59363a72cb681a53afdcc6381a4`: structured PostgreSQL 16 recovery metrics and downloadable CI artifact workflow.
- PR #326 merged by squash as `b647256d6a340b6df51dd4e1312b5eb8e2c082dd`: project status, competitive benchmark, master-roadmap refresh and independent restore runbook.
- The latest `main` checkpoint is `b647256d6a340b6df51dd4e1312b5eb8e2c082dd`. Post-merge workflows for this commit were queued/pending/in progress at the time this section was authored; they are not represented as passed here. Re-check the exact main commit before declaring the post-merge gate complete.
- The owner-provided Windows SeaweedFS 4.51 local S3 suite passed 14/14 with zero failures, errors or skips. This proves local S3-compatible behavior only; it is not a Cloudflare R2 test, remote immutable backup or independent restore.
- PR #327's synthetic PostgreSQL 16 recovery artifact is engineering evidence only. Its logical backup window is not RPO; its PITR data-loss interval is synthetic; its local recovery duration is not end-to-end production RTO.
- PR #325 is a read-only policy verifier, not an enabled R2 storage integration. No R2 account activation, purchase, bucket, API token, remote upload or paid action was performed.

### B. Product decisions — binding until formally amended

| ID | Decision | Rationale and guardrail |
|---|---|---|
| PD-01 | NEXORA remains a research-first, risk-centric, multi-asset portfolio intelligence and wealth-workflow platform. | Preserve the governed chain: Data → Research/AI → Suitability → Portfolio → Independent Risk Gate → Human Approval → Paper Execution → Reconciliation → Accounting → Audit/Reporting. |
| PD-02 | The first product wedge is decision support and portfolio/risk workflow for professional investment teams; family offices and wealth managers are candidate segments, not yet validated customers. | Validate the wedge with interviews/design partners before building a broad CRM, retail trading terminal or generic AI assistant. |
| PD-03 | Initial geographic focus remains a hypothesis: Middle East first, then selected European jurisdictions. | No customer onboarding or marketing in a jurisdiction until qualified legal review, service classification, licensing and data-protection requirements are approved. |
| PD-04 | Paper-only execution is the default and only permitted mode in the current release line. | Live broker dispatch, custody, client-money handling and discretionary management remain disabled until separate legal, operational, quantitative and human approvals. |
| PD-05 | AI is advisory and evidence-linked; it cannot bypass deterministic controls or directly authorize sensitive execution. | Independent Risk Gate may reject; signed tenant-bound human approval is required where configured; every material decision is auditable and reproducible. |
| PD-06 | Risk, suitability, liquidity and data-quality constraints precede return optimization. | Missing, stale, unauthorized, contradictory or unverified inputs fail closed; no unsupported performance/profitability claims. |
| PD-07 | The product must preserve multi-tenant isolation, least privilege and tenant-scoped evidence from ingestion through accounting. | Tenant context is not inferred from user-supplied object paths; runtime roles and database RLS remain mandatory. |
| PD-08 | Web/API/mobile are delivery channels over one governed domain/API contract, not separate business logic implementations. | Build core domain and API contracts first; mobile and broad localization follow stable workflows and accessibility/security review. |

### C. Architecture decisions — binding direction

1. **Provider-neutral core:** define stable internal contracts for market data, identity, KMS, object storage, notification and broker interfaces. Provider adapters are replaceable; no business rule may depend on one vendor's proprietary semantics.
2. **Data Gateway:** separate raw immutable observations from normalized/canonical data and derived analytics. Every observation carries provider/source, instrument identity, event/observation time, ingestion time, timezone, currency/unit, quality flags, entitlement reference and provenance digest. Enforce freshness, schema, range, ordering, duplicate and cross-source checks before downstream use.
3. **Entitlement before ingestion:** every dataset must have documented rights for intended storage, display, redistribution and derived use. A free endpoint is not presumed commercially reusable. Unapproved data is blocked from customer/pilot workflows.
4. **Canonical financial domain:** maintain explicit instrument, account, portfolio, currency, calendar, corporate-action, order, fill, cash, position, fee, tax, settlement and ledger models. Use Decimal/fixed precision, explicit FX provenance and deterministic rounding. Preserve immutable source events and append corrections/reversals rather than rewriting financial history.
5. **Portfolio and Quant:** deterministic calculations and versioned assumptions are the source of truth; AI can explain or propose but cannot silently change model parameters. Record model/data versions, constraints, scenarios, sensitivities and reproducibility inputs.
6. **Independent Risk Gate:** isolate policy evaluation from optimizer/AI proposal code. Risk Gate consumes validated portfolio/order state and versioned limits; failures, missing dependencies and stale approvals reject by default. Risk overrides require authorized dual control and immutable audit.
7. **Approval and execution:** signed, tenant-bound, expiring, single-use approvals bind to the exact action/portfolio/risk snapshot. Paper execution uses transactional state transitions, idempotent inbox/outbox, replay-safe handlers and reconciliation. External broker adapters remain disabled.
8. **Audit and evidence:** append-only decision/audit records, integrity digests, source lineage and evidence manifests. Hashes alone are not a substitute for independent off-host anchoring and custody.
9. **Backup/DR:** generic backup receipts must distinguish provider version IDs from immutable object identities. R2 cannot be used through the existing S3 provider unchanged because its documented S3 versioning/Object Lock compatibility differs. Any future R2 adapter must use unique create-only keys, conditional writes, NEXORA-side encryption, digest verification, policy read-back/drift detection and independent restore evidence.
10. **Security/runtime:** production secrets belong in an approved secret/KMS system, never source or CI logs. Runtime identities are distinct by service and tenant; use TLS, rotation/revocation, egress controls, monitoring, incident response and tested recovery.
11. **Interfaces:** versioned API contracts and authorization are shared across web/mobile. Persian/English/Arabic RTL/LTR support is an early design requirement; other target languages require professional translation and locale review before release.

### D. Remaining execution roadmap — ordered gates

| Order | Work package | Required outputs | Exit/acceptance gate | Depends on |
|---:|---|---|---|---|
| 0 | Post-merge integrity | Re-run and inspect all required workflows on exact `main` SHA; confirm artifacts, branch state and docs links; resolve any regression | All required main workflows completed success; no unreviewed drift | Merged #325–#327 |
| 1 | P1/P5/P8 security and recovery closure | Threat model refresh; production IAM/runtime roles; secret/KMS custody and rotation; TLS/egress; immutable off-host audit; backup encryption; remote copy; restore-only identity; worker supervision; incident runbooks | Independent Security/Database/Operations review; witnessed restore in separate trust domain; measured and owner-approved RPO/RTO; no shared source/restore credentials | 0 |
| 2 | Stage 2 identity and compliance foundations | Jurisdiction matrix; service classification; KYC/KYB/UBO/sanctions/PEP requirements; consent, retention/deletion, manual review and appeal workflow; provider entitlement/legal review | Qualified counsel and compliance owner approve operating model and pilot jurisdiction; no real identity provider assumed until contract/approval | 1 |
| 3 | P3 suitability and behavioral policy | Expert-reviewed questionnaire; capacity vs tolerance; knowledge/experience; objectives/horizon/liquidity; contradictions; vulnerability/bias/locale tests; versioned consent and reassessment | Independent suitability/compliance review; explainable fail-closed policy; human escalation and audit evidence | 2 |
| 4 | P4 Data Gateway and data rights | Provider/dataset entitlement registry; canonical instrument/reference master; FX cross-rate/triangulation; point-in-time history; calendars/corporate actions; ingestion/replay; quality/freshness monitoring | Approved real-data Staging with documented rights; independent Quant reproduces critical results; Security/Risk/Data owners sign off. Synthetic fixtures do not satisfy this gate | 0, 2 |
| 5 | Stage 5 Research and AI governance | Evidence-linked research pipeline; model/provider registry; prompt-injection and untrusted-content isolation; evaluations/drift; privacy/retention review; cost/latency budgets and safe fallback | Independent Quant/Security review; traceable model/data versions; AI cannot bypass Risk Gate or approve execution | 3, 4 |
| 6 | Stage 6 Portfolio and independent risk | Multi-asset optimizer; suitability coupling; liquidity/concentration/turnover/currency/fees/tax constraints; nonlinear and stress testing; scenario/version ledger | Independent Quant validation; approved risk limits; reproducible calculations and fail-closed integration tests | 3, 4, 5 |
| 7 | Stage 7 complete paper decision-to-accounting | End-to-end workflow; full ledger/ABOR; settlement, fees, financing, tax, corporate actions; partial fill/cancel/replace/reject; correction/reversal; reconciliation exceptions; worker supervision and recovery | Independent Risk/Database/Operations acceptance; balanced ledger and idempotent replay under failure; persistent synthetic-only Staging; live mode remains disabled | 1, 3, 6 |
| 8 | Stage 8 customer-facing product | Production API/web; role workflows; accessible dashboards; portfolio/risk/reporting; mobile; audit export; RTL/LTR and expert-reviewed localization | Security/privacy/accessibility tests, customer workflow acceptance and operational monitoring | 2–7 |
| 9 | Controlled paper pilot | Design partners; pilot scope/limitations; DPA/security pack; approved data; onboarding and support; stop criteria; incident and recovery drills | Written sponsor, legal, compliance, Security, Risk, Quant and Operations approvals; no custody/live execution | 1–8 |
| 10 | Commercial release and scale | Jurisdiction licensing/registration; data contracts; service SLAs; pricing/unit economics; support/on-call; HA/DR; independent pen test/model validation; ongoing governance | Formal release board approval for each jurisdiction and product capability; no implied approval from engineering CI | 9 |

**Critical-path rule:** work packages 1–4 can proceed in parallel only where dependencies permit; Stage 5 depends on approved data and suitability constraints; Stage 6 depends on independently validated data/models; Stage 7 depends on Risk Gate and approved workflow; pilot and commercial release are blocked until all preceding gates pass.

### E. Immediate next engineering sequence

1. Confirm post-merge `main` CI for `b647256d6a340b6df51dd4e1312b5eb8e2c082dd`; inspect any failed/cancelled runs and rerun only where appropriate.
2. Reconcile this roadmap with the project status report and README, then merge the documentation update only after exact-head checks pass.
3. Run a focused file-by-file audit of the remaining P1/P5/P8 controls, mapping each finding to code, test, owner, evidence and blocker.
4. Design the provider-neutral immutable object identity/receipt contract before any R2 object adapter. Do not modify the existing S3 contract in a way that fabricates version IDs.
5. Extend PostgreSQL 16 recovery artifacts with repeated larger synthetic drills and explicit witness/acknowledgement records; keep production RPO/RTO as NOT MEASURED until separate trust domains exist.
6. Establish the no-cost Staging path only after host, database, network, TLS and backup constraints are verified. No paid activation or billing commitment.

### F. Change control and completion rules

- This roadmap is the baseline for prioritization and product/architecture decisions. New work must cite the relevant PD/architecture decision and roadmap gate in its PR description.
- Changes to product wedge, geographic launch order, live execution, custody, data entitlements, vendor lock-in or risk authority require a dated decision record and explicit owner approval.
- A stage closes only with code/test evidence where applicable plus independent operational/legal/quantitative approval where required.
- Report `PASS`, `FAIL`, `BLOCKED` or `NOT MEASURED`; do not replace missing evidence with a percentage.
- Never treat a green CI, local SeaweedFS, synthetic recovery metric, design document or adapter interface as production certification.
- No paid service/API activation without explicit approval. Keep paper-only and Live Trading disabled.


---

## 2026-12-23 — Active execution checkpoint (evidence-linked)

This checkpoint supplements the ordered roadmap above. It does not close any production or regulatory gate.

### Recovery / Worker Resilience — merged

- PR #335 was merged into main as commit 7dfe0126aec9638272ca5f54535cf94d3bb94044.
- Exact-head commit tested: 036755e32d1ebd7bd668977a128d26b455cddb7c. All 9/9 required workflows succeeded, including PostgreSQL 16 Integration run 51340162398.
- Final artifact: 17667400384. JSON SHA-256 independently recomputed and matched bfc00e210eefe4178969977a66b6a6adc7681a4cd228d5307d662cfd3830b755; ZIP SHA-256 matched GitHub artifact metadata d98a9e18b5236c662a208da3faa76de968f2739b8fd6b6bdfe3cb8516dee9149.
- PostgreSQL 16 result: 78 passed, 0 failed. Worker capacities 8/16/32 observed. Successful benchmark ACKs: 1,104; measured throughput: 34.019748 events/sec. Event latency P50/P95/P99: 136.188669/1118.493634/1544.145959 ms. Pool wait P50/P95/P99: 0.007331/0.011818/0.023304 ms across 359,441 samples (2 pool wait timeouts).
- Recovery counters: 27 lease takeovers, 7 replays, 4 retries, duplicate suppression Outbox/Inbox 1/7. Negative-path diagnostics: 20 explicitly expected outcomes; 0 unclassified operational errors; measured operational error rate 0.0.
- The initial schema-v1 report incorrectly classified ten asserted negative-path exceptions as unexpected. Schema v2 now matches both exact exception type and exact test case, records diagnostic counts, includes regression tests for false-positive prevention, and fails CI on any unclassified operational error. This changes measurement classification only; it does not suppress pytest failures or change application behavior.
- These are ephemeral synthetic CI measurements, not production throughput/SLO/availability, RPO or RTO. They do not prove off-site immutability or independent remote restore.

### Backup / Restore evidence boundary

- NEXORA PostgreSQL Integration run 51340162343, artifact 17665304263, passed logical restore validation and PostgreSQL 16 physical base-backup manifest verification.
- Synthetic PITR restored markers A/B and excluded marker C; synthetic point-in-time loss window 0.277285s and local recovery-to-query time 1.141771s.
- This remains local synthetic recovery evidence only. Remote fetch, external KMS/IAM separation, independent restore witness, production RPO/RTO and Security/Risk/Database approvals remain NOT MEASURED/BLOCKED. Issue #320 remains open.

### Identity / Membership / Revocation

- PR #336 adds isolated PostgreSQL integration tests for active/disabled membership, signed tenant-context binding, cross-tenant key rejection, digest-only token storage, least-privilege function access, revocation scope, append-only evidence, idempotency and concurrent single-winner behavior.
- Its pre-rebase head 9411e40b9f73863289499ce1c97ede54ce9579a5 passed 9/9 required workflows, including NEXORA PostgreSQL Integration run 51338132938 and PostgreSQL 16 worker soak run 51338132915. However, PR #335 has since advanced main to 7dfe0126aec9638272ca5f54535cf94d3bb94044; PR #336 must merge the new main history and rerun exact-head checks before it can be merged.
- Issue #337 tracks the remaining revocation target/tenant binding and governed membership lifecycle. The current revocation ledger is globally keyed by issuer and token digest and does not persist target subject or revoking tenant. Do not expose administration routes until the tenant/subject policy is explicitly decided and implemented.
- Membership provisioning/offboarding, consent/retention, legal operating model, live IdP/JWKS, and independent Security review remain OPEN. PR #336 is not production identity acceptance.

### Ordered next execution

1. Reconcile PR #336 with the merged main commit, rerun exact-head PostgreSQL 16 and all required checks, review and merge only after the combined tree is green.
2. Complete Stage 2 identity/compliance engineering: revocation tenant/subject policy, governed membership administration, consent and retention/deletion contracts, audit and human review. Obtain legal/Compliance approval separately; do not invent regulatory requirements.
3. Complete P3 suitability: versioned policy, consent linkage, evidence provenance/expiry, contradiction handling, bias/locale validation and mandatory human review; no unapproved financial thresholds.
4. Complete P4 Data Gateway and Quant: licensed data rights, provenance/freshness/entitlement gates, reference FX separated from execution pricing, real-provider integration tests and independent quantitative regression.
5. Complete Stage 7 paper decision-to-accounting: atomic ledger, idempotent Outbox/Inbox, reconciliation, correction/reversal, crash/replay and audit. Live Trading remains disabled.
6. Continue remaining security, backup/DR, product, operational and legal gates in the ordered roadmap; no synthetic CI or design-only evidence closes production acceptance.

**Reporting rule:** keep each gate marked PASS, FAIL, BLOCKED or NOT MEASURED against reproducible evidence. No overall completion percentage is inferred from green CI.


---

## 2026-12-23 — P2 tenant-bound session revocation implementation

- PR #336 is merged as `eac91a2af54f2bf1cd60d897192333bba24c3c6c`; its PostgreSQL 16 combined-tree suite passed 78/78 tests and all 9/9 required workflows. This closes only the tested membership lookup and prior revocation-store integration contract, not production identity onboarding.
- Issue #337 remains OPEN for tenant/subject-bound revocation and governed membership lifecycle.
- Branch `feature/p2-tenant-bound-session-revocation-2026-12-23` adds migration 0033, changes authentication ordering to verify active tenant membership before session registration, introduces a tenant-bound verified-session registry, and requires the database to derive target subject/tenant from signed context and registry, and requires an active tenant_admin membership with the persisted revoke scope plus a transient signed MFA step-up marker. Revocation rows bind a bounded reason code and request correlation UUID to the signed transaction context nonce/key ID as immutable evidence.
- Conservative authority boundary: tenant administrators can revoke only a previously registered session in their own tenant. Existing legacy global revocation rows remain global deny entries; no tenant API can create global revocations. A global compromised-credential workflow remains separate and unimplemented pending explicit security authority and dual-control design.
- ADR: [ADR-0033 — Tenant-scoped verified-session revocation](architecture/ADR-0033-tenant-scoped-session-revocation.md).
- Current state: implementation branch only; PostgreSQL 16 and full CI acceptance are pending. Do not mark P2 closed until same-tenant success, cross-tenant denial, idempotency, concurrent revoke/register behavior, append-only evidence and least-privilege ACLs pass on the exact PR head.
- Remaining P2 work after this boundary: governed invitation/provisioning, role/scope changes, suspension/offboarding, recovery and appeal; session-registry retention/cleanup; live IdP/JWKS contract tests; independent Security and legal/compliance review. No customer identity, production IdP, paid provider or legal compliance claim is involved.
