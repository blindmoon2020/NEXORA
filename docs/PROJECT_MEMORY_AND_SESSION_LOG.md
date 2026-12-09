# NEXORA — Project Memory, Conversation Summaries & Session Log

> Durable engineering memory for continuity across ChatGPT sessions. This file records verified project decisions and actions; it is not a verbatim export of chat history.

## Mission and business objective

NEXORA (NEXORA — Institutional Portfolio Intelligence) is being built as the technology foundation for an institutional **investment management, risk management and wealth management company**. It must not drift into a generic AI toolkit or a standalone trading bot.

The product must ultimately support the complete controlled investment-management lifecycle:
1. Client onboarding, identity/mandate and investor suitability/behavioral risk profiling.
2. Secure multi-source market, instrument, FX, portfolio and reference-data ingestion with provenance and quality controls.
3. Research and multi-asset intelligence, with specialist AI agents acting as research assistants rather than autonomous authorities.
4. Quantitative portfolio risk, allocation and construction.
5. Independent Risk Gate with policy-based rejection authority.
6. Human-approved decisions and paper execution, reconciliation and audit.
7. Institutional reporting, monitoring, client servicing and wealth/risk oversight.

Primary priorities: capital protection and security first; risk management before return optimization; no unsupported performance/profitability claims; no live trading before independent technical, quantitative, security and operational validation. Paper Trading is the default.

## Governance and development rules

- The independent GitHub repository `blindmoon2020/NEXORA` is the primary code source of truth.
- Original repositories (`aurora-quant-platform`, `AURORA-CAPITAL-`, `AURORA_PROJECT`, `AURORA-CEO`) must not be deleted, overwritten or directly modified without explicit approval.
- `AURORA-CEO` remains the education source of truth. Only approved/final educational documents may be mirrored.
- Work on dedicated branches; inspect real source; write meaningful unit/integration/regression/security tests; run checks on exact code heads; update documentation; open PRs.
- User has explicitly authorized automatic merging of NEXORA PRs **only when all required tests/checks are successful**. Do not ask again for that approval. Never merge if checks fail, are pending/unknown, or there are unresolved material security/integrity concerns. Verify merge result.
- Never claim a file, test, workflow, branch or PR exists unless verified from GitHub/tool output.
- Keep development within free GitHub capabilities where feasible; do not assume paid plan upgrades.
- AI may recommend; the independent Risk Gate may reject; sensitive actions require authorized human approval. AI does not bypass policy.
- No production/customer data or live broker connection is implied by disposable CI tests.

## Architecture domains

1. Data Gateway & Data Quality
2. AI Intelligence & Specialist Agents
3. Quantitative Research Engine
4. Investor Suitability & Behavioral Profiling
5. Portfolio Construction & Allocation
6. Independent Risk Gate
7. Execution, Paper Trading & Reconciliation
8. Web, API & Mobile Interfaces
9. Security, Audit & Governance

## Current technical baseline

- Prototype version: 0.1.0.
- Initial scope: Data, Risk, Portfolio, Execution.
- An earlier local test result of 47/47 was reported but must not be treated as official until independently reproduced in repository CI.
- The repository's current CI baseline and stage-specific evidence must be tied to exact commit SHAs in their acceptance reports.
- Public repository status was confirmed by user and repository inspection.

## Recorded milestones (verified in project work)

### PRs #82, #84, #85
These were merged into the repository's main branch in the earlier session. They covered instrument metadata provenance, FX conversion foundations, and independent risk-state evidence. Exact merge SHAs previously recorded in the project session context.

### Phase 3 — PostgreSQL Risk State Store
- Dedicated branch: `phase3/postgres-risk-state-store`.
- PR #86 was merged successfully after the user authorized automatic merge for PRs with successful required tests.
- Merge commit: `f593c6248c1d8d41d58ead00ba0e4dca395c1a23`.
- Implementation includes atomic snapshot/audit/head writes, optimistic version conflict, per-account row locking, monotonic timestamps, immutable snapshot/audit rows, append-only hash-chain verification, tenant RLS and PostgreSQL migration lifecycle.
- The exact code head previously tested was `0e257106c6c7065c2c73a6f5eedc22341a83966e`; a docs-only follow-up commit was `9c65a0d573cdad8f00e49f5292ecf31e5a718c64`.
- On the tested code head, recorded CI evidence: NEXORA CI 756 passed / 53 skipped; PostgreSQL 16.16 integration successful (48 successful integration indicators); Security Checks, Browser E2E Chromium, OIDC/JWT and optional portfolio optimizer workflows successful.
- Acceptance was reported as 99% engineering implementation acceptance, not production readiness. Remaining gates include independent security/code review, runtime least-privilege role and deployed-identity RLS verification, approved real account/positions/fills adapters, custodian/broker provenance lineage in paper environment, Staging TLS/network/rotation/failure recovery, concurrency/load, failover, backup/restore and measured RPO/RTO.
- Hash-chain/tamper evidence does not protect against a privileged DBA who can alter schema/triggers or rewrite the database.

## Priority roadmap (current project ordering)

