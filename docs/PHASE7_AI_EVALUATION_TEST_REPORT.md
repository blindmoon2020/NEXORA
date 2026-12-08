# NEXORA Phase 7 — AI Evaluation Gate Regression Report

Date: 2026-12-07  
Branch: `phase7/ai-evaluation-test-hardening`  
Verified code head: `45670109bc500148ac1d7566e9e22c28bb1f8d7f`  
Pull request: [#37](https://github.com/blindmoon2020/NEXORA/pull/37)

## Scope delivered

Added regression tests for the existing deterministic, privacy-preserving specialist model evaluation gate:

- Strict observation validation: normalized identifiers, strict booleans, non-negative integer latency, finite non-negative cost, lowercase SHA-256 output hashes and unique evidence IDs.
- Strict policy validation: sample count, pass-rate threshold, p95 latency, average cost, shared-evidence ratio, required categories and evidence requirement flag.
- Invalid and empty observations, mixed-provider input rejection and duplicate case/provider rejection.
- Inclusive threshold-boundary behavior for pass rate, p95 latency and average cost.
- Explicit behavior when evidence is not required.
- Deterministic shared-evidence ratio calculation across evaluation cases.

The test suite stores no raw prompts, customer payloads or model output text.

## Exact GitHub Actions evidence

On code head `45670109bc500148ac1d7566e9e22c28bb1f8d7f`:

| Workflow | Result |
|---|---|
| NEXORA CI — main test suite | **395 passed, 13 skipped** |
| Optional portfolio optimizer | **6 passed** |
| NEXORA Security Checks | **Success** |
| PostgreSQL 16 integration | **Success** |
| OIDC/JWT verification | **Success** |

Compared with Phase 6, the main suite increased from 367 to 395 passing tests: **28 additional passing tests**, with 13 skipped. The optional optimizer suite is separate.

## Engineering foundation status

AI Intelligence remains at an estimated **80%**. The expanded tests improve regression confidence but do not replace the missing independent labeled evaluation corpus, provider retention/DPA evidence, prompt-injection red-team, correlated-evidence analysis, drift monitoring or fallback/rollback operations.

The equal-weight workstream foundation estimate therefore remains **78.9%** at this phase. This is not a production-readiness or compliance score.

## Remaining AI gates toward 95%

1. Build a versioned, independently labeled evaluation corpus across risk, data quality, suitability, portfolio, security and adversarial prompt categories.
2. Add adversarial prompt-injection and tool/output-manipulation tests, including untrusted retrieved content.
3. Validate provider-specific retention, training-use, region, subprocessors, deletion and DPA terms before enabling each adapter.
4. Add provider disagreement, correlated-evidence and confidence calibration tests.
5. Add bounded cost/latency budgets, circuit breakers, backup-provider policy and safe fallback tests.
6. Add model-version drift monitoring, scheduled evaluation and rollback criteria.
7. Obtain independent AI/security review before any sensitive-data or customer-facing model workflow is enabled.

## Safety and limitations

- No live provider integration or external customer data was added.
- No raw prompt or model response content is persisted by the evaluation test additions.
- Model outputs remain advisory and cannot bypass the independent Risk Gate or human approval.
- No profitability, predictive-accuracy or production-readiness claim is made from passing tests.


## 2026-12-08 engineering re-audit and hardening

The source audit found that the previous evidence rule passed when at least one case in the whole dataset had evidence. This allowed individual ungrounded cases to be counted as evaluated. The gate now fails if any case lacks evidence when evidence is required and reports the evidence coverage ratio.

The evaluator also now:
- prevents aggregate pass rates from masking poor performance in an individual category;
- requires a minimum sample count for each represented category;
- binds each report to one provider, model, model version and evaluation-set version, and records the policy version;
- rejects promotion when model/evaluation-set version metadata is unspecified;
- reports deterministic per-category pass rates; and
- aggregates large finite cost observations without intermediate float overflow.

New regression coverage includes a one-case evidence omission, aggregate/category disagreement, inclusive category thresholds, mixed model/dataset versions, missing version metadata, malformed policy/observation metadata and large finite costs.

**Acceptance status:** implementation and regression tests are committed to the Phase 7 hardening branch. Exact-head GitHub Actions results are pending; no 99% acceptance claim is made until all required workflows pass on the final PR head.
