# NEXORA — Eight-Stage Status and Four-Source Re-Audit v0.5.8

Review date: 2026-12-06. Target: NEXORA main. Review method: current GitHub branch checks, representative source/document inspection, prior recursive-tree audit and NEXORA PR/CI evidence. This is not a full legal opinion, penetration test, exhaustive file-by-file dependency scan or production certification.

## 1. Eight-stage implementation status

| # | Stage | NEXORA implementation now present | What is still required before production completion |
|---|---|---|---|
| 1 | Cybersecurity and data protection | Tenant-scoped role/scope authorization, session expiry, sensitive-resource MFA check, data classification and external egress policy, audit event shape | Production identity provider, MFA/passkeys, KMS/encryption, secrets management, secure session storage, immutable durable access audit, threat model, pen test and incident/recovery drills |
| 2 | Identity, KYC/KYB and compliance | Explicit onboarding checklist and human approval boundary | Licensed/approved KYC/KYB, sanctions/PEP/adverse-media providers, identity verification, jurisdiction-specific legal controls, retention and case-management integration |
| 3 | Investor suitability and behavioral profiling | Versioned profile separates risk capacity, tolerance, horizon, knowledge, experience, objectives and liquidity need; explainable restriction reasons | Validated questionnaire/instrument, behavioral bias measures, consistency checks, consent/version lifecycle, suitability policy approval and independent validation |
| 4 | Data Gateway | Existing provider-neutral quote/candle contracts; source/freshness checks; entitlement; macro publication/vintage as-of selection; bounded retry, process-local rate limiter and circuit breaker | Licensed live adapters, multi-source ingestion, durable queues, distributed rate limiting, encrypted tenant-aware cache, calendars, schema evolution, vendor SLA/monitoring and real data reconciliation |
| 5 | Research and AI intelligence | Evidence provenance/freshness/correlation-aware consensus; technical indicators; point-in-time fundamentals; macro vintages; hash-locked research registration; embargoed walk-forward splits; explicit cost assumptions | Live data and model provider APIs, news/event pipeline, point-in-time universe/corporate actions, calibration/drift evaluation, model registry, model/data lineage, privacy controls and independent quant validation |
| 6 | Portfolio construction and independent risk | Covariance/risk contribution functions, weight/concentration constraints, scenario shocks, customer stress-loss ceiling, independent Risk Gate | Multi-asset optimizer, liquidity/turnover/FX/fees/tax constraints, nonlinear derivatives repricing, scenario library validation, portfolio-to-suitability coupling and independent model validation |
| 7 | Decision, paper execution and accounting | Decision hash-chain ledger, human approval control, paper order workflow through Risk Gate, SQLite paper ledger, accounting persistence and reconciliation; live mode denied | Authenticated approval records, atomic order/fill/accounting/decision transaction or outbox, broker/custodian integration, multi-currency/settlement/fees/tax, recovery drills and external reconciliation |
| 8 | Web/mobile experience | Responsive Persian RTL static dashboard prototype, accessibility-minded HTML, no-data disclosures, transport-neutral API contracts | Authenticated API server, real backend integration, English/localization, native mobile app, accessibility/usability testing, deployment hardening, CSP/headers, telemetry/privacy and controlled pilot |

**Status rule:** all eight architectural stages now have NEXORA-native implementation foundations and/or explicit contracts. They are NOT all production-complete. Do not mark a stage VALIDATED until its external integrations, acceptance criteria and independent evidence exist. The dashboard is a static prototype; external identity, data, AI and broker providers are not connected.

## 2. Four-source re-audit

### A. AURORA_PROJECT — primary quant/research engineering reference

Fresh checks: active branch `aurora-v2`; current root README describes AURORA v2 as a research/measurement platform, not a money machine. Its status document reports 1,064 green tests, 265 core contract members, 335 catalog instruments, 25 exchanges, 11 UI languages, 5 psychology categories and 7 portfolio models (generated 2026-12-05). The README/research documents explicitly state that the tested strategy has no proven edge; one walk-forward study reports PF 1.11 with p=0.58, another daily study PF 0.42, and deflated Sharpe 0.000. These results must not be presented as NEXORA performance.

Reusable strengths: strategy/risk/execution separation; exact accounting invariants; realistic next-bar/gap/slippage/spread execution; walk-forward/embargo research discipline; pre-registration; portfolio scenario and asset-class architecture; explicit data-source limitations.

NEXORA reuse: risk-first execution boundary, research pre-registration and embargoed walk-forward, cost model, point-in-time data, stress testing and decision provenance.

Not yet transferred: vendor adapters for FRED/EDGAR/Finnhub/FMP/EODHD/Tiingo/Twelve Data/Yahoo/TSETMC; full execution-cost engine; complete asset-class calendars/corporate-action coverage; production data pipeline. These require licensing, source quality and integration tests.

License status: no root LICENSE or aurora_v2/LICENSE was found in the targeted checks. Do not copy source files until the applicable license/ownership and dependency obligations are documented. NEXORA work to date is independently implemented under NEXORA contracts.

### B. aurora-quant-platform — data/news/operations reference

Fresh checks: active branch `main`; README lists core risk/portfolio, strategies, backtest, execution and analytics areas. Its `docs/REALITY_CHECK.md` (2026-11-15) reports 707 passing tests and an 88-member core contract, while explicitly noting that REST/WebSocket and executable broker bridges are not implemented as README claims suggest. It documents RSS/CSV economic news ingestion and an event-risk gate; missing events must be treated as unknown, not as evidence of safety. Its LICENSE is MIT (copyright 2026 blindmoon2020).

