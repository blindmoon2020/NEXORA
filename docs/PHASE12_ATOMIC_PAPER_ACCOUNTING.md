# Phase 12 — Atomic Paper Execution and Accounting

**Branch:** `phase12/atomic-paper-accounting`  
**Base:** `main` after PR #42 merge (`327ae792337839254a2ebd051f997fdc6d0588dd`)  
**Status:** implementation in progress; exact-head CI evidence pending  
**Execution safety:** paper-only; no broker connectivity or live trading.

## Objective

Close the P0 cross-phase gap recorded in the Phase 1–10 audit: the paper order/fill ledger and accounting ledger were separate persistence systems. A fill could therefore update order state without atomically updating cash, positions, fees and accounting evidence.

## Implementation

- Extend `SQLitePaperLedger` with a unified paper-accounting state, applied-fill table and append-only accounting audit table in the same SQLite database.
- Add `apply_fill_and_accounting(fill, accounting_fill)`, which validates that both representations describe the same economic event.
- In one `BEGIN IMMEDIATE` transaction, update the order, persist the order fill, persist the accounting fill, update cash/positions/realized P&L/fees and append a SHA-256-linked audit event.
- Reject conflicting duplicate fill IDs and inconsistent partial legacy records.
- Add `PaperExecutionWorkflow.record_fill` as the workflow-facing atomic entry point.
- Preserve the existing standalone accounting primitive for deterministic calculations and compatibility.

## Safety and failure behavior

- Invalid fill identity, side, quantity, price, fee, FX or timestamp fails closed.
- A failure at any point in the write path rolls back order, fill, accounting state and audit changes together.
- Duplicate identical fills are idempotent; reuse of a fill ID with different economics is rejected.
- SQLite write serialization and busy timeout are used for local paper-mode concurrency.
- Existing legacy fills without matching accounting evidence are not silently backfilled; they are rejected by the combined path and require a separately reviewed migration/reconciliation.

## Automated acceptance tests

- Atomic order + accounting update.
- Duplicate fill idempotency.
- Conflicting duplicate and mismatched economic fill rejection.
- Simulated audit-write failure rolls back every table.
- Unknown order fails closed.
- State and order survive ledger restart.
- Concurrent duplicate submissions produce exactly one accounting effect.

## Important scope limitation

This phase closes the atomicity gap for the local SQLite paper ledger. It does **not** yet prove PostgreSQL production parity, multi-process deployment suitability, tenant-scoped accounting in PostgreSQL, broker settlement, tax-lot accounting, or production financial reconciliation. Those require separate PostgreSQL schema/store work and independent operational review.

## Acceptance criteria

- [ ] Full unit suite passes on exact Phase 12 head.
- [ ] PostgreSQL, Security, Browser E2E and OIDC/JWKS workflows pass on exact Phase 12 head.
- [ ] Failure injection proves rollback of order, fill, accounting and audit.
- [ ] Restart and concurrent duplicate tests pass.
- [ ] Documentation accurately describes SQLite-only scope and legacy-fill migration requirement.
- [ ] Independent code review confirms transaction boundaries and idempotency semantics.

No percentage is assigned until exact-head tests and review evidence are available.
