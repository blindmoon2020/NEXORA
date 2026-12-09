# Priority 6 — Paper Execution & Reconciliation

**Status:** implementation in progress on `phase6/postgres-paper-fill-outbox-integration`.  
**Execution mode:** paper-only. No broker adapter or live order dispatch is enabled.

## Existing verified foundations

- `PostgresPaperOrderStore.create_approved_order()` consumes a one-time approval and inserts a paper order inside one authenticated tenant transaction.
- `PostgresPaperOrderStore.record_paper_fill_and_accounting()` invokes `nexora.record_paper_fill_and_accounting`, a SECURITY DEFINER PostgreSQL function that updates the paper fill, positions, cash, realized P&L, fees, accounting audit chain and order status atomically.
- PostgreSQL integration tests already cover atomic accounting, overfill rollback, immutable accounting audit and concurrent duplicate fill idempotency.
- Priority 5 provides the worker outbox API, lease/renew/reclaim logic, tenant RLS and append-only outbox audit.

## Gap identified and implementation in this branch

The existing PostgreSQL paper fill/accounting function did not publish a durable outbox event. The previous outbox schema also lived outside the versioned migration directory and used a text tenant key, while NEXORA's PostgreSQL tenant identity is UUID-based.

This branch addresses both issues:
1. Adds versioned migration `db/postgresql/0013_transactional_outbox.sql`, consumed by the existing ordered migration runner and integration-test fixture.
2. Uses UUID tenant identity with forced RLS policies matching the established `nexora.tenant_id` context.
3. Adds an AFTER INSERT trigger on `nexora.paper_fills`. The trigger runs as the constrained `nexora_paper_execution_owner` and inserts `paper.fill.recorded` into the outbox in the same PostgreSQL transaction as the fill/accounting function.
4. An outbox insert failure therefore aborts the same transaction and rolls back fill, accounting state, position, order status and accounting audit together.
5. The integration regression asserts concurrent duplicate paper-fill submission produces one fill, one accounting effect and exactly one outbox event with a matching payload digest.
6. Replaces the unversioned outbox SQL artifact with the versioned migration.

## Required validation

- Apply the complete ordered migration set through `db/postgresql/*.sql` on PostgreSQL 16.
- Verify paper fill + accounting + outbox atomicity, including rollback on a conflicting outbox identity.
- Verify concurrent duplicate fill creates one durable event.
- Verify tenant RLS under `nexora_runtime_test` and constrained SECURITY DEFINER owner.
- Verify outbox claim/lease/recovery, audit hash chain and process crash tests.
- Run all six required workflows on the exact PR head.

## Remaining Priority 6 scope

- Reconciliation against independently sourced expected/observed positions and cash.
- Partial fill, cancel, reject, correction/reversal and late execution event handling.
- Durable consumer idempotency and dead-letter/replay operations.
- End-to-end restart and reconciliation after worker interruption.
- No live broker integration until separate approval and validation.


## 7. Merged atomic outbox integration — PR #124

- Merge commit: `bbbe138a614d7734ead33e1bc8a62b0fbad8d9e6`.
- Exact tested head: `274fbba6f542c8902354389c79ec92ed645c17a9`.
- Versioned migration: `db/postgresql/0013_transactional_outbox.sql`; the previous unversioned migration artifact was removed.
- PostgreSQL 16.16 outbox integration suite: **8 tests passed**.
- NEXORA CI: **833 passed, 54 skipped**.
- NEXORA PostgreSQL Integration, Security Checks, Browser E2E and OIDC/JWT Verification all succeeded on the exact PR head.
- Existing `nexora.record_paper_fill_and_accounting` inserts into `nexora.paper_fills`; the new constrained SECURITY DEFINER trigger creates `paper.fill.recorded` in the same transaction. The tenant key is UUID and the outbox/audit tables use forced RLS.
- Regression evidence: concurrent duplicate paper fill produces one outbox event; a conflicting pre-existing outbox event aborts and rolls back the fill transaction.

### Remaining Priority 6 acceptance
1. Reconciliation against independently sourced expected cash/positions and break handling.
2. Partial fills, cancel/reject, correction/reversal and late event behavior.
3. Consumer-side idempotency, retry/dead-letter replay and operational monitoring.
4. Recovery/reconciliation drills across interrupted consumer processing.
5. Independent Quant, Security and Operations review before any production integration.

Paper-only. No broker dispatch or live execution is enabled.


## File-level audit — 2026-12-09

See [Priority 6 File-Level Audit](PRIORITY6_FILE_LEVEL_AUDIT_2026-12-09.md) for verified source findings and the full acceptance matrix. Key additional finding: the application-level `PaperExecutionWorkflow` still uses `SQLitePaperLedger`; the PostgreSQL order/fill store is a separate path. Priority 6 must close this persistence boundary before claiming end-to-end PostgreSQL paper execution. The PostgreSQL store still needs durable cancel/reject and independent reconciliation operations; immutable fill corrections must be represented as linked compensating events, never UPDATE/DELETE.
