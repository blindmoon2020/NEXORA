# Core Migration Decisions — NEXORA 0.1.1

Date: 2026-12-06

## Scope

This change establishes a NEXORA-native, dependency-light first vertical slice for market-data integrity and independent pre-trade risk decisions. It is a selective migration, not a repository mirror. The source repositories remain unchanged.

## Source-by-source decisions

### 1. AURORA_PROJECT — primary engineering source

Reviewed pinned source revision: `aurora-v2`, commit `ab0781806ed59381c189bbe8eeb7f0cd177f38e1`.

Selected design ideas:
- immutable candle value object and explicit side model from `aurora/core/types.py`;
- quality reporting and explicit data-quality diagnostics from `aurora/data/validate.py`;
- central pre-trade rejection contract and risk-based sizing from `aurora/risk/engine.py`;
- independent unified risk gate and volatility overlay concept from `aurora/risk/unified_gate.py`;
- portfolio-risk budget and correlation-aware allocation concepts;
- order lifecycle, duplicate-fill handling, and reconciliation veto patterns for the next execution phase.

Changes made for NEXORA:
- no automatic sorting, deduplication, OHLC repair, or silent data deletion;
- strict finite/positive OHLCV validation;
- caller-supplied risk state snapshot, fail-closed missing baselines;
- realized plus unrealized P&L in daily loss calculation;
- volatility scalar constrained to (0, 1], never increasing risk;
- no execution side effects in RiskGate.

Not copied yet:
- the legacy in-memory risk engine reset/state behavior;
- direct JSON paper-book persistence;
- any live broker bridge or route;
- portfolio covariance routines before strict matrix and finite-value validation.

### 2. aurora-quant-platform — data, research and portfolio patterns

Reviewed the repository's `docs/REALITY_CHECK.md` and selected cache, portfolio risk-budget and unified-gate modules.

Useful candidates for subsequent phases:
- SQLite candle cache with a composite instrument/timeframe/timestamp key;
- explicit cache statistics and data-age visibility;
- pure-Python correlation/covariance and equal-risk-contribution research;
- crisis-correlation stress and news-calendar lockout concepts.

Important exclusions:
- its reality check explicitly states broker bridges are not implemented and the API server is not a running production service;
- psychometric and SaaS modules are documented as untested in that repository's own reality check;
- the reported 707 passing tests belong only to that repository/revision and are not NEXORA test evidence.

### 3. AURORA-CAPITAL- — suitability, behavioral assessment and client experience

Reviewed `backend/portfolio_engine.py`, `backend/risk_management.py`, `psychological_assessment.py`, and `security_system.py`.

Potentially valuable product concepts:
- investor suitability and behavioral questionnaire domains;
- customer-facing risk profile explanations;
- separation of KYC/account-security concepts from investment risk decisions.

Rejected from direct code migration at this stage:
- portfolio engine claims profitable recommendations and calculates expected returns without a validated evidence contract;
- risk module returns zero VaR for empty input and uses simplified assumptions; no silent zero-risk result is acceptable;
- psychological assessment has no independent validation evidence yet and processes sensitive personal data;
- security system is not accepted as production authentication or cryptographic implementation without dedicated security review.

No customer PII, credentials, or security secrets are migrated.

### 4. AURORA-CEO — governance, contracts and education

Reviewed NEXORA architecture/decision records and selected legacy provenance and idempotency primitives.

Useful concepts:
- explicit source provenance attached to data and analytical outputs;
- stable event fingerprints for duplicate detection and replay safety;
- separation of domain contracts, services, orchestration, and governance.

Limitations:
- the reviewed idempotency registry is in-memory only; it is not a durable distributed idempotency store;
- education remains governed by AURORA-CEO; unfinished or unverified handouts are not copied as completed course material.

## Implemented files

- `src/nexora/data/models.py`
- `src/nexora/data/quality.py`
- `src/nexora/risk/models.py`
- `src/nexora/risk/gate.py`
- `tests/test_core.py`
- `pyproject.toml`
- `.github/workflows/ci.yml`

## Known limitations — do not mistake this slice for production readiness

1. RiskState is an immutable input snapshot; durable, atomic, restart-safe state storage and authenticated kill-switch reset are not implemented yet.
2. RiskGate is a single-trade gate; portfolio covariance, asset-class concentration, event calendars, instrument-specific contract multipliers and currency conversion are next-phase work.
3. Data quality currently checks sequence integrity and optional fixed-interval gaps; exchange calendars, session-aware FX/derivative calendars, source freshness and corporate actions are not implemented yet.
4. No database adapter, API, AI agent, broker connection, live execution, or customer data integration is enabled.
5. CI results must be read from GitHub Actions for the exact commit; no local test result is claimed here.

## Acceptance gates for the next phase

- GitHub Actions green on this branch;
- independent review of data and risk edge cases;
- persistent risk-state ledger with atomic writes, audit history and fail-closed recovery;
- portfolio covariance input validation and crisis scenarios;
- order/fill lifecycle, idempotency and reconciliation with immutable records;
- paper-only execution and explicit prohibition of live routes;
- regression tests for all safety-critical rejection paths.
