# NEXORA — Wealth & Investment Management Product Blueprint
Version: 0.2.0  
Status: Proposed architecture baseline; implementation and regulatory validation pending.

## 1. Product mission

NEXORA is a secure, research-first wealth and investment management platform. It transforms permissioned customer and market data into a traceable investor profile, validated research, risk-aware portfolio recommendations, controlled paper execution, reconciled accounting and clear client reporting.

It is not initially a broker, custodian, bank, or autonomous live-trading system. Paper trading remains the default until independent technical, quantitative, security, legal and operational gates are passed.

## 2. Non-negotiable product priorities

1. Cybersecurity, privacy and protection of customer assets/data.
2. Identity assurance, KYC/KYB, AML/sanctions screening where legally applicable, fraud controls and access governance.
3. Investor suitability: financial capacity, risk willingness, knowledge, experience, objectives, horizon, liquidity needs and behavioral tendencies.
4. Trusted market/fundamental data with provenance, licensing, freshness and quality controls.
5. Explainable technical, fundamental, macroeconomic and event analysis.
6. Portfolio construction and independent risk controls.
7. Decision governance, paper execution, accounting and reconciliation.
8. Web/mobile experience, accessibility, localization and client reporting.

Security, privacy, audit and risk are cross-cutting controls, not isolated delivery phases.

## 3. Product architecture — modular monolith first

Keep a modular Python backend with explicit domain boundaries. Add services or distributed infrastructure only when measured scale, resilience or regulatory requirements justify them.

### Domain modules

- **Identity & Access:** account lifecycle, verified identity attributes, MFA/passkeys, sessions, device/risk signals, RBAC/ABAC, privileged access and recovery.
- **KYC/KYB & Compliance:** configurable evidence collection, identity verification provider adapters, beneficial-owner checks for entities, PEP/sanctions/adverse-media workflows where required, case review, periodic refresh and audit. Do not hard-code one jurisdiction's legal rules.
- **Customer Data Vault:** tenant isolation, data classification, encryption, key management, consent/purpose records, retention, export/deletion workflows and tightly scoped access.
- **Investor Suitability & Behavioral Profile:** separate risk capacity from risk willingness; knowledge/experience; goals; horizon; liquidity; loss-bearing capacity; behavioral bias indicators. Questionnaires are decision-support tools, not clinical or psychological diagnoses.
- **Data Gateway:** provider allowlist, credentials from managed secrets, entitlement/license tracking, source timestamps, retrieval timestamps, schema contracts, freshness, completeness, anomaly detection and immutable raw observations.
- **Research & Analytics:** deterministic calculations for technical/fundamental/macro indicators; versioned models; independent validation; AI-generated explanations kept separate from numerical truth.
- **Portfolio & Risk:** strategic allocation, constraints, concentration, correlation, volatility, liquidity, FX, leverage, counterparty and stress scenarios; independent Risk Gate.
- **Decision & Governance:** immutable decision references, data/model/policy versions, rationale, risk verdict, human approvals and outcomes.
- **Execution & Accounting:** paper-first order lifecycle, fills, fees, FX conversion, cash, positions, realized/unrealized P&L, corporate actions, reconciliation and recovery.
- **Experience Layer:** responsive web, mobile app, client portal, advisor/investment-manager console, alerts and reports.

## 4. Security baseline

### Identity and access
- Require verified email/phone only as contact channels; they are not by themselves proof of legal identity.
- Use phishing-resistant MFA/passkeys for privileged users and step-up authentication for sensitive actions.
- Store passwords only with a modern adaptive password hash; never reversible encryption.
- Short-lived access tokens, rotating refresh tokens, revocation, secure cookies and session/device management.
- Enforce least privilege, separation of duties and tenant-scoped authorization on every server-side request.
- KYC evidence must be segregated from ordinary profile data; avoid copying identity documents into analytics prompts or logs.
- Manual review and appeal path for failed/ambiguous identity checks; no automatic permanent rejection solely from a probabilistic signal.

### Customer data
- TLS in transit; envelope encryption at rest using managed KMS/HSM-backed keys where available.
- Separate tenant/customer encryption context and key rotation.
- Classify data as public, internal, confidential or restricted.
- Minimize collection; record purpose, lawful basis/consent where applicable, retention period and access history.
- Never put credentials, identity documents, account numbers or raw sensitive questionnaires into logs, analytics events or unapproved AI services.
- Backup encryption, access review, retention expiry and tested restore procedures.
- Threat modeling, secure code review, dependency scanning, secret scanning and independent penetration testing before production.

### Security governance
- Establish an asset inventory, threat model, security requirements and abuse cases.
- Map controls to an appropriate baseline such as OWASP ASVS and NIST Digital Identity guidance; choose assurance levels based on risk and applicable law.
- Maintain incident response, breach assessment, customer notification and disaster recovery playbooks.
- No claim of compliance or certification until independently assessed.

## 5. KYC/KYB and suitability lifecycle

1. Registration and minimal contact verification.
2. Risk-based identity assurance and document/liveness checks through approved providers.
3. Sanctions/PEP/adverse-media screening only where required and under documented policies.
4. Manual escalation for mismatches, false positives and high-risk cases.
5. Account activation only after required checks and human/compliance approval.
6. Investor suitability assessment, disclosures and explicit acknowledgement.
7. Reassessment after material changes, on a risk-based schedule and before unsuitable product access.
8. Secure retention/deletion according to applicable law and contractual obligations.

