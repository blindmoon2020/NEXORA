# NEXORA Repository Integration Register

**Status:** Integration inventory / not an implementation approval.
**Target:** NEXORA 0.1.x
**Rule:** Preserve source repositories unchanged. NEXORA is the destination of reviewed, tested adaptations—not a bulk mirror.

## Executive decision

All useful capabilities from the four source repositories are in scope. "Transfer all strengths" means preserve each distinct capability in NEXORA after technical, security, licensing, dependency, and test review. It does not mean importing every file or retaining known defects.

## Source repository register

| Source | Reviewed branch | Intended contribution | Transfer decision | Current access |
|---|---|---|---|---|
| AURORA_PROJECT | aurora-v2 | Primary engineering baseline: data validation, risk engine and unified risk gate, portfolio controls, allocation research, paper execution, order lifecycle, reconciliation, backtesting and CI patterns | Selective adaptation; preserve provenance and test independently | Public API read succeeded |
| aurora-quant-platform | main | Additional market-data providers, cache/provider contracts, macro/fundamental data, survivorship and research/analytics patterns | Import only distinct capabilities; deduplicate files with identical Git blob SHA; adapters remain disabled until terms, rate limits, freshness and offline tests are satisfied | Public API read succeeded |
| AURORA-CAPITAL- | aurora-v2 | Investor onboarding, behavioral questionnaire, suitability workflow, product UX and client reporting concepts | Retain requirements and UX patterns; redesign implementation. Do not copy security/authentication or risk math without a fresh audit | Public API read succeeded |
| AURORA-CEO | aurora-v2 | AI CEO curriculum, completed Persian handouts, governance, decision records and education mapping | One-way mirror of approved/published education only. Keep AURORA-CEO as education source of truth | Private repository returned 404 to current GitHub connection; access not verified |

## Capability register and acceptance gates

### 1. Data Gateway and Data Quality
Preserve:
- Multi-provider adapter architecture and provider-specific schema contracts.
- Cache and freshness metadata, source provenance, rate-limit handling, timeout/retry/backoff.
- OHLC and timestamp validation, duplicate/out-of-order detection, gap and market-calendar awareness.
- Macro/fundamental release-time handling and survivorship-aware datasets.

Acceptance:
- Fail closed on missing, stale, malformed, non-finite or out-of-order data.
- Never silently sort, deduplicate, repair or drop source rows.
- Quarantine invalid rows with an auditable reason.
- Record provider terms/licensing, rate limits, timezone, schema version and as-of/availability timestamps.
- Offline adapter tests; no API key or secret committed.

### 2. Risk Engine and Independent Risk Gate
Preserve:
- Position sizing from account equity, stop distance and instrument contract specifications.
- Daily loss, drawdown, leverage, exposure, position-count and kill-switch controls.
- Independent veto authority, reason codes, event/audit history and news/event lock concepts.

Required redesign:
- Finite/positive validation at every boundary.
- Equity mark-to-market and a mandatory daily baseline.
- Volatility scaling may reduce risk only; it must never increase approved size.
- Persistent, atomic and idempotent risk state/ledger.
- Explicit contract multiplier, quote/base currency conversion and instrument metadata.
- Human-controlled kill-switch reset.

### 3. Portfolio Construction and Allocation
Preserve:
- Total, asset-class, issuer/name and gross-exposure limits.
- Risk budgets, inverse-volatility and equal-risk-contribution research, covariance/correlation stress scenarios.
- Diversification and concentration analysis.

Acceptance:
- Keep NEXORA 0.1 conservative aggregation (sum of open monetary risk; no diversification credit).
- Before enabling covariance-based risk reduction, validate aligned return windows, missing-data policy, matrix symmetry/diagonal/range and positive-semidefinite properties.
- Allocation research must include costs, turnover, liquidity, borrow/short constraints, benchmark, walk-forward/no-look-ahead and survivorship controls.
- No performance or profitability claims from unvalidated research.

### 4. Execution, Paper Trading and Reconciliation
Preserve:
- Explicit order lifecycle, idempotent fills, partial fills, overfill rejection and immutable transition history.
- Spread, commission, fee and slippage cost models.
- Paper broker, manual ticket preview and reconciliation concepts.

Acceptance:
- Paper-only; live routes and broker credentials remain absent/disabled.
- Finite-value, symbol/side/quantity matching, monotonic timestamps and terminal-state checks.
- Reconciliation breaks block all new risk.
- No silent fallback from a failed live route to a simulated success.
- Independent tests for duplicate/conflicting fills, partial/cancel/reject, reconnect/recovery and accounting balances.

### 5. Investor Experience and Suitability
Preserve:
- Onboarding, behavioral questionnaires, investor profile, consent and client-facing report requirements.