1. Instrument Master
2. FX Conversion
3. Independent Risk State
4. **Multi-Asset Portfolio Risk**
5. Concurrency / Crash Recovery
6. Paper Execution / Reconciliation
7. Kill Switch / Human Approval
8. Runtime / Security

Priority 4 must cover timestamp-aligned multi-asset risk, correlations, shared and overlapping exposures, concentration, base-currency valuation, FX stress, crisis scenarios and independent portfolio-level risk rejection. The initial supported scope should be verified linear instruments. Nonlinear derivatives require separate validated pricing/revaluation models.

## Priority 4 — current work

- Independent branch created: `priority4/multi-asset-portfolio-risk`.
- Branch base: merge commit `f593c6248c1d8d41d58ead00ba0e4dca395c1a23`.
- Engineering plan committed: `docs/PRIORITY4_MULTI_ASSET_PORTFOLIO_RISK_PLAN.md`.
- Plan commit: `090e52e9cc0c68108c5de8f783e9d494f731a1fc`.
- Initial source audit identified foundations in `portfolio/risk_budget.py`, `risk_allocation.py`, `scenarios.py`, `optimizer.py`, `data/fx.py`, `data/instruments.py` and `risk/gate.py`.
- Main gaps: timestamped return alignment, canonical positions/instrument/FX contract, multi-dimensional overlapping exposure, stronger correlation stress, cross-asset/FX/liquidity scenarios, portfolio-wide independent Risk Gate and independent Quant review.
- Priority 4 implementation and acceptance tests are still pending; do not assign a completion percentage based on planning alone.

## Competitive intelligence and differentiation

Competitor monitoring is a standing product activity, not a one-off report. Track institutional platforms and wealth/risk/portfolio technology providers, including (but not limited to) BlackRock Aladdin, MSCI, Bloomberg, FactSet, State Street, JPMorgan, SimCorp and relevant specialist providers. Compare only verified capabilities and public evidence.

Evaluate:
- data coverage, provenance and quality;
- multi-asset portfolio and factor risk;
- stress testing and scenario analysis;
- suitability, mandates and wealth workflows;
- explainability, auditability and governance;
- cybersecurity, tenant isolation and deployment choices;
- execution controls, reconciliation and operational resilience;
- integration/API ecosystem, usability, latency and total cost.

Potential NEXORA differentiators to validate—not assume as proven:
1. Independent Risk Gate separated from AI recommendation and execution.
2. Evidence lineage, immutable audit and reproducible decisions.
3. Integrated suitability-to-portfolio-to-risk workflow.
4. Security-first hybrid deployment and tenant/data controls.
5. Coordinated specialist research agents with measurable quality benchmarks.
6. Transparent multi-asset exposure and crisis-risk reporting.

For each competitor review, record date, sources, verified features, gaps, implications, NEXORA response, owner/priority and validation metric. Do not make unsupported superiority claims.

## Conversation continuity policy

This file is a structured project memory and session log, **not a verbatim transcript**. ChatGPT cannot guarantee automatic capture of every message in every chat. At the end of each substantial work session, append:
- user decisions and new requirements;
- files/branches/commits/PRs actually created or changed;
- exact test commands/workflows, commit SHAs and outcomes;
- defects, limitations, open risks and next actions;
- competitor findings and resulting product decisions.

Where a verbatim transcript is required, export or provide the conversation text and store it separately under `docs/conversation-archive/` (or another approved archive location). Do not fabricate missing historical messages.

## Session log

### 2026-12-09 — continuity, mission and Priority 4
- User reaffirmed that the NEXORA end goal is an investment, risk and wealth management company foundation.
- User requested durable summaries and, if possible, full conversation archives.
- User reaffirmed continuation of Priority 4 on the independent branch.
- User required continuous competitor monitoring and strengthening competitive advantages.
- Branch and Priority 4 engineering plan are recorded above. Implementation work continues in that branch.

### 2026-12-09 — Priority 4 implementation and competitor baseline
- Added `src/nexora/portfolio/multi_asset_risk.py`: strict aligned return observations, base-currency return conversion using explicit FX-return semantics, multi-asset risk assessment and overlapping exposure aggregation.
- Added `tests/test_multi_asset_risk.py` for FX compounding, missing/misaligned/stale/future data, portfolio risk, overlapping dimensions and concentration rejection.
- Exported the new public portfolio primitives from `src/nexora/portfolio/__init__.py`.
- Opened PR #87: https://github.com/blindmoon2020/NEXORA/pull/87 . Initial PR head was `77c67f905ef59c81e0be32e635ceed231ee517a6`; GitHub Actions were still running when recorded. A subsequent competitor documentation commit changed the branch head; always query the current PR head before accepting test results.
- Added `docs/COMPETITIVE_INTELLIGENCE_BASELINE_2026-12-09.md` based on official BlackRock, MSCI, Bloomberg and SimCorp product sources. Key conclusion: multi-asset risk and integrated analytics are established category features; NEXORA must prove differentiation through independent Risk Gate, evidence lineage, suitability-linked workflow, security and operational resilience.
- Priority 4 is in progress. Do not merge PR #87 until all required checks on its exact latest head are completed successfully and no material defects are found.

