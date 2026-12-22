# NEXORA Product and Architecture Decision Register

**Decision date:** 2026-12-22  
**Status:** Approved working baseline for engineering prioritization; changes require dated decision records.  
**Repository:** `blindmoon2020/NEXORA`  
**Related authority:** [Master Roadmap](../MASTER_ROADMAP_AND_ENGINEERING_COMPLETION.md)

## 1. Product definition

NEXORA is a research-first, risk-centric, multi-asset investment and portfolio intelligence platform. Its governed value chain is:

**Governed Data → Research/AI Intelligence → Investor Suitability → Portfolio Construction → Independent Risk Gate → Human Approval → Paper Execution → Reconciliation → Accounting → Audit and Reporting.**

It is not a generic chatbot, signal-selling service, retail broker terminal or autonomous live-trading bot.

## 2. Initial market and customer wedge

- Initial customer hypothesis: professional investment teams that need governed research, portfolio/risk analysis, suitability-aware decision support and auditable paper workflows.
- Candidate segments: small/mid-sized asset managers, wealth managers, family offices and investment funds.
- The first segment is not validated. Conduct design-partner interviews before committing to broad CRM, retail, custody or broker features.
- Geographic hypothesis: Middle East first, followed by selected European jurisdictions. Each country requires independent service classification, legal, licensing, data-protection and data-rights approval before onboarding or marketing.
- No customer assets, custody or discretionary authority are in scope for the current paper-only release.

## 3. Product guardrails

1. Risk and suitability constraints precede return optimization.
2. AI proposes and explains using traceable evidence; it does not approve sensitive actions.
3. Independent Risk Gate can reject proposals and cannot be bypassed by UI, AI, API or worker paths.
4. Human approval is tenant-bound, action-bound, expiring, revocable and single-use where required.
5. Missing, stale, unauthorized, contradictory or unverified data fails closed.
6. Every material decision must be reproducible from data/model/policy versions and audit evidence.
7. No unsupported performance/profitability claims.
8. Paper Trading only; Live Trading disabled until a separate release decision after legal, quantitative, security and operational validation.

## 4. Architecture direction

### 4.1 Domain boundaries

- Data Gateway and Data Quality
- AI Intelligence and Specialist Agents
- Quantitative Research Engine
- Investor Suitability and Behavioral Profiling
- Portfolio Construction and Allocation
- Independent Risk Gate
- Paper Execution, Reconciliation and Accounting
- Web/API/Mobile Interfaces
- Security, Audit and Governance

Each module owns explicit contracts and versioned schemas. UI, mobile and AI orchestration call domain services; they do not implement parallel financial rules.

### 4.2 Data architecture

- Preserve raw provider observations separately from normalized/canonical records and derived analytics.
- Store source/provider, instrument identity, event time, observation time, ingestion time, timezone, units/currency, quality flags, entitlement, and provenance digest.
- Enforce data rights before ingestion into customer-facing or pilot workflows. “Free API” does not imply commercial display, redistribution, caching or model-use rights.
- Use replaceable provider adapters and deterministic synthetic fixtures for engineering tests only.
- Maintain point-in-time correctness, corporate actions, calendars, FX provenance, freshness and reconciliation.

### 4.3 Financial and accounting architecture

- Use canonical instrument/account/portfolio/currency/order/fill/position/cash/fee/tax/settlement/ledger models.
- Use Decimal/fixed precision and explicit rounding/FX provenance.
- Preserve immutable source events. Corrections and reversals are linked append-only events; never rewrite historical fills or ledger evidence.
- Enforce atomic transactional boundaries across financial state and outbox/audit events; consumers are idempotent and replay-safe.

### 4.4 Risk and AI architecture

- Deterministic, versioned calculations and limits are authoritative.
- Risk Gate is isolated from AI/optimizer proposal code and fails closed on missing dependencies, stale data or invalid approval.
- Record assumptions, model versions, input-data digests, constraints, scenarios, stress results and overrides.
- AI output is untrusted until validated; defend against prompt injection and data exfiltration from retrieved content.
- Independent Quant validation is mandatory before real-data pilot acceptance.

