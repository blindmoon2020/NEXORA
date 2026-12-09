# Priority 6 — PostgreSQL Paper Execution & Reconciliation: File-Level Audit

**Audit date:** 2026-12-09  
**Audit base:** `main` at `c5df9f4d70b9c47cc5171064509f8f03e917d1c3`  
**Scope:** PostgreSQL paper order creation, fills, accounting, outbox, lifecycle state, reconciliation and the legacy workflow boundary.  
**Execution boundary:** paper-only. No broker dispatch or live trading.

## Executive finding

Priority 6 has a substantially implemented and tested PostgreSQL backend core, but is **not fully accepted**. PR #124 connects paper-fill accounting to the transactional outbox; PR #133–#136 add durable accepted/cancel/reject lifecycle, consumer inbox, independent Decimal reconciliation, FX/fee and multi-fill known answers, missing-accounting-fill detection, tenant RLS, and fill/cancel race evidence. The application-level `PaperExecutionWorkflow` still writes to `SQLitePaperLedger`, and correction/reversal plus additional race cases remain. These paths must not be described as one end-to-end production workflow.

**Audit snapshot note:** The findings below describe the source baseline and are updated by the merged implementation evidence listed after the table. PR #133–#136 are now merged; their exact-head required workflows passed, but Priority 6 overall remains open for the blockers below.

## File-by-file findings

| File | Verified responsibility | Finding / gap |
|---|---|---|
| `src/nexora/execution/workflow.py` | Risk Gate, FX evidence checks, signed human approval and submission; records fills through a ledger interface | Constructor requires `SQLitePaperLedger`; successful submission calls `ledger.create_order`. `record_fill` calls `ledger.apply_fill_and_accounting`. This remains a SQLite application path, not the PostgreSQL store. Do not silently swap implementations without an interface and transaction-boundary design. |
| `src/nexora/execution/postgres_store.py` | Authenticated tenant transactions; approval consumption; accepted/cancelled/rejected order lifecycle; account initialization; atomic fill/accounting; audit verification | Accept/cancel/reject are tenant-scoped, idempotent and row-locked; lifecycle events emit to outbox in the same transaction. Replace/correction/reversal commands remain absent. |\n| `src/nexora/execution/postgres_reconciliation.py` | Independent Decimal replay of immutable fills; cash, realized P&L, fees and positions compared to stored PostgreSQL accounting; immutable reconciliation run evidence | Detects cash/position mismatch, FX/fee differences, missing accounting fill/audit evidence and cutoff violations. Short-crossing and correction/reversal accounting remain. |
| `src/nexora/execution/postgres_outbox.py` | Transactional enqueue, claim, lease renew/reclaim, acknowledge, retry/dead-letter, audit linkage and `consume_once` | `consume_once` validates a live lease and atomically commits DB-local handler effects with an immutable tenant-scoped inbox row. External effects are prohibited inside the handler; external delivery remains at-least-once. |
| `src/nexora/execution/orders.py` | Immutable in-memory order state and fill transitions | Uses binary floats and process-local state. It models pending/partial/filled/cancelled/rejected but does not provide persisted cancel/reject commands or durable event identity. It is not the PostgreSQL lifecycle authority. |
| `src/nexora/execution/accounting.py` | Deterministic in-memory weighted-average cash/position calculations | Uses floats and in-memory applied-fill tuples. Documentation explicitly says it is not a tax-lot or broker ledger. It can be a test/reference implementation, not the persisted accounting authority. |
| `src/nexora/execution/sqlite_ledger.py` | SQLite-backed local paper ledger, order/fill/accounting and legacy reconciliation | The current high-level workflow still uses this store. SQLite tests are not PostgreSQL 16 acceptance evidence. |
| `db/postgresql/0001_core.sql` | PostgreSQL order/fill tables, status constraints, immutable fills, RLS and transition trigger | Status values include pending, accepted, partially_filled, filled, cancelled and rejected. Transition trigger permits pending/accepted to terminal states, and partially_filled to partially_filled/filled/cancelled. It does not permit reject after partial fill. This is a sensible conservative boundary but needs explicit lifecycle commands and tests. |
| `db/postgresql/0009_paper_accounting.sql` | PostgreSQL cash/position accounting, immutable fill/accounting audit, hash-chain verification and atomic fill function | Accounting updates and audit are transactional. `verify_paper_accounting_audit` checks hash linkage and that fills are accounted, but it does not independently recompute expected cash and positions from source fill facts and compare them to the stored balances. |
| `db/postgresql/0013_transactional_outbox.sql` | Tenant-RLS outbox/audit and SECURITY DEFINER trigger that emits `paper.fill.recorded` after fill insertion | PR #124 makes fill/accounting/outbox atomic. The file header says “migration 0010” although the filename and ordered migration sequence are 0013. It is checksum-verified; do not edit it in place. |\n| `db/postgresql/0014_paper_lifecycle_reconciliation.sql` | Append-only lifecycle events, immutable reconciliation runs, tenant-scoped outbox inbox and lifecycle-to-outbox trigger | Creates tenant-isolated evidence; runtime grants must be provisioned by deployment/IaC. |\n| `db/postgresql/0015_paper_order_acceptance_event.sql` | Extends lifecycle event type to include `accepted` | Preserves prior migration checksums and supports pending → accepted → partial/filled/cancelled/rejected. |
| `tests/test_postgres_integration.py` | Real PostgreSQL tests for RLS, approvals, lifecycle, fill/accounting, reconciliation and recovery | Current suite covers accepted/cancel/reject, partial/full fills, fill/cancel race with independent connections, weighted-average/realized-P&L, non-identity FX/fees, cash mismatch, missing accounting fill, immutable evidence and tenant isolation. Fill/reject race and short-crossing remain. |
| `tests/test_postgres_outbox.py` | PostgreSQL 16 outbox idempotency/conflict, independent-connection claims, process crash/reclaim, lease renewal, RLS, hash-chain and consumer-inbox replay tests | Consumer replay after commit-before-ack is tested with a DB-local side effect; external side effects remain outside this guarantee. |
| `docs/PHASE6_PAPER_EXECUTION_RECONCILIATION_PLAN.md` | Phase 6 scope and PR #124 evidence | Correctly lists the main remaining gaps; this audit adds the SQLite/PostgreSQL split and a concrete acceptance matrix. |