### 2026-12-09 — Priority 4 first slice merged and portfolio gate started
- PR #88 merged successfully: https://github.com/blindmoon2020/NEXORA/pull/88
- Merge commit: `25df435fa929afe5d34187d270d9d832e555a24b`.
- Exact tested PR head: `80b288ee78c6c86a13f38ab42dec99ec725459fc`.
- Required workflows on that exact head all succeeded: NEXORA CI, PostgreSQL Integration, Security Checks, Browser E2E Chromium and OIDC/JWT.
- NEXORA CI log: 773 passed, 53 skipped. The newly added tests for duplicate timestamps, unexpected FX and invalid currency were included in this run.
- PR #87 was closed unmerged as superseded by PR #88; no unique code changes were lost.
- Added `docs/NEXORA_BUSINESS_AND_ENGINEERING_ROADMAP.md`, defining engineering priorities 4–8, company capabilities, the 99% acceptance evidence standard, and legal/operational release gates.
- New branch: `priority4/portfolio-risk-gate-and-business-roadmap`, based on merge commit `25df435fa929afe5d34187d270d9d832e555a24b`.
- Began an independent portfolio policy gate in `portfolio/risk_gate.py` with integrity, freshness, observation, volatility and concentration checks. Tests are in `tests/test_portfolio_risk_gate.py`; exact-head CI evidence is pending.

### 2026-12-09 — Portfolio Risk Gate merged; stress engine started
- PR #91 merged successfully: https://github.com/blindmoon2020/NEXORA/pull/91
- Merge commit: `fea87987067bd896313e301c028dfc9d87e93209`.
- Exact tested PR head: `613966f6e203b1e69a36bcbe9eb01838015d5369`.
- All five required workflows succeeded on that exact head: NEXORA CI, PostgreSQL Integration, Security Checks, Browser E2E and OIDC/JWT.
- NEXORA CI: 781 passed, 53 skipped. Security Checks, PostgreSQL integration and Browser E2E all completed successfully.
- One earlier PR #90 CI run failed because the valid-case test fixture set a 90% currency cap while the portfolio held 100% in USD. The fixture was corrected to permit 100% in the valid case and a separate explicit test now confirms rejection at a 90% currency cap. PR #90 was closed unmerged; corrected PR #91 passed all required workflows and was merged.
- New branch `priority4/correlation-and-fx-stress` created from the PR #91 merge commit.
- Added `portfolio/stress_engine.py`: mathematically valid convex blending toward an equicorrelation matrix (PSD constraint enforced) and joint local-asset/FX shock stress in portfolio base currency.
- Added `tests/test_stress_engine.py` for known-answer covariance, PSD bounds, zero-volatility asset, joint FX compounding, missing/extra shocks, duplicate scenarios and invalid policies. Exact-head tests pending.

### 2026-12-09 — Correlation/FX stress engine merged; Quant benchmark added
- PR #92 merged successfully: https://github.com/blindmoon2020/NEXORA/pull/92
- Merge commit: `993fc5277268d724d3999438067d86fdefd4b024`.
- Exact tested PR head: `f997cc9958af3137890aff2d64ac5aeade1ef16c`.
- All five required workflows succeeded on the exact head: NEXORA CI, PostgreSQL Integration, Security Checks, Browser E2E and OIDC/JWT.
- NEXORA CI: 789 passed, 53 skipped.
- New branch `priority4/quant-benchmark-integration` created from the PR #92 merge commit.
- Added deterministic known-answer benchmark tests for two-asset sample covariance, portfolio volatility, component risk contributions and FX-adjusted base-currency return.
- Added `docs/PRIORITY4_QUANTITATIVE_KNOWN_ANSWER_BENCHMARK.md`. These are internal synthetic known-answer tests, not independent external Quant validation or live-market evidence. Exact-head CI is pending.

### 2026-12-09 — Quant benchmark merged; factor/look-through risk started
- PR #93 merged successfully: https://github.com/blindmoon2020/NEXORA/pull/93
- Merge commit: `6c69eb7399e0723b37790aadcab58f09fc15290e`.
- Exact tested PR head: `847722ea78bb372e8ff90077d3d05a3635339919`.
- All five required workflows succeeded on the exact head: NEXORA CI, PostgreSQL Integration, Security Checks, Browser E2E and OIDC/JWT.
- NEXORA CI: 791 passed, 53 skipped.
- New branch `priority4/factor-and-lookthrough-risk` created from the PR #93 merge commit.
- Added `portfolio/factor_model.py` for systematic factor and asset-specific variance decomposition.
- Added `portfolio/lookthrough.py` for fractional look-through exposure aggregation across fund/pooled holdings.
- Added tests for known-answer factor variance, correlated factors, PSD rejection, fractional sector/country/currency exposure, missing look-through and concentration limits. Exact-head CI is pending.