### 4.5 Identity, tenancy and audit

- Tenant identity is derived from authenticated context, not arbitrary client-supplied paths or headers.
- Use least-privilege service identities, PostgreSQL RLS/forced RLS and separate operational roles.
- Separate approval, execution, storage, backup and restore identities.
- Append-only audit records and integrity digests must eventually be anchored off-host in a separately controlled trust domain.
- Secrets and customer data must never be committed or emitted in logs/artifacts.

### 4.6 Storage and disaster recovery

- NEXORA backup core remains provider-neutral.
- Generic receipts distinguish provider version IDs from stable immutable object identities.
- The existing S3 provider must not be used against Cloudflare R2 unchanged: R2's documented S3 API does not provide the same bucket versioning and Object Lock semantics. PR #325 is a read-only R2 Control Plane verifier only.
- A future R2 object adapter requires unique create-only object keys, conditional writes, NEXORA-side encryption, digest verification, retention-policy read-back/drift monitoring and independent restore evidence.
- R2 remains disabled until cost-free activation is proven and separately approved. No paid service activation is authorized.
- Production backup acceptance requires separate source/storage/KMS/restore/witness trust domains and witnessed restore. Production RPO/RTO remain NOT MEASURED.

### 4.7 Interface and localization

- One versioned API and domain contract serves web and mobile.
- Build role-based workflows for investment analyst, portfolio manager, risk officer, operations, compliance and auditor.
- Design RTL/LTR, locale-aware dates/numbers/currencies and Persian/English/Arabic from the start; add other languages only with professional translation and review.
- Mobile and broad localization follow secure, stable core workflows rather than preceding them.

## 5. Binding decision register

| ID | Decision | Status |
|---|---|---|
| PD-01 | Research-first institutional portfolio/risk intelligence; preserve Data-to-Accounting chain | Active |
| PD-02 | Professional investment teams as initial wedge; validate customer segment through design partners | Hypothesis requiring validation |
| PD-03 | Middle East first, selected Europe later; jurisdiction gates mandatory | Geographic hypothesis |
| PD-04 | Paper-only; no live broker dispatch, custody or client-money handling | Active guardrail |
| PD-05 | AI advisory; independent Risk Gate and human approval retain authority | Active guardrail |
| PD-06 | Risk/suitability/data quality before return optimization | Active guardrail |
| PD-07 | Provider-neutral architecture; no vendor-specific semantics in core domain | Active |
| PD-08 | Data entitlements precede ingestion/use; synthetic data never substitutes for real-data acceptance | Active |
| PD-09 | Immutable event/accounting history; corrections/reversals are linked append-only events | Active direction |
| PD-10 | Web/API/mobile share versioned domain contracts; mobile follows core workflow acceptance | Active direction |
| PD-11 | No paid service/API activation without explicit owner approval | Active guardrail |

## 6. Decisions that remain deliberately unresolved

- Exact first customer segment and willingness to pay: requires interviews and design-partner evidence.
- Country-by-country launch order and service classification: requires qualified legal advice.
- Market-data providers and entitlements: requires provider terms and commercial-use review.
- Production KMS/HSM and cloud/hosting choice: provider-neutral design first; cost and jurisdiction review before selection.
- Broker/custody integrations and any live execution: out of current scope; separate future approval only.
- RPO/RTO targets: require business impact analysis and owner-approved service objectives; do not invent values.
- Suitability/risk thresholds: require expert and independent validation, not arbitrary defaults.

## 7. Decision-change control

Any change to product scope, launch geography, data rights, custody/live execution, risk authority, vendor dependency or cost policy requires a dated ADR amendment, owner approval, impact analysis and tests/documentation updates. The Master Roadmap remains the execution baseline.
