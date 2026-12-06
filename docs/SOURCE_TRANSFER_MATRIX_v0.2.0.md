# NEXORA — Source Repository Transfer Matrix
Version: 0.2.0  
Policy: source repositories are read-only; NEXORA is the only implementation destination.

## 1. Transfer principles

- Reuse proven domain logic and patterns, not marketing claims or entire applications.
- Inspect source, dependencies, tests, security posture, license and data rights before transfer.
- Preserve attribution/license obligations.
- Do not copy secrets, customer data, credentials, private keys, tokens or production dumps.
- Keep original repositories unchanged.
- Every transferred component needs a NEXORA owner, tests, source commit reference and explicit limitations.

## 2. Repository decisions

| Source | Useful candidates | Risks / validation | NEXORA decision |
|---|---|---|---|
| AURORA_PROJECT | Quant/data adapters, risk gate patterns, portfolio math, order lifecycle, backtest/research utilities | Large repository; inspect per file. Prior audit found in-memory risk state, mutable/repairing candle cleaning, permissive volatility scalar and incomplete durable execution semantics in selected modules | Selective transfer only after tests and safety hardening |
| aurora-quant-platform | Provider/cache architecture, macro/fundamental research, data-quality patterns, SQLite and research organization | Its reported test count is not evidence for NEXORA; API and broker bridges are not assumed production-ready | Reuse provider/research patterns after license, quality and dependency review |
| AURORA-CAPITAL- | Onboarding, suitability questionnaire concepts, KYC/MFA UX concepts, client dashboard/reporting, responsive visual design | README claims 4-tier KYC, AES-256 and MFA while JWT is described as in development; marketing feature tables are not proof. Verify every implementation and test before reuse | Reuse UX/questionnaire concepts; do not treat security claims as implemented controls |
| AURORA-CEO | AI governance, human oversight, education, risk principles and course-to-product traceability | Education source of truth must remain AURORA-CEO; only approved/finalized course documents may be mirrored | Governance mapping only; no unfinished lessons copied as completed |

## 3. Existing NEXORA capabilities verified on main

- Data Gateway and data quality inspection.
- Source-aware SQLite candle storage.
- Versioned risk state persistence and audit events.
- Portfolio covariance and PSD validation.
- Paper order/fill lifecycle and SQLite paper ledger.
- Deterministic paper accounting and separate SQLite accounting ledger.
- Hash-chained decision ledger and SQLite backup/integrity helper.
- GitHub Actions CI currently reports 73 passing tests on Python 3.12.

These are prototype foundations, not proof of production or regulatory readiness.

## 4. Missing or incomplete integration work

- One transaction spanning paper order, fill, accounting, and decision/audit references.
- Provider authentication/allowlisting, entitlements, rate limiting, circuit breaker and schema governance.
- FX freshness/lineage, financing, borrow, corporate actions, settlement and multi-currency accounting.
- Identity/KYC/KYB, MFA/passkeys, session security, tenant isolation and compliance case workflows.
- Suitability/behavioral assessment engine with versioned questionnaire, consent and manual review.
- Complete security/dependency/secret scanning and hardened CI.
- Encrypted off-host backups, retention and restore drills.
- Technical/fundamental/macro research integration with source licensing and reproducibility.
- Web/mobile application and role-based client/advisor/compliance experiences.

## 5. Transfer acceptance checklist

- [ ] Source path and exact commit recorded.
- [ ] License and redistribution rights checked.
- [ ] No secrets or personal data included.
- [ ] Threat model and input validation reviewed.
- [ ] Unit, integration and regression tests added.
- [ ] Failure, replay, concurrency and recovery paths tested.
- [ ] Documentation and limitations recorded.
- [ ] Independent review completed before production use.