### 2026-12-09 — Factor and look-through risk merged; gate integration started
- PR #94 merged successfully: https://github.com/blindmoon2020/NEXORA/pull/94
- Merge commit: `b750c74d8230788689f33045a9f0cbe010e5969d`.
- Exact tested PR head: `cdea686c1bb205a78a8256dad59fde1d0487d9e2`.
- All five required workflows succeeded on the exact head: NEXORA CI, PostgreSQL Integration, Security Checks, Browser E2E and OIDC/JWT.
- NEXORA CI: 799 passed, 53 skipped.
- New branch `priority4/factor-gate-integration` created from the PR #94 merge commit.
- Extending `PortfolioRiskPolicy` and `PortfolioRiskGate` to enforce maximum absolute factor exposures and validate factor-risk evidence integrity.
- Added tests for factor-limit acceptance/rejection, missing/corrupt factor reports and look-through exposure evidence passed into the independent portfolio gate. Exact-head CI is pending.

### 2026-12-09 — Factor-gate integration merged; multi-FX benchmark started
- PR #95 merged successfully: https://github.com/blindmoon2020/NEXORA/pull/95
- Merge commit: `b0d52b5e75a5e11b8b6470ff3ea812def67710dc`.
- Exact tested PR head: `935b6f79fbdb7555959eb6529145a90e6b067af0`.
- All five required workflows succeeded on the exact head; NEXORA CI reported 803 passed, 53 skipped.
- New branch `priority4/multifx-three-asset-benchmark` created from the PR #95 merge commit.
- Portfolio Risk Gate now validates component risk contributions reconcile to 1 for positive-volatility portfolios.
- Added a deterministic three-asset/two-FX-currency benchmark and an end-to-end multi-currency exposure-to-portfolio-gate test. Exact-head CI is pending.

### 2026-12-09 — Multi-FX benchmark merged; Priority 4 acceptance report
- PR #96 merged successfully: https://github.com/blindmoon2020/NEXORA/pull/96
- Merge commit: `78c3b26f887245d2694cb30fc1fbcffe22d23f6c`.
- Exact tested PR head: `09ce58046fa658ac5b14e5c48a05f208da0aec1b`.
- All five required workflows succeeded on the exact head; NEXORA CI: 806 passed, 53 skipped.
- Added a 3-asset / 2-FX known-answer benchmark and end-to-end multi-currency exposure-to-Risk-Gate test.
- Strengthened PortfolioRiskGate to reject non-reconciling component risk contributions.
- Added `docs/PRIORITY4_ENGINEERING_ACCEPTANCE_STATUS_2026-12-09.md` with verified merge/test evidence, capability matrix, remaining 99% gates, real-test boundary, next engineering priorities and competitive position.
- Priority 4 is not yet 99% accepted: independent Quant review, authorized real-data Staging, approved Risk Policy/suitability integration and operational/security evidence remain.

### 2026-12-09 — Priority 4 acceptance report merged; market-calendar alignment started
- PR #97 merged successfully: https://github.com/blindmoon2020/NEXORA/pull/97
- Merge commit: `7468dafe9a12e728185d8673958f1ac13b62d075`.
- Exact tested docs PR head: `e17f7356a40a641a1280d39562d12b6d0b98dfbe`.
- All five required workflows succeeded; CI remained 806 passed, 53 skipped.
- Added `docs/PRIORITY4_ENGINEERING_ACCEPTANCE_STATUS_2026-12-09.md` and the business/engineering roadmap is now on main.
- New branch `priority4/market-calendar-alignment` created from the PR #97 merge commit.
- Added `portfolio/market_calendar.py`: canonical valuation-grid contract, source timestamp provenance, maximum source-age and valuation-age checks, and fail-closed calendar-id/session alignment.
- Added tests for different exchange source lags, exact valuation grid, stale/future/missing observations, duplicate sessions and calendar version drift. This does not invent exchange calendars; an approved calendar provider must supply the grid. Exact-head CI is pending.

### 2026-12-09 — Market calendar alignment merged
- PR #98 merged successfully: https://github.com/blindmoon2020/NEXORA/pull/98
- Merge commit: `2b933b3c0ace013672066395db85b89ade0f898f`.
- Exact tested PR head: `097b02f061229462f0cc7dc590b7cf22bd5a507a`.
- All five required workflows succeeded: NEXORA CI, PostgreSQL Integration, Security Checks, Browser E2E and OIDC/JWT.
- NEXORA CI: 812 passed, 53 skipped.
- Market-calendar alignment preserves source timestamps and normalizes only onto an explicitly supplied approved valuation grid; it does not invent exchange sessions or holidays.
- Priority 4 still requires authorized calendar provider integration, real licensed market/FX data in Staging, independent Quant validation, approved policy/suitability integration and operational/security evidence before 99% acceptance.

