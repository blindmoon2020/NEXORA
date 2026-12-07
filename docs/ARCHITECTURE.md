# NEXORA — Target Architecture

**Status:** Target architecture with implemented research/data foundations; external production integrations remain gated  
**Date:** 2026-12-05

## 1. End-to-end flow

```
External Data Sources
        |
        v
Data Gateway -----> Entitlement / Privacy Policy
        |
        v
Data Quality Gate (freshness, gaps, outliers, provenance)
        |
        v
Feature Store / Analytics
        |
        v
Research Models (technical, fundamental, macro, cross-asset)
        |
        v
Portfolio Construction
        |
        v
Independent Risk Gate -----> VETO / REJECT
        |
        v
Human Review & Approval
        |
        v
Paper Execution Adapter (initially only)
        |
        v
Decision Ledger + Monitoring + Client Reporting
```

## 2. Architectural style

Start with a modular monolith and explicit domain boundaries. Use asynchronous jobs only for expensive or scheduled workloads. Do not introduce Kubernetes, microservices, or a complex event mesh before customer demand, team size, and operating economics justify them.

## 3. Domain boundaries

### Data Gateway
- Provider adapters must implement a common interface.
- Every observation carries instrument identifier, provider, event time, retrieval time, currency, unit, quality flags and license/entitlement metadata.
- Missing, stale, duplicated, malformed or suspicious data must be visible and may block downstream decisions.
- Provider credentials are injected at runtime from a secret manager.

### Research & Analytics
- Separate deterministic calculations from AI-generated narrative.
- Point-in-time dataset snapshots bind source, instrument universe, as-of timestamp, revision selection and content hashes.
- Historical universe membership and corporate-action revisions must be selected by what was knowable at each decision timestamp.
- Every experiment binds pre-registration, immutable dataset snapshot, code commit, configuration and execution-cost assumptions.
- Walk-forward/OOS evaluations must enforce temporal embargoes; independent replication evidence is recorded separately from author results.
- Every model has a version, configuration, training/research window, supported universe and known limitations.
- Research hypotheses and parameter search counts are pre-registered.
- AI output cannot silently alter risk limits, position sizing or execution state.

### Investor Profile
- Separate financial capacity to bear loss from stated willingness to take risk.
- Behavioral questionnaires are not medical or psychological diagnoses.
- Explain purpose, scoring limitations, retention and deletion; obtain appropriate consent.
- Conflicts between answers are flagged for human review rather than averaged away.

### Portfolio Engine
- Evaluate portfolio-level risk, not merely the count of holdings.
- Include concentration, correlation, volatility, liquidity, currency, leverage, counterparty and scenario exposures.
- A diversified number of holdings is not proof of diversification.
- Allocation recommendations must show assumptions and trade-offs.

### Independent Risk Gate
- Runs independently from strategy generation.
- Fail closed on missing critical data, stale prices, breached limits or unavailable controls.
- Enforce per-position, aggregate, daily, drawdown, leverage, liquidity and concentration limits.
- Provide a tested emergency stop and auditable override policy.
- No service account or AI agent may bypass the gate.

### Execution
- Disabled in initial releases.
- Paper adapter must model order states: created, submitted, acknowledged, partially filled, filled, rejected, cancelled and expired.
- Model spread, commissions, financing, borrow, slippage, FX conversion, nonlinear market impact, gaps and rejected orders.
- Reconcile every fill and account statement against the decision ledger.

### Decision Ledger
- Append-only records with stable IDs and tamper-evident chaining.
- Store data snapshot references, model version, decision rationale, risk verdict, human approval and execution outcome.
- Do not store secrets or unnecessary personal data in audit payloads.

## 4. Security and privacy controls

- Tenant isolation and least-privilege access.
- Encryption in transit and at rest, key rotation and managed secrets.
- MFA for privileged roles; secure password hashing and session lifecycle.
- Data classification: public, internal, confidential and restricted.
- Restricted customer data must not be sent to external AI providers without explicit, documented approval and technical safeguards.
- Retention schedules, deletion workflows, backup expiry and incident response.
- Threat modeling and independent penetration testing before production.

## 5. AI governance

Initial permitted uses:
- Research summarization and hypothesis generation.
- Data anomaly explanation.
- Drafting investor-facing explanations from approved structured outputs.
- Code assistance and test generation subject to review.

Initially prohibited:
- Autonomous live order placement.
- Autonomous changes to risk limits or strategy parameters.
- Fabricating missing market data or presenting unverified forecasts as facts.
- Sending confidential customer records to unapproved models.

AI may influence investment decisions only after a controlled A/B evaluation demonstrates statistically robust improvement out of sample and independent model-risk review approves the change.

## 6. Reliability and observability

Track:
- Data freshness, completeness and provider failure rate.
- Model version and drift.
- Risk veto counts and reasons.
- Order rejects, partial fills, slippage and reconciliation breaks.
- API latency, availability and security events.

Every alert must have an owner, severity, runbook and audit trail.


## Phase 10 implementation record — 2026-12-07

The repository now includes point-in-time snapshot and universe primitives, corporate-action timing controls, reproducible research manifests, authenticated PostgreSQL research evidence persistence, and portfolio liquidity/correlation stress metrics. The PostgreSQL migration adds tenant-forced RLS and append-only snapshot/registration/evaluation records. These capabilities are under PR #41 and are not part of `main` until reviewed and merged.

Licensed historical datasets, vendor factor validation, independent quantitative replication, venue-specific cost calibration and representative crisis/liquidity tests remain required before any investment methodology is accepted.
