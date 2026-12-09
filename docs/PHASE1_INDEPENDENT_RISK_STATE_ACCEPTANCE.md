# Phase 1 — Independent Risk State evidence acceptance

## Repository audit findings

The current SQLite risk-state store already enforces optimistic versions, monotonic timestamps and append-only audit events. PostgreSQL has tenant-isolated paper accounting tables for cash, positions, fills and audit, but there is no dedicated PostgreSQL risk-state snapshot repository that combines those independent inputs into one validated pre-trade snapshot.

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

## Remaining in this stage

1. Add a tenant-scoped PostgreSQL risk snapshot and append-only evidence audit table.
2. Persist the source digest and source timestamps atomically with the risk snapshot and optimistic version.
3. Add real PostgreSQL 16 tests for cross-tenant isolation, version conflicts, stale-source rejection and atomic rollback.
4. Build source adapters for actual account equity, positions and fills with independently verified identity, timestamp and currency semantics.
5. Reconcile snapshots against permitted custodian/broker statements in a controlled paper environment.

Live trading remains disabled.