### 2026-12-09 — Session continuity and competitor refresh
- PR #99 merged successfully: https://github.com/blindmoon2020/NEXORA/pull/99
- Merge commit: `3f20ec37939eb4b1666bcac3b15a67de9eb4b3c8`.
- Exact tested docs PR head: `0d713bd81382c06693e378880edcc67adc83fdcf`; all five required workflows succeeded; CI 812 passed, 53 skipped.
- PR #98 calendar alignment implementation is merged; exact tested head `097b02f061229462f0cc7dc590b7cf22bd5a507a`, CI 812 passed / 53 skipped, all five required workflows successful.
- Refreshed official competitor review for BlackRock Aladdin Risk, MSCI BarraOne/Total Portfolio Solutions, Bloomberg PORT and SimCorp One in `docs/COMPETITIVE_INTELLIGENCE_BASELINE_2026-12-09.md`.
- Competitive conclusion: multi-asset risk, factor models, stress testing, optimization and institutional reporting are already marketed by established platforms. NEXORA must prove its potential advantages through independent Risk Gate behavior, audit lineage, suitability propagation, security and controlled customer pilots.
- Current Priority 4 remains below 99% engineering acceptance pending independent Quant validation, approved real-data/calendar Staging integration, Risk Policy approval and operational/security evidence.


### 2026-12-09 — GitHub connector access verified and session logging resumed
- User provided GitHub App installation settings showing `Only select repositories` with `blindmoon2020/NEXORA` and `blindmoon2020/AURORA-CEO` selected, and read/write permissions for actions, code, issues, pull requests and workflows. User was asked to click Save because the screenshot still showed the Save control; subsequent repository reads succeeded, so functional read access to NEXORA is verified. Do not infer the Save click itself from the screenshot.
- Verified live access by reading `docs/PRIORITY4_MULTI_ASSET_PORTFOLIO_RISK_PLAN.md` and `src/nexora/portfolio/multi_asset_risk.py` from GitHub.
- Verified the repository session archive `docs/PROJECT_MEMORY_AND_SESSION_LOG.md` exists on main and contains the prior Priority 4 implementation and CI history.
- Verified PR #98 exact tested head `097b02f061229462f0cc7dc590b7cf22bd5a507a`: all five required workflows completed with conclusion `success` (NEXORA CI, PostgreSQL Integration, Security Checks, Browser E2E, OIDC/JWT). The acceptance document records 812 passed / 53 skipped. This is repository CI evidence; it does not establish licensed real-market data validation or production readiness.
- Verified main's recent commit `268d70c2943f1a14630a7416c3d9e39e52f947e7` updates competitor intelligence and session memory.
- Created documentation-only branch `docs/session-log-github-access-2026-12-09` from `268d70c2943f1a14630a7416c3d9e39e52f947e7` to append this session record. This entry is pending PR review/required CI and is not yet merged.
- Priority 4 acceptance remains below 99%. Remaining gates include independent Quant reproduction/review, authorized licensed real market/FX and calendar-provider Staging validation, approved Risk Policy/suitability integration, and independent operational/security evidence. Paper Trading only; live trading remains prohibited.
- Next engineering work: inspect the latest merged Priority 4 code and tests on main (including calendar alignment), identify the current active implementation branch/PR rather than assuming the original planning branch is current, then continue the remaining acceptance gaps with exact-head test evidence.


### 2026-12-09 — Priority 4 deep audit and acceptance work
- PR #101 (session continuity) was verified with all five required GitHub workflows successful and squash-merged. Merge commit: `58d6de133ccdd016fe2e68cddbc8d48df90c5cf0`.
- Deep audit found that market-calendar normalization checked the valuation grid but did not require source timestamps to be unique and strictly increasing. PR #102 added the fail-closed check, two regression tests, and documentation. The first CI attempt exposed a faulty test fixture (the supposed out-of-order timestamps were still increasing); the fixture was corrected. Exact final PR head `6cbb5cbe86a4921663eeb8cce7bfddaf8b3ab701`: 814 passed / 53 skipped, all five required workflows successful. Merged as `6c7ff1f29705f9a50a710d10c79bf131a375ef6b`.
- Quant numerical audit found the covariance PSD validator used an absolute tolerance anchored to 1.0, which could accept a non-PSD matrix at very small covariance magnitudes. PR #103 changed the tolerance to a matrix-scale-aware floating-point tolerance and added tiny-scale PSD/non-PSD tests. Exact tested PR head `6ef3280732c30557d123d781afbc8405c7b8fb33`: 814 passed / 53 skipped, all five required workflows successful. Merged as `0f6b967260ae549c6483f1d23debf6219ef43c7e`.
- PR #102 and #103 were tested separately against the same prior main base. A combined-main push CI run for `0f6b967260ae549c6483f1d23debf6219ef43c7e` is required before claiming combined regression proof; it was in progress at the time of this log update.
- Added `docs/PRIORITY4_STAGING_DATA_VALIDATION_PLAN.md` defining licensing, provider, calendar, FX, provenance, security, read-only ingestion, test scenarios and go/no-go gates. This is preparation only: no licensed vendor, credentials, provider connection or deployed Staging environment has been verified.
- Updated `docs/PRIORITY4_ENGINEERING_ACCEPTANCE_STATUS_2026-12-09.md` with the findings and exact PR evidence. The internal known-answer tests remain synthetic and do not constitute independent external Quant sign-off.
- Priority 4 is not at 99%. Remaining gates: combined-main CI; broader numerical/stress/FX benchmarks; independent Quant review; approved/licensed provider and Staging execution; approved Risk Policy/suitability integration; independent security and operational review.
- Paper Trading only. No live execution was enabled. Priority 5 (Concurrency and Crash Recovery) must wait until the user's stated Priority 4 acceptance gates are closed.