Reusable strengths: domain-separated data sources; macro release lag; official RSS/Atom parsing; event-risk blocks; bounded retry/throttling concepts; core contract and broad provider catalogue.

NEXORA reuse: as-of macro vintages, missing-value preservation, retry policy, provider boundaries and explicit production-integration gaps.

Not yet transferred: complete official-feed parser and event-risk gate, production provider adapters, durable/distributed throttling and health monitoring. Do not copy the source's module-global mutable throttle/registry patterns.

### C. AURORA-CAPITAL- — customer journey and UX reference

Fresh checks: active branch `main`; README contains extensive customer journey, questionnaire, dashboard and mobile feature concepts. Targeted source inspection reconfirms that `psychological_assessment.py` is truncated/corrupted mid-token and is not a valid assessment engine. `security_system.py` uses process-memory customer/session structures and custom password hashing; this is not production identity/security. `backend/price_service.py` includes random/synthetic fallback behavior; it must never be treated as authoritative live investment data. README feature/security claims are not implementation evidence.

Reusable strengths: customer journey concepts, understandable risk communication, questionnaire topic taxonomy, dashboard/report presentation and mobile-first UX ideas.

NEXORA reuse: structured suitability dimensions and Persian RTL responsive dashboard concept; all questionnaires/scoring must be independently validated.

Rejected: custom password hashing/session store, unvalidated psychological scores, synthetic fallback prices and unsupported claims of enterprise security/MFA/KYC.

License status: no root LICENSE found in targeted checks. Do not copy code until rights and dependencies are confirmed; NEXORA implementations are independent.

### D. AURORA-CEO — governance, evidence and education source of truth

Fresh checks: `education-foundation` branch contains `education/README.md`, `COURSE_MASTER_INDEX.md`, `STATUS_POLICY.md`, `TRACEABILITY_MATRIX.md` and `RECOVERY_REGISTER.md`. The education README explicitly mandates Persian instruction, chapter handouts in DOCX/PDF, source recovery, traceability, user approval for code changes and separate explicit approval for push/merge/deploy/live execution. The course index marks CH-STR-01 complete and CH-STR-02 designed/not started; the recovery register says the full ChatGPT export is still needed to reconcile historical lessons. Do not mirror unfinished/reconstructed education as finalized source content.

Reusable strengths: evidence records with source/capability/timestamps/dependency keys; freshness governance; correlation-aware consensus; specialist routing; human approval boundaries; course-to-product traceability and explicit DESIGNED/IMPLEMENTED/VALIDATED status semantics.

NEXORA reuse: evidence freshness and correlation-aware consensus (PR #10), decision ledger, human approval controls, auditability and the rule that a design or test count is not product validation.

Not yet transferred: production model routing, calibrated reliability, provider/model lineage inference, vendor API integrations and full education synchronization. No customer data should be sent to model vendors before the data egress and vendor controls are technically enforced.

## 3. Source closure and transfer register

| Source | Decision | Status |
|---|---|---|
| AURORA_PROJECT | Preserve read-only; primary quant/research reference | Strengths selectively adapted; vendor adapters and cost engine remain open |
| aurora-quant-platform | Preserve read-only; data/news/operations reference | Macro vintages and retry foundations adapted; RSS/event-risk service remains open |
| AURORA-CAPITAL- | Preserve read-only; UX/questionnaire inspiration only | UX and suitability concepts adapted; source security/pricing/psychometric code rejected |
| AURORA-CEO | Preserve read-only; governance and education source of truth | Evidence governance adapted; education synchronization remains governed by chapter completion and user approval |

No original source repository was modified. “Closed” means the source is inventoried and the reuse/reject decision recorded; it does not mean every file/dependency/license has been exhaustively audited or every source feature has been integrated. File-by-file dependency/SBOM/license verification remains a gate for each future port.

## 4. Differentiation hypotheses retained for later competitor benchmarking

1. Evidence-grade multi-source data with source rights, publication/vintage times, quality and explicit conflict handling.
2. Correlation-aware multi-agent intelligence that reveals disagreement and discounts duplicated upstream evidence.
3. Investor suitability as a hard portfolio constraint: capacity and tolerance constrain risk before return optimization.
4. Independent Risk Gate, transparent rejection reasons and authenticated human approval.
5. Reproducible research: pre-registration, embargoed walk-forward, real transaction costs and explicit no-edge reporting.
6. End-to-end accounting, reconciliation and decision audit.
7. Client transparency: expose evidence, assumptions, data age, uncertainty, costs and risk limits.

These are differentiating product hypotheses, not a claim that NEXORA currently outperforms any competitor. Competitor benchmarking is deliberately not included in this eight-stage implementation/re-audit change.

## 5. Evidence links

- NEXORA eight-stage foundation PR #11: https://github.com/blindmoon2020/NEXORA/pull/11
- NEXORA research validation PR #12: https://github.com/blindmoon2020/NEXORA/pull/12
- NEXORA macro vintages PR #13: https://github.com/blindmoon2020/NEXORA/pull/13
- NEXORA data egress PR #14: https://github.com/blindmoon2020/NEXORA/pull/14
- NEXORA portfolio scenario PR #15: https://github.com/blindmoon2020/NEXORA/pull/15
- NEXORA multi-layer analytics PR #16: https://github.com/blindmoon2020/NEXORA/pull/16
- NEXORA web prototype PR #17: https://github.com/blindmoon2020/NEXORA/pull/17
- NEXORA paper execution workflow PR #18: https://github.com/blindmoon2020/NEXORA/pull/18
