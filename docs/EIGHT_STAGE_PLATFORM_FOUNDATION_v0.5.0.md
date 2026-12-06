# NEXORA — Eight-Stage Platform Foundation v0.5.0

## Scope and status

This change adds NEXORA-native, dependency-light control primitives for the agreed eight-stage roadmap in `src/nexora/platform_foundation.py`. It is a tested foundation, not a declaration of production readiness. External identity/KYC, market-data subscriptions, AI vendors, broker connections, deployed API/mobile applications, jurisdictional legal opinions and independent penetration testing are not connected or certified by this change.

## Eight implementation stages

| # | Stage | Delivered foundation | Remaining production gate |
|---|---|---|---|
| 1 | Cybersecurity and data protection | Tenant-scoped authorization, role/scope checks, expiring sessions, MFA requirement for sensitive resources | Production IdP, MFA provider, secrets manager, encryption/key rotation, security monitoring and penetration test |
| 2 | Identity, KYC/KYB and compliance | Explicit onboarding case, consent/check prerequisites, human approval gate | No KYC/KYB/sanctions/PEP vendor connected; jurisdiction-specific legal review and provider due diligence |
| 3 | Investor suitability and behavioral profiling | Versioned profile, separate capacity/tolerance, horizon, knowledge, experience, objectives and liquidity need; explainable restriction reasons | Questionnaire validation, psychometric validity, consent lifecycle, suitability policy approval and independent validation |
| 4 | Data Gateway | Purpose/provider/instrument/time-bounded entitlement, release-time ordering, freshness rejection, process-local rate limiter and circuit breaker | Licensed provider adapters/subscriptions, distributed rate limiting, encrypted tenant-aware cache and provider SLA monitoring |
| 5 | Research and AI intelligence | Deterministic descriptive research report with observation provenance and fundamentals/macro/news references; governed evidence and correlation-aware consensus retained | No vendor/model APIs or live data feeds connected; model registry, prompt/data lineage, calibration, evaluation and privacy/vendor controls |
| 6 | Portfolio construction and independent risk | Long-only weight budget and concentration validation; existing covariance/portfolio risk functions retained | Asset-class constraints, liquidity/transaction costs, scenario library, suitability coupling and independent quant validation |
| 7 | Decision, paper execution and accounting | Risk rejection cannot be overridden, sensitive decisions require human approval, optional append-only decision ledger; live mode explicitly denied; transactional paper ledger/reconciliation retained | Broker adapters intentionally disabled; external custodian/broker reconciliation and operational recovery drills |
| 8 | Web/API/mobile customer experience | Transport-neutral response and pagination contracts | No deployed web/mobile UI, API server, accessibility review, usability study or customer pilot |

## Safety and data boundaries

- Authorization checks are deny-by-default and include tenant equality; these primitives do not replace a production identity provider.
- KYC/KYB and sanctions outcomes must come from authorized, auditable providers and human-reviewed workflows. No customer is automatically approved by a questionnaire.
- Suitability is a financial suitability control, not a clinical or psychological diagnosis.
- Data entitlements are explicit and purpose-bound. A process-local limiter is not safe as a distributed production quota.
- Research calculations are descriptive. They do not predict returns or claim an investment edge.
- AI consensus is advisory and cannot authorize orders or override the Risk Gate.
- Paper execution remains the only supported mode. This build has no live enablement switch.
- Customer data must not be sent to external AI providers until data minimization, contractual retention, residency, access, encryption and vendor security reviews are approved.

## Validation

Regression suite: `tests/test_eight_stage_foundation.py`. GitHub Actions on the pull request is the authoritative test result. No local execution is claimed. Merge is conditional on successful CI and review.

## Next release gates

1. Independently validate the eight stages and transferred source capabilities against the source repositories and licensing/dependency obligations.
2. Select and contract approved identity, KYC/KYB, market-data and AI providers after legal, security and data-residency review for Middle East-first deployment and later Europe.
3. Build deployed API/web/mobile services only after threat modelling and authorization integration.
4. Keep production customer onboarding, portfolio recommendations and all trading activity disabled until the relevant legal, quantitative, security and operational gates pass.