### 2026-12-09 — Follow-up verification after Priority 4 documentation merge
- PR #104 (Staging validation plan, Priority 4 acceptance evidence, and session log) passed all five required GitHub workflows on exact head `3bbfffaaf4e517e964d268f0e9fc7f6956954a68`; NEXORA CI reported 816 passed / 53 skipped. PR #104 was squash-merged as `770070345668f6184c4beb9f4c6fc3bc58db77c8`.
- The PR #104 CI run exercised the combined main code containing both PR #102 and PR #103 changes. All five workflows (NEXORA CI, PostgreSQL Integration, Security Checks, Browser E2E, OIDC/JWT) completed successfully. This confirms combined repository CI, not independent external Quant validation or licensed real-data Staging.
- The controlled Staging plan and updated engineering acceptance record are now merged on main. Provider entitlements, vendor credentials, and Staging deployment remain unconfigured/unverified.
- Priority 4 remains below 99%; no Priority 5 implementation has started. Continue independent Quant test expansion and arrange approved data/license/security prerequisites before real-data Staging execution.


### 2026-12-09 — PR #105/#106 completion and Priority 4 acceleration
- PR #105 passed all five required workflows on exact head `264753cc4bbfb2f4c22b1d9a7c50dee0da01b8d8` and was squash-merged as `c6b1f5dbe0b540bd8a0ea8c76033fd6536d171ea`.
- PR #106 added 13 additional deterministic numerical/stress/FX edge-case tests. Exact head `ded25c5decccf1b8171e9c8322426e97ec664665`: NEXORA CI 829 passed / 53 skipped; all five required workflows succeeded. PR #106 was squash-merged as `027b69d81622714056dcf8d8580da75561b0fae4`.
- Added near-singular PSD/indefinite matrix tests, correlation stress known-answer tests, FX pair orientation/provider identity/stale/future/wide-spread/overflow/provenance/identity tests.
- No external licensed provider, Staging deployment, or real-data validation was verified. No independent external Quant or Security reviewer sign-off was obtained. Those are real blockers to 99% acceptance, not paperwork that can be assumed.
- Updated Priority 4 engineering acceptance status with exact PR #105/#106 evidence and outstanding gates.
- Next: verify post-merge push CI for #106; complete controlled Staging only after an approved licensed provider and authorized secret setup are supplied; obtain independent Quant and Security review; then issue a formal Priority 4 acceptance decision. Priority 5 remains gated until Priority 4 acceptance.


### 2026-12-09 — PostgreSQL outbox implementation transfer to current main base
The PostgreSQL 16 transactional outbox and worker lease implementation, tests, migration and dedicated workflow are included in PR #114 for validation against the latest main base. The first PostgreSQL 16.16 exact-head run completed successfully after correcting the clock fixture and savepoint handling; the suite reported eight passing tests by its eight progress dots. Full required workflow checks on the rebased PR head remain mandatory before merge. Delivery remains at-least-once, no broker dispatch, paper-only.


### 2026-12-09 — PostgreSQL worker abrupt-crash test merged
- PR #116 merged as `6e1f4a5f09e32c0683149716705beae2e0774a15` after six exact-head workflows passed.
- The PostgreSQL 16.16 integration test now uses a separate spawned worker process. It commits a lease and terminates with `os._exit` without closing its database connection. A restarted worker reclaims the expired lease with a different token; stale acknowledgement is rejected.
- PostgreSQL 16.16 integration suite remained 8/8 passing. This is stronger crash/restart evidence than merely closing a connection.
- Priority 5 still requires outbox wiring into the actual PostgreSQL paper order/fill/accounting transaction path, backup/restore and measured RPO/RTO, worker supervision and independent deployed-role/security review.


### 2026-12-09 — Priority 6 PostgreSQL paper-fill outbox integration merged
- PR #124 merged as `bbbe138a614d7734ead33e1bc8a62b0fbad8d9e6`.
- Added versioned migration `db/postgresql/0013_transactional_outbox.sql` after existing migrations 0010 and 0011 and existing migration 0012. Removed the earlier unversioned outbox migration artifact.
- Added a constrained SECURITY DEFINER AFTER INSERT trigger on `nexora.paper_fills` that inserts `paper.fill.recorded` into the outbox in the same PostgreSQL transaction as the existing paper fill/accounting function. UUID tenant identity and forced RLS are used.
- Added real PostgreSQL integration assertions: concurrent duplicate fill => one outbox event; conflicting outbox identity => transaction rollback. Exact-head PostgreSQL 16.16 suite 8/8 passed; NEXORA CI 833 passed / 54 skipped; six workflows green.
- Priority 6 remains in progress for reconciliation breaks, partial/cancel/reject/reversal, late events and consumer idempotency. Paper-only; no broker/live dispatch.


