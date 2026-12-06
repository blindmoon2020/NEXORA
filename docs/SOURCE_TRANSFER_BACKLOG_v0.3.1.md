# NEXORA — Source Transfer Backlog (v0.3.1)

This backlog converts the four-repository audit into independent implementation work. NEXORA remains the only target repository. Original repositories remain read-only.

## Execution sequence

### Track A — Evidence and intelligence (highest differentiation)
1. Typed evidence contract: source ID, provider/model ID, instrument/entity, capability, direction, confidence, reliability, event time, observed time, expiry, dependency keys, raw artifact reference and policy version.
2. Freshness governance: FRESH / STALE / EXPIRED / FUTURE_DATED with domain-specific policies; stale evidence is visibly downgraded; expired/future evidence is rejected.
3. Correlation and dependency graph: cluster evidence sharing the same upstream source or dataset; discount duplicated support; never count repeated model summaries as independent evidence.
4. Specialist routing: task/capability-based agent selection, allowlisted adapters, cost/latency budgets and structured output validation.
5. Explainable consensus: publish direction, confidence, conflict ratio, independent evidence clusters, rejected evidence and reasons.
6. Human decision boundary: AI may recommend; Risk Gate may reject; sensitive actions require approval.

### Track B — Data Intelligence
1. Separate contracts for quotes, candles, order books, FX, fundamentals, corporate actions, macro series and news.
2. Provider adapters with authentication, entitlements, schema versioning, rate limits, retries, circuit breaker and health monitoring.
3. Raw immutable observations plus normalized derived data; corrections and vendor disagreements remain visible.
4. Event time, receive time, publication/release time and effective time; as-of queries to prevent look-ahead.
5. Asset-specific freshness and market calendars; no fabricated fallback values.
6. Streaming and scheduled ingestion; durable queue and replay; explicit data licensing/redistribution metadata.

### Track C — Research and portfolio
1. Research pre-registration with hash-locked hypotheses and evaluation criteria.
2. Walk-forward validation with embargo, nested parameter selection and out-of-sample evidence.
3. Transaction costs, slippage, financing, borrow, corporate actions, delisted assets and survivorship/look-ahead controls.
4. Portfolio construction under suitability, liquidity, concentration, currency and drawdown constraints.
5. Scenario/stress testing and crisis correlation; no unsupported return forecasts.
6. Independent quant validation and reproducible research artifacts.

### Track D — Customer and institutional workflow
1. Identity, MFA/passkeys, tenant isolation, consent and audit.
2. KYC/KYB provider adapters and case management; provider selection depends on target jurisdiction and customer segment.
3. Suitability: capacity, tolerance, knowledge, experience, horizon, objectives, liquidity needs and behavioral preferences.
4. Explainable customer risk profile and review triggers; no clinical psychological diagnosis.
5. Investor, advisor, investment manager, compliance and operations roles.
6. Client reporting, performance attribution and transparent fee/cost disclosure.

### Track E — Risk, execution and accounting
1. Independent Risk Gate with hard constraints and fail-closed defaults.
2. Atomic order/fill/accounting/decision transaction boundary or durable outbox/saga with idempotent recovery.
3. Multi-currency cash and positions, FX valuation, financing, fees, tax lots, corporate actions and settlement.
4. Broker/custodian adapter contracts; no live adapter enabled by default.
5. Paper trading, order rejection path tests, reconciliation and kill-switch with audited human reset.
6. Backup/restore drills, RPO/RTO, operational incident procedures.

### Track F — Security and governance
1. Threat model and data classification.
2. Secret management and credential rotation.
3. Encryption in transit/at rest, tenant isolation and least privilege.
4. Dependency and secret scanning, SBOM, signed artifacts and CI policy gates.
5. Immutable/tamper-evident audit with external anchoring/signatures and actor identity.
6. Vendor risk review for data and AI providers, retention, residency, subprocessors and deletion.
7. Incident response, backup recovery and independent penetration testing.

### Track G — Product interfaces
1. API boundary and versioned contracts.
2. Institutional dashboard, investor portal and advisor workflow.
3. Data freshness/provenance, risk, performance and audit views.
4. Accessibility, localization, responsive web and mobile.
5. Product analytics with privacy-safe telemetry.

### Track H — Institutional validation
1. Independent code review and threat-model review.
2. Independent quant model validation and data-quality validation.
3. Paper pilot with representative instruments and controlled users.
4. Operational resilience, reconciliation, incident and recovery drills.
5. Acceptance criteria before any production or live-money capability.
6. Jurisdiction and licensing assessment before commercial financial services.

## Definition of done for every transferred capability
- Candidate source file and commit SHA recorded.
- License and dependency compatibility checked.
- Data/security threat review completed.
- NEXORA-native interface and implementation, not a blind copy.
- Unit, integration, regression and failure-mode tests.
- CI green on a dedicated branch and reviewed PR.
- Documentation, limitations and traceability updated.
- No merge until review conditions are satisfied.

## Status
This is a prioritized implementation backlog, not a declaration that all eight tracks are complete. Work proceeds in small PRs, with independent CI evidence for each.
