# Risk State, AI Evaluation and Policy Governance Review — 2026-12-14

**Scope:** 5 Risk source modules, 5 AI source modules and 5 focused tests inspected on main. PostgreSQL risk-state integration tests were cross-checked in targeted sections; the large integration file is not marked fully reviewed.
**Review type:** focused static review. This is not independent Quant sign-off, production data-source verification or model validation.
**Decision:** Risk Gate and persistence controls are fail-closed in several important paths, but source provenance, runtime integration and signed policy governance remain high-priority blockers.

## File-by-file results

| File | Result | Evidence / limitation |
|---|---|---|
| src/nexora/risk/evidence.py | PASS with provenance gate | Validates account/positions/fills freshness, independent equity/P&L/count reconciliation and canonical digest. Source IDs and values are supplied by the caller; no cryptographic source authentication or trusted source registry is implemented here. |
| src/nexora/risk/gate.py | PASS — independent fail-closed decision | Rejects stale/future state, invalid stop direction, daily loss/drawdown/trade/position limits, invalid FX and excessive leverage. It deliberately has no execution side effects. Uses float arithmetic and relies on caller-provided state. |
| src/nexora/risk/models.py | PASS — validated immutable inputs | Rejects non-finite values, booleans and invalid limits/state fields; permits missing baselines only so the Risk Gate can reject them. |
| src/nexora/risk/postgres_state.py | PASS with provenance gap | Atomic optimistic versioning, immutable snapshots, tenant RLS, canonical hash chain and audit verification. source_digest_sha256 is optional on save; load returns only (RiskState, version), not the source digest/IDs/timestamps that produced it. Hash integrity proves stored bytes, not source truth. |
| src/nexora/risk/sqlite_state.py | LEGACY / NOT FOR PRODUCTION | Local versioned and append-only store; no tenant isolation or production key custody. |
| src/nexora/ai/contracts.py | PASS — typed bounded contracts | Validates model request/response fields, identity, correlation and timestamps. It does not certify provider accuracy or rights. |
| src/nexora/ai/orchestrator.py | PASS — allowlisted advisory orchestration | Provider allowlist, egress gate, durable audit-before-adapter, response validation and failure isolation. It is not a decision or execution authority. |
| src/nexora/ai/postgres_runtime.py | PASS with approval gate | Composition requires PostgreSQL egress audit and injected trusted approval verifier; no default permissive verifier. Production verifier and approval provenance are not provided by this module. |
| src/nexora/ai/evaluation.py | PASS — measurable evaluation policy | Enforces minimum samples, category pass rates, evidence IDs, latency/cost, confidence calibration and version consistency. Evidence IDs are labels; their underlying evidence and adjudication are not independently verified here. |
| src/nexora/ai/benchmark_runner.py | PASS — deterministic benchmark harness | Runs versioned evaluation cases and records outputs. Synthetic fixtures and deterministic harness execution are not independent provider/model performance evidence. |
| tests/test_risk_state_evidence.py | PASS — freshness and reconciliation | Covers each source stale/future, account/positions equity mismatch, P&L/trade/position mismatch, invalid metadata and digest changes. |
| tests/test_risk_state_store.py | PASS — local-store invariants | Covers version conflicts, monotonic snapshots, append-only audit and malformed values for SQLite; PostgreSQL store has separate integration coverage. |
| tests/test_portfolio_risk_gate.py | PASS — portfolio/Risk Gate rejection cases | Covers hard exposure limits and missing/invalid factor-risk evidence. It does not replace signed policy governance. |
| tests/test_ai_evaluation.py | PASS — deterministic evaluation gates | Covers sample size, evidence coverage, category failures, latency/cost, drift/version and calibration. The fixture evidence is synthetic. |
| tests/test_phase2_ai_contracts.py | PASS — AI contract/egress cases | Covers malformed requests/responses, provider allowlists, future response timestamps and audit-before-adapter. Test verifier is permissive only inside synthetic fixtures. |

## Findings

1. **RISK-EVIDENCE-001 — Critical production gate:** PostgresPaperExecutionWorkflow.submit accepts a caller-supplied RiskState directly and passes it to RiskGate; it does not load the latest validated state from PostgresRiskStateStore. No public order route is exposed today, which is a positive guard. Do not expose execution until the workflow obtains a tenant-bound, freshness-checked and provenance-verified snapshot from a trusted source pipeline.
2. **RISK-STATE-002 — High, provenance persistence:** PostgresRiskStateStore.save permits source_digest_sha256=None, while load returns only the state and version. The immutable hash chain cannot prove account/positions/fills origin. Persist mandatory source IDs, timestamps, digest and verifier result; return them on load and reject missing evidence.
3. **RISK-SOURCE-003 — High, independent source authentication:** RiskStateEvidence checks consistency but does not authenticate source signatures, source ownership, or adapter identity. No approved custodian/account, positions or execution-fill source adapters are evidenced. Keep synthetic evidence test-only.
4. **RISK-POLICY-004 — High, governance:** RiskLimits can be instantiated from values, but signed/versioned maker-checker policy, effective dates, emergency change control and independent Risk approval are not established in this code path.
5. **AI-EVAL-005 — High, model promotion:** evaluation policy is measurable, but current benchmark inputs are synthetic and evidence IDs are not independently adjudicated. Do not publish model accuracy, suitability or performance claims or promote a model based on synthetic-only evaluation.
6. **RISK-NUMERIC-006 — Medium, numerical validation:** Risk Gate position sizing uses binary floating-point. Continue independent cross-checks for extreme magnitudes, near-zero stop distance, FX conversion, rounding and leverage boundaries before any operational use.

## Acceptance

- Risk Gate remains separate from portfolio optimizer and has no execution side effects.
- Risk-state PostgreSQL storage provides atomic versioning and immutable hash-chained audit, but origin provenance is not established by hashes alone.
- AI remains advisory, provider-allowlisted and gated by durable egress audit; it has no authority to approve trades.
- No live execution route is exposed.
- Independent source verification, signed Risk Policy governance and external Quant/model adjudication remain open.
- This review covers the listed 15 files only and does not complete the 344-file Stage 6 inventory.
- Stage 6 remains open; 99% engineering acceptance is not established; Stage 7 remains blocked.