### 2026-12-09 — Priority 7 PostgreSQL order-admission interlock
- Source audit found `PaperExecutionWorkflow` checks a kill-switch protocol but still uses `SQLitePaperLedger`; the separate `PostgresPaperOrderStore` consumed approval and created PostgreSQL orders without reading durable `tenant_control_state`.
- Added fail-closed `ExecutionHalted` check in `PostgresPaperOrderStore.create_approved_order`: a new order requires an existing unhalted tenant control row locked `FOR SHARE` in the same authenticated tenant transaction. Missing state or active halt rejects before approval consumption.
- Existing idempotent retry for an already-created order remains readable after halt; no new order is created by the retry.
- Added PostgreSQL integration tests for active halt, missing state, no approval consumption on rejection, and idempotent retry after halt. Updated fake connection tests to recognize the control-state query.
- Extended Phase 11 runtime-role append-only denial list to include `outbox_audit`.
- Remaining: end-to-end unification of PaperExecutionWorkflow with PostgresPaperOrderStore, concurrent halt/order race tests, dual-control and approval revocation semantics; independent Security/Risk review remains mandatory.


### 2026-12-09 — Priority 7 interlock merged; Priority 8 runtime-security audit
- PR #127 merged as `4689a401a36b9ae793a5ec906fcbc4f35646b501` after all six exact-head workflows passed; NEXORA CI 833 passed / 58 skipped.
- PostgreSQL paper-order creation now checks the durable tenant kill switch under FOR SHARE in the same authenticated tenant transaction; missing/active state fails closed before approval consumption. Idempotent retries remain read-only after halt.
- Added real PostgreSQL integration tests for active halt, missing state, no approval consumption on rejection and idempotent retry after halt.
- Added `outbox_audit` to append-only runtime-role DELETE-denial coverage.
- Priority 8 source audit recorded: forced RLS, runtime role, API controls, managed signing contract and recovery-evidence model exist; external gates remain real Staging grants, TLS/edge, KMS/HSM, encrypted immutable backups, witnessed restore drills, measured RPO/RTO and independent penetration/operational review.
- Priority 7 remaining: unify `PaperExecutionWorkflow` with PostgreSQL store, concurrent halt/order race tests, dual-control and approval revocation.


