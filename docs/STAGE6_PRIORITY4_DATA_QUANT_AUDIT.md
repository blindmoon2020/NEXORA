# Stage 6 — Priority 4 Data Gateway & Quantitative Research Audit

**Status:** PARTIAL FILE-LEVEL REVIEW COMPLETE; 99% acceptance WITHHELD.  
**Audit date:** 2026-12-13  
**Base:** `main` at `b6d37465790103c15d50ee67d566a9cd8d177963`

## 1. Files reviewed

### Data Gateway / provenance
- `src/nexora/data/gateway.py`
- `src/nexora/data/providers.py`
- `src/nexora/data/quality.py`
- `src/nexora/data/entitlements.py`
- `src/nexora/data/fx.py`
- `src/nexora/data/https_transport.py`
- `src/nexora/data/postgres_store.py`

### Tests
- `tests/test_data_gateway_security_probes.py`
- `tests/test_fx_conversion_edge_cases.py`
- `tests/test_multi_asset_quant_benchmark.py`
- `tests/test_three_asset_multifx_benchmark.py`
- `tests/test_market_calendar_alignment.py`
- `tests/test_postgres_market_store.py`
- `tests/test_data_entitlements.py`

### Prior evidence
- `docs/PRIORITY4_ENGINEERING_ACCEPTANCE_STATUS_2026-12-09.md`
- `docs/PRIORITY4_REAUDIT_2026-12-09.md`
- `docs/PRIORITY4_STAGING_DATA_VALIDATION_PLAN.md`
- `docs/PRIORITY4_QUANTITATIVE_KNOWN_ANSWER_BENCHMARK.md`

## 2. Strengths confirmed

- DataGateway rejects empty, stale, future-dated, out-of-range, duplicate and out-of-order observations and does not silently reorder or repair provider rows.
- Data-quality inspection is non-mutating and checks missing intervals, extreme returns and other structural anomalies.
- HTTPS transport uses TLS verification, bounded timeout/response size, host allowlisting and rejects redirects.
- Data entitlement model is tenant/provider/territory/instrument/purpose/time scoped and carries storage/display/redistribution/external-AI rights.
- FX conversion requires explicitly allowlisted direct pairs, checks quote freshness, provider identity and spread, and preserves event/receive provenance.
- PostgreSQL market-observation store uses Decimal values, tenant database context and stable keyset pagination.
- Multi-asset known-answer tests independently recompute sample covariance and risk contribution math on deterministic fixtures.

## 3. Findings and decisions

### P4-F-001 — No approved real-data provider or licensed Staging feed is evidenced
- **Severity:** HIGH (acceptance blocker)
- **Evidence:** `PRIORITY4_STAGING_DATA_VALIDATION_PLAN.md` explicitly says no external provider, calendar provider, credentials, license or Staging deployment has been configured or verified. The provider layer is provider-neutral and does not itself constitute a vendor integration.
- **Risk:** Synthetic fixtures cannot establish real timestamps, corrections, instrument metadata, commercial use rights, customer display rights, storage/redistribution rights or actual provider reliability.
- **Decision:** **DEFER 99% acceptance.** Connect only a free provider if its license expressly permits the intended commercial use; otherwise retain adapter interfaces and do not ingest or redistribute its data. Record provider contract, entitlement, data residency and source lineage before Staging.

### P4-F-002 — Quantitative benchmarks are deterministic internal evidence, not independent validation
- **Severity:** HIGH (quantitative governance gate)
- **Evidence:** Priority 4 acceptance record reports deterministic synthetic benchmarks and explicitly withholds 99% pending independent Quant reproduction, authorized data rights and Staging. PR history documents numerical outputs, but no independent reviewer sign-off is present in the reviewed record.
- **Risk:** Passing known-answer tests demonstrates implementation consistency against selected cases; it does not establish model suitability, calibration, regime robustness, real-market validity or absence of shared assumptions.
- **Decision:** **KEEP benchmarks; DEFER independent Quant acceptance.** Require an independently authored reproduction with separate implementation, reference calculations, edge cases, ill-conditioned/near-singular covariance, FX and stress validation.

### P4-F-003 — Calendar and instrument master provenance remain an external dependency
- **Severity:** HIGH (data correctness gate)
- **Evidence:** Staging plan requires approved calendar identifiers/versioning, instrument master, contract multipliers, tick/lot sizes, settlement/expiry metadata, correction/revision events and timestamp provenance. Existing calendar alignment tests use deterministic fixtures.
- **Risk:** Incorrect trading sessions, contract metadata, corporate actions or FX cutoffs can create materially wrong returns and risk estimates even when the numerical engine is correct.
- **Decision:** **DEFER real-market risk claims** until versioned authoritative calendar and instrument-master sources are approved and validated.

### P4-F-004 — Current model scope is bounded and must not be overstated
- **Severity:** MEDIUM (model limitation)
- **Evidence:** Prior Priority 4 re-audit describes linear historical covariance/factor decomposition, look-through and PSD-preserving correlation stress. It explicitly notes the need for broader real datasets, scenario governance, liquidity and market-impact extensions.
- **Risk:** Historical linear risk measures do not capture all nonlinear derivatives, liquidity gaps, market impact, default, path dependency or regime shifts.
- **Decision:** **KEEP as a bounded risk analytics foundation.** Document model assumptions and add instrument-specific/nonlinear extensions only with validated pricing and independent model review.

### P4-F-005 — Entitlement flags and operational data rights need end-to-end verification
- **Severity:** HIGH (security/legal gate; cross-reference P1-F-001)
- **Evidence:** Entitlement records model purpose and provider rights, while Priority 1 found caller-asserted egress approval flags without trusted provenance. Data entitlement enforcement must be shown across ingestion, storage, display, derived outputs and external AI.
- **Risk:** A correct ingestion check can be bypassed by downstream export/display or an incorrectly constructed entitlement context.
- **Decision:** **FIX/VERIFY.** Bind entitlements to trusted tenant/provider contract records and enforce them at every use boundary; add negative tests for revoked/expired rights and purpose escalation.

## 4. Test evidence and limitations

Focused tests exist for data quality rejection, FX pair/provider mismatch, stale/wide spreads, entitlement rules, PostgreSQL persistence, market calendar alignment and quantitative known answers. The audit did not execute a new local suite or connect a licensed real feed in this session. Existing repository CI is evidence only for the commit/workflow that actually ran; skipped tests remain separately disclosed.

## 5. Acceptance gates

Priority 4 remains **NOT ACCEPTED at 99%** until:
1. Approved licensed real data and FX sources are connected in isolated Staging.
2. Calendar and instrument-master versions and all transformations are auditable.
3. Independent Quant reproduces covariance, FX, factor, stress and risk-gate results.
4. Independent Security validates tenant/data entitlements and all data egress paths.
5. Model limitations, data-quality rejection rates and operational failure behavior are measured.
6. No synthetic test result is represented as real-market validation.

No overall engineering percentage is assigned.

---
**Last updated:** 2026-12-13.
