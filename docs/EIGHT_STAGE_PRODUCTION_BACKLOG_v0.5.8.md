# NEXORA — Eight-Stage Production Completion Backlog v0.5.8

This is the execution backlog after the initial NEXORA-native foundation for all eight stages and the four-source re-audit. The four original repositories remain read-only. Work must continue in dedicated NEXORA branches with independent CI and auditable PRs.

## Priority order

### P0 — Security and compliance gates
- Select an identity provider supporting OIDC/OAuth2, MFA/passkeys, tenant claims, session revocation and audit export.
- Select KYC/KYB, sanctions/PEP and adverse-media providers appropriate for Middle East-first jurisdictions and later Europe.
- Implement production secrets/KMS, encryption at rest/in transit, key rotation, tenant isolation, data retention/deletion, immutable audit and incident response.
- Complete threat model, dependency/SBOM/secret scans and independent penetration testing.
- Enforce data egress policy in actual pipelines, not only as a decision helper.

### P1 — Licensed data and AI integrations
- Establish vendor entitlements and contracts for each market/data domain and redistribution purpose.
- Implement provider adapters under NEXORA contracts; preserve raw observations and source disagreements.
- Add official RSS/Atom/news and economic-event risk service with unknown-calendar fail-closed behavior.
- Add durable queues, replay, distributed rate limits, retries/jitter, circuit-breaker metrics and encrypted tenant-aware cache.
- Connect AI model providers only after privacy/vendor review; implement model registry, task routing, cost/latency budgets, schema validation, lineage, evaluation and fallback controls.

### P2 — Investor suitability and portfolio
- Validate questionnaire items and scoring with qualified financial/behavioral experts; distinguish risk capacity, tolerance, knowledge, experience, horizon, objectives and liquidity.
- Add suitability versioning, contradictions, consent, periodic review and customer challenge process.
- Implement multi-asset portfolio optimization with constraints for risk budget, liquidity, concentration, currency, fees, tax, turnover and market access.
- Extend scenario analysis for nonlinear derivatives, liquidity gaps, cross-currency effects and stress correlations.
- Independently validate risk models and portfolio construction; no return target can override suitability or Risk Gate.

### P3 — Execution, accounting and operations
- Add transactional outbox/saga or a single transaction boundary across order, fill, accounting, risk state and decision audit.
- Add authenticated human approval with actor, timestamp, MFA and scope; boolean flags are prototype-only.
- Add instrument metadata, contract multipliers, tick/lot rules, FX conversion, settlement, financing, fees, taxes and corporate actions.
- Expand paper execution to multi-account, partial fills, cancel/replace, rejection, restart and reconciliation failure paths.
- Keep broker adapters and LIVE mode disabled until independent technical, quantitative, security, legal and operational acceptance.

### P4 — Web, API and mobile
- Implement authenticated API server with versioned schemas, tenant authorization, rate limits, idempotency, audit and security headers.
- Connect the static dashboard to real backend data; keep explicit empty/stale/failed states.
- Build institutional manager, compliance, operations and investor role views.
- Add English and target-region localization, accessibility testing, responsive/mobile-native clients, usability testing and pilot telemetry with privacy controls.

### P5 — Independent validation and pilot
- Complete full file-by-file dependency/license/SBOM review for every candidate source capability.
- Run independent code/security review and quantitative model validation.
- Define Middle East-first legal entity, licensing, data residency and customer-protection requirements with qualified counsel before commercial service.
- Run a controlled paper pilot with small investment firms/funds; measure data quality, suitability, risk, reporting, reliability, customer acceptance and unit economics.
- Scale only after repeatable independent pilot evidence; no unsupported profitability claim.

## Source transfer status

- AURORA_PROJECT: pre-registration, embargoed walk-forward, cost assumptions and research discipline adapted; vendor adapters and full execution-cost engine remain.
- aurora-quant-platform: macro vintage and retry foundations adapted; RSS/news/event-risk integration and production distributed throttling remain.
- AURORA-CAPITAL-: customer journey and suitability dimensions adapted; original security, synthetic pricing and unvalidated psychometric implementation rejected.
- AURORA-CEO: evidence provenance/freshness/correlation consensus, decision governance and human approval adapted; production model routing and education synchronization remain separate.

## Definition of done

A stage is COMPLETE only when: implementation exists in NEXORA; external dependencies are selected and contracted where required; security/legal review is complete; tests include negative/failure/recovery paths; CI is green; docs and traceability are current; independent reviewer signs off; and the relevant acceptance criteria are demonstrated. A prototype, interface, README claim or green unit test alone is insufficient.
