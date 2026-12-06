# NEXORA — Production Readiness Plan v0.5.9

**Date:** 2026-12-06  
**Baseline:** v0.5.8, main commit `1fba889c29dea0a4ddbdd69e3572b3e20ff16917`  
**Status:** execution plan; not a production certification.

## Executive decision

All eight NEXORA stages have foundations, contracts or prototype components. None should be represented as production-complete until external integrations, security/legal reviews, negative and recovery tests, independent validation, CI, operational runbooks and acceptance evidence are complete.

The sequence is dependency-driven: security/compliance gates first; then data and suitability; research/AI and portfolio risk; paper execution/accounting; multilingual web/API/mobile; independent pilot and jurisdictional expansion.

## 1. Four-source reuse decision

The strategic audit is complete; selective file-level technical review is not. Do not repeat the broad audit without a specific candidate capability. For each future transfer, record source path and commit, license and dependency obligations, security review, NEXORA-native interface, tests, documentation and PR. Keep all four original repositories unchanged.

| Source | Reuse focus | Do not copy blindly |
|---|---|---|
| AURORA_PROJECT | Data quality, point-in-time research, walk-forward/embargo, portfolio risk and paper execution methods | Unlicensed files, source-specific contracts, unvalidated strategy claims, silent data repair |
| aurora-quant-platform | Macro vintages, provider boundaries, official feeds, retry/throttling concepts | Mutable global registries/throttles, insecure cache/credential patterns |
| AURORA-CAPITAL- | Customer journey, dashboard/report UX and suitability topic taxonomy | Custom password/session code, synthetic prices, corrupted or unvalidated psychometric scoring |
| AURORA-CEO | Evidence provenance/freshness, dependency-aware consensus, governance and human approval | Unfinished education content, uncalibrated model reliability, external customer-data disclosure |

## 2. Eight-stage operational plan

### Stage 1 — Cybersecurity and data protection (P0)

**Blockers:** production identity provider; MFA/passkeys; tenant isolation; RBAC/ABAC; KMS and secrets; encryption at rest/in transit; key rotation; secure session lifecycle; durable immutable audit; DLP/data-egress enforcement; SIEM; backup/restore; incident response; independent penetration test.

**Execution:** threat model and data classification; select identity/KMS/security vendors; implement least-privilege service identities; enforce tenant context at every API/data boundary; add secrets scanning, dependency/SBOM scanning and security CI; test cross-tenant access, privilege escalation, replay, session revocation, key rotation and restore.

**Exit criteria:** no open critical/high security findings; cross-tenant negative tests pass; MFA enforced for privileged/sensitive actions; no secrets in repository/logs; restore and incident drills evidenced; access and egress audit is durable.

### Stage 2 — Identity, KYC/KYB and jurisdiction compliance (P0)

**Blockers:** country-by-country legal map; individual/entity verification; UBO; sanctions/PEP/adverse media; ongoing screening; case management; consent and retention/deletion; provider licensing and contracts.

**Execution:** define target-country onboarding policies with qualified counsel; map customer types and regulated activities; select compliant providers; design manual escalation and false-positive review; version every policy decision; keep onboarding fail-closed when mandatory checks are unavailable.

**Exit criteria:** every case has source, timestamp, policy version, reviewer and reason; no customer is activated without mandatory checks; country-specific legal review documented.

### Stage 3 — Investor suitability and behavioral profiling (P1)

**Blockers:** validated questionnaire/scoring; separation of capacity and tolerance; knowledge/experience; objective, horizon, liquidity and financial constraints; contradiction handling; consent/versioning and periodic reassessment.

**Execution:** co-design with qualified financial and behavioral experts; do not make clinical/psychological diagnoses; test question validity and score stability; explain restrictions; link suitability to portfolio constraints.

**Exit criteria:** suitability restrictions cannot be bypassed by AI/optimizer; profile version and consent are auditable; independent review approves instrument and policy.

### Stage 4 — Data Gateway and data quality (P1)

**Blockers:** licensed provider subscriptions and redistribution rights; asset-class adapters; raw/normalized separation; durable ingestion and replay; distributed throttling; encrypted tenant-aware cache; corporate actions/calendars; macro release/vintage handling; vendor SLA and monitoring.

**Execution:** establish data-domain entitlement matrix; implement provider adapters behind stable NEXORA contracts; preserve raw observations and disagreements; attach source, publication, observation and ingestion timestamps; reject stale/invalid values; implement queue, retry with jitter, circuit breaker and reconciliation.

