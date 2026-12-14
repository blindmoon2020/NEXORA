# Suitability and Liquidity Policy Decision Register

**Decision date:** 2026-12-14  
**Owner:** NEXORA Product / Risk Governance  
**Status:** DRAFT — NOT APPROVED FOR CLIENT SUITABILITY DECISIONS  
**Engineering state:** fail-closed policy gate implemented; independent expert and governance approval outstanding.

## 1. Purpose and boundary

This register records what the current P3 implementation is permitted to do and, importantly, what it is not permitted to decide. It is not a legal opinion, psychometric validation, investment recommendation, or authorization to allocate capital.

The profile catalogue contains five design profiles. Their drawdown budgets and minimum horizons are provisional product-design values only. Until a versioned policy is approved, the engine does not apply those thresholds to declare a profile eligible or ineligible. A complete mandate therefore remains UNASSESSED, not eligible, while policy approval is false.

## 2. Current engineering guardrails

| ID | Guardrail | Current implementation decision | Status |
|---|---|---|---|
| SG-01 | Missing mandatory facts | Missing jurisdiction approval, data completeness, capacity, tolerance, horizon or liquidity need produces UNASSESSED | Implemented |
| SG-02 | Jurisdiction | Explicitly unapproved jurisdiction is a non-compensable NOT_ELIGIBLE hard gate | Implemented |
| SG-03 | Data completeness | Explicitly incomplete required data is a non-compensable NOT_ELIGIBLE hard gate | Implemented |
| SG-04 | Capacity vs tolerance | Store separately; compute the lower value for audit/display, but do not apply draft profile thresholds while policy is unapproved | Implemented |
| SG-05 | Liquidity | Preserve liquidity_need_days; no numeric liquidity cutoff is applied without approved evidence | Implemented |
| SG-06 | Policy gate | SUITABILITY_POLICY_APPROVED remains false; all otherwise complete profiles remain UNASSESSED pending policy approval | Implemented |
| SG-07 | Human decision | Profile comparison is not an approval, investment recommendation, or execution authorization | Implemented |
| SG-08 | Psychometrics | No questionnaire or behavioral profile is represented as scientifically validated | Explicitly disclosed |
| SG-09 | Auditability | Policy version and approval state are exposed in the comparison payload | Implemented |

## 3. Provisional profile design values — not active policy

These values are retained as design references in the code and payload. They are not active decision thresholds and must not be used to approve or reject a client's suitability until an authorized policy decision replaces this draft.

| Profile | Provisional drawdown budget | Provisional minimum horizon | Liquidity description |
|---|---:|---:|---|
| Capital Preservation & Liquidity | 5% | 3 months | High |
| Defensive Income | 8% | 6 months | High to moderate |
| Balanced | 15% | 12 months | Moderate |
| Growth | 25% | 24 months | Horizon dependent |
| Opportunistic / Higher-Risk | 35% | 12 months | Instrument and mandate dependent |

No numeric liquidity thresholds are approved. The engine does not infer a liquidity cutoff from these qualitative descriptions. A value such as 0 days or 36,500 days is preserved and flagged for human review; it is not automatically accepted as suitable.

## 4. Decisions intentionally left open

The following decisions require a documented Risk Governance approval before the policy gate can be enabled:

1. Maximum loss capacity methodology and its distinction from psychological risk tolerance.
2. Profile-level drawdown limits, horizon minima and whether any exceptions are permitted.
3. Liquidity tiers and cash-access horizons by asset class, product, instrument and settlement cycle.
4. Emergency liquidity, concentration, leverage, currency, counterparty and market-stress overlays.
5. Contradiction handling when a client's stated horizon, cash needs, objectives and risk answers conflict.
6. Questionnaire design, psychometric validity, reliability, bias testing, language/cultural validation and periodic reassessment.
7. Suitability review frequency, change triggers, client consent, versioning and evidence retention.
8. Jurisdiction-specific requirements and legal review for target markets.
9. Human reviewer qualifications, dual control, override reasons, escalation and appeal process.
10. Independent Quant, Compliance, Security and Operations sign-off.

No threshold or questionnaire score should be invented to close these items.

## 5. Required approval evidence

Before changing SUITABILITY_POLICY_APPROVED to true, the governance record must contain:

- Named accountable approver and approval date.
- Exact policy version and immutable document hash.
- Approved definitions, units, threshold tables and exceptions.
- Independent expert review and validation methodology.
- Test evidence for boundary, contradiction, missing-data, fairness and adverse-market cases.
- Jurisdiction and legal review.
- Human review and escalation workflow.
- Client disclosure, consent, reassessment and audit-retention requirements.
- Rollback procedure and effective date.

A code change alone cannot approve this policy. The policy decision must be recorded first, then implemented in a dedicated reviewed PR with updated tests and CI.

## 6. P3 test acceptance coverage

The engineering tests must prove:

- All five profiles remain visible, including unassessed profiles.
- Missing mandatory facts never become approval.
- Jurisdiction and incomplete-data hard gates cannot be compensated by other inputs.
- Booleans are not silently accepted as numeric values.
- NaN, infinity, negative values, malformed profile lists and unknown profile IDs are rejected.
- Liquidity values are preserved without invented numeric cutoffs.
- Unapproved policy means no profile becomes ELIGIBLE_FOR_HUMAN_REVIEW.
- Payload explicitly discloses policy version, approval state, non-validated psychometrics, no recommendation and no execution authority.

## 7. Current decision

**P3 engineering decision:** ACCEPT the fail-closed implementation only for profile comparison and data-quality gating.

**P3 suitability-policy decision:** NOT APPROVED. The engine must continue to return UNASSESSED for otherwise complete mandates until the required governance evidence is approved.

**Execution:** NOT AUTHORIZED. Paper-only platform mode remains in force; this profile module cannot authorize orders or live trading.