Required redesign:
- Data minimization, purpose limitation, explicit consent, retention/deletion policy and access controls.
- No medical/psychological diagnosis or unsupported inference.
- Suitability outputs are decision support, not automatic authorization to trade.
- Legal/privacy review before customer-data processing.

### 6. AI Intelligence, Research and Governance
Preserve:
- Specialist research/analysis patterns where they add distinct, measurable value.
- Backtesting, validation, model/version provenance and reproducible research artifacts.
- AURORA-CEO education and governance as the authoritative source.

Acceptance:
- AI may propose; the independent Risk Gate may reject.
- Model outputs must include data/model version, timestamp, assumptions, limitations and evidence.
- Approved completed education only may be mirrored from AURORA-CEO; drafts, raw chats, secrets and personal data are excluded.

## Known duplication and known hazards

- The prior file-level audit found multiple core files with identical Git blob SHA across AURORA_PROJECT and aurora-quant-platform. These are one implementation, not two independent capabilities; do not duplicate them.
- Prior audit flagged unsafe or incomplete patterns including silent data repair/sorting, stale-cache risk, provider release-time leakage, volatility scaling that could increase risk, incomplete persistent/atomic risk state, insufficient reconciliation and a live-router success fallback. These must not be copied as-is.
- AURORA-CAPITAL- security/authentication code was explicitly excluded from direct transfer pending fresh threat modelling and redesign.

## Transfer execution sequence

1. Establish this register and preserve the source repositories unchanged.
2. Transfer the reviewed NEXORA 0.1.0 bootstrap package and verify its exact file manifest. The previously referenced ZIP is not available in the current accessible file set; the current NEXORA branch contains only README.md, so the 47/47 local test claim is not yet reproducible here.
3. Reconcile AURORA_PROJECT core against NEXORA's intended Data, Risk, Portfolio and Execution contracts; transfer code only with its dependency closure and tests.
4. Add distinct aurora-quant-platform providers/cache/research modules behind disabled-by-default adapter interfaces.
5. Translate AURORA-CAPITAL product and suitability strengths into NEXORA requirements and independently implemented modules.
6. Enable AURORA-CEO read-only access and mirror only handouts marked published/approved.
7. Run independent unit, integration, regression, security and CI checks; report actual results.
8. Open review PRs. Do not merge without owner approval.

## Current repository snapshot

- NEXORA default branch: main.
- Working branch: bootstrap/v0.1.0-transfer.
- Verified branch snapshot at start of this transfer: README.md only.
- No source repository was modified.
- No application code or tests are claimed as transferred by this register.
- AURORA-CEO access remains the blocking dependency for education synchronization.


## Verified access and education synchronization update (2026-12-06)

- GitHub access to private `blindmoon2020/AURORA-CEO` is verified. Repository metadata reports private visibility and Admin/Pull/Push permissions. Default working branch: `aurora-v2`.
- The education foundation is on branch `education-foundation`, commit `b0e93a2a5f9536d7d5592eb42719bdd6a4b710c0`.
- The education branch contains the course index, status policy, recovery register, traceability matrix, chapter template, and chapter summaries. Only CH-STR-01 and CH-STR-02 are registered there.
- **Important discrepancy:** CH-STR-01 README claims a final DOCX and PDF exist in `education/booklets/`, but the verified Git tree contains only `education/booklets/README.md`; the two binary handouts are absent from that branch snapshot. Therefore CH-STR-01 is not mirrored as a completed handout package yet. Its summary is not promoted to COMPLETE in NEXORA.
- CH-STR-02 is explicitly DESIGNED / NOT STARTED and is not copied as a completed lesson.
- Education governance/index/template files have been mirrored as source-attributed metadata. AURORA-CEO remains the education source of truth.
- NEXORA architecture, decision record and four-repository audit from AURORA-CEO have been mirrored into `docs/`. They are design and static-review evidence, not proof of implementation or runtime validation.

## Current migration facts

- AURORA_PROJECT `aurora-v2` is the primary engineering reference. Its current reviewed tree is broad (2,085 tracked files including legacy material); migration must exclude bytecode, logs, caches, secrets, archived legacy code and unrelated deploy artifacts.
- The core package has distinct modules for data providers/validation/cache, risk and unified gate, portfolio allocation/brakes/scenarios, execution lifecycle/paper book/reconciliation, governance/model cards and a substantial test suite. Each module still requires file-level review and dependency closure before active integration.
- AURORA-CAPITAL- review identifies useful ideas already redesigned in AURORA_PROJECT (guard, manual bridge, metrics, API/OpenAPI and database migration concepts). Its fake IBKR bridge, hard-coded zero backtest metrics, unsecured parallel API and per-call Redis connection pattern are rejected.
- aurora-quant-platform documents 707 green tests on its reviewed revision, but its own reality-check says API server and executable broker bridges are not implemented. Those test counts are not transferable evidence for NEXORA.
- No source repository has been modified. No live execution capability is enabled.