**Exit criteria:** every investment-relevant datum has provenance and rights metadata; stale/missing data is explicit; no silent repair; freshness/coverage/conflict dashboards and reconciliation tests pass.

### Stage 5 — Research and AI intelligence (P1)

**Blockers:** real model/news/event APIs; provider privacy and retention review; model registry; prompt-injection defense; model/data lineage; calibration/drift evaluation; bounded task routing; cost/latency budgets; safe fallback; independent quant validation.

**Execution:** connect only approved providers after vendor and data-egress review; pseudonymize/minimize inputs; isolate customer tenants; log model/provider/version and evidence references; evaluate hallucination, leakage, bias, drift, robustness and correlated sources; preserve disagreement and uncertainty.

**Exit criteria:** model outputs are advisory only; no model can directly place orders; every material claim has evidence and timestamps; failure/timeout/stale paths fail safely; no unapproved customer data leaves the platform.

### Stage 6 — Portfolio construction and independent risk (P1)

**Blockers:** multi-asset optimizer; liquidity, concentration, turnover, currency, fee, tax and market-access constraints; nonlinear derivative repricing; stress scenarios; model validation; suitability coupling.

**Execution:** define instrument master and risk factor taxonomy; build portfolio constraints; test normal and crisis correlations, FX shocks, liquidity gaps and nonlinear exposures; validate independently; make Risk Gate independent of AI and optimizer.

**Exit criteria:** Risk Gate can reject any recommendation; rejection reason is auditable; risk/suitability constraints cannot be overridden by return targets; model validation and stress suite signed off.

### Stage 7 — Decision, paper execution and accounting (P2)

**Blockers:** authenticated approval identity/time/MFA/scope; transactional consistency across orders/fills/ledger/risk/audit; multi-account/currency; settlement, financing, fees, tax; broker sandbox; recovery and external reconciliation.

**Execution:** test full lifecycle (submit, accept, partial fill, cancel/replace, reject, duplicate, conflict, restart); use transaction/outbox design; reconcile cash and positions; implement operational runbooks; keep live mode technically denied.

**Exit criteria:** no unexplained ledger differences; idempotency/replay and restart tests pass; all approvals attributable; paper-only mode remains enforced; live enablement requires separate independent approval.

### Stage 8 — Web, API, mobile and localization (P1/P2)

**Blockers:** production API/authentication; tenant authorization; API versioning; real backend integration; role-specific workflows; responsive mobile experience; accessibility; telemetry privacy; ten-language localization and specialist review.

**Required languages:**

| Language | Locale | Direction |
|---|---|---|
| Persian | `fa-IR` | RTL |
| English | `en` | LTR |
| Arabic | `ar` | RTL |
| French | `fr` | LTR |
| Russian | `ru` | LTR |
| Turkish | `tr` | LTR |
| Spanish | `es` | LTR |
| Italian | `it` | LTR |
| Japanese | `ja` | LTR |
| Chinese | `zh-Hans` / `zh-Hant` | LTR |

**Execution:** use Unicode/UTF-8, BCP 47 locale tags, ICU message formatting, locale-aware dates/numbers/currencies, translation catalogs and terminology glossary; store timestamps canonically in UTC; implement RTL/LTR layouts; support Chinese simplified/traditional; validate fonts, PDF, charts, search, accessibility and mixed-direction text. Financial, legal and risk-warning translations require expert review. Architecture must support all ten from the start; staged translation rollout is acceptable, architecture omission is not.

**Exit criteria:** end-to-end tests for every language and role; no clipped/misaligned RTL/LTR controls; financial terms and warnings reviewed; localized number/date/currency tests pass; mobile and accessibility acceptance passes.

## 3. Competitive differentiation policy

NEXORA must learn from strong competitor capabilities and address customer pain points, but must not claim universal superiority without evidence. The following are hypotheses to benchmark and validate with buyers:

| Competitive category | Capabilities to learn from | NEXORA differentiation hypothesis | Proof required |
|---|---|---|---|
| Whole-portfolio platforms | Unified portfolio, risk and scenario views | Evidence lineage + suitability + independent Risk Gate | Coverage, reconciliation, audit and usability tests |
| Enterprise investment management | Workflow, order lifecycle and accounting | Decision-to-accounting traceability with paper-first controls | Lifecycle, ledger and recovery tests |
| Market-data terminals/platforms | Breadth, search and analytics | Licensed multi-source data with quality, freshness and conflict transparency | Entitlement, coverage, freshness and conflict metrics |
| Risk analytics providers | Factor risk and stress testing | Suitability-constrained risk with explainable rejection | Independent model validation and stress evidence |
| Wealth reporting platforms | Consolidated holdings and client reporting | Ten-language, transparent reports with provenance and uncertainty | Report accuracy and customer comprehension |
| Advisor workflow tools | Client onboarding and rebalancing | Capacity/tolerance/liquidity as hard constraints across workflow | Suitability review and pilot outcomes |
| Private-market platforms | Private asset access and workflow | Explicit liquidity, valuation uncertainty and lock-up risk | Instrument-level liquidity and disclosure tests |
| Regional wealth platforms | Local access and regional workflows | Middle East-first, Europe-ready localization and jurisdiction controls | Legal map, customer interviews and localized UAT |

### Product principles to encode in architecture and roadmap

1. Evidence before opinion: provenance, timestamp, quality, rights, assumptions and uncertainty.
2. Risk before return: independent Risk Gate and non-bypassable suitability constraints.
3. Explainable multi-agent intelligence: dependency-aware consensus, disagreement visibility and calibrated reliability.
4. Reproducible research: point-in-time data, pre-registration, embargo, costs and negative results.
5. Operational accountability: approvals, paper orders, accounting and audit linked end-to-end.
6. Customer transparency: expose stale data, uncertainty, limitations, costs and model boundaries.
7. Global by design: ten-language architecture; Middle East first, Europe after jurisdictional review.
8. Security as a product feature: tenant isolation, privacy, least privilege and controlled AI data egress.
9. No feature race: release only capabilities that are secure, tested, supportable and useful.

## 4. Customer acquisition and pilot

**Initial ICP:** small/medium investment firms and funds in the Middle East; buyer typically CEO, CIO or investment manager, with compliance, operations, security and sales stakeholders involved.

**Positioning:** “NEXORA turns fragmented market evidence into integrated multi-asset analysis, independent risk assessment and auditable decision-support reporting.”

**Design-partner offer:** limited, paper-only pilot; no live trading or guaranteed returns. Measure data quality, suitability, explainability, risk rejection, report usefulness, operational reliability, security and unit economics. Share customer-specific results externally only with explicit permission.

**Pilot exit:** multiple independent customers; repeatable acceptance of critical criteria; no unresolved critical security/compliance issue; validated costs and service levels; documented renewal intent; independent review before scale.

## 5. Production acceptance dashboard

Track at minimum:
- Security: critical/high findings, tenant-isolation tests, MFA coverage, secrets findings, restore and incident drills.
- Data: licensed coverage, freshness, missingness, conflict rate, reconciliation and vendor uptime.
- AI/research: evidence coverage, stale-output rejection, hallucination/leakage/drift, latency and cost.
- Risk: stress coverage, limit breaches, rejection tests, independent validation findings.
- Operations: order/fill/accounting reconciliation, recovery time, duplicate handling, service reliability.
- UX/localization: task completion, accessibility, translation defects, RTL/LTR and mobile performance.
- Business: pilot adoption, renewal intent, customer value, support burden and unit economics.

## 6. Governance and release rules

A stage may be labeled **IMPLEMENTED** when code exists; **TESTED** when automated and integration tests pass; **VALIDATED** only after independent evidence and acceptance criteria; **PRODUCTION-READY** only after external dependencies, security/legal/operational review, runbooks, monitoring, recovery, support and customer pilot gates pass.

No live trading, regulated service launch, production customer-data transfer to model vendors or material security-policy weakening without separate explicit approval.

## 7. Immediate next engineering sequence

1. Recheck current main and branch state; create dedicated feature branch.
2. Inspect existing Stage 1 security/data-egress modules and test coverage.
3. Produce threat model, security control matrix and tenant-isolation negative-test plan.
4. Implement missing P0 controls in small reviewable PRs.
5. Add CI security scans and dependency/SBOM checks.
6. Re-run all tests in GitHub Actions; report exact results.
7. Continue with KYC/jurisdiction design and provider selection only after legal/privacy review.

**This roadmap is a delivery contract, not a claim of production readiness or competitive superiority.**
