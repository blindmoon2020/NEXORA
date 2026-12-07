# Phase 12 — Atomic Paper Execution and Accounting

**Branch:** `phase12/engineering-100-audit-integrity`  
**Base:** `main` after PR #42 merge (`327ae792337839254a2ebd051f997fdc6d0588dd`)  
**Status:** SQLite and PostgreSQL accounting implementations are present; exact-head acceptance and independent review are pending  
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
- Add PostgreSQL migration `0008_paper_accounting.sql` with tenant-isolated accounts, positions, accounting fills and chained audit evidence.
- Add the PostgreSQL transaction function `record_paper_fill_and_accounting`, which locks the order and account and atomically writes fill, accounting state, position, order status and audit chain.
- Add `PostgresPaperOrderStore` methods for authenticated account initialization, fill recording and audit verification; opening cash is recorded in immutable `audit_events`.
- Add a portfolio-currency guard, strict numeric precision checks, append-only PostgreSQL evidence triggers, forced RLS and account-level serialization.

## Safety and failure behavior

- Invalid fill identity, side, quantity, price, fee, FX or timestamp fails closed.
- A failure at any point in the write path rolls back order, fill, accounting state and audit changes together.
- Duplicate identical fills are idempotent; reuse of a fill ID with different economics is rejected.
- SQLite uses WAL, `synchronous=FULL`, bounded busy timeout and an explicit consistent backup/restore check.
- PostgreSQL serializes portfolio fills with row locks on the order and accounting account; duplicate concurrent submissions are designed to be idempotent.
- Existing legacy order fills without matching accounting evidence are not silently backfilled. They block new execution until each fill is matched and reconciled with an explicit reviewer identity and reason.
- Existing SQLite audit rows from the pre-chain schema are not silently re-hashed. They remain invalid for new writes until the old SHA-256 payloads are checked and `migrate_legacy_audit_chain` is explicitly run with reviewer identity and reason.
- SQL triggers prevent ordinary UPDATE/DELETE operations on fill and audit evidence. The hash chain detects accidental or out-of-band payload changes. This is tamper-evident application-level evidence, not WORM storage or protection against a database administrator who can replace the database and recompute the entire chain.

## Automated acceptance tests

- Atomic order + accounting update.
- Duplicate fill idempotency.
- Conflicting duplicate and mismatched economic fill rejection.
- Simulated audit-write failure rolls back every table.
- Unknown order fails closed.
- State and order survive ledger restart.
- Concurrent duplicate submissions produce exactly one accounting effect.
- Consistent SQLite backup/restore preserves orders, balances, fills and audit verification.
- Legacy pre-chain audit hashes require explicit reviewed migration; tampered legacy hashes are rejected.
- PostgreSQL integration exercises partial/complete order fill transitions, FX and fees, realized P&L, position cost basis, overfill rollback, idempotency, append-only audit and tamper detection.
- PostgreSQL concurrent duplicate fill requests across independent connections produce one accounting effect.

## Important scope limitation

This phase now implements order-linked accounting in both local SQLite paper mode and a tenant-isolated PostgreSQL store. It does **not** establish broker settlement, tax-lot accounting, production financial reconciliation, external immutable/WORM backup, or live-execution readiness. PostgreSQL runtime grants must be deployed with least privilege; the integration test role is intentionally broader than a production role and is not deployment evidence.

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
- [x] SQLite backup/restore test verifies database integrity and audit evidence.
- [x] Legacy audit migration is explicit, reviewer-attributed and rejects tampered old hashes.
- [x] PostgreSQL schema and atomic fill function are covered by real PostgreSQL integration tests.
- [x] Runtime privilege tests include the new accounting evidence tables and mutable-position DELETE boundary.
- [ ] Exact-head CI (unit, security, PostgreSQL, browser and OIDC) passes after all latest changes.
- [ ] Independent code review confirms transaction boundaries, numeric accounting, concurrency, migration policy and audit threat model.
- [ ] Production runtime grants are reviewed and tested using the actual non-owner NOBYPASSRLS deployment role.
- [ ] Operational acceptance confirms encrypted backup/restore preserves audit evidence and reconciliation records.

**Engineering completion: NOT YET 100%.** No final percentage is assigned until the exact branch head passes all required workflows, the full execution call graph is audited for bypasses, SQLite legacy migration and backup/restore tests pass, PostgreSQL accounting integration and concurrency tests pass, and independent review is recorded. This is engineering completion only, not production or live-trading readiness.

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


## PostgreSQL accounting data model and transaction boundary

Migration `0008_paper_accounting.sql` introduces:

- `paper_accounting_accounts`: one base-currency cash account per tenant portfolio
- `paper_accounting_positions`: signed quantity and weighted-average base-currency cost
- `paper_accounting_fills`: immutable accounting interpretation of each order fill
- `paper_accounting_audit`: per-portfolio SHA-256 chained event history

The stored function `nexora.record_paper_fill_and_accounting` locks the paper order and portfolio accounting account, rejects stale or overfilled orders, writes the paper fill and accounting fill, updates cash/fees/realized P&L/position cost, transitions order status, appends the audit event and advances the account audit head in one PostgreSQL transaction. Forced tenant RLS applies to all four new relations.

Opening paper-account cash must use `PostgresPaperOrderStore.initialize_paper_account`, which requires the `paper_account:initialize` scope and writes an immutable account-initialization audit event. Fill recording requires `paper_order:fill`.

## Legacy evidence and backup

- Old SQLite audit rows whose original event hash was SHA-256(payload) are not automatically upgraded. A human reviewer must validate the original payload hashes and exact matching accounting fills, then invoke `migrate_legacy_audit_chain(reviewed_by, reason)`. Failed validation leaves the database unchanged and execution blocked.
- `SQLitePaperLedger.backup_to` uses SQLite's online backup API, refuses overwrite, checks SQLite integrity, verifies the audit chain and opens the backup as a restored ledger. It is not an encrypted off-site or WORM backup service.
- PostgreSQL audit chaining is tamper-evident under ordinary application permissions. A database superuser can disable triggers or rewrite data; independent external anchoring and immutable storage remain operational controls.

The branch remains open for review. PR #44 is not merged, and no live broker integration is enabled.
