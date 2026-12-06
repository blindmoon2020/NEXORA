# NEXORA Core Integration Hardening v0.1.2

## Delivered
- Data Gateway provider protocol with explicit source identity, requested-range enforcement, freshness rejection and non-mutating sequence quality validation.
- SQLite candle store using WAL and a composite key (instrument, timeframe, timestamp, source). Conflicting provider observations remain visible rather than being silently overwritten.
- SQLite RiskState store with transactional version checks, durable snapshots and append-only audit events. Concurrent stale writers fail closed.
- SQLite paper ledger with transactional order/fill updates, restart recovery, duplicate-fill idempotency, conflicting duplicate detection, order identity checks and overfill rejection.
- Portfolio covariance and crisis-correlation analysis, paper order lifecycle and cash/position reconciliation from the preceding phase.

## Source lineage
- AURORA_PROJECT remains the primary engineering source for immutable market data, risk gating, order state transitions and reconciliation.
- aurora-quant-platform informed SQLite candle cache, source-aware cache keys, risk-budget and crisis correlation concepts.
- AURORA-CAPITAL contributed product/suitability design concepts only; unvalidated portfolio, behavioral and security code was excluded.
- AURORA-CEO contributed governance, provenance and idempotency patterns; unfinished education remains in its source repository.

## Verification boundary
GitHub Actions is the authoritative test runner for this branch. The final acceptance report must identify the exact tested head SHA and test count. A successful intermediate commit does not validate later commits.

## Explicit non-production limitations
1. DataGateway uses a fixed max-age and caller-provided clock; provider authentication, retries, rate limiting, exchange calendars, timezone/DST handling, corporate actions and source quorum are not implemented.
2. SQLite stores are single-node persistence, not a distributed database. Production deployment needs backup/restore drills, migration controls, encryption-at-rest policy and operational monitoring.
3. RiskStateStore does not expose a kill-switch reset operation. Reset must be implemented only with authenticated human authorization, dual control where required, and immutable audit evidence.
4. Paper ledger persists orders and fills, but is not yet a full cash/position accounting engine. Fees, financing, FX conversion, contract multipliers, corporate actions, cancel/replace, pending-order expiry and realized/unrealized P&L reconciliation remain.
5. Portfolio covariance requires additional positive-semidefinite and condition-number validation before institutional use; crisis correlation is a transparent scenario blend, not a forecast.
6. No live broker connectivity or live trading route is included.

## Acceptance gates before production or live use
- Independent review and adversarial tests of all risk/data boundaries.
- Backup/restore, crash recovery and concurrent writer tests.
- Provider-specific calendar, freshness and outage behavior.
- Full paper accounting and reconciliation with fees/financing/FX.
- Portfolio covariance PSD/conditioning tests and deterministic stress scenarios.
- Security review, threat model, secrets scan and dependency/license inventory.
- Explicit Risk Owner and human approval; no live mode until all gates pass.