### 2026-12-09 — Refreshed Priority 5 acceptance record and next engineering sequence
- Rechecked repository access and current merged history through PR #130; current main base for this documentation branch is merge commit `c5df9f4d70b9c47cc5171064509f8f03e917d1c3`.
- PR #118 remains open and has a merge conflict against the newer main history. This branch is a clean replacement documentation update; PR #118 is not force-merged.
- Priority 5 is accepted only for its defined PostgreSQL concurrency/crash-recovery core (PR #114/#116, PostgreSQL 16.16 8/8 and six exact-head workflows). Backup/restore, measured RPO/RTO, worker supervision and independent runtime/Security review remain Priority 8 gates.
- Priority 6: PR #124 merged migration 0013 and atomic paper-fill outbox integration. Remaining lifecycle/reconciliation gaps are independently sourced cash/position breaks, partial fills, cancel/reject, correction/reversal, late events, consumer idempotency, dead-letter/replay and interrupted-consumer recovery.
- Priority 7: PR #127 merged durable PostgreSQL kill-switch order admission. Remaining gaps include application workflow unification, concurrent halt/order race tests, dual control, approval revocation/replacement and independent Security/Risk review.
- Priority 4 remains not accepted at 99%; independent Quant/Security review, approved zero-cost data rights, controlled Staging and Risk Policy/Suitability approval are outstanding. Synthetic fixtures remain engineering-only.
- Execution remains paper-only; no broker dispatch, live trading, or exactly-once external delivery is claimed.


### 2026-12-09 — Priority 6 lifecycle and reconciliation implementation candidate
- Dedicated branch: `phase6/postgres-lifecycle-reconciliation`; PR #133 opened against current main.
- Added migration 0014 for tenant-scoped append-only order lifecycle events, immutable reconciliation runs and an outbox consumer inbox.
- Added PostgreSQL cancel/reject methods with tenant-scoped idempotency, row locking, fill-aware state validation and same-transaction lifecycle outbox events.
- Added independent Decimal-based paper cash/position replay and immutable reconciliation run evidence with explicit break codes.
- Added `consume_once` with live-lease validation and same-transaction DB-local handler/inbox semantics; external side effects are forbidden in this callback.
- Added PostgreSQL integration tests for partial-fill cancellation, rejection, idempotency conflict, outbox event creation, reconciliation match/break, immutable lifecycle evidence and consumer replay after crash-before-ack.
- CI is pending/unknown until exact-head workflow runs are returned. No tests are claimed as passed. Priority 6 remains unaccepted; end-to-end workflow still uses SQLite and correction/reversal plus broader concurrency cases remain.


### 2026-12-09 — Priority 6 backend evidence refreshed after PR #133–#136
- PR #133 merged migration 0014, accepted/cancelled/rejected lifecycle events, transactional lifecycle outbox, durable consumer inbox and independent Decimal reconciliation.
- PR #134 merged known-answer multi-fill weighted-average/realized-P&L coverage and independent PostgreSQL connection fill/cancel race coverage.
- PR #135 merged non-identity FX/fee reconciliation, missing-accounting-fill detection, and lifecycle/reconciliation tenant-RLS tests.
- PR #136 merged migration 0015 and explicit pending → accepted → partial/filled/cancelled/rejected transitions. The accepted event is idempotent and emits `paper.order.accepted` to the outbox.
- PR #136 exact-head six required workflows all succeeded. Full PostgreSQL integration displayed 62 passing dots; PostgreSQL 16 outbox suite displayed 9 passing dots.
- Priority 6 remains unaccepted: the high-level `PaperExecutionWorkflow` still uses `SQLitePaperLedger`; linked correction/reversal and additional fill/reject/lifecycle-idempotency races and short-crossing reconciliation cases remain.
- Priority 7 must not begin until Priority 6 acceptance gates close. Priority 4 remains a parallel NOT ACCEPTED validation track. Priority 8 operational/security acceptance remains later. Paper-only; no broker dispatch or live trading.


### 2026-12-09 — Priority 6 PostgreSQL backend core accepted; Priority 7 started
- PR #138 merged after all six exact-head required workflows passed: NEXORA CI, PostgreSQL 16 Integration, NEXORA PostgreSQL Integration, Security Checks, Browser E2E and OIDC/JWT.
- Full PostgreSQL integration showed 67 passing test dots; PostgreSQL 16 outbox suite showed 9 passing test dots.
- PR #138 adds short-to-long crossing reconciliation, position-only break detection, fill/reject race coverage, and concurrent lifecycle idempotency for same payload and conflicting payload.
- Decision: accept Priority 6 **backend core** for paper execution/reconciliation. This is not full product readiness or live-trading approval.
- High-level `PaperExecutionWorkflow` still uses `SQLitePaperLedger`; signed approval persistence/consumption and application workflow integration move to Priority 7, now started.
- Linked correction/reversal remains a separately gated accounting extension; immutable fills must never be edited or deleted. Any future correction must be an approved linked compensating event.
- Priority 4 remains parallel and NOT ACCEPTED. Priority 8 operational/security acceptance remains later. Paper-only; no broker dispatch or live trading.


### 2026-12-09 — Priority 7 concurrency gate passed
- PR #140 merged after all six exact-head workflows succeeded: NEXORA CI, PostgreSQL 16 Integration, NEXORA PostgreSQL Integration, Security Checks, Browser E2E and OIDC/JWT.
- Full PostgreSQL integration displayed 70 passing dots.
- Added independent-connection races: one winner for tenant kill-switch generation CAS; halt/order admission linearizability; one-time approval consumption for concurrent order attempts.
- Priority 7 remains in progress. High-level workflow still uses SQLite; PostgreSQL approval issuance and signed-evidence binding, dual control, expiry/revocation and all-entry-point kill-switch enforcement remain.
- No cryptographic trust-root, signature format or KMS/HSM behavior was changed. A reviewed implementation plan and explicit owner approval are required before modifying those sensitive paths.


### 2026-12-09 — Priority 7 PostgreSQL approval backend and workflow service merged
- PR #142 merged to `main`; merge commit `2ebbde3f8bfb91c3620a7623a0894df92bc09c87`; tested PR head `9c86206e6f53f81efbbfd34d72299feddc9df971`.
- Added Migration 0016, `PostgresApprovalStore`, evidence digest binding, one-time revocation and immutable audit events. Signature verification continues to use the existing verifier; no signature format, cryptographic algorithm, trust root or KMS/HSM changes.
- Active tenant `risk_officer`/`tenant_admin` membership is required for approver; initiator/approver separation is enforced. Signed evidence binds tenant, approval ID, initiator, approver, nonce hash, decision hash, action scope, MFA timestamp, issue time and expiry.
- PostgreSQL order admission re-verifies signed evidence and checks all persisted bindings. Approval consumption and order insert remain atomic with durable kill-switch lock. Unsigned admission is disabled by default; legacy mode is explicit opt-in for legacy test fixtures only.
- Added `PostgresPaperExecutionWorkflow`; the existing SQLite `PaperExecutionWorkflow` remains a legacy implementation. Current WSGI API has no trading routes; no HTTP execution route was added.
- Added tests for expiry, unauthorized approver, invalid signature, nonce replay, one-time revocation, revoked order rejection and independent-connection revocation-vs-consumption race.
- Exact-head six workflows passed: NEXORA CI, PostgreSQL 16 Integration, NEXORA PostgreSQL Integration, Security Checks, Browser E2E and OIDC/JWT. NEXORA CI: 834 passed / 81 skipped.
- Priority 7 remains in progress pending reviewed application composition, SQLite fallback isolation, broader entry-point/rollback tests and independent Security/Risk review. Priority 8 operational assurance remains open. Paper-only; no live trading.
