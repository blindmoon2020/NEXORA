# NEXORA — Source Code Audit, Phase 1

**Date:** 2026-12-06  
**Source:** `blindmoon2020/AURORA_PROJECT`, branch `aurora-v2`, commit `ab0781806ed59381c189bbe8eeb7f0cd177f38e1`  
**Scope:** Initial static inspection of canonical types, data validation, risk engine/gate, portfolio risk budgeting, and paper execution/reconciliation. This is not a full line-by-line audit or runtime test report.

## Executive decision

AURORA_PROJECT is the primary code source, but it is not safe to bulk-copy into NEXORA. The source contains strong research and execution patterns alongside several behaviors that conflict with NEXORA's fail-closed data and risk policies. The first migration must be a reviewed port, not a blind copy.

## High-value capabilities to preserve

| Source module | Strength | NEXORA destination concept |
|---|---|---|
| `aurora/core/types.py` | Immutable Candle value object and typed Side enum | `nexora/domain/market_data.py` |
| `aurora/data/validate.py` | Explicit quality report, gap coverage, FX weekend calendar awareness | `nexora/data/quality/` after strict-mode redesign |
| `aurora/risk/engine.py` | Central pre-trade decision with explicit reject reasons and limits | `nexora/risk/engine.py` |
| `aurora/risk/unified_gate.py` | Single entry gate combining trade, portfolio, event and volatility controls | `nexora/risk/gate.py` after fail-closed fixes |
| `aurora/portfolio/risk_budget.py` | Portfolio volatility, risk contribution, ERC and diversification calculations | `nexora/portfolio/risk_budget.py` after numerical input validation |
| `aurora/execution/order_state.py` | Explicit order state machine, duplicate fill idempotency, overfill rejection, terminal-state rules and event history | `nexora/execution/order_lifecycle.py` after numeric/time validation |
| `aurora/execution/reconcile.py` | Explicit position/cash breaks and trading block on any break | `nexora/execution/reconciliation.py` |
| `aurora/execution/paper_book.py` | Paper-session fills at next bar open, stale decision expiry and measured slippage | `nexora/execution/paper/` after persistence and accounting review |

## Critical and high-priority findings

### DQ-001 — Data validation mutates the evidence
- Source: `aurora/data/validate.py`, blob `d1821af43f1a3835e264c4fab13176d4f49625a0`.
- `clean_candles()` sorts input candles, removes duplicate timestamps, drops zero-range bars and repairs some OHLC inconsistencies.
- The report records some removals, but downstream callers receive a modified series. Sorting can conceal provider ordering faults; deduplication can conceal conflicting duplicate observations; repair can alter source prices.
- Decision: preserve the diagnostic/reporting approach, but NEXORA's ingestion boundary must retain the raw sequence and reject/quarantine invalid observations. Any normalization must be an explicit, versioned transformation with raw-to-normalized lineage and a reject reason.

### DQ-002 — Candle factory widens invalid ranges
- Source: `aurora/core/types.py`, blob `c39ac1b6d04cecff8bbf10c0755e39fbee74a6a8`.
- The `candle()` helper expands high/low to include open/close without applying a documented tolerance.
- Decision: do not port this helper unchanged. Validate finite values, positivity where instrument rules require it, OHLC geometry and tick-size tolerance; reject or quarantine out-of-tolerance bars.

### RISK-001 — Volatility scalar can increase risk
- Source: `aurora/risk/unified_gate.py`, blob `8feb99f609b0e8e4403502ab78432a9a88fb9258`.
- The gate accepts `volatility_scalar` in [0.1, 1.5], then multiplies approved size and risk by that value. Values above 1 increase approved risk.
- Decision: NEXORA scalar must be constrained to [0, 1]. It may reduce risk only; no model or regime signal can increase a hard risk budget.

### RISK-002 — Risk engine state and equity inputs need hardening
- Source: `aurora/risk/engine.py`, blob `72c72ef6df5af7690fe1d5480bbcc637836e91a5`.
- State is in-memory (daily baseline, realized P&L, trade count, open notional, peak equity); no durable restart-safe ledger is shown in this module.
- Daily loss uses realized P&L only; unrealized losses are not included in the daily cap calculation shown.
- Reset clears the kill switch and peak equity without an approval record or durable reset protocol.
- Input checks do not consistently reject NaN/infinity and invalid/non-positive equity, entry, stop, notional or timestamp values at every public boundary.
- Decision: NEXORA must use a persistent, atomic, idempotent risk state; include realized plus unrealized P&L; fail closed if daily baseline is missing; validate all numeric inputs as finite and within instrument/account constraints; require an authenticated human approval and audit event to reset a kill switch.

### EXEC-001 — Order lifecycle needs stronger validation
- Source: `aurora/execution/order_state.py`, blob `6bd2cba1af4a3b2479219e5f763f2040eb45f39a`.
- Strengths include legal transition checks, duplicate fill-id idempotency, overfill rejection and terminal-state enforcement.
- Initial static review indicates numeric comparisons alone are insufficient to reject NaN/infinity, and event timestamps need monotonicity checks. Persistence/recovery is not provided by the in-memory order object itself.
- Decision: preserve the state machine and tests, add strict finite/positive validation, symbol/side/order identity binding, monotonic timestamps, durable event persistence and restart/replay tests.

### EXEC-002 — Paper book is not yet a production ledger
- Source: `aurora/execution/paper_book.py`, blob `4ad0f4f4615f7c291a0dd1d626f5d8927e08e54d`.
- The module has useful next-open fills and stale-decision expiry, but persistence uses direct JSON file writes rather than an atomic transaction. Its simplified equity/position accounting needs reconciliation against explicit cash, fees, financing, partial fills and order lifecycle.
- Decision: preserve next-open and stale-decision concepts; rebuild the paper ledger around explicit orders/fills/cash/positions and atomic persistence.

### EXEC-003 — Reconciliation gate is a strong pattern
- Source: `aurora/execution/reconcile.py`, blob `40142db0337474b02ad86b94d1c7b79ddcee8dc3`.
- Any break blocks trading, which matches NEXORA's safety posture.
- Decision: retain the fail-closed contract, add finite-value checks, currency/contract-unit normalization, fees/financing, pending orders and immutable reconciliation records.

## Required independent tests before acceptance

1. Data: preserve raw order, duplicate timestamp conflicts, OHLC outliers, NaN/infinity, stale/future timestamps, missing bars, DST/market-calendar boundaries, provider outage and malformed payload.
2. Risk: NaN/infinity/zero/negative inputs; missing daily baseline; realized + unrealized daily loss; peak-to-trough drawdown; exposure aggregation; volatility scalar >1 rejection; kill-switch persistence and authorized reset.
3. Portfolio: covariance shape/symmetry/diagonal/PSD validation; missing observations; zero/negative volatility; singular and ill-conditioned matrices; deterministic ERC convergence; no diversification credit when evidence is inadequate.
4. Execution: every legal/illegal transition; duplicate and conflicting fill IDs; partial/cancel/reject/expire; overfill; non-monotonic timestamps; process restart and replay; reconciliation break blocks all new orders.
5. CI: clean install, deterministic offline test suite, static checks, dependency/license inventory, secret scanning and artifact/report retention.

## Migration decision

- Do not copy these source files unchanged into NEXORA.
- Implement the NEXORA-native contracts first, porting only accepted algorithms and behavior with provenance comments and tests.
- Keep live routing absent/disabled. The paper execution adapter is the only permitted execution mode.
- No tests are claimed as run by this static audit.
