# Phase 1 — Core Risk and Paper Workflow Engineering Acceptance

**Status:** 99% engineering implementation, conditional on exact-head CI.  
**Base after PR #80:** Phase 2 merge commit `6854355f08a434bc01c3d7f167e2a798e1ff30ee`.  
**Branch:** `phase1/engineering-hardening-99pct`.  
**Scope:** risk controls, timestamped state persistence, account-currency multi-asset sizing, approval binding, and paper-only execution.

## Existing baseline inspected

- `src/nexora/risk/models.py`: validated immutable `RiskLimits`, `RiskState`, and `RiskDecision`.
- `src/nexora/risk/gate.py`: fail-closed pre-trade checks for daily loss, drawdown, position/trade limits, stop geometry, volatility scalar and leverage.
- `src/nexora/risk/sqlite_state.py`: SQLite snapshot store with optimistic version checks and append-only audit triggers.
- `src/nexora/execution/workflow.py`: durable kill-switch check, independent Risk Gate, cryptographic human approval, replay protection, decision digest, paper-only order creation.
- `src/nexora/execution/sqlite_ledger.py`: transactional paper ledger, atomic fill/accounting, append-only accounting audit chain.
- Existing tests cover core risk rejection paths, paper approvals/replay, kill-switch failure, stale state, accounting, and PostgreSQL tenant/RLS controls.

## Engineering changes in this candidate

### 1. Account-currency multi-asset risk sizing

Risk sizing now accepts:
- `unit_value_multiplier`: contract/point value per unit.
- `quote_to_account_fx`: conversion from quote currency to account base currency.

The calculated risk per unit is:

`abs(entry - stop) × unit_value_multiplier × quote_to_account_fx`

Position units are:

`risk_budget_in_account_currency / risk_per_unit_in_account_currency`

Gross exposure/leverage is also calculated using the multiplier and FX conversion. Boolean, string, zero, negative, NaN, infinity and overflow values fail closed.

The paper workflow forwards both inputs into the Risk Gate and binds them into the approval digest. Changing either after approval invalidates the approval. This closes a critical gap where price-distance sizing alone was not sufficient for instruments with different contract multipliers or quote currencies.

**Important:** this is a validated generic sizing primitive, not a substitute for instrument-master metadata. Production use requires authoritative contract specifications, tick values, lot increments, margin rules, FX rates, trading calendars and venue-specific risk parameters. Those sources are not fabricated here.

### 2. Durable risk-state monotonicity

- Persisted risk snapshots must include `as_of_ts`.
- Each account's state timestamp cannot move backwards.
- Account and event identifiers must be normalized.
- Existing optimistic version checks remain in force.
- Rejected writes do not increment the version or append audit events.

### 3. Executable regression tests

Added tests in:
- `tests/test_core.py`: account-currency sizing across multiplier/FX combinations, invalid numeric values and exposure overflow.
- `tests/test_risk_state_store.py`: timestamp requirement, monotonic timestamp, normalized identity rejection and no side effects on failed writes.
- `tests/test_paper_execution_workflow.py`: approval digest binds multiplier/FX; paper workflow applies account-currency risk sizing.

## Reproducible test commands

Clean checkout, Python 3.12:

```bash
python -m pip install -e ".[dev]"
python -m pytest tests/test_core.py tests/test_risk_state_store.py tests/test_paper_execution_workflow.py tests/test_paper_accounting.py tests/test_atomic_paper_accounting.py
python -m pytest
```

The CI workflow also runs security scans, PostgreSQL 16 integration, OIDC/JWT verification, browser E2E and the optional portfolio optimizer. Test results will be reported only after completion on the exact final PR head.

## Evidence and acceptance matrix

| Requirement | Evidence | Candidate status |
|---|---|---|
| Invalid/non-finite risk inputs rejected | `tests/test_core.py` | Added; exact-head CI pending |
| Daily loss, drawdown, stop, leverage and limits | `tests/test_core.py` | Existing tests |
| Stale/missing/future risk-state rejection in paper workflow | `tests/test_core.py`, `tests/test_paper_execution_workflow.py` | Existing tests |
| Account-currency risk sizing | `tests/test_core.py` | Added; exact-head CI pending |
| Contract multiplier and FX included in leverage exposure | `tests/test_core.py` | Added; exact-head CI pending |
| Invalid multiplier/FX and overflow rejected | `tests/test_core.py` | Added; exact-head CI pending |
| Risk snapshot timestamp monotonicity | `tests/test_risk_state_store.py` | Added; exact-head CI pending |
| Approval cryptographically bound to exact sizing inputs | `tests/test_paper_execution_workflow.py` | Added; exact-head CI pending |
| Kill switch storage outage fails closed | `tests/test_paper_execution_workflow.py` | Existing tests |
| Human approval replay rejected | `tests/test_paper_execution_workflow.py` | Existing tests |
| Atomic fills, accounting, append-only audit | paper accounting and PostgreSQL integration suites | Existing tests |
| Tenant isolation and runtime least privilege | PostgreSQL integration and Phase 11 suites | Existing tests |

## Remaining engineering 1% and real-world gates

1. Independent quantitative/security review of risk formulas, sizing units, leverage and all boundary conditions.
2. Authoritative instrument master for FX, equities, futures, options, rates, commodities and digital assets: contract multiplier, tick size/value, lot increment, settlement, margin and trading session.
3. Independent, timestamped market FX conversion source with freshness, spread and fallback policy. No synthetic/default FX may be used for production orders.
4. Durable authoritative account/equity/positions/fills source; reconciliation against independently sourced broker/custodian statements in a controlled non-trading environment.
5. Concurrency and crash-recovery tests for simultaneous state updates and paper order/fill transactions under production-like storage.
6. Independent verification of approval key custody, signature verifier, replay store and kill-switch persistence.
7. Actual staging runtime identities, least-privilege grants, backup/restore and immutable audit evidence.
8. Clean-clone baseline and independently reproduced test inventory. The historical 47/47 local result is not treated as official evidence.

## Safety boundary

- Paper mode only. No broker adapter or live order route is enabled by this work.
- No investment return or profitability claim is made.
- The Risk Gate can reject; AI cannot override it.
- Missing, stale, untrusted or invalid risk data must reject the action.
- This engineering score is not a production-readiness certification.


## Exact-head GitHub Actions acceptance — 2026-12-08

**PR #81 tested head:** `435dfbf28ac33aff77eec6fd2e9755fe0d76dbb9`

All five required workflows completed successfully on that exact code-and-test commit:

| Workflow | Result | Verified evidence |
|---|---|---|
| NEXORA CI | PASS | **717 passed, 49 skipped** |
| Portfolio Optimizer | PASS | **6 passed** |
| Security Checks | PASS | Unit suite, Python SAST, dependency audit, secret scan, license inventory and CycloneDX SBOM evidence all successful |
| PostgreSQL 16 Integration | PASS | Disposable PostgreSQL integration and migration/RLS/audit acceptance job successful |
| Browser E2E | PASS | Chromium E2E and keyboard accessibility job successful |
| OIDC/JWT | PASS | Signed JWT verification and rejection-path job successful |

The results above are from GitHub Actions on GitHub-hosted runners, not claims of local execution. The tests use deterministic synthetic fixtures and a disposable PostgreSQL 16 service. They do not prove external market-data correctness, broker reconciliation, vendor instrument metadata, real-world FX rates, or production deployment readiness.

**Engineering score:** 99% implementation is accepted for the repository-defined Phase 1 engineering scope. The remaining 1% is reserved for independent quantitative/security review and closure of findings. External authoritative data and operational gates remain separately open.
