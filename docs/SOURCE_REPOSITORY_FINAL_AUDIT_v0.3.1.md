# NEXORA — Final Source Repository Audit (v0.3.1)

Review date: 2026-12-06  
Target of truth: `blindmoon2020/NEXORA`, branch `main`  
Review method: live GitHub repository metadata, recursive Git trees, and targeted source-file inspection. This is a source-code and architecture review, not a penetration test, legal opinion, or full execution of every source repository's test suite.

## 1. Repository inventory and disposition

| Repository | Default branch | Visibility | Recursive tree entries observed | Decision |
|---|---|---:|---:|---|
| NEXORA | main | Private | 74 | Sole product source of truth |
| AURORA_PROJECT | aurora-v2 | Public | 2,775 | Primary engineering reference; read-only |
| aurora-quant-platform | main | Public | 335 | Selective data/research reference; read-only |
| AURORA-CAPITAL- | aurora-v2 | Public | 48 | UX and questionnaire reference only; read-only |
| AURORA-CEO | aurora-v2 | Private | 2,597 | Governance/education reference; read-only |

"Source repository closure" means the audit and transfer decision for each repository is documented. It does NOT mean deleting, archiving, disabling, or modifying those repositories. They remain preserved as historical/source references. No source repository was modified during this review.

## 2. AURORA_PROJECT — primary engineering reference

### Verified strengths to reuse
- Explicit market data adapters for multiple vendors and data domains (e.g. FRED, EDGAR, Finnhub, FMP, EODHD, Tiingo, Twelve Data, Yahoo and TSETMC CSV). Each adapter still requires entitlement, timestamp, licensing, schema and quality review.
- Data-quality reporting for duplicates, ordering, gaps, coverage and outliers.
- FX calendar awareness in gap analysis.
- Walk-forward validation with an embargo between training and out-of-sample windows.
- Research pre-registration: hash-locked hypothesis, universe, parameter grid and evaluation rules.
- Portfolio risk budgets, stress/scenario concepts, order lifecycle and paper execution.
- Investor onboarding and psychometric assessment as a product concept.

### Risks and adaptation rules
- The inspected data validator sorts, deduplicates, drops bars and may repair OHLC values. NEXORA must preserve raw provider observations and record any normalized/adjusted derivative separately; no silent repair of source evidence.
- The inspected walk-forward harness is valuable but depends on AURORA-specific Candle, StrategyDNA, broker and backtest types. Port its methodology and tests through NEXORA contracts; do not copy it as an untested file drop.
- The pre-registration gate contains sample thresholds. They are research policy candidates, not universal profitability guarantees; calibrate by asset class, sample size and multiple-testing burden.
- Risk engine and execution modules require independent tests against NEXORA's persistent Risk Gate and paper ledger.
- Reported source test counts or strategy metrics are not NEXORA evidence and do not establish a profitable edge.

### Decision
Use as the main reference for data quality, quant research, portfolio/risk, paper execution, attribution and walk-forward validation. Rebuild/adapt modules under NEXORA's contracts and test suite.

## 3. aurora-quant-platform — data/research reference

### Verified strengths to reuse
- Broad provider inventory and data-domain separation.
- Macro series and release-lag concepts: missing observations should remain missing rather than become zero; avoid look-ahead by considering public release times.
- Request throttling and bounded retry concepts.
- Provider/plugin registry concept for decoupled analyzers and integrations.
- Research and portfolio modules that can inform a provider catalogue and future institutional workflow.

### Risks and adaptation rules
- Inspected plugin registry is not actually thread-safe despite its docstring, uses a global mutable registry and has incomplete registration paths. NEXORA must use explicit dependency injection, immutable/controlled registration and concurrency tests.
- Inspected throttle uses module-global mutable state and does not provide a production distributed rate limiter. Rebuild with per-provider policy, bounded jittered backoff, Retry-After handling, circuit breaking and observable metrics.
- Inspected FRED adapter writes raw responses to a local cache without a complete atomic/encrypted/tenant-aware cache lifecycle. Preserve the release-lag idea, but use NEXORA storage, secret management and data lineage.
- Repository reality-check documentation identifies incomplete REST/WebSocket and executable broker integration. Do not equate provider modules with a deployed live data service.
- Any hard-coded credentials or insecure deployment defaults must be treated as defects, not reused.

### Decision
Use as a secondary source for provider coverage, macro/fundamental/news integration patterns, throttling, research and operational ideas. No blind directory copy.

## 4. AURORA-CAPITAL- — customer journey reference

### Verified strengths to reuse
- Customer journey and onboarding concepts.
- Customer-facing behavioral questionnaire categories and risk communication ideas.
- Product/report presentation concepts and a mobile UX direction.

