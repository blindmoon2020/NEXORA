# Phase 2 — AI Intelligence, Specialist Agents and Security Boundaries

**Status:** implementation candidate; 99% is conditional on exact-head CI passing.  
**Base:** `main` at `9fad6f05e8a9aaa43f587cc597628d56ade24ce0`.  
**Working branch:** `phase2/engineering-hardening-99pct`.  
**Execution mode:** synthetic fixtures only; no customer data, production credentials, or live provider calls.

## Scope and acceptance boundary

Phase 2 covers vendor-neutral specialist-model contracts, provider allowlisting, model orchestration, data classification, outbound egress authorization, durable pre-transmission audit, safe failure diagnostics, model evaluation metadata and tenant-aware identity boundaries.

The AI layer is advisory. It cannot authorize suitability, risk, portfolio changes, approvals, orders, or execution. The independent Risk Gate and human-approval controls remain authoritative.

## Main-branch baseline inspected

- `src/nexora/ai/contracts.py`: request/response dataclasses and adapter protocol.
- `src/nexora/ai/orchestrator.py`: provider registry, allowlist, egress gate before adapter invocation, sanitized adapter failure type.
- `src/nexora/ai/evaluation.py` and `benchmark_runner.py`: deterministic evaluation and benchmark controls.
- `src/nexora/security/data_policy.py`, `egress.py`, `identity.py`: data classification, egress decisions, audit contract and OIDC/tenant-membership boundary.
- Existing tests: `test_provider_ai_integration.py`, `test_ai_evaluation.py`, `test_security_egress.py`, `test_security_data_policy.py`, `test_security_identity.py`.

## Changes in this candidate

1. Strictly validate model request task/content types and normalized identifiers.
2. Bound correlation identifiers to 256 characters; empty IDs remain constructible for local use, but orchestration rejects them before audit or provider invocation.
3. Validate response provider/model/content identifiers and reject boolean, negative, or non-integer response timestamps.
4. Require the model provider allowlist to be an immutable tuple of unique, normalized, non-empty identifiers.
5. Reject adapters with whitespace-padded provider identities.
6. Reject future-dated model responses; they are recorded as a sanitized failed attempt and are never exposed as successful model output.
7. Validate orchestration request and runtime timestamp types before egress audit or adapter execution.
8. Add `tests/test_phase2_ai_contracts.py` for malformed contracts, invalid allowlists, provider identity normalization, future response timestamps and fail-before-egress clock validation.

## Reproducible tests

Run from a clean checkout with Python 3.12:

```bash
python -m pip install -e ".[dev]"
python -m pytest tests/test_phase2_ai_contracts.py tests/test_provider_ai_integration.py tests/test_ai_evaluation.py tests/test_security_egress.py tests/test_security_data_policy.py tests/test_security_identity.py
python -m pytest
```

The tests use deterministic synthetic adapters and synthetic data. They validate control flow and rejection paths; they are not evidence of real vendor model quality, production network security, or contractual provider compliance.

## Evidence matrix

| Control | Test evidence | Status in candidate |
|---|---|---|
| Malformed request rejected | `test_phase2_ai_contracts.py` parametrized cases | Added; CI pending |
| Malformed model response rejected | `test_phase2_ai_contracts.py` parametrized cases | Added; CI pending |
| Provider allowlist immutable/normalized/unique | `test_phase2_ai_contracts.py` | Added; CI pending |
| Adapter provider identity normalized | `test_phase2_ai_contracts.py` | Added; CI pending |
| Future-dated response not promoted | `test_phase2_ai_contracts.py` | Added; CI pending |
| Invalid clock fails before audit and adapter | `test_phase2_ai_contracts.py` | Added; CI pending |
| External data denied before adapter | `test_provider_ai_integration.py` | Existing; must pass exact-head CI |
| Audit failure fails closed | `test_provider_ai_integration.py`, `test_security_egress.py` | Existing; must pass exact-head CI |
| Confidential data classification and approvals | `test_security_data_policy.py`, `test_provider_ai_integration.py` | Existing; must pass exact-head CI |
| OIDC claims and tenant membership | `test_security_identity.py`, OIDC/JWT workflow | Existing; must pass exact-head CI |
| Evaluation metadata, category gates and drift | `test_ai_evaluation.py` | Existing; must pass exact-head CI |

## Remaining 1% and external gates

- Independent security/model-risk review and recorded closure of findings.
- Real provider adapter integration in an isolated environment, using provider-owned test credentials stored only in GitHub Actions Secrets or a managed secret store. No credentials are committed.
- Provider DPA, retention/training, region, subprocessor and deletion evidence.
- Independently expert-labelled benchmark corpus and adversarial red-team for prompt injection, leakage, hallucination and numerical accuracy.
- Network egress enforcement, TLS validation, provider timeout/rate-limit behavior, outage/fallback and rollback drills.
- Production tenant identity, access control and immutable audit-sink verification.

No live provider test is claimed in this PR. No customer data is used. Paper-only remains mandatory; broker/live execution remains disabled.
