# NEXORA Business & Engineering Roadmap — Investment, Risk and Wealth Management

**Product objective:** Build the technology foundation for an institutional investment management, risk management and wealth management company.  
**Status:** Strategic roadmap; items are planned until implemented and independently evidenced.  
**Operating principle:** Capital protection and data security first; risk controls before return optimization; paper execution until independent approval.

## 1. Target operating model

NEXORA is not intended to be only a trading system. It must support the controlled operating model of an investment and wealth manager:

1. Client and mandate onboarding.
2. Investor suitability and behavioral risk profiling.
3. Secure data ingestion and validation.
4. Research and investment intelligence.
5. Portfolio construction and allocation.
6. Independent portfolio and pre-trade risk control.
7. Human approval and paper execution.
8. Position, cash and transaction reconciliation.
9. Portfolio monitoring and exception management.
10. Client/institutional reporting, audit and governance.

The system can provide technology and decision support; actual investment-management activity, client asset custody, advice, execution and regulated services require separate legal, licensing, jurisdictional and operational review before offering them.

## 2. Engineering priority roadmap

### Priority 4 — Multi-Asset Portfolio Risk (in progress)
**Objective:** Provide a trustworthy portfolio-level risk view across supported asset classes and currencies.

Work packages:
- P4.1 timestamp-aligned base-currency return panel and strict data-quality gates;
- P4.2 covariance/correlation and marginal/component risk;
- P4.3 overlapping exposure and concentration by asset class, sector, issuer, country, currency, factor and liquidity bucket;
- P4.4 correlation breakdown, cross-asset and FX stress scenarios;
- P4.5 independent portfolio Risk Gate and policy evidence;
- P4.6 independent Quant benchmark and regression suite.

Acceptance: known-answer tests, timestamp and FX tests, overlapping exposure tests, crisis stress tests, numerical stability/PSD tests, policy rejection tests and independent Quant review. No nonlinear derivatives without separately validated valuation/revaluation models.

### Priority 5 — Concurrency and Crash Recovery
**Objective:** Ensure that concurrent requests, restarts and partial failures cannot corrupt portfolio/risk/execution state.

Work packages:
- idempotency keys and duplicate request protection;
- transaction boundaries, locking and optimistic concurrency;
- crash injection at every durable state transition;
- restart/replay and event ordering;
- outbox/inbox or equivalent durable event delivery where needed;
- reconciliation after partial failure;
- measured recovery objectives and operational runbooks.

Acceptance: deterministic race tests, process-kill tests, PostgreSQL concurrency tests, repeatable replay, no duplicate state transitions, and measured RPO/RTO from controlled recovery exercises.

### Priority 6 — Paper Execution and Reconciliation
**Objective:** Simulate the institutional order lifecycle safely before any live connectivity.

Work packages:
- order intent, approval and immutable lifecycle;
- instrument-specific quantity, tick, lot and contract validation;
- paper broker adapters only;
- partial fills, rejects, cancels, corrections and duplicate messages;
- fees, FX, financing and corporate-action treatment where supported;
- cash/position reconciliation and break management;
- pre-trade/post-trade risk snapshots and audit linkage.

Acceptance: end-to-end paper scenarios, duplicate/late/out-of-order event tests, position/cash reconciliation, fail-closed mismatch handling and independent execution review. No live broker route is implied.

### Priority 7 — Kill Switch and Human Approval
**Objective:** Make safety authority explicit and operational.

Work packages:
- independent kill-switch state and scope;
- human approval policy by action, risk level and client mandate;
- dual control / four-eyes review for high-impact actions;
- emergency stop propagation and recovery rules;
- alerting, escalation, override restrictions and audit;
- safe behavior when approval or identity services are unavailable.

Acceptance: adversarial rejection tests, unauthorized approval tests, kill-switch propagation tests, recovery drills and human-factors review.

### Priority 8 — Runtime, Security and Operational Resilience
**Objective:** Prepare controlled Staging and, only after all gates, a production candidate.

Work packages:
- tenant isolation, least privilege and service identity;
- secrets management, encryption, key rotation and TLS;
- SAST, dependency and container scanning, SBOM and penetration testing;
- monitoring, alerting, incident response and immutable audit export;
- load, soak, failover, backup/restore and disaster recovery;
- data retention, deletion, residency and jurisdiction policies;
- release controls, rollback and change management.

Acceptance: independent security review, penetration-test closure, Staging evidence, measured RPO/RTO, operational runbooks and signed release authorization. Production readiness is distinct from engineering unit-test completion.

## 3. Business capability roadmap beyond the current engineering priorities

The following capabilities are essential to the long-term company objective. They should be designed in parallel at the domain-contract level, then implemented after their data/security dependencies are ready.

### A. Client, mandate and suitability
- institutional and individual client profiles;
- investment mandate, objectives, restrictions and liquidity needs;
- suitability/appropriateness and behavioral risk assessment;
- investment horizon, loss capacity and loss tolerance;
- consent, data permissions and client-specific retention rules;
- periodic reassessment and change history.