### Risks and adaptation rules
- Inspected psychological_assessment.py is truncated/corrupted in the middle of a string and cannot be treated as a working assessment engine.
- Its scoring concepts include unvalidated assumptions and should not be used to infer a clinical or scientifically validated psychological profile. NEXORA must distinguish risk capacity, risk tolerance, knowledge, experience, goals and behavioral preferences; document validity and consent.
- Inspected security_system.py stores customer/session state in process memory and uses a custom password hashing approach. This is not a production identity system and must not be copied.
- Inspected price_service.py returns simulated random stock prices and synthetic historical prices. Such data must never be shown as live market prices or used for investment decisions.
- README feature claims are not proof of working KYC, MFA, enterprise security or real-time market connectivity.

### Decision
Use only as UX and questionnaire design inspiration after scientific, privacy, security and suitability review. Reimplement with secure identity providers and validated assessment instruments.

## 5. AURORA-CEO — governance and decision-intelligence reference

### Verified strengths to reuse
- Explicit evidence objects with source, capability, direction, confidence, reliability, timestamp and dependency keys.
- Evidence freshness assessment and deterministic decay; expired and future-dated evidence are rejected and retained for audit.
- Correlation-aware consensus that discounts multiple reports derived from the same underlying source.
- Reliability-aware and governance-aware evidence aggregation.
- Specialist/capability routing concepts for AI agents.
- Governance, human approval, course-to-product traceability and decision documentation.

### Risks and adaptation rules
- The source repository contains overlapping legacy and newer architecture. Select only the coherent, tested decision-evidence package and its direct dependencies.
- AI consensus is not truth: correlated providers, shared source data, common model training and prompt leakage can create false agreement. NEXORA must track data lineage and provider/model lineage.
- Evidence freshness must be domain-specific (market quote vs macro release vs company filing vs news); a single universal TTL is unsafe.
- Reliability weights require calibration, drift monitoring and audit; they must not be assigned from reputation alone.
- Education files are governed by the separate education workflow. Do not mirror unfinished chapters into NEXORA.

### Decision
Use as the governance and evidence-intelligence reference. Port evidence provenance, freshness, dependency/correlation handling, explainable consensus and human-approval boundaries into NEXORA through a small, independently tested package.

## 6. Transfer register

| Capability | Origin | NEXORA status | Transfer decision |
|---|---|---|---|
| Core market data gateway and quote provider contract | NEXORA + prior design | Implemented baseline | Extend with typed provider families |
| Data quality and provenance | PROJECT + NEXORA | Partial | Preserve raw observations; add explicit quality decisions |
| Macro release-lag awareness | Quant Platform | Not yet implemented | Rebuild with as-of timestamps and vintage-aware data |
| Provider throttling/circuit breaker | Quant Platform | Not yet implemented | Rebuild; do not copy global throttle |
| Walk-forward + embargo validation | PROJECT | Not yet implemented | Port methodology and independent tests |
| Research pre-registration | PROJECT | Not yet implemented | Port hash-locked experiment records and immutable revisions |
| Suitability and behavioral profiling | PROJECT/CAPITAL | Not yet implemented | Rebuild after validation, consent and privacy review |
| Evidence governance and freshness | CEO | Not yet implemented | High-priority port |
| Correlation-aware evidence consensus | CEO | Not yet implemented | High-priority port |
| Multi-model adapter and policy boundary | NEXORA | Initial interface implemented | Add vendor adapters after review |
| Identity/KYC/MFA | CAPITAL concepts | Not implemented | Integrate a vetted identity/KYC provider; do not copy custom auth |
| Real-time stock pricing | CAPITAL | Rejected as implemented | Simulated stock values are prohibited in production |
| Live broker execution | Multiple | Not enabled | Paper mode only until independent validation |

## 7. Repository closure checklist

- [x] Confirm repository identity, default branch, visibility and recursive tree.
- [x] Inspect representative source modules in all four repositories.
- [x] Record strengths and technical/security limitations.
- [x] Decide source-of-truth ownership and read-only status.
- [x] Record per-capability transfer decision.
- [ ] Complete file-by-file dependency/license/test review for every candidate module.
- [ ] Port and independently test selected modules in NEXORA.
- [ ] Re-run source audit after each selected transfer.

The first five items are complete. The last three are intentionally open because they require implementation and evidence; the source repositories must not be declared fully integrated merely because this audit is complete.

## 8. Product differentiation hypothesis

NEXORA should differentiate through a combined capability rather than a single indicator or AI model:
1. Evidence-grade multi-source data with provenance, release-time awareness, freshness and conflict handling.
2. Correlation-aware multi-agent intelligence that discounts duplicated evidence and exposes disagreement.
3. Suitability-constrained portfolio construction: risk capacity and tolerance constrain allocation before return optimization.
4. Independent Risk Gate, explainable rejection reasons and human approval.
5. Full lifecycle accounting, reconciliation and auditable decision history.
6. Reproducible research with pre-registration, walk-forward, embargo, costs, stress tests and explicit uncertainty.
7. Customer-level transparency: explain not only what the platform recommends, but which evidence, assumptions, limitations and risks support it.

These are product hypotheses and design goals, not claims that NEXORA currently outperforms competitors.
