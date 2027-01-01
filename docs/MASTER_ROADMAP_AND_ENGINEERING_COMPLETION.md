# P5 Tenant Isolation & Audit Integrity — kickoff continuation (2026-12-31)

**Branch:** `audit/p5-tenant-isolation-integrity-2026-12-31` (based on main `aec7392cd9d9d7de43ff2cbaa9e51ae52b884d77`).  
**P5 status:** engineering audit started; not accepted.  
**Audit report:** [P5 Tenant Isolation Audit & Recovery](P5_TENANT_ISOLATION_AUDIT_RECOVERY_2026-12-28.md).

- Added a read-only PostgreSQL catalog collector, a dedicated PG16.16 workflow, and source-level audit of SECURITY DEFINER routines and trigger functions.
- Clean post-teardown PostgreSQL 16.16 catalog run [52958818623](https://github.com/blindmoon2020/NEXORA/actions/runs/52958818623): **29/29 tests passed**; no fixture trigger/function rows; 37 tenant tables / 37 RLS policies; 10 private tenant tables; 30 active SECURITY DEFINER functions; 50 enabled application triggers; 28 unique trigger functions (6 SECURITY DEFINER); 0 runtime-role memberships; 0 automated findings.
- Artifact 18326024407; ZIP SHA-256 `8370633b947d34929d724920ec38e12df508c62b5546b8646128c3e1b0627840`; independently recomputed JSON SHA-256 `d0d6eac17485eaaeb1ae7ebebeb812bb2d39077622124a3d9e5a4830761d688c`, matching the embedded sidecar.
- All 28 trigger-function definitions and 50 trigger attachments have been inventoried and semantically grouped. Open review items: signed actor attribution for outbox audit, worker/lease-to-subject binding, reconciliation evidence provenance, tenant-control actor binding, TRUNCATE/privileged paths, key-material lifecycle and off-host audit-head anchoring.
- PostgreSQL 16 outbox Crash/Recovery run [52958818645](https://github.com/blindmoon2020/NEXORA/actions/runs/52958818645) is still running; a separate broad integration run [52958818599](https://github.com/blindmoon2020/NEXORA/actions/runs/52958818599) failed on a missing test role and incomplete recovery metrics. No Crash/Recovery acceptance is claimed.
- Detailed review: [P5_FUNCTION_TRIGGER_REVIEW_2026-12-31.md](P5_FUNCTION_TRIGGER_REVIEW_2026-12-31.md).

**Limitations:** evidence is ephemeral CI only. Privileged TRUNCATE/trigger-disable paths, external immutable audit anchoring, actor attribution semantics, deployed Staging catalog/ACL snapshot, witnessed recovery and independent Security/Database/Operations review remain open. P5 is not accepted.

**Upstream gates:** P2 and P3 remain not production accepted. P4's atomic provider-to-PostgreSQL engineering path has exact-head CI and PostgreSQL 16 end-to-end evidence in PR #426, but P4 remains open pending qualified legal/provider rights, independent review and off-host signed audit-head anchoring. This P5 branch does not waive or imply closure of upstream gates.

---

# Verified status update — 2026-12-27 (PR #370)

**Main commit:** `a61f13ab96788a53d6f4a84ea9de8aafc7b1a161`  
**Post-merge verification:** all 7/7 workflows on this exact `main` commit completed successfully (run IDs: 52071742200, 52071742245, 52071742331, 52071742382, 52071742392, 52071742428, 52071742441).

## Verified changes

- PR [#369](https://github.com/blindmoon2020/NEXORA/pull/369) merged to main at `12c0889524da4228655c1582471fe0f781bdf7ca`. Exact-head CI passed 12/12. The Free Staging Compose acceptance workflow applied 36 migrations on PostgreSQL 16.16, provisioned runtime roles, and passed a separate non-superuser read-only catalog/ACL audit. This was an ephemeral CI environment.
- On the #369 merge commit, all seven post-merge workflows passed, including PostgreSQL 16 Integration. The PostgreSQL 16 recovery job completed its Outbox tests, recovery-metrics validation, SHA-256 evidence validation and artifact upload.
- PR [#370](https://github.com/blindmoon2020/NEXORA/pull/370) merged by squash at `a61f13ab96788a53d6f4a84ea9de8aafc7b1a161`, from exact head `045c57c2713eb696187dd683cccb601bfdc1a830`. All 11 exact-head checks passed: CI test and optimizer jobs, Local R2, Free Staging Compose, Browser E2E, S3 Object Lock, Security, Worker Smoke, PostgreSQL Integration, OIDC/JWT and PostgreSQL 16 Integration.
- PostgreSQL 16 recovery artifact for #369 merge commit: run [52059881091](https://github.com/blindmoon2020/NEXORA/actions/runs/52059881091), artifact `17955953871`, GitHub artifact digest `sha256:bf9e082d2002a0c06ec0292ee113162df0bdefa8044863e52bdb77fd5bbfbcf5`.
- PostgreSQL 16 recovery artifact for PR #370 exact head: run [52059991066](https://github.com/blindmoon2020/NEXORA/actions/runs/52059991066), artifact `17956541745`, GitHub artifact digest `sha256:453f9ef847227b30bb5e62f9c3a1508daa730e5ae288555913b4783e9ce1746b`.
- PR #370 adds a dependency-free, read-only PostgreSQL monitoring snapshot with bounded aggregate counters and a disposable local Compose smoke. Its output excludes tenant/user/query/DSN fields. It is not persistent monitoring, alert routing, paging or an on-call service.
- PR #370 adds fail-closed tests for KMS data-key generation and unwrap outages, and verifies that backup-purpose context is passed during DEK generation. These tests use test-only FakeKMS.

## Important limits and outstanding work

- **Post-merge CI on #370 merge commit:** PASS — all 7/7 workflows succeeded: PostgreSQL Integration, Worker Smoke, OIDC/JWT, Security, NEXORA CI (both jobs), PostgreSQL 16 Integration and Local R2. Evidence runs: [52071742200](https://github.com/blindmoon2020/NEXORA/actions/runs/52071742200), [52071742245](https://github.com/blindmoon2020/NEXORA/actions/runs/52071742245), [52071742331](https://github.com/blindmoon2020/NEXORA/actions/runs/52071742331), [52071742382](https://github.com/blindmoon2020/NEXORA/actions/runs/52071742382), [52071742392](https://github.com/blindmoon2020/NEXORA/actions/runs/52071742392), [52071742428](https://github.com/blindmoon2020/NEXORA/actions/runs/52071742428), [52071742441](https://github.com/blindmoon2020/NEXORA/actions/runs/52071742441).
- **KMS purpose-bound unwrap gap:** the current decrypt API does not pass backup purpose/identity context into the KMS unwrap operation. The tests do not prove purpose authorization on unwrap, managed KMS/HSM custody, key separation or production key governance. Track this security-critical API/ADR change and negative tests separately; do not silently infer acceptance from PR #370.
- Backup/PITR evidence remains local and synthetic. It does not prove encrypted external backup, remote fetch, separate-target witnessed restore, production KMS/HSM, or approved production RPO/RTO.
- Monitoring evidence is a one-off ephemeral smoke, not continuous production monitoring or incident-response readiness.
- P2 remains **OPEN / NOT ACCEPTED FOR PRODUCTION**. Independent Security, qualified Legal/Compliance, and Database/Operations reviewers have not supplied signed acceptance. Keep Issue [#337](https://github.com/blindmoon2020/NEXORA/issues/337) open; keep production investor onboarding disabled.
- P3 remains limited to synthetic engineering. No real investor data, production suitability determinations, allocation or execution authority.
- Data Gateway → Quant → Portfolio real-data integration remains gated on independent P2 acceptance, approved source entitlements and independent Risk/Quant controls.
- No paid provider/account/bucket/billing activation is claimed. Paper execution remains the default; Live remains disabled.

## Next ordered actions

1. Main CI checkpoint for `a61f13ab96788a53d6f4a84ea9de8aafc7b1a161` is complete: 7/7 workflows passed.
2. Review and approve a purpose-bound KMS unwrap contract change, including compatibility/migration and negative authorization tests.
3. Complete separate-target encrypted backup/restore, production-grade key custody, approved RPO/RTO, persistent monitoring and incident drills.
4. Obtain signed independent Security, Legal/Compliance and Database/Operations findings for P2.
5. Continue P3 only in the synthetic lane until P2 acceptance is recorded.

---

# NEXORA Master Roadmap and Completion Register

**Repository:** `blindmoon2020/NEXORA`  
**Status date:** 2026-12-26 (main `b31bbd401ba20302b8393a845f3cb83d095fd20a`; all 7/7 post-merge workflows passed; PostgreSQL 16 78/78 and recovery artifact verified; P3 Synthetic Engineering Acceptance recorded; P2 production acceptance remains open)  
**Product mode:** research and decision support; paper execution only  
**Cost policy:** GitHub Free and zero-cost data access for current development; no paid subscription or paid API is assumed.

## 0A. Latest verified status — 2026-12-26

This is the authoritative current checkpoint and supersedes earlier 2026-12-26 checkpoints retained below for historical traceability.

| Workstream | Verified status | Boundary / next work |
|---|---|---|
| CI / PostgreSQL 16 | **PASS — 7/7 post-merge workflows** on main `b31bbd401ba20302b8393a845f3cb83d095fd20a` | PostgreSQL 16 run [51950356631](https://github.com/blindmoon2020/NEXORA/actions/runs/51950356631): 78/78 passed; 639.036263s; 1,256 successful benchmark events; 47.803444 events/sec; event claim-to-ACK P50/P95/P99 70.973473/903.558203/1209.272651 ms; pool wait P50/P95/P99 0.007064/0.009150/0.021822 ms; 605,980 instrumented operations; 20 expected negative-path outcomes; zero test failures and unexpected operational errors; 27 lease takeovers, 7 replays, 4 retries; Outbox/Inbox duplicate suppression 1/7. Artifact ZIP SHA-256 `893208d67db36a563277b1caf068f5707e07c038889bffa20172f05f4c8d5819`; metrics JSON SHA-256 `493ae6448f94942b53dd3798d07eb06945f5b60e29a5c70d35fb4d6bcbad2121`. Synthetic CI evidence only. |
| P3 Suitability | **P3 Synthetic Engineering Acceptance RECORDED** in [P3_SYNTHETIC_ENGINEERING_ACCEPTANCE_2026-12-26.md](P3_SYNTHETIC_ENGINEERING_ACCEPTANCE_2026-12-26.md) | Accepted only for deterministic synthetic domain/orchestration and tested fail-closed boundaries. No real investor data, persistence, API/UI, expert-approved thresholds, legal validation, recommendation/allocation/execution authority or production approval. |
| P2 Identity and access | **OPEN / NOT ACCEPTED FOR PRODUCTION** — Issue [#337](https://github.com/blindmoon2020/NEXORA/issues/337) | Independent Security, qualified Legal/Compliance and operational/restore evidence still required. No real investor identity or suitability data until independent P2 acceptance. |
| Infrastructure engineering | CI and local contract foundations pass; **persistent operational deployment remains OPEN** | Continue no-cost Staging, Backup/Restore, KMS/HSM design/validation and Monitoring packages. No paid provider/account activation or production custody is claimed. Issues [#155](https://github.com/blindmoon2020/NEXORA/issues/155) and [#320](https://github.com/blindmoon2020/NEXORA/issues/320). |
| Data Gateway → Quant → Portfolio | Not yet authorized for real-data/product integration | Begin after independent P2 acceptance and approved data-entitlement, Risk and Quant controls. |

## 0A-old. Previous verified checkpoint — 2026-12-26 (superseded by latest status above)

This section supersedes the 2026-12-23 execution ordering below. Product owner has paused P2 operational closeout at its current state and directed P3 engineering to proceed only in an isolated synthetic-data lane.

| Workstream | Verified status | Boundary / next work |
|---|---|---|
| P2 Identity and access | Code foundations merged through PR #349; P2 remains OPEN / NOT ACCEPTED FOR PRODUCTION | Do not spend the current work cycle on operational P2 closeout. Production IdP trust, HSM/KMS custody, witnessed rotation/incident and lifecycle drills, approved retention, global revocation governance and independent Security/Legal approval remain external gates in Issue #337. |
| CI / PostgreSQL 16 | On PR #361 merge commit `4d329a386cb751d046c793543e71288a074f4504`, all 7/7 observed post-merge workflows passed, including PostgreSQL 16 Integration | Exact-commit PG16 run `51946702170`: 78/78 passed in 657.773903s; 1,192 successful benchmark events at 30.455503 events/sec; event claim-to-ACK P50/P95/P99 134.99228/1490.108073/1925.673297 ms; pool wait P50/P95/P99 0.010249/0.013776/0.033362 ms; 326,384 instrumented operations; 20 expected negative-path outcomes; zero test failures and zero unexpected operational errors; 27 lease takeovers, 7 replays, 4 retries; Outbox/Inbox duplicate suppression 1/7. Artifact ZIP SHA-256 `928e5af52b7272676e1def597aac09f57f3319fdf03bbb44416bcaf72f17d817`; metrics JSON SHA-256 `0986f0034b57a74778416062d01cbf7d748dc25da9b0255dd5be8e209cea7324`. ZIP digest and internal JSON digest were independently recomputed and matched. Synthetic CI evidence only, not production SLO/RPO/RTO certification. |
| Infrastructure engineering | Ephemeral Worker Staging Smoke and Local R2 CI passed on PR #361 merge commit; no persistent production-like Staging or managed KMS/HSM has been evidenced | Engineering test infrastructure supports isolated synthetic P3 work. Operational completion remains open: persistent Staging, independently controlled KMS/HSM custody, external encrypted backup/restore with separate-target witness and measured RPO/RTO, production monitoring/alerting/on-call, incident/failover drills and independent assurance. Track deployed evidence under Issues #155 and #320; do not activate paid services or assume a free tier without verified account eligibility and owner approval. |
| P3 suitability | PRs #350, #352, #353, #354, #358 and #361 are merged; #361 adds fail-closed assessment orchestration | Synthetic domain implementation is merged. Verify exact-commit post-merge CI, then close remaining synthetic integration/regression gaps (including review/appeal/audit chain end-to-end contracts and malformed/duplicate/replay cases). Automated success only opens human review; no recommendation, allocation or execution authority. No persistence/API/UI or real investor data. |
| Data Gateway + Quant | Not yet accepted as a completed workstream | Resume after the P3 domain boundary is stable; verify source licensing/entitlements and independent quantitative review. |
| Paper Execution / Accounting | Paper-only foundations exist | Continue after Data/Quant; Live remains disabled. |

**P3 implementation boundary:** The 2026-12-26 product-owner instruction supersedes the earlier design-only sequencing only for isolated, deterministic, synthetic-data domain code and tests. PostgreSQL persistence of investor data, live identity integration, production APIs/UI, client-facing suitability decisions and downstream investment/execution integration remain blocked until independent P2 acceptance is recorded. No financial or liquidity thresholds, legal rules, psychometric validity or approval quorum may be invented.

## 0. Historical execution sequence — 2026-12-23 (superseded by current status below)

This was the ordered engineering sequence as of 2026-12-23 and is retained for historical traceability. It is superseded by the verified 2026-12-26 status and execution boundaries in Section 0A.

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
| P2 — Identity and access revocation | #227, #228, #337, PR #341, PR #342, PR #343 | PR #341 tenant-bound session registry/revocation; PR #342 ADR-0034; PR #343 adds Migration 0034, versioned server-owned role policies with database-enforced privilege classification, tenant/initiator-scoped idempotent hashed invitations, audited expiry transitions, distinct MFA approver for portfolio-write/paper-submit/risk-approve and administrative roles, OIDC pre-membership acceptance, bounded JSON API routes, transaction-bound actor-session revalidation, version-checked suspension/offboarding, atomic tenant session invalidation, append-only lifecycle audit and session-registration row-lock fencing | PR #343 implementation is unmerged; exact-head CI and PostgreSQL 16 integration are pending. Tests cover idempotency replay/token non-redelivery, privileged approval, role derivation, tenant isolation, stale MFA, revoked actor sessions, suspension/offboarding and registration/suspension races. P2 remains OPEN: existing-admin dual-control bootstrap, role/scope change workflow, invitation revocation, recovery/appeal, approved retention policy, global emergency authority, live IdP/JWKS/key rotation, production secret custody, operational drills and independent Security/legal review remain incomplete. No production authorization. |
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

1. Complete and verify post-merge PostgreSQL 16 workflow for PR #342 commit `46799d9f006e72b908de648490e2f8156686ec23`; do not infer success from the other green jobs.
2. Implement and test P2 lifecycle on the dedicated branch: invitation/provisioning, server-owned role/scope policy, privileged grants with distinct initiator/approver and recent MFA, suspension/offboarding with tenant-scoped session invalidation, idempotency and immutable audit. Migration 0034 and API/service/tests are in progress; merge only after exact-head PostgreSQL 16 and Security CI pass. Keep global emergency revocation outside tenant-admin authority.
3. Verify route-level wiring of verified OIDC `amr=mfa`/`auth_time` and `require_step_up` into every sensitive identity route; the service signs the transient database MFA marker only after trusted verification. Add negative tests for forged claims, missing/stale MFA, cookie auth and oversized/ambiguous JSON.
4. Define session-registry retention/cleanup only after an accountable legal/compliance owner approves the retention schedule. Never purge append-only revocation or material decision audit evidence through routine cleanup.
5. Complete P3 suitability: versioned policy, consent linkage, evidence provenance/expiry, contradiction handling, bias/locale validation and mandatory human review; no unapproved financial thresholds.
6. Complete P4 Data Gateway and Quant: licensed data rights, provenance/freshness/entitlement gates, reference FX separated from execution pricing, real-provider integration tests and independent quantitative regression.
7. Complete Stage 7 paper decision-to-accounting: atomic ledger, idempotent Outbox/Inbox, reconciliation, correction/reversal, crash/replay and audit. Live Trading remains disabled.
8. Continue remaining security, backup/DR, product, operational and legal gates in the ordered roadmap; no synthetic CI or design-only evidence closes production acceptance.

**Reporting rule:** keep each gate marked PASS, FAIL, BLOCKED or NOT MEASURED against reproducible evidence. No overall completion percentage is inferred from green CI.


---

## 2026-12-23 — P2 tenant-bound session revocation (PR #341 merged)

- PR #341 was merged by squash as `a1a645c80b4f53fd00657466be730d4f9d02a05e`.
- All 12 checks on exact PR head `942d117bad16f4a1bbb727ac6c3c3cf88ef34b25` succeeded, including PostgreSQL 16, PostgreSQL Integration, Security, OIDC/JWT, CI, S3 Object Lock, Local R2, Chromium E2E and Worker Smoke.
- Post-merge workflows were created on the exact merge commit. Their results are tracked separately; pre-merge success is not a substitute for post-merge confirmation.
- Migration 0033 registers verified sessions only after cryptographic JWT verification and active tenant membership. It stores a digest of the token identifier, subject, tenant and expiry; it does not store raw JWT or raw `jti`.
- Tenant revocation derives actor/tenant from signed transaction context and target subject/expiry from the private registry. The database requires an active `tenant_admin`, persisted revoke scope and a signed MFA step-up marker. Revocation evidence binds a bounded reason code and correlation UUID to the signed context nonce/key ID and is append-only.
- Tenant administrators can revoke only sessions registered in their own tenant. Legacy global revocations remain deny-only. No tenant API can create a global revocation; global compromised-credential response remains a separate unimplemented dual-control security-authority workflow.
- ADR-0033: [Tenant-scoped verified-session revocation](architecture/ADR-0033-tenant-scoped-session-revocation.md).

### P2 remains OPEN — implementation and operational blockers

1. Governed invitation/provisioning, role/scope changes, suspension/offboarding, recovery and appeal workflows are not implemented.
2. The current API is read-only. There is no membership-administration or session-revocation route, and the database MFA marker is not yet wired to a trusted route. OIDC verifier recognizes `amr=mfa` with `auth_time`; the action-specific `require_step_up` helper exists, but route enforcement remains unimplemented.
3. Session registry retention/cleanup policy is undefined. No deletion schedule is inferred.
4. Global emergency revocation remains unimplemented pending an explicit authority model and dual-control design.
5. Live IdP/JWKS lifecycle, key rotation, production secret custody, operational offboarding drills, independent Security review and jurisdiction-specific legal/compliance approval remain BLOCKED / NOT MEASURED.
6. No production identity onboarding, KYC/AML compliance, legal authorization or customer identity readiness is inferred from this PR or CI.

### Next P2 design/implementation boundary

The next package is a governed membership lifecycle. It must keep roles/scopes server-owned, bind each transition to tenant/target/version/request correlation, require independent approval for privileged grants, and atomically invalidate only the affected tenant's sessions on suspension/offboarding. Invitations must use hashed single-use expiring tokens; recovery/appeal must not silently restore access. Retention and jurisdiction-specific obligations remain subject to qualified approval. See ADR-0034 for the proposed state machine and acceptance contract.



## P2 continuation — governed role changes, cancellation, recovery and appeal (2026-12-25)

- PR #343 has been merged as `e94bc4e61f08f97c460cefea2c442e67ee1c6272`; its exact PR head had 9/9 successful workflows. Post-merge checks on `main` are being verified separately.
- Next P2 scope is specified in ADR-0035 on branch `feature/p2-role-scope-recovery-appeal-2026-12-25`.
- Remaining implementation: versioned role/scope changes; invitation cancellation; durable recovery/appeal cases; dual-control continuity/reconstitution for existing administrators.
- Mandatory gates: two distinct fresh-MFA actors for privilege increases/reinstatement, decision-hash and policy binding, atomic one-time approval, tenant isolation, append-only audit, session revocation and PostgreSQL 16 race/crash/replay tests.
- P2 remains OPEN. No role/scope change, cancellation, appeal, recovery, or administrator reconstitution is considered complete until implementation and exact-head CI evidence are reviewed.


## 2026-12-25 — P2 governance implementation checkpoint (PR #344)

**Verified merge:** PR #344 merged by squash at `3df6e10fd085115e931f30f174e46b859ccdbb18` after 9/9 required PR workflows passed on exact head `cc56b779399b4927cdda8aeb83c51ecafb1c6f60`. The branch included migration 0035, governed invitation cancellation, server-policy-derived role/scope changes, two-person approval and suspended-member reinstatement, OIDC-verified recovery/appeal submission, independent human review, API boundary tests and PostgreSQL lifecycle tests.

**Post-merge main CI:** initiated on exact merge SHA `3df6e10fd085115e931f30f174e46b859ccdbb18`; status at this document checkpoint: pending. Do not mark the post-merge gate passed until every required main workflow completes successfully on this exact SHA.

**PostgreSQL 16 CI evidence (pre-merge exact head):** migration/lifecycle integration job passed; independent PG16 recovery instrumentation reported 78/78 tests passed, 1,240 successful events, throughput 51.628438 events/s, claim-to-ack P95 601.510102 ms and P99 836.769445 ms, zero test failures and zero unexpected operational errors. Artifact ZIP SHA-256: `37fb2d52b91d6e72e1a59ac09d7afbdbdf131186e1c1b010886c244211c65467`. This is synthetic/CI evidence, not production backup, production RPO/RTO, availability or performance certification.

**P2 status: OPEN / NOT ACCEPTED for production.** PR #344 closes a material implementation slice only. Remaining blockers include live IdP/JWKS trust and key rotation, production secret custody, operational suspension/offboarding/recovery drills, retention and cleanup policy, global emergency revocation authority decision, independent Security/legal review, and jurisdiction-specific compliance/consent/retention decisions. Issue #337 remains open. P3 Suitability implementation is gated until P2 receives its required independent security/governance acceptance; design requirements may be prepared, but do not claim P3 has started or P2 is complete.


### Verified post-merge PostgreSQL 16 and main CI evidence (2026-12-25)

All 8 post-merge workflow runs observed on exact `main` merge SHA `3df6e10fd085115e931f30f174e46b859ccdbb18` completed successfully: NEXORA CI, PostgreSQL Integration, PostgreSQL 16 Integration, Security Checks, OIDC/JWT, Stage 7 Worker Smoke and Local R2 (plus one duplicate successful NEXORA CI run). The PR #344 pre-merge head had already passed all 9 PR workflows.

**Post-merge PG16 worker recovery artifact** (run [51752403705](https://github.com/blindmoon2020/NEXORA/actions/runs/51752403705), artifact `17836426213`): 78/78 tests passed; 1,192 successful benchmark events; 34.582411 events/sec; claim-to-ack P50/P95/P99 126.390375/1220.646690/1593.684527 ms; pool wait P50/P95/P99 0.009202/0.012775/0.028478 ms; 403,934 instrumented operations; 20 expected negative-path outcomes; zero unexpected operational errors; zero test failures; 27 lease takeovers, 7 replays, 4 retries; duplicate suppression 1 Outbox / 7 Inbox. ZIP SHA-256: `a9cfdb32359f7f9fce2619170728e378c24d1d366abf9eba918769f6dfddcf8a`; metrics JSON SHA-256: `4216457b28523a4b20ce79642f88afd88da2cb820d1d0eb0e3c3d7250a327d68`.

**Post-merge PG16 backup/PITR artifact** (run [51752403709](https://github.com/blindmoon2020/NEXORA/actions/runs/51752403709), artifact `17834588571`): logical custom archive 1,894 bytes; backup 0.121276 s; restore 0.095150 s; backup-window proxy 0.202574 s; restore validation passed; logical-backup RPO explicitly not measured. Physical base backup 40,401,472 bytes; manifest verified; four archived WAL segments; synthetic PITR data-loss window 0.271609 s; markers A/B restored and marker C excluded; local recovery start-to-query 1.138727 s. ZIP SHA-256: `ac3e30aee37e85c7aa002188b93855e6bbcd3cc379a66b8819909cf66f5075d7`; JSON SHA-256: `a82d40c0c6105f291d9d58fb43072df584cc07c6d911260eba8f74bb3ad47c51`.

Both artifacts were downloaded, their ZIP hashes matched the GitHub artifact digests, and the JSON hashes were recomputed from the extracted files. These are **ephemeral synthetic CI results only**. They do not prove off-site backup, independent restore witness, production RPO/RTO, remote fetch/KMS recovery, or production SLOs. Issue #320 remains open.


## 2026-12-25 — P2 session registry retention guard (PR #347; validation pending)

Migration 0036 adds an immutable per-tenant versioned retention-policy ledger and a bounded cleanup function for expired verified OIDC session registry rows only. There is no default retention duration or active policy. Cleanup is fail-closed until an independently approved policy with an evidence digest exists; the latest disabled policy blocks cleanup. The operations runtime requires signed tenant context and `identity:session:cleanup`, and has function-only access. Each batch is append-audited. Revocation and membership audit ledgers and invitation records are not deleted. PostgreSQL 16 CI and security acceptance are pending; no policy is configured and no scheduled cleanup is enabled. See ADR-0036.

P2 remains OPEN / NOT ACCEPTED. External legal/compliance and independent Security review must approve the actual duration before any tenant policy is activated.


## 2026-12-25 — Live OIDC integration and key-rotation gate

PR #346 merged at `11c17465279b72862e7240dd3c456c21fd388e31` after 9/9 exact-head workflows passed. The ephemeral TLS Keycloak 26.3.3 test performed authorization-code + PKCE, validated state, obtained a real access token, and verified its signature through live HTTPS JWKS with the existing NEXORA verifier. Required `iss`, `aud`, `sub`, `jti`, `iat`, `nbf`, and `exp` claims passed. The fixture uses an explicit Subject mapper and a per-run not-before claim; no verifier rule was relaxed.

**Remaining P2 engineering gate:** live signing-key rotation with overlap and JWKS cache refresh is under implementation in PR #348. ADR-0037 defines the test contract. Do not mark key rotation complete until a new-key token verifies after cache refresh and a prior-key token remains valid while the old key is published.

Production IdP trust anchors, private-key custody, HSM/KMS, rotation operator governance, key-compromise response, production overlap duration and independent Security review remain separate deployment gates.


## 2026-12-26 — P2 live OIDC key rotation merged; production acceptance remains gated

- PR #348 merged to `main` at `c9dfe640b671da964e46f8a0fa745c87651f0cd1`; exact PR head `81824b260a2445e18aadbb0ab9c5724cb7709c53` passed 9/9 required workflows.
- Live Keycloak 26.3.3/TLS OIDC rotation test passed 2/2: new signing key, live JWKS refresh for unknown `kid`, and overlap acceptance of old/new tokens.
- PostgreSQL 16 run [51899803843](https://github.com/blindmoon2020/NEXORA/actions/runs/51899803843) passed 78/78 tests and the configured 10-minute worker-pool soak. Artifact ZIP SHA-256: `6eda1d982f866f5080ab989933192565b86b479d99e40cc3de2e179b88d98711`; metrics JSON SHA-256: `19ef115c9b168cdbaa1efc37461be57a7a60efcd298816aa11ce2e736892e46c`. Synthetic CI evidence only; not production RPO/RTO or performance certification.
- Merge commit: `c9dfe640b671da964e46f8a0fa745c87651f0cd1`. Post-merge main workflows are pending at the time of this entry and must be checked on the exact SHA.
- P2 remains **OPEN / NOT ACCEPTED for production** pending production IdP/trust-anchor and HSM/KMS governance, key-compromise/rotation drill, approved session retention policy, independent operational lifecycle drills, global emergency revocation authority decision, and independent Security plus qualified Legal/Compliance approvals. Issue #337 remains open.
- **P3 is gated:** do not implement suitability policy or collect/act on investor suitability data until independent P2 acceptance is recorded. P3 scope remains versioned policy, consent/revocation, evidence provenance/expiry, contradiction handling, human review and immutable decision audit; no invented financial thresholds.


## 0B. P3 property/metamorphic and audit-chain milestone — 2026-12-26

PR #358 merged to `main` at `c940121c8f40911b03c12686603b41eaa81cafe3`.

- Exact-head PR CI: 9/9 workflows successful.
- Post-merge `main` CI: 7/7 workflows successful.
- Python suite: 1,222 passed, 186 skipped.
- PostgreSQL 16: 78 passed, 0 failed in 655.59s.
- Recovery soak: 1,216 successful events; 32.835879 events/sec; claim-to-ACK P50/P95/P99 = 125.243724 / 1310.731509 / 1747.561645 ms.
- Pool wait P50/P95/P99 = 0.009624 / 0.018288 / 11.523668 ms.
- 27 lease takeovers; Inbox duplicate suppression 7; Outbox idempotency 1.
- Zero unexpected operational errors; zero test failures.
- Recovery metrics SHA-256: `67148ad93aaf60812492fa49b1d35fb2ab13c934f23e7f754afd35b8e5803275`.
- Artifact: [PostgreSQL 16 recovery metrics](https://github.com/blindmoon2020/NEXORA/actions/runs/51934541844/artifacts/17907522000), artifact digest `sha256:c9269add716de60cc4e8d15b70763fbb2d5eaf76cab89af0d3d7b0ae72bb3009`.

The P3 property/metamorphic tests cover exact policy-version selection, consent scope and revocation monotonicity, evidence freshness/scope, contradiction permutation invariance, non-compensable invalid evidence, and no authority escalation across approval, rejection, appeal and re-review. The synthetic audit chain verifies sequence, tenant scope, monotonic timestamps, duplicate IDs, hash links, tampering and refusal to append to an invalid chain.

These are CI and synthetic-domain results only. The audit chain is not a durable append-only store, signed record, trusted timestamp or external anchor. Production integration remains blocked by P2 acceptance and the open operational infrastructure gates above.


## P3 synthetic orchestrator — merged checkpoint (2026-12-26)

- PR #361 merged to `main` at `4d329a386cb751d046c793543e71288a074f4504` (head `4470acb28d60f07ccf50952e2fee16220d92138b`).
- Exact-head and post-merge evidence must be recorded separately; post-merge `main` CI passed 7/7 workflows, including PostgreSQL 16 Integration run `51946702170` (78/78 tests; recovery artifact hashes independently verified).
- Implements exact-version policy selection, purpose/tenant/subject-bound consent, evidence completeness and provenance/freshness checks, contradiction routing, synthetic ReviewCase creation and tenant-scoped SHA-256 audit-chain append.
- Outcomes are blocked or pending human review only. All three investment/allocation/execution authority flags are hard-false.
- Tests use synthetic fixtures; no persistence, API/UI exposure, live identity integration or real investor data. Production integration remains blocked by P2 Issue #337.


## 0C. PR #361 post-merge PostgreSQL 16 recovery evidence — 2026-12-26

- Exact main commit: `4d329a386cb751d046c793543e71288a074f4504`.
- Post-merge workflows: 7/7 successful (NEXORA CI, Security, PostgreSQL Integration, PostgreSQL 16 Integration, OIDC/JWT, Local R2 and ephemeral Worker Staging Smoke).
- PostgreSQL 16 run: [51946702170](https://github.com/blindmoon2020/NEXORA/actions/runs/51946702170), job `160609188791`; 78/78 tests passed in 657.773903 seconds.
- Recovery/soak: 1,192 successful benchmark events; 30.455503 events/sec; claim-to-ACK P50/P95/P99 134.99228/1490.108073/1925.673297 ms; pool wait P50/P95/P99 0.010249/0.013776/0.033362 ms.
- 326,384 instrumented operations; 20 expected negative-path outcomes; zero unexpected operational errors; zero test failures; 27 lease takeovers, 7 replays, 4 retries; Outbox/Inbox duplicate suppression 1/7.
- Artifact [postgres16-worker-recovery-metrics](https://github.com/blindmoon2020/NEXORA/actions/runs/51946702170/artifacts/17912081861), ZIP SHA-256 `928e5af52b7272676e1def597aac09f57f3319fdf03bbb44416bcaf72f17d817`; metrics JSON SHA-256 `0986f0034b57a74778416062d01cbf7d748dc25da9b0255dd5be8e209cea7324`. Both were independently recomputed and matched.
- Synthetic CI evidence only. This does not establish production throughput/availability, persistent Staging, off-site backup, independent restore, or production RPO/RTO.


---

## 2026-12-27 — P3 synthetic regression hardening (validation pending)

- PR #371 merged at `12ec7f5722c4282e2ab1b99bc94e0bdf2bb82c7b`; exact-head CI passed 9/9. Post-merge main workflows are tracked on that exact merge SHA.
- Post-merge main CI: Security, PostgreSQL Integration/WAL-PITR, OIDC/JWT, NEXORA CI, Local R2 and ephemeral Worker Staging Smoke succeeded. PostgreSQL 16 Integration run `52077827430` remained in progress at this checkpoint; do not mark the 7/7 main gate complete until it succeeds and uploads its recovery evidence.
- P3 source review identified missing defensive invariants in direct `AssessmentResult` construction: review-case scope was not bound back to the assessment, and supplied audit chains were not independently verified by the result object.
- Branch `test/p3-assessment-result-integrity-2026-12-27` adds fail-closed checks and synthetic regression tests for tenant/subject/purpose/policy/evidence binding, audit-chain validity and audit tenant isolation. Exact-head CI is pending; no passing result is claimed.
- Continue synthetic-only P3. No real investor data, persistent investor evidence, production API/UI, recommendation, allocation or execution authorization before independent P2 acceptance.
- P2 remains OPEN / NOT ACCEPTED under Issue #337; independent Security, Risk, Legal/Compliance and operational approvals remain separate mandatory gates.


## 2026-12-27 — P3 audit aggregate binding follow-up (validation pending)

- Source review found a valid same-tenant hash chain could still cross assessment aggregates; the assessment result boundary also did not bind its first audit event to the exact assessment status.
- Branch `test/p3-audit-aggregate-binding-2026-12-27` adds aggregate, status-event and follow-up-event-type checks plus synthetic regressions for a foreign assessment aggregate and event-type mismatches.
- Run independent exact-head CI and merge only after every required workflow succeeds.
- Continue synthetic-only P3. P2 Issue #337 remains OPEN / NOT ACCEPTED; no real investor data or production authorization.


## 2026-12-27 — P3 canonical Assessment payload binding (validation pending)

- Branch `test/p3-assessment-payload-digest-binding-2026-12-27` binds the first Assessment audit event's `payload_sha256` to the existing canonical digest of status, policy ID/version, evidence IDs and reason codes.
- Adds a regression in which a valid hash-linked chain carries an unrelated payload digest and must be rejected at the `AssessmentResult` boundary.
- Run exact-head CI and merge only after all required workflows succeed; then independently verify post-merge `main` CI.
- Synthetic-only integrity check; it is not a signature, durable audit persistence or external anchoring. P2 Issue #337 remains OPEN / NOT ACCEPTED.


## 2026-12-27 — PR #374 post-merge PostgreSQL 16 and security-audit evidence

- Exact main commit: `f6ec51efeb7a6d52d32147f25e40f7eb717bfbf6`; all 7/7 push workflows succeeded.
- PostgreSQL 16 run [52093181349](https://github.com/blindmoon2020/NEXORA/actions/runs/52093181349): 78 passed, 0 failed, 2 warnings; duration 638.942422 seconds. `NEXORA_SOAK_SECONDS=600`; the 600-second tenant-context/pool reuse soak and the separate 12-second producer/consumer soak both passed.
- Artifact [postgres16-worker-recovery-metrics-52093181349](https://github.com/blindmoon2020/NEXORA/actions/runs/52093181349/artifacts/17969943402), ID `17969943402`. ZIP SHA-256: `e5db09d86161d9025014b2f5f7ff5c4a8f66e2ef3d63b4bd6f2c666676a4320f`; JSON SHA-256: `8e7bca92abda972d129f708ac9f56f4ec8cdef99cc3ee50570be7eee60d7906a`. Independently recomputed from downloaded bytes and matched.
- Metrics: 583,970 instrumented operations; 1,248 successful events; 48.537195 events/sec; claim-to-ACK P50/P95/P99 71.906093/879.290961/1212.770959 ms; pool wait P50/P95/P99 0.007465/0.009633/0.023112 ms; 27 lease takeovers, 7 replays, 4 retries, 8 duplicate suppressions; zero unexpected operational errors; 20 expected negative-path outcomes; zero test failures.
- PostgreSQL Integration backup/WAL-PITR artifact [52093181305](https://github.com/blindmoon2020/NEXORA/actions/runs/52093181305/artifacts/17969029241), ID `17969029241`. ZIP SHA-256: `657c7ccec34650bd68c72bb7c7fe0e462299eb4ce775c26f9d121cab8131e016`; JSON SHA-256: `22118cf0ca79a6a3b68f83ffa95b29e0604a753c1a9a035904431d83f8469048`. Logical restore passed; synthetic PITR restored A/B and excluded C. Not a production RPO/RTO measurement.
- The PostgreSQL Integration log's runtime-security audit failure is an expected negative-path probe. The test first runs the audit cleanly, temporarily grants API UPDATE on `outbox_audit`, expects the audit to reject the ACL drift, then revokes the grant in `finally`. A later test verifies all forbidden API privileges and sequence USAGE are absent. The complete suite passed; this is not evidence of a persistent runtime grant.
- P2 Issue #337 remains OPEN / NOT ACCEPTED; no production or real-investor-data authorization follows from synthetic CI.


---

# Verified checkpoint — 2026-12-28 (P2/P3/P4/P5)

**Current main base for this P5 review branch:** `3669c79a84afb556e61e5a98fdb3897785e64f8f`.  
**Decision boundary:** this checkpoint records engineering evidence, not production acceptance.

| Priority | Verified state | Remaining gate |
|---|---|---|
| P2 — Identity, membership, recovery, tenant revocation | Engineering changes and prior synthetic PG16 CI evidence exist. Purpose/resource-bound KMS unwrap is proposed in PR #379; exact-head 10/10 workflows were reported successful. | OPEN / NOT ACCEPTED FOR PRODUCTION. Independent Security, qualified Legal/Compliance, Database/Operations witness, persistent Staging, production IdP/KMS, approved governance, witnessed external restore and incident/alert evidence remain outstanding. |
| P3 — Suitability and behavioral governance | ACCEPTED for synthetic engineering only. PRs #372–#374 and #377 record aggregate/event/digest integrity and acceptance evidence. | Production P3 remains blocked by P2 and independent Risk/Legal/Compliance review. No real investor data, client-facing suitability, recommendation, allocation or execution. |
| P4 — Data Gateway and Quant | PR #378 public-series rights gates are merged. PR #380 adds temporal provenance to the gateway/storage contract, Decimal multi-FX reference, joint FX stress and covariance conditioning diagnostics. Exact-head PostgreSQL 16 push/PR runs `52231715214` and `52231720655`: each 78/78 passed, 0 failures; recovery artifact JSON SHA-256 values independently matched their embedded manifests. PR #382 adds Migration 0037 and `PostgresTemporalMarketObservationWriter`; its first three PostgreSQL 16 attempts failed at `SELECT ... FOR UPDATE` because the least-privilege owner has no market-table UPDATE grant. Latest branch commit `4cbd129acc120b619279d73076ee8d68b46f4659` replaces row locking with transaction-scoped advisory serialization and adds a concurrent replay test; exact-head CI is pending. | OPEN / NOT ACCEPTED. Database-backed series-rights approval is still missing; PostgreSQL 16 must pass on the corrected #382 head; external Quant/Security review and exact series-rights approval remain. |
| P5 — Tenant isolation, audit integrity and recovery | Draft PR #381 records the source audit. PostgreSQL 16 on exact P5 head `6a28c6a5c758d860416de8c0028eff56f7f6b00f`: 78/78 tests passed, 0 test failures and 0 unexpected operational errors; artifact JSON SHA-256 `6acaf994c13c8d23bfed6faa30b9bd29f5eb7c9afedcd31215cb30cea37bb95c` matched its embedded digest. A scan of all 36 migrations found legacy GUC-based RLS policies in 10 migrations; migration 0023 hardens routines but does not replace those table policies. | OPEN / BLOCKED. Add restrictive signed-context RLS guards and catalog-driven PG16 negative tests for forged `nexora.tenant_id`; complete ACL/SECURITY DEFINER/partition review and audit/restore verification. No P5 acceptance claimed. |

## Latest P4 test evidence

- NEXORA CI push run: `52231715209`; test and optimizer jobs passed.
- Full suite: 1,308 passed, 186 skipped, 0 failed, 2 warnings (8.02s).
- Focused temporal/FX/Quant suite: 49 passed, 0 skipped, 0 failed (0.315s).
- Evidence artifact: `p4-temporal-fx-quant-evidence`, ID `18024591258`.
- GitHub artifact digest and independently recomputed ZIP SHA-256: `1d029d6a7d580ed63e3df798d26f4298fbc9c2b51b082e82e9f6022abd94f867`.
- Artifact manifest exact tested head: `ac0b50010f967ae42345f52c648199dce609e340`.
- The 186 skipped tests include PostgreSQL suites in generic CI because `NEXORA_TEST_POSTGRES_DSN` is not configured. This is not a PostgreSQL 16 pass.

## Current PRs

- [PR #378 — P4 public-series rights gates](https://github.com/blindmoon2020/NEXORA/pull/378) — merged to `main`.
- [PR #379 — purpose/resource-bound KMS unwrap](https://github.com/blindmoon2020/NEXORA/pull/379) — open/draft; exact-head CI success does not replace independent Security or production key-custody evidence.
- [PR #380 — P4 temporal, FX and Quant validation](https://github.com/blindmoon2020/NEXORA/pull/380) — open/draft; dedicated PostgreSQL 16 passed, external review/rights gates remain.
- [PR #382 — P4 durable PostgreSQL temporal provenance storage](https://github.com/blindmoon2020/NEXORA/pull/382) — open/draft, stacked on #380; first PG16 attempts exposed a least-privilege locking defect; corrected head CI pending.
- [PR #381 — P5 tenant isolation/audit/recovery kickoff](https://github.com/blindmoon2020/NEXORA/pull/381) — open/draft; source-audit plan and initial findings only.

PR #378 is merged; PRs #379–#382 remain unmerged. Paper execution remains the only permitted execution mode; live trading and production investor data remain disabled.


## 0D. P5 two-tenant adversarial and Crash/Recovery checkpoint — 2026-12-31

**Current P5 audit branch:** `audit/p5-tenant-isolation-integrity-2026-12-31`  
**Dedicated two-tenant/catalog workflow:** [52933088588](https://github.com/blindmoon2020/NEXORA/actions/runs/52933088588)  
**PG16 worker Crash/Recovery workflow:** [52927314069](https://github.com/blindmoon2020/NEXORA/actions/runs/52927314069)

- Dedicated P5 PG16 gate: **6/6 passed in 1.08s** — RLS read/write isolation, missing context fail-closed, portfolio API tenant scoping, cross-tenant approval invisibility, tenant-bound key non-reuse, and catalog invariant audit.
- Catalog artifact: ID `18316670938`; ZIP SHA-256 `7b91d823718f972b744fe6a1868150a9edd2379a70e9b7aae547e4f64fb6e34a`.
- PG16 Crash/Recovery: **78/78 passed**, 0 failures, 0 unexpected operational errors; process termination, transaction rollback, lease reclaim/fencing, replay/idempotency, backend/database restart, pool reuse and multi-tenant worker stress exercised.
- 10-minute worker-pool context soak: 574,449 successful operations; 0 failed operations; 0.0% measured error rate (synthetic CI only).
- Recovery metrics JSON SHA-256: `7d21d0dcfdc0d78a1e65970aa858e9ebd8605893b2e510338cab7f36d13a086b`; artifact ID `18315020769`.

**Still open:** detailed SECURITY DEFINER business-logic/dynamic-SQL review, Trigger transition semantics, complete private/partition ACL review, deployed Staging catalog/ACL evidence, external audit anchoring and independent Security/Database/Operations review. CI evidence is not production certification. **P5 remains OPEN / NOT ACCEPTED.**


## 0E. P5 SECURITY DEFINER search-path trust gate — 2026-12-31

- The P5 catalog collector now resolves SECURITY DEFINER `search_path` entries and records schema owners/CREATE grantees. It rejects missing schemas, runtime-owned schemas and CREATE grants to PUBLIC/runtime roles.
- Six negative-path unit tests cover PUBLIC/runtime CREATE, runtime ownership, unresolved schemas and safe pinned paths.
- Dedicated P5 PG16 run [52933883299](https://github.com/blindmoon2020/NEXORA/actions/runs/52933883299): **12 passed in 0.70s**, zero automated catalog findings; artifact ID `18317650583`, ZIP SHA-256 `85bb6061270fefa9846ce9a99bd105e4aecef4616acfcea790ae3e0e0d5d2cbe`.
- Remaining manual source review of all 30 SECURITY DEFINER bodies and 51 triggers, full ACL inventory, deployed Staging evidence and independent review remains open. P5 is still OPEN / NOT ACCEPTED.


## 0F. P5 missing/forged/expired tenant-context gate — 2026-12-31

- Added PostgreSQL 16 adversarial checks proving that a forged legacy `nexora.tenant_id` GUC cannot authorize RLS access and an expired, otherwise correctly signed tenant context is rejected.
- Dedicated P5 workflow [52934854325](https://github.com/blindmoon2020/NEXORA/actions/runs/52934854325): **14 passed in 0.96s**, 0 automated catalog findings; artifact ID `18317900734`, ZIP SHA-256 `b81c161fba5f4de0bc382b8478199f8b492f478e2205f322dfa7d6231ca00ef2`.
- P5 synthetic CI now covers missing, forged, expired and cross-tenant context cases. Deployed Staging evidence, complete source/ACL review, external audit anchoring and independent Security/Database/Operations acceptance remain open.


## 0G. P5 detailed function/trigger review — 2026-12-31

- Added `docs/P5_FUNCTION_TRIGGER_REVIEW_2026-12-31.md` with a live-catalog review of all 30 SECURITY DEFINER functions and all 50 application triggers.
- Focused P5 PostgreSQL 16.16 run [52954304191](https://github.com/blindmoon2020/NEXORA/actions/runs/52954304191): **29 passed, 0 failed**; artifact ID `18325888337`, ZIP SHA-256 `0033fa9374c2822f03fcabebb4931267eac8bef15f89758d28131851618617e8`.
- Catalog: 37 tenant relations/37 RLS policies; 10 private tenant tables; 30 SECURITY DEFINER functions; 50 enabled application triggers; 28 distinct trigger functions; 0 runtime-role memberships; 0 automated findings.
- Fixed database-side signed actor/scope checks for paper-account initialization, paper fills, membership audit writes and paper-order lifecycle events. Removed test-only key-provisioning trigger contamination and expanded trigger-function catalog checks. Added a negative test for a paper fill missing the signed `paper_order:fill` scope.
- P5 is still OPEN / NOT ACCEPTED pending the full crash/recovery rerun after aligning paper lifecycle test actors with signed tenant context, deployed Staging evidence, external immutable audit anchoring and independent review.


### P5 Crash/Recovery rerun status — 2026-12-31

- First full PR-code PostgreSQL 16 run [52954087049](https://github.com/blindmoon2020/NEXORA/actions/runs/52954087049): 75 passed / 3 failed in 651 seconds. Failures were stale paper lifecycle test actor fixtures, not a rollback of the signed-subject trigger guard.
- Updated the outbox integration fixtures to use the signed tenant subject `outbox-test-service`.
- Full reruns are queued: [52956697493](https://github.com/blindmoon2020/NEXORA/actions/runs/52956697493) and latest-head [52957108037](https://github.com/blindmoon2020/NEXORA/actions/runs/52957108037). Current-code Crash/Recovery acceptance remains pending.


### P5 execution continuation — 2026-12-31 (latest)

- Clean catalog workflow [52958818623](https://github.com/blindmoon2020/NEXORA/actions/runs/52958818623) completed **29/29 passed** on PostgreSQL 16.16; artifact ID `18326024407`; ZIP SHA-256 `8370633b947d34929d724920ec38e12df508c62b5546b8646128c3e1b0627840`; catalog JSON SHA-256 `d0d6eac17485eaaeb1ae7ebebeb812bb2d39077622124a3d9e5a4830761d688c`.
- Catalog reconciliation: 50 enabled application triggers, 28 unique trigger functions, 6 SECURITY DEFINER trigger functions, 0 fixture rows; all 28 definitions captured and 50 trigger attachments accounted for.
- Full source semantics and residuals are recorded in `docs/P5_FUNCTION_TRIGGER_REVIEW_2026-12-31.md`.
- Crash/Recovery run [52958818645](https://github.com/blindmoon2020/NEXORA/actions/runs/52958818645) is still in progress at the PostgreSQL 16 outbox test step; no artifact is available and no result is claimed.
- Commit `61c64dba614e4632644e2f7715d9ec9b52306f05` adds three negative PostgreSQL tests for signed-subject mismatch after context establishment, distinct worker-subject/DB-principal audit attribution, and runtime/operations TRUNCATE/trigger-disable denial. The tests have not yet run on PostgreSQL 16; the earlier Crash/Recovery run does not include this commit.
- **Identity boundary remains open:** the new mismatch test covers an already-established signed context only. Initial worker identity binding when no context exists still requires a trusted worker-to-subject mapping; passing `worker_id` into context establishment is not independent authentication.
- **Current P5 decision:** OPEN / NOT ACCEPTED. Continue two-tenant and crash/recovery validation, privileged-owner controls, signed evidence provenance, external audit anchoring, and independent review. Do not merge PR #427.


### Exact-head CI launched for current P5 branch head — 2026-12-31

Current branch head: `7682d3cc44332c6c4213584720231e8f522f1f3e`.

- PostgreSQL 16 Integration [52959914951](https://github.com/blindmoon2020/NEXORA/actions/runs/52959914951) — running; the job is still initializing its PostgreSQL service. This workflow includes the outbox crash/recovery instrumentation and is the first exact-head execution that can validate the newly added negative tests.
- P5 Tenant Isolation Catalog Audit [52959914691](https://github.com/blindmoon2020/NEXORA/actions/runs/52959914691) — running; PostgreSQL service initialization in progress.
- NEXORA CI [52959914669](https://github.com/blindmoon2020/NEXORA/actions/runs/52959914669) — queued.
- Worker Soak [52959914653](https://github.com/blindmoon2020/NEXORA/actions/runs/52959914653) — pending.
- Security Checks [52959914720](https://github.com/blindmoon2020/NEXORA/actions/runs/52959914720) — queued.
- S3-Compatible Backup Integration [52959914677](https://github.com/blindmoon2020/NEXORA/actions/runs/52959914677) — queued.
- Local R2 Integration [52959914746](https://github.com/blindmoon2020/NEXORA/actions/runs/52959914746) — completed successfully; no artifact was returned by the artifact listing.

The older Crash/Recovery run [52958818645](https://github.com/blindmoon2020/NEXORA/actions/runs/52958818645) remains in progress on an earlier source commit and has no artifact yet. It is tracked separately and is not substituted for exact-head validation. No current-head PostgreSQL result or SHA-256 is claimed until the new run completes and its artifact is independently verified.


### PostgreSQL 16 recovery artifact independently verified — 2026-12-31

Run [52958818645](https://github.com/blindmoon2020/NEXORA/actions/runs/52958818645), source commit `639bc26f352abad66445fad3ab8a9fa39c5d9cd2`, completed successfully. Artifact ID `18327083954` was downloaded and independently checked:
- ZIP SHA-256: `9d6de8c91455a8da017f44cbc1bddaaf21bd649d72e027100c1b672277800fa4` — matches GitHub artifact digest.
- JSON SHA-256: `26fef577e76fba25ce5783e2b7b4457ff7f8ea798ba8deffebb44bd7c3d4a32c` — matches the embedded sidecar and `sha256sum -c`.
- 78/78 tests passed; 1,264 successful benchmark events; 58.409577 events/sec; 599,007 instrumented operations; zero unexpected operational errors; 27 lease takeovers; 7 replays; 4 retries; Inbox duplicate suppression 7; Outbox enqueue idempotency 1.
- This is an earlier source commit and does **not** include the three new negative tests. It is valid recovery baseline evidence only.
- Exact-head run [52959914951](https://github.com/blindmoon2020/NEXORA/actions/runs/52959914951) on commit `7682d3cc44332c6c4213584720231e8f522f1f3e` remains in progress at the PostgreSQL 16 outbox test step and has no artifact yet. It must validate the three new tests before they can be marked passing.
- P5 remains OPEN / NOT ACCEPTED. Do not merge PR #427.


### Exact-head PostgreSQL 16 recovery verification — 2027-01-01

- Run [52964289937](https://github.com/blindmoon2020/NEXORA/actions/runs/52964289937) completed successfully on commit `95b2f1144626159acb276378f7ebc957e134e5f3`; all nine workflow steps succeeded.
- Artifact `18329074284`; ZIP SHA-256 independently verified against GitHub digest: `b4c6a37fd27784cd22a76a68dbbecb862bf23c6c91989cf3b402c91a2d19cf69`.
- JSON SHA-256 `1db6cf874b55399a7ef9207504fe6af7c909904fe2f3427bb9a320b985a04b9d`, exact match with embedded sidecar; schema version 3.
- **83 passed / 0 failed.** JSON test inventory explicitly contains all three new P5 negative tests, including both worker/operations role parameterizations.
- Metrics: 1,136 successful benchmark events; 39.372391 events/sec; claim-to-ACK P50/P95/P99 130.953955 / 799.076965 / 1,103.91828 ms; 295,386 instrumented operations; zero unexpected operational errors; 21 expected negative-path outcomes.
- The expected PermissionError from the signed-subject mismatch test is correctly classified; validator requires the three test names in JSON.
- This is synthetic CI evidence only. Initial worker identity authentication, privileged owner/superuser controls, external audit anchoring, deployed Staging evidence and independent reviews remain open.
- **P5 remains OPEN / NOT ACCEPTED.** PR #427 remains Draft and unmerged.


### Broad PostgreSQL integration follow-up — 2027-01-01

- Run [52964289783](https://github.com/blindmoon2020/NEXORA/actions/runs/52964289783) failed before WAL/PITR: one lifecycle actor test attempted `SET LOCAL ROLE nexora`, but its fixture creates `nexora_runtime_test`.
- Commit `5053d1270ee0798062c07f317dfadbed2d2d84c1` changes only that test role reference to the fixture-provisioned `nexora_runtime_test`.
- The WAL/PITR step was skipped because the preceding pytest step failed; the two-drill metrics assertion then failed because only the logical backup drill had been recorded. WAL/PITR itself was not executed in that run.
- The runtime-security audit's failure log was the expected negative half of a test that temporarily grants UPDATE to the API role to prove the auditor detects ACL drift, then revokes it in a `finally` block.
- Fresh PostgreSQL 16 and broad PostgreSQL integration workflows are pending against the corrected head. No result is claimed until both complete.
- The focused exact-head P5 recovery run [52964289937](https://github.com/blindmoon2020/NEXORA/actions/runs/52964289937) remains successful: 83/83, schema v3, all three negative tests present in JSON, ZIP and JSON hashes independently verified.
- P5 remains OPEN / NOT ACCEPTED.


---

# Verified checkpoint — 2027-01-01 (P5 and local web staging)

## P5 — Tenant isolation, audit integrity and recovery

**Exact tested source head:** `c633e373924bd552f5bfc0eb2dda78cd5bd66f02`.

- PostgreSQL 16 Worker/Outbox run [53101392639](https://github.com/blindmoon2020/NEXORA/actions/runs/53101392639): 84 passed, 0 failed; 3 required P5 negative-test names present; 0 unexpected operational errors.
- Worker benchmark: 1,168 successful events, 34.35236 events/sec; claim-to-ACK P50/P95/P99 119.260563 / 1,287.874152 / 1,821.469536 ms; worker capacities 8/16/32; 27 lease takeovers, 7 replays, 4 retries.
- PostgreSQL 16 backup/WAL-PITR run [53101392699](https://github.com/blindmoon2020/NEXORA/actions/runs/53101392699): all steps passed; PostgreSQL 16.16; 4 archived WAL segments; base backup manifest verified; PITR restored markers A/B and excluded C. Synthetic PITR data-loss window 0.763887 seconds; recovery-start-to-query 1.029589 seconds.
- Both ZIP artifact SHA-256 values were independently recomputed and matched GitHub's artifact digests. Worker JSON digest also matched its embedded sidecar.
- Detailed evidence: [P5 PostgreSQL 16 Recovery Evidence](P5_POSTGRES16_RECOVERY_EVIDENCE_2027-01-01.md).

**Disposition: OPEN / NOT ACCEPTED.** These are ephemeral synthetic CI results, not production RPO/RTO or SLA evidence. Initial worker identity binding, privileged owner/superuser paths, external signed/off-host audit anchoring, deployed persistent Staging, restore witness and independent Security/Database/Operations review remain open. PR #427 remains Draft/open/unmerged.

## Local Web Staging workstream

A separate branch, `feature/local-staging-web-2027-01-01`, was created from `main` at `aec7392cd9d9d7de43ff2cbaa9e51ae52b884d77`. It is intentionally isolated from PR #427 and begins with a loopback-only static web shell, local CMD launcher, health contract and tests. It does not yet connect the authenticated API, PostgreSQL, external providers or live market feeds. The detailed plan is in [LOCAL_WEB_STAGING_PLAN.md](LOCAL_WEB_STAGING_PLAN.md).

The local web workstream does not replace or reorder P1–P8. The next implementation gates remain secure local execution, authenticated API composition, rights-approved data adapters, tenant-scoped read-only portfolio views, Risk Gate and paper-only workflow, then a measured prolonged test period.
