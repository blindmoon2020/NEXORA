# NEXORA Engineering Acceptance Audit — Priorities 1–8

**Audit date:** 2026-12-10  
**Repository:** `blindmoon2020/NEXORA`  
**Audit type:** repository-evidence review and acceptance-gate definition; not an independent third-party certification.  
**Execution mode:** paper-only. Live Trading remains disabled.

## Executive decision

**Engineering completion is NOT declared. No 99% aggregate or per-priority score is awarded.** The current repository contains substantial implementation and CI evidence, but the available evidence is uneven: some priorities have merged core implementations, while independent validation, Staging deployment, licensed data entitlement, backup/restore drills and external reviews remain open.

The latest verified Priority 7 implementation is PR #153 (tested head `e045fec6e595b89ad25ce3a5dc4cde00da5b3af9`, merge `e9cb7c5b9c7eef2a060410b9b3ee93a5cbd5f2cf`). Its exact-head evidence was NEXORA CI 852 passed / 86 skipped, Portfolio Optimizer 6 passed, and PostgreSQL Integration, PostgreSQL 16, Security, Browser E2E and OIDC/JWT successful. Documentation PR #154 merged at `ee5c9cb214b67cae3e231c6be246d9640cb842ef`; post-merge main NEXORA CI, Security and OIDC/JWT runs were successful. This is strong CI evidence, not proof of deployed Staging or independent sign-off.

## Evidence and status matrix

| Priority | Current evidence in repository | Current decision | Remaining acceptance evidence |
|---|---|---|---|
| P1 — Instrument Master | Roadmap records canonical instrument foundations; detailed final audit evidence was not established in this review. | **Not accepted** | Complete file-level inventory; required-field coverage; canonical ID uniqueness; venue/exchange, currency, multiplier, tick/lot, calendars, lifecycle and corporate actions; missing/ambiguous instrument fail-closed tests; independent data-domain review. |
| P2 — FX Conversion | Roadmap records direct-pair foundations; inverse/cross-rate and independent benchmarks remain. | **Not accepted** | Direct/inverse/cross route matrix; quote convention; bid/ask/spread; timestamp/freshness; missing-leg and conflicting-source behavior; triangular consistency; high-precision known-answer benchmark and documented numerical tolerance. |
| P3 — Independent Risk State | PostgreSQL versioned state store is recorded as merged. | **Core implementation present; operational acceptance open** | Exact-head CI references; concurrent expected-version CAS; atomic snapshot/audit/head; forced RLS under actual runtime role; append-only integrity; rollback, process restart, backup/restore and replay evidence. |
| P4 — Multi-Asset Portfolio Risk | PR #88–#98 evidence recorded; deterministic benchmarks and Risk Gate hardening. The P4 source re-audit explicitly says synthetic benchmarks do not establish real-market validity and no independent Quant sign-off is recorded. | **Not accepted at 99%** | Independent Quant reproduces covariance, factors, contributions, FX and stress independently; ill-conditioned/near-singular tests; approved Risk Policy/Suitability limits; authorized zero-cost data Staging with entitlement evidence where available; independent Security/Operations review. |
| P5 — Concurrency & Crash Recovery | Core accepted in roadmap based on PostgreSQL 16.16 tests, independent connections, lease renew/reclaim, crash/restart and stale-token rejection. | **Core engineering accepted; production recovery open** | Backup/restore, measured RPO/RTO, worker process supervision, failover and independently witnessed recovery drills. |
| P6 — Paper Execution & Reconciliation | PostgreSQL atomic fill/accounting/outbox, lifecycle, Decimal reconciliation, FX/fees, tenant RLS and race tests recorded as merged. | **Backend core accepted; full operational acceptance open** | Independent expected-vs-observed cash/position source; complete partial-fill/cancel/reject/late-event matrix; linked correction/reversal design; consumer recovery and dead-letter operations; independent Quant/Security/Operations review. |
| P7 — Kill Switch & Human Approval | PR #148/#151/#153 merged; signed portfolio/instrument binding, expiry/revocation, immutable evidence, atomic order admission, worker composition and DB-local idempotency tests. Exact-head CI passed. | **Internal implementation and CI passed; Staging and independent acceptance open** | Real Staging runtime grants/RLS; deployed gateway/TLS probes; migration rollout/rollback; deployed worker supervision; independent Security, Risk and Database reviews; witnessed restore/RPO/RTO. See Issue #147 and Issue #155. |
| P8 — Runtime & Security | Runtime-role test foundations, API controls, signing interface, recovery-evidence validation and PR #153 worker identity checks. | **Foundations present; operational acceptance open** | Actual KMS/HSM, secret rotation, deployed TLS/edge, SIEM/alerts, SBOM and penetration test, encrypted immutable backup, witnessed restore, measured RPO/RTO, incident and failover exercises. |

## Measurable acceptance protocol

A priority may be accepted only when all applicable criteria below have attached evidence. A percentage is not calculated by counting features or skipped tests.