### B. Portfolio and wealth lifecycle
- strategic and tactical asset allocation;
- model portfolios and mandate-specific restrictions;
- cash/liquidity planning and portfolio drift monitoring;
- rebalancing proposals subject to Risk Gate and human approval;
- performance, risk and attribution reporting;
- client goals and wealth-level aggregation where legally and operationally appropriate.

### C. Institutional data and books/records
- canonical security/instrument master and corporate actions;
- positions, cash, orders, fills and transaction records;
- custodian, broker, administrator and market-data adapters;
- source reconciliation and exception queues;
- investment book of record (IBOR) / accounting integration strategy;
- data licensing, lineage and point-in-time reproducibility.

### D. Client and institutional interfaces
- portfolio manager and risk officer workspaces;
- executive and investment committee dashboards;
- client portal with permissions and approved disclosures;
- secure API and integration framework;
- reporting templates, scheduled delivery and export controls;
- mobile experience only after role, identity and audit controls mature.

### E. Company operations and governance
- role-based access and segregation of duties;
- compliance workflows and regulatory reporting requirements by jurisdiction;
- complaints, incidents, breaches and remediation records;
- service-level, vendor and business continuity management;
- fee, billing and client agreement integration only after legal/accounting design;
- model risk management, independent validation and change approval.

## 4. 99% engineering acceptance standard

A phase may be reported at 99% engineering acceptance only when all of the following are true for its exact release candidate:

1. Scope and acceptance criteria are explicit and traceable.
2. Implementation is complete for the declared scope; unsupported capabilities are explicitly excluded.
3. Unit, integration, regression, negative, boundary and failure-path tests pass.
4. Real infrastructure integration tests pass where relevant (for example, PostgreSQL 16—not an in-memory substitute).
5. Security checks and applicable threat-model controls pass.
6. Reproducible benchmarks and known-answer datasets support quantitative claims.
7. Exact-head GitHub Actions checks pass; skipped tests are disclosed, not counted as passed.
8. Independent engineering, Quant and/or Security review is complete for the relevant risk domain.
9. Operational evidence exists in a controlled Staging environment for capabilities that depend on deployment, external services or recovery.
10. Documentation, runbooks, audit evidence and unresolved-risk register are current.

The remaining 1% is reserved for explicitly identified residual issues, external operational evidence or independent sign-off. It is not a cosmetic buffer and cannot be awarded by subjective estimate.

**Important distinction:** 99% engineering acceptance does not mean 99% production readiness, regulatory authorization, suitability approval, profitability or permission for live trading.

## 5. When can a phase reach 99%?

There is no responsible calendar date until the work packages, dependencies, test evidence and external review capacity are known. A phase reaches 99% when its acceptance gates above are met—not when a coding sprint ends or a CI badge turns green.

For Priority 4 specifically, remaining gates after the first merged slice include:
- validate numerical and statistical behavior with independent known-answer datasets;
- extend stress scenarios to correlation breakdown and joint asset/FX shocks;
- ensure exposure dimensions and classifications are governed and point-in-time;
- connect mandate/suitability constraints and policy limits;
- implement and test the independent portfolio Risk Gate;
- benchmark against reference calculations and obtain independent Quant review.

## 6. Competitive intelligence and product positioning

Competitor monitoring is a continuous product-management function. Maintain a dated, source-backed review at least quarterly and after material product announcements.

Current reference set includes BlackRock Aladdin/Aladdin Wealth, MSCI BarraOne/Total Portfolio Solutions, Bloomberg PORT, SimCorp One, FactSet and specialist providers relevant to the target customer segment.

Do not attempt to replicate all enterprise features at once. The initial strategic wedge is small investment firms and funds with a secure, integrated, evidence-first workflow.

Potential advantages to prove:
- an independent Risk Gate that can reject AI/optimizer outputs;
- immutable, reproducible source-to-decision evidence;
- integrated investor suitability, mandate and portfolio risk controls;
- secure hybrid deployment and strong tenant/data boundaries;
- transparent multi-asset and crisis-risk reporting;
- measurable quality benchmarks for specialist AI research.

These are hypotheses until validated through independent tests, customer pilots and competitor comparisons. No unsupported “best”, “safer” or superior-return claim is permitted.

## 7. Release and go-to-market gates

Before a controlled customer pilot:
- define target jurisdiction and legal entity/service model;
- complete legal and regulatory analysis with qualified counsel;
- establish data licenses and permitted use;
- threat model customer data and test tenant isolation;
- approve client onboarding, suitability and disclosures;
- validate operational support, incident response and business continuity;
- run paper-only pilot with customer-approved data and explicit limitations.

Live execution, custody or regulated advice remains disabled until separate legal, technical, quantitative, security and operational approvals are documented.