## Priority 6 implementation sequence

1. **Close the persistence boundary:** define one PostgreSQL-backed application service contract for order admission, fill recording, order lifecycle and reconciliation. Preserve the existing SQLite workflow only as an explicitly named local/test adapter until migration is verified. Do not allow silent fallback from PostgreSQL to SQLite.
2. **Durable lifecycle commands:** add tenant-scoped, idempotent cancel and reject operations. A cancellation after partial fill must preserve already-accounted fills and cancel only the unfilled remainder. Reject must be disallowed after any fill unless a separately reviewed correction event is introduced. Record immutable actor, reason, event time, idempotency key and decision digest.
3. **Correction/reversal model:** never update or delete an immutable fill. Corrections must be new, linked compensating events with original-fill reference, reason, actor, approval evidence and deterministic accounting reversal/replacement. Reject ambiguous or unlinked corrections.
4. **Consumer idempotency:** add a durable consumer inbox/deduplication key scoped by tenant and consumer. A repeated event must return the original result; same identity with different payload must fail. Model crash after side effect but before outbox acknowledgement and prove replay is safe.
5. **Independent reconciliation:** recompute expected cash and positions from immutable fill facts using a separately structured reference calculation; compare with PostgreSQL stored accounting state at a declared cutoff. Persist immutable run metadata, input digest, expected/observed values, tolerances, break codes and resolution links. Missing, extra, duplicate, stale, out-of-order or unexplained differences must fail closed.
6. **Real PostgreSQL 16 tests:** use independent connections and runtime roles; test partial fills, cancel/reject races, duplicate/conflicting fills, overfill, late events, reversal, consumer crash/replay, reconciliation breaks, rounding and multi-currency/fees/multipliers.
7. **Exact-head CI and review:** all required workflows must pass on the exact PR head; document migrations, rollback/forward-fix, runbooks and independent Security/Operations review. No broker integration.

## Required acceptance matrix

| Area | Required executable evidence |
|---|---|
| Order lifecycle | pending → partial → filled; pending/accepted → cancelled/rejected; partial → cancelled; invalid transitions rejected |
| Fill identity | exact duplicate idempotent; same fill ID with changed payload rejected; provider reference unique per tenant |
| Quantity | multiple partial fills sum exactly to order quantity; overfill rejected; no fill after terminal status |
| Time | timezone-aware event times; future and out-of-order fills rejected or quarantined by explicit policy |
| Cancellation | unfilled remainder cancelled; already executed quantity and accounting remain unchanged; duplicate cancellation idempotent |
| Rejection | no fill exists; approval/order transition is atomic and audited |
| Corrections | append-only compensating events; original fill preserved; reversal and replacement linked and idempotent |
| Accounting | cash, fees, realized P&L, position quantity and weighted cost independently recomputed |
| Reconciliation | exact match; rounding tolerance; missing/extra fill; cash/position mismatch; duplicate event; FX/fee/multiplier discrepancy; unresolved break blocks acceptance |
| Outbox consumer | at-least-once replay, durable inbox, duplicate delivery, conflicting payload, dead-letter and re-drive |
| Security | runtime NOBYPASSRLS, tenant isolation, immutable lifecycle/reconciliation audit, least privilege |
| Recovery | process termination before/after side effect and before acknowledgement; restart/replay produces no duplicate accounting effect |

## Current decision and boundaries

- Priority 6 PostgreSQL backend core is **accepted** for the defined paper-execution and reconciliation scope after PR #138. Application workflow/approval/kill-switch integration is Priority 7. Linked correction/reversal remains a separately gated accounting extension and must use append-only compensating events.
- No independent broker/custodian position source is connected. For the paper-only stage, reconciliation is against independently recomputed internal expected state and clearly labeled simulated records; it must not be represented as broker reconciliation.
- Synthetic data may test correctness only. It is not real-market or operational evidence.
- No paid data/API is required for this engineering work. Any external free data must have documented rights before use.
- No broker dispatch, live trading, or exactly-once external delivery is claimed.


## Post-merge evidence update — 2026-12-09

- PR #133: migration 0014, accept/cancel/reject lifecycle evidence, lifecycle outbox, consumer inbox and Decimal reconciliation.
- PR #134: multiple-fill known-answer and independent-connection fill/cancel race.
- PR #135: non-identity FX/fees, missing accounting-fill detection, and tenant RLS for lifecycle/reconciliation records.
- PR #136: accepted-order state and migration 0015.
- PR #138: short-to-long crossing, position-only break, fill/reject race and concurrent lifecycle idempotency/conflict tests.
- All six required workflows passed on PR #138 exact head. PostgreSQL integration showed 67 passing dots; PostgreSQL 16 outbox tests showed 9 passing dots.