1. **Traceability:** each requirement maps to code, test, exact commit SHA, workflow run and owner.
2. **CI:** all required workflows succeed on the exact PR head and post-merge main. Report passed, failed and skipped separately. Skipped tests are never counted as passed.
3. **Negative behavior:** every invalid, missing, stale, future, unauthorized, cross-tenant, replayed and inconsistent input has a test proving fail-closed behavior.
4. **Concurrency:** race tests use independent database connections or processes; assert durable row counts and state, not only return values.
5. **Fault recovery:** inject failure before/after durable transaction boundaries; prove rollback or deterministic recovery after restart.
6. **Database security:** test with the actual non-owner runtime role, forced RLS, least privilege and tenant identities; verify zero cross-tenant visibility or mutation.
7. **Numerical validation:** independent known-answer/reference implementation; documented tolerances, units, conventions and stability tests. Synthetic fixtures validate code behavior only.
8. **Data rights:** each real dataset has a recorded provider, endpoint, delay, rate limit, attribution, storage/cache, redistribution, customer-display and AI-processing entitlement. Unknown rights mean blocked.
9. **Operational evidence:** Staging topology, configuration, logs, TLS checks, backup manifest, restore evidence, measured RPO/RTO and runbook execution.
10. **Independent review:** reviewer is distinct from implementer; record role, scope, commit reviewed, methodology, findings/severity, remediation and explicit sign-off. Self-review cannot satisfy this gate.

## Priority 7 Staging test plan

Run only in isolated Staging with synthetic test tenants and no customer or broker credentials.

| Test | Procedure | Pass condition |
|---|---|---|
| Runtime role | Connect using deployed worker/app identity; inspect role attributes, memberships and table ownership. | NOSUPERUSER, NOBYPASSRLS, NOINHERIT, no role memberships, no tenant-table ownership. |
| Tenant isolation | Create two test tenants; attempt cross-tenant reads/writes against approval, order, outbox and audit tables. | Zero cross-tenant rows returned; all unauthorized writes denied. |
| Approval binding | Issue signed approval for portfolio A/instrument X; submit portfolio B or instrument Y. | Rejected before consumption; zero order created. |
| Replay | Repeat same idempotency key, then use a different key after approval consumption. | Same key returns same logical order; different key rejected; exactly one order exists. |
| Revocation/expiry | Revoke approval and separately use expired approval. | Both rejected; no order and no unintended approval consumption. |
| Kill switch race | Race halt activation against order admission using independent connections. | Once halt transaction wins, no later order is admitted; outcome is deterministic and auditable. |
| Worker recovery | Kill worker after lease claim and restart another worker after lease expiry. | Work is reclaimed; stale lease token cannot acknowledge; no duplicate DB-local effect. |
| Migration safety | Upgrade a disposable prior-version DB; exercise downgrade/restore procedure on a separate clone. | Schema and data checksums match expected state; historical NULL-target rows remain unchanged; rollback/restore evidence attached. |
| Gateway | Probe TLS, certificate chain, forwarded headers, auth, rate/request limits, tenant boundary and invalid market observations. | No plaintext or trust bypass; unauthorized requests denied; stale/future/invalid observations rejected. |
| Backup/restore | Take encrypted immutable backup and restore to isolated target. | Integrity and tenant scope verified; actual elapsed RPO/RTO measured and signed by witness. |

## Global release gates

- No unresolved Critical or High security finding.
- No known cross-tenant data leakage or authorization bypass.
- No missing/ambiguous instrument, stale/future price, unapproved dataset or invalid risk state silently accepted.
- No broker dispatch or live execution path enabled.
- No production claim based solely on CI, synthetic data, an adapter interface or a recovery-evidence data structure.
- No paid data dependency during the current zero-cost development constraint. Free access must still be checked for actual commercial and customer-display rights.

## Work tracking

- [Issue #147](https://github.com/blindmoon2020/NEXORA/issues/147): portfolio-bound signed approval and independent Security/Risk/Database acceptance.
- [Issue #155](https://github.com/blindmoon2020/NEXORA/issues/155): Priority 7 Staging evidence and full P1–P8 audit checklist.
- [Priority 4 Engineering Acceptance Status](PRIORITY4_ENGINEERING_ACCEPTANCE_STATUS_2026-12-09.md).
- [Priority 4 Source Re-audit](PRIORITY4_REAUDIT_2026-12-09.md).
- [Priority 8 Runtime & Security Plan](PRIORITY8_RUNTIME_SECURITY_PLAN.md).

## Limitations of this audit

This review inspected the current main-branch README, master roadmap, Priority 4 acceptance/re-audit documents, Priority 5 and 6 plans, Priority 7 approval plan, Priority 8 runtime/security plan, Issue #147, PR #153 and PR #154 metadata and recorded CI evidence. It is a repository-evidence synthesis, not a complete line-by-line audit of every source file in priorities 1–8, not a deployed Staging test, and not an independent third-party review. Those tasks remain explicit gates rather than being represented as complete.

**Final decision:** Engineering package remains **IN PROGRESS**. No 99% score, engineering completion declaration, production certification or live-trading authorization is granted.
