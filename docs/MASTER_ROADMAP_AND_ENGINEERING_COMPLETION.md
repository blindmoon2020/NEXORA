# NEXORA Master Roadmap and Completion Register

**Repository:** `blindmoon2020/NEXORA`  
**Status date:** 2026-12-22 (PR #324 merged; PR #325 R2 verifier under CI)  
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
- PR #325 proposes a read-only R2 bucket-lock policy verifier. Its scope is GET-only; policy mutation, bucket creation and object operations are excluded. Do not merge until all exact-head workflows pass.
- Cloudflare's S3 compatibility matrix currently marks S3 Object Lock headers and bucket versioning APIs unimplemented. The existing NEXORA S3 provider is not R2-compatible as-is because it requires provider version IDs and Object Lock receipt evidence. A dedicated R2 object adapter plus a generic receipt-contract change is required.
- R2 free allowance does not prove account activation is cost-free; token generation docs state R2 must be purchased first. No purchase, payment method, subscription, bucket or token is authorized.
- See [R2 adapter design](architecture/r2-control-plane-adapter-design.md), [project status report](PROJECT_STATUS_AND_COMPLETION_REPORT_2026-12-22.md), and [competitive benchmark](COMPETITIVE_BENCHMARK_INSTITUTIONAL_WEALTH_PLATFORMS_2026-12-22.md).
- Stage 6 and Priority 8 remain OPEN. Paper-only; Live Trading disabled.


- Independent PostgreSQL 16 restore and RPO/RTO drill runbook: [runbook](runbooks/postgres16-independent-restore-rpo-rto-drill.md). It defines independent trust domains, failure matrix, witness-based RPO and end-to-end RTO evidence. It is design only; no independent Staging restore or production RPO/RTO has been executed.
