# Phase 1 — Independent Risk State evidence acceptance

## Repository audit findings

The SQLite store remains available for local/test use. PostgreSQL now has a dedicated tenant-scoped RiskState snapshot repository (PR #86 / migration 0012) with atomic snapshot+audit+head persistence, optimistic versions, monotonic timestamps, immutable history and RLS.

## Implemented in this increment

- A strict immutable evidence contract for account, positions and fills sources.
- Separate source identifiers and timestamps for all three source domains.
- Freshness and future-timestamp rejection for each source independently.
- Equity reconciliation between account and independently valued positions.
- Realized-P&L and trade-count reconciliation against the fills ledger.
- Open-position count reconciliation against the positions source.
- A canonical SHA-256 digest of all source evidence.
- The assembled RiskState uses the oldest source timestamp, so one fresh source cannot hide a stale peer.

## Verification boundary

Tests use synthetic source fixtures. They validate reconciliation and fail-closed logic only; no custodian, broker, vendor or production account was connected. This does not certify external account data or actual positions valuation.

## Completed PostgreSQL persistence controls — PR #86

1. Tenant-scoped PostgreSQL risk snapshot/head and append-only audit tables added in migration 0012.
2. Source digest, timestamps, state payload and optimistic version are committed atomically.
3. Real PostgreSQL 16 tests cover tenant isolation, concurrent first writes, version conflicts, monotonic timestamps, immutable history and rollback.
4. Audit hash-chain verification binds each event to its canonical payload and immutable snapshot.

## Remaining external evidence gates

1. Build and independently validate source adapters for actual account equity, positions and fills, including identity, timestamp, currency and valuation semantics.
2. Reconcile snapshots against permitted custodian/broker statements in a controlled paper environment.
3. Verify effective least-privilege grants and RLS with the deployed non-owner Staging identity.

Live trading remains disabled.


## Verification reference

See [PHASE3_POSTGRES_RISK_STATE_STORE_ACCEPTANCE.md](PHASE3_POSTGRES_RISK_STATE_STORE_ACCEPTANCE.md) for exact-head CI evidence and the PostgreSQL 16 integration test matrix. The implementation is accepted at 99% engineering pending independent review; this does not certify external source correctness or authorize live execution.
