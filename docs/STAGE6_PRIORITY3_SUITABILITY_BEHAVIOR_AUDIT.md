# Stage 6 — Priority 3 Investor Suitability & Behavioral Profiling Audit

**Status:** PARTIAL FILE-LEVEL REVIEW COMPLETE; not approved for client suitability decisions.  
**Audit date:** 2026-12-13  
**Base:** `main` at `b6d37465790103c15d50ee67d566a9cd8d177963`

## 1. Files reviewed
- `src/nexora/portfolio/profiles.py`
- `tests/test_portfolio_profiles.py`

The repository tree currently exposes only this one implementation module and one focused test module for portfolio profile suitability/behavioral profiling. This is not a validated psychometric instrument.

## 2. Findings

### P3-F-001 — No validated behavioral/psychometric assessment exists
- **Severity:** HIGH (product suitability gate)
- **Evidence:** `profiles.py` defines five descriptive profiles and evaluates jurisdiction approval, data completeness, capacity/tolerance drawdown and investment horizon. Its module documentation explicitly says thresholds are provisional policy inputs, not validated risk advice or automatic allocations. No questionnaire, psychometric scale, validation study, reliability report, bias analysis or jurisdiction-specific suitability methodology was found in the focused implementation/test inventory.
- **Risk:** The feature must not be presented as a psychological test, risk-tolerance diagnosis, or regulatory suitability assessment.
- **Decision:** **DEFER client-facing behavioral claims.** Design a governed assessment with validated constructs, transparent scoring, consent, accessibility/language validation, bias testing, periodic review and qualified human oversight. Keep current module as a mandate constraint comparator only.

### P3-F-002 — liquidity_need_days is validated but not used in assessment
- **Severity:** MEDIUM (confirmed functional gap)
- **Evidence:** `ClientMandate.liquidity_need_days` is validated as a non-negative integer, but `assess_profiles()` never uses it to determine status or reasons. Profile rows contain qualitative `liquidity_emphasis` labels, but no minimum/maximum liquidity rule is applied.
- **Risk:** A mandate with an immediate liquidity need can still be marked eligible for a profile whose liquidity emphasis is only moderate or horizon-dependent.
- **Decision:** **FIX.** Define explicit profile liquidity constraints and compare the client's liquidity need against them, or remove the field until a policy exists. Unknown liquidity data must remain unassessed where the product's approved suitability policy requires it.
- **Tests:** boundary values per profile; same risk capacity with different liquidity needs; unknown liquidity; contradictory horizon/liquidity; property tests that tighter liquidity requirements never increase eligibility.

### P3-F-003 — Eligibility status is a human-review gate, not a suitability approval
- **Severity:** HIGH (usage/labeling gate)
- **Evidence:** The module returns `ELIGIBLE_FOR_HUMAN_REVIEW`, includes `requires_authorized_human_decision=True`, `is_investment_recommendation=False` and `execution_authorized=False`.
- **Risk:** Downstream UI/API consumers could mislabel this result as “suitable” or use it as an automatic recommendation if response semantics are not preserved.
- **Decision:** **KEEP fail-closed semantics; strengthen contracts.** Ensure every UI/API output carries non-recommendation and human-review metadata; test that no profile result can authorize portfolio allocation, order creation or execution.

### P3-F-004 — Current test coverage is narrow and lacks behavioral validation
- **Severity:** MEDIUM
- **Evidence:** `tests/test_portfolio_profiles.py` tests five profiles, missing facts, capacity/tolerance, jurisdiction/data hard gates, visible rows, non-executable payload, unknown IDs and NaN. It does not test liquidity behavior, suitability bias, cross-language equivalence, explainability, consent or integration with independent Risk Gate.
- **Decision:** **EXPAND tests after policy design.** Add boundary/property tests, locale tests, fairness review and end-to-end non-execution tests. Synthetic test data is not evidence of psychometric validity.

## 3. Strengths confirmed
- Missing mandatory facts produce UNASSESSED rather than approval.
- Jurisdiction and data completeness are non-compensable hard gates.
- Effective drawdown budget is the lower of client capacity and tolerance.
- Output retains all five rows and explicit cautions.
- Human decision is required and execution authorization is false.

## 4. Acceptance gates
Priority 3 remains **NOT ACCEPTED** until:
1. Liquidity requirements are implemented and tested.
2. A validated and governed suitability/behavioral methodology is selected or the feature is explicitly restricted to mandate comparison.
3. Consent, data minimization, retention, access and deletion controls are specified.
4. Results cannot be represented as investment advice or auto-allocation.
5. Independent suitability, legal/compliance and Risk review is documented.

No 99% score is assigned.

---
**Last updated:** 2026-12-13.


## Superseding code recheck — 2026-12-15

The earlier P3-F-002 finding (liquidity_need_days validated but unused) is **closed for repository implementation** on current main. The current `src/nexora/portfolio/profiles.py` includes liquidity_need_days among mandatory facts, preserves it in the comparison payload, and adds `liquidity_requirement_requires_approved_policy_and_human_review` when supplied. Missing, zero and extreme liquidity values have explicit regression tests in `tests/test_portfolio_profiles.py`. Because `SUITABILITY_POLICY_APPROVED=False`, otherwise complete profiles remain UNASSESSED and provisional thresholds are not applied.

P3 remains NOT ACCEPTED for client suitability: numeric liquidity rules, profile policy thresholds, validated psychometrics, questionnaire reliability/fairness, consent, jurisdictional review and independent Risk/Compliance approval are not established. Do not invent a numeric liquidity cutoff.
