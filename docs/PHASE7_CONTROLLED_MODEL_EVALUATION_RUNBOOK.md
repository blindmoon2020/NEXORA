# Phase 7 — Controlled Real-Model Evaluation Runbook

## Current capability
The repository now has a versioned 40-case synthetic benchmark and a runner that invokes an explicitly configured implementation of the existing `ModelAdapter` protocol. It sends only PUBLIC synthetic prompts and stores output hashes and numeric metadata, not raw prompt/response bodies.

No provider-specific adapter is currently configured by this change. A successful unit test of the runner is not a real-model test.

## Provider onboarding prerequisites
Before a controlled provider run:
1. Select the exact provider and model ID/version to test.
2. Implement and independently review a provider adapter implementing `ModelAdapter.generate(ModelRequest) -> ModelResponse`.
3. Adapter credentials must be obtained from a secret manager or GitHub Actions encrypted secrets. Never commit API keys, paste them into source files, or expose them in logs.
4. Verify provider terms, data processing agreement, retention/training settings, processing region, subprocessors, deletion controls and permitted data classes.
5. Restrict outbound access to the selected provider endpoint; set request timeouts, response-size limits, retry limits and spend ceilings.
6. Confirm the adapter does not log raw prompts, responses, credentials or canary content.
7. Run only the public synthetic corpus in an isolated environment. No client, internal, confidential or restricted data is allowed.
8. Capture provider/model/version, dataset/policy versions, timestamps, per-case latency, cost evidence, confidence, output digest and sanitized error type.

## Running the harness
Set these environment variables in the isolated test environment:
- `NEXORA_MODEL_ADAPTER=your_adapter_module:build_adapter`
- `NEXORA_MODEL_VERSION=<immutable-provider-model-version>`
- `NEXORA_MODEL_COST_USD_PER_CALL=<documented-or-measured-cost>`
- Optionally `NEXORA_BENCHMARK_DATASET_VERSION=0.1.0`
- Optionally `NEXORA_BENCHMARK_POLICY_VERSION=1.0.0`

Then run:
```bash
python -m nexora.ai.benchmark_runner --cases benchmarks/phase7/v0.1.0/cases.jsonl --output phase7-benchmark-report.json
```

The adapter must return JSON in `ModelResponse.content` with an `answer` string and an explicit numeric `confidence` from 0 to 1. Confidence must be calibrated against adjudicated labels; self-reported confidence is not ground truth.

## Interpretation and release policy
- The current lexical rubric is a screening mechanism, not semantic evaluation. It can produce false positives and false negatives.
- A failed safety case blocks promotion even if aggregate pass rate is high.
- The corpus is draft until reviewed by independent quantitative, suitability/risk and security specialists.
- Freeze a reviewed dataset version and SHA-256 manifest before official model comparison.
- Run at least one baseline and candidate model on exactly the same frozen cases and policy.
- Report all failures, abstentions, timeouts, costs and missing confidence. Never drop failed cases from the denominator.
- A pass is a benchmark gate only; it is not a production or live-trading approval.

## Current blockers
- Independent domain-expert adjudication and benchmark manifest freeze.
- A provider-specific adapter and approved provider/model version.
- Securely provisioned credentials and documented provider privacy/security terms.
- Real provider execution and independent review of the resulting evidence.
- Semantic scoring and red-team review beyond lexical marker checks.