KYC status and investment suitability are separate decisions. Passing KYC does not mean a product is suitable; a low-risk profile does not mean identity is verified.

## 6. Investor psychology and suitability

Use multiple evidence dimensions rather than one questionnaire score:
- Financial capacity to bear loss (income, assets, liabilities, liquidity, obligations).
- Stated risk willingness and loss tolerance.
- Knowledge and investment experience.
- Objectives, time horizon and withdrawal needs.
- Behavioral indicators: loss aversion, overconfidence, recency, herd behavior, disposition effect and stress response.

Controls:
- Explain questions and scoring limitations.
- Detect contradictory responses and request clarification/review.
- Do not infer mental-health diagnoses.
- Do not use a behavioral score as the sole allocation determinant.
- Preserve the customer's answers, questionnaire version, scoring version and reviewer decision.
- Re-run suitability when financial circumstances or objectives change.

## 7. Research quality and source policy

Technical analysis must be reproducible and include indicator definitions, timeframe, input series, parameters and limitations. Fundamental analysis must record fiscal period, publication date, restatements, currency, accounting basis and source. Macro/news analysis must include publication timestamp, event timestamp, source reliability and potential conflicts.

Potential provider categories to evaluate (not pre-approved vendors):
- Market prices/reference data: exchange-authorized feeds and licensed market-data aggregators.
- Fundamentals/filings: official issuer filings, regulator/exchange disclosures and licensed fundamentals vendors.
- Macro: official statistical agencies and central banks.
- News/events: licensed newswire/calendar providers with redistribution rights.
- Identity: regulated KYC/KYB providers with jurisdiction coverage and privacy/security documentation.

Vendor selection criteria: legal data rights, geographic coverage, source quality, correction policy, SLA, provenance, API security, residency/retention, subprocessor list, cost, rate limits and exit strategy. No vendor or indicator is declared “best” without a documented evaluation.

## 8. Portfolio decision and risk control

The research engine proposes; the independent Risk Gate can veto. Risk checks include:
- Customer suitability and mandate constraints.
- Instrument eligibility and data quality/freshness.
- Position and issuer concentration.
- Asset-class, sector, country and currency exposures.
- Correlation and volatility, including stressed correlation.
- Liquidity, leverage, counterparty and gap risk.
- Drawdown and account-level limits.
- Scenario/stress tests and model uncertainty.

Missing critical data, expired suitability, unresolved identity/compliance holds or unavailable risk controls must fail closed.

## 9. End-to-end customer decision record

Every recommendation should link:
- customer/tenant pseudonymous ID and authorization context;
- suitability profile version and consent/purpose reference;
- market data snapshot IDs, provider and timestamps;
- analytics/model versions and parameters;
- portfolio constraints and proposed allocation;
- Risk Gate verdict and reason codes;
- human approval identity, role and timestamp where required;
- order/fill references, accounting journal and reconciliation outcome.

Do not place raw identity evidence or unnecessary personal data in the decision ledger.

## 10. User experience

Deliver separate role-based experiences:
- Investor: onboarding, identity status, goals, suitability explanation, portfolio, risk, performance, fees, documents and secure support.
- Advisor/portfolio manager: client overview, suitability flags, research evidence, proposals, approvals and audit trail.
- Compliance/security: KYC cases, access review, suspicious activity workflow, retention and incident dashboards.
- Operations: data provider health, execution simulator, reconciliation breaks, backups and alerts.

Design requirements: responsive web, accessible contrast/keyboard navigation, plain-language risk explanations, localization, clear fee disclosures, no dark patterns, consistent design system and mobile-first critical flows. Web/mobile must use the same authorization and domain APIs.

## 11. Release gates

- **Gate A — Foundation:** threat model, data classification, tenant isolation design, identity architecture, secure CI and dependency/secret scanning.
- **Gate B — Identity & suitability:** provider due diligence, KYC workflow, manual review, MFA/session controls, suitability versioning and privacy tests.
- **Gate C — Research & data:** provider entitlements, provenance, freshness, validation, reproducible analytics and model governance.
- **Gate D — Portfolio decision:** independent Risk Gate, stress testing, suitability constraints, human approval and complete decision record.
- **Gate E — Paper accounting:** atomic order/fill/accounting lifecycle, fees/FX, restart/replay, reconciliation and operational backups.
- **Gate F — Client experience:** security-tested web/mobile, accessibility, localization, support and audit visibility.
- **Production gate:** independent security/quantitative/legal/operational review, penetration test, recovery drill, customer acceptance and explicit owner approval.

## 12. Current truth

NEXORA main currently contains foundational Data Gateway, quality checks, SQLite stores, portfolio covariance validation, Risk Gate, paper order/fill ledger, accounting persistence, decision ledger and backup helper. Current CI evidence is 73 passing tests on Python 3.12. This is a prototype-level regression signal only; it is not security certification, regulatory approval, production readiness or proof of end-to-end atomicity across order, fill and accounting stores.
