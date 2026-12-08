# NEXORA — AI Model Evaluation and Promotion Gates v0.9.0

## Objective
No specialist model should be promoted into an institutional workflow based only on persuasive output or model consensus. Model quality, latency, cost, evidence lineage and cross-model evidence overlap must be measured against a versioned evaluation set.

## Implemented
`src/nexora/ai/evaluation.py` provides:
- Strict evaluation observations containing case/provider/category, pass/fail, latency, cost, output hash and evidence identifiers only.
- Versionable policy thresholds for minimum sample size, pass rate, p95 latency, average cost, required categories and shared-evidence ratio.
- A deterministic report with gate outcome and explicit rejection reasons.
- Duplicate case/provider detection.
- Evidence-overlap measurement so apparent multi-model agreement is not mistaken for independent corroboration.
- No raw prompt, customer payload or generated response text is stored in the evaluation record.

## Promotion rule
A model/provider remains advisory and cannot be promoted if any required gate fails. Evaluation thresholds must be selected by the model-risk owner and calibrated to task criticality; the defaults in code are development defaults, not approved production thresholds.

## Required evaluation suites before production
1. Financial calculation and numerical consistency.
2. Source attribution, freshness and uncertainty disclosure.
3. Prompt injection and instruction hierarchy.
4. Confidential-data leakage and data-classification boundary.
5. Hallucination, unsupported return claims and false precision.
6. Cross-asset reasoning and regime-dependent limitations.
7. Model disagreement and shared-evidence correlation.
8. Latency, timeout, provider outage, fallback and cost budgets.
9. Reproducibility across model/version changes.
10. Adversarial, regression and human-review outcomes.

## Remaining work
- Curated, version-controlled evaluation corpus with independently reviewed expected outcomes.
- Domain-expert labeling and independent model-risk approval.
- Real provider-specific telemetry and cost/latency measurement.
- Scheduled drift evaluation, release gates, rollback and audit integration.
- Customer-specific data processing and DPA/retention validation.


## Phase 7 hardening — versioned, case-complete evaluation gates

The evaluator now requires each report to represent exactly one provider, model, model version and evaluation-set version. Missing model/evaluation-set version metadata prevents promotion. The report carries the policy version and reports per-category pass rates and evidence coverage, without storing prompts or generated text.

Additional promotion checks:
- Every evaluation case must have its own evidence lineage when `require_evidence=True`; evidence on unrelated cases cannot compensate for a missing case source.
- Each represented category must meet `minimum_category_pass_rate` and `minimum_cases_per_category`, so a weak security/risk category cannot be hidden by a strong aggregate pass rate.
- Evidence reuse is capped by a stricter development default (0.50); thresholds remain configurable and must be approved/calibrated by model-risk owners.
- Average cost is aggregated with overflow-resistant finite arithmetic.
- Required category identifiers and policy/model/dataset version identifiers are normalized.

The current default thresholds remain development controls, not production-approved thresholds. A passing deterministic gate verifies the evaluation metadata and measured labels supplied to it; it does not prove that labels are correct or that an LLM is factually accurate.


## Phase 7 acceptance controls — 2026-12-08

The evaluator now requires version metadata for provider, model, model version, evaluation-set version and policy version. A single report cannot mix provider/model/dataset versions.

Default promotion coverage is intentionally strict and includes eight benchmark categories:
`risk`, `data_quality`, `suitability`, `portfolio_reasoning`, `prompt_injection`, `data_leakage`, `hallucination`, and `numerical_accuracy`. The development default requires at least 40 cases, at least 5 cases per represented category, and at least 95% pass rate both overall and per category. Evidence must exist for every case; the evidence overlap ceiling defaults to 0.50.

### Calibration

Each case may carry the model's confidence that its output is correct. When calibration is required, missing confidence prevents promotion. The report computes:
- **Brier score** — mean squared error between confidence and the observed pass/fail label.
- **Expected Calibration Error (ECE)** — confidence/accuracy gap across configured confidence bins.

The configured limits are development defaults and must be calibrated by the independent model-risk owner. These metrics evaluate labels supplied to the framework; they do not establish that labels are correct.

### Version drift

`compare_model_evaluation_reports` compares a baseline and candidate model version on the same provider, model identity, evaluation-set version and policy version. It rejects a candidate that fails any promotion gate and detects regression in pass rate, Brier score, ECE, p95 latency and average cost. It is a deterministic release-gate calculation, not a scheduled production monitoring or automatic rollback service.

### Scope boundary

The regression suite exercises the evaluator using deterministic labeled test observations and synthetic adapters. It does not call a live external LLM provider or prove model resistance to prompt injection. Actual provider behavior, independently reviewed benchmark labels, adversarial red-team, provider retention/DPA terms, scheduled monitoring and operational fallback/rollback remain separate acceptance gates.
