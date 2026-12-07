# Phase 12 — Atomic Paper Execution and Accounting

**Branch:** `phase12/engineering-100-audit-integrity`  
**Base:** `main` after PR #42 merge (`327ae792337839254a2ebd051f997fdc6d0588dd`)  
**Status:** hardening implementation in progress; final acceptance is pending exact-head CI and independent review  
**Execution safety:** paper-only; no broker connectivity or live trading.

## Objective

Close the P0 cross-phase gap recorded in the Phase 1–10 audit: the paper order/fill ledger and accounting ledger were separate persistence systems. A fill could therefore update order state without atomically updating cash, positions, fees and accounting evidence.

## Implementation

- Extend `SQLitePaperLedger` with a unified paper-accounting state, applied-fill table and append-only accounting audit table in the same SQLite database.
- Add `apply_fill_and_accounting(fill, accounting_fill)`, which validates that both representations describe the same economic event.
- In one `BEGIN IMMEDIATE` transaction, update the order, persist the order fill, persist the accounting fill, update cash/positions/realized P&L/fees and append a SHA-256-linked audit event.
- Reject conflicting duplicate fill IDs and inconsistent partial legacy records.
- Add `PaperExecutionWorkflow.record_fill` as the workflow-facing atomic entry point.
- Disable the legacy order-only `SQLitePaperLedger.apply_fill` write path; it now fails closed and directs callers to the atomic API.
- Add an explicit, reviewer-attributed legacy-fill reconciliation method. New fills are blocked while any historical order fill lacks accounting evidence.
- Add a SHA-256 chained audit sequence, append-only SQL triggers for fill/audit evidence, chain verification, and fail-closed execution when the chain or evidence coverage is invalid.
- Keep `apply_accounting_fill` as an in-memory deterministic calculation primitive; it is not a persistence API.

## Safety and failure behavior

- Invalid fill identity, side, quantity, price, fee, FX or timestamp fails closed.
- A failure at any point in the write path rolls back order, fill, accounting state and audit changes together.
- Duplicate identical fills are idempotent; reuse of a fill ID with different economics is rejected.
- SQLite write serialization and busy timeout are used for local paper-mode concurrency.
- Existing legacy fills without matching accounting evidence are not silently backfilled. They block new execution until each fill is matched and reconciled with an explicit reviewer identity and reason.
- SQL triggers prevent ordinary UPDATE/DELETE operations on fill and audit evidence. The hash chain detects accidental or out-of-band payload changes. This is tamper-evident application-level evidence, not WORM storage or protection against a database administrator who can replace the database and recompute the entire chain.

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

- [x] Full unit suite passes on exact Phase 12 head: 485 passed, 29 skipped.
- [x] PostgreSQL Integration (25 passed), Security, Browser E2E and OIDC/JWKS workflows pass on exact Phase 12 head.
- [x] Failure injection proves rollback of order, fill, accounting and audit.
- [x] Restart and concurrent duplicate tests pass.
- [x] Documentation accurately describes SQLite-only scope and legacy-fill migration requirement.
- [x] Legacy order-only persistence path fails closed.
- [x] Unreconciled historical fills block new fill processing.
- [x] Explicit legacy reconciliation requires matching economics, reviewer identity and reason.
- [x] Audit chain verifies event sequence, payload hashes and accounting-fill coverage.
- [x] SQL UPDATE/DELETE attempts against evidence tables are rejected.
- [x] Audit tampering is detected and subsequent fill processing fails closed.
- [ ] Exact-head CI (unit, security, PostgreSQL, browser and OIDC) passes after these changes.
- [ ] Independent code review confirms transaction boundaries, legacy migration policy and audit threat model.
- [ ] Operational acceptance confirms backup/restore preserves the audit chain and reconciliation evidence.

**Engineering completion: NOT YET 100%.** No final percentage is assigned until the exact branch head passes all required workflows, the full execution call graph is audited for bypasses, migration/recovery tests pass, and independent review is recorded. This scope remains local SQLite paper accounting, not PostgreSQL production parity or production readiness.

Historical baseline validation before the current hardening work (not evidence for the current branch head):

- [NEXORA CI #47813649390](https://github.com/blindmoon2020/NEXORA/actions/runs/47813381716) — success; 485 passed, 29 skipped.
- [Security #47813649461](https://github.com/blindmoon2020/NEXORA/actions/runs/47813381713) — success.
- [PostgreSQL Integration #47813649467](https://github.com/blindmoon2020/NEXORA/actions/runs/47813381835) — success; 25 tests passed on PostgreSQL 16.
- [Browser E2E #47813649623](https://github.com/blindmoon2020/NEXORA/actions/runs/47813381639) — success.
- [OIDC/JWKS #47813649482](https://github.com/blindmoon2020/NEXORA/actions/runs/47813381738) — success.
- Optional portfolio optimizer — 6 passed.

Passing CI does not authorize production deployment. Live execution remains disabled.


## Phase 12 hardening acceptance — current branch

The current branch adds controls that were missing from the initial implementation. The tests must prove behavior, not merely importability or row counts:

1. Direct order-only fill persistence is rejected and leaves order state unchanged.
2. An existing unmatched legacy fill blocks new execution.
3. A legacy fill can be reconciled only when the reviewed order event and accounting event match exactly, with a non-empty reviewer and reason.
4. The reconciled state can accept later atomic fills and remains consistent across reopen.
5. SQL UPDATE/DELETE against evidence tables is rejected.
6. Out-of-band audit tampering is detected by chain verification.
7. Once tampering is detected, subsequent fills are rejected without changing the order.
8. Audit evidence must cover every persisted accounting fill exactly once.

The branch remains open for review. No live broker integration is enabled.
