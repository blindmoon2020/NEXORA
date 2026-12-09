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


See [Priority 6 File-Level Audit](PRIORITY6_FILE_LEVEL_AUDIT_2026-12-09.md) for the source-by-source baseline and acceptance matrix.

## Priority 6 implementation candidate — PR #133

The dedicated implementation branch adds the following candidate scope, pending exact-head CI and PostgreSQL 16 verification:

1. Migration 0014 adds append-only tenant-scoped lifecycle events, immutable reconciliation runs and a tenant-scoped consumer inbox.
2. PostgreSQL order-store methods add idempotent cancel/reject transitions. A partial fill may be cancelled only for its remaining quantity; rejection is limited to unfilled pending/accepted orders. Lifecycle events are emitted to the transactional outbox in the same transaction.
3. `PostgresPaperReconciliation` independently replays immutable fill facts with Decimal arithmetic and compares expected cash, realized P&L, fees and positions to stored PostgreSQL accounting state. It persists a digest-bound immutable reconciliation run and explicit break codes.
4. `consume_once` requires a live lease and serializes a tenant/consumer/event key. The handler's database-local writes and inbox record share one transaction, so replay after commit-before-ack does not repeat the database effect. External side effects are prohibited inside the handler.
5. PostgreSQL integration tests cover partial-fill cancellation, reject, lifecycle idempotency, append-only evidence, reconciliation match/break and consumer replay after worker restart.

### Verified implementation evidence — 2026-12-09

- PR #133 merged migration 0014, append-only tenant-scoped lifecycle events, idempotent cancel/reject, transactional lifecycle outbox events, immutable reconciliation runs, consumer inbox and independent Decimal replay.
- PR #134 merged known-answer multiple-fill accounting and independent-connection fill/cancel race tests.
- PR #135 merged non-identity FX/fee reconciliation, detection of a fill without accounting/audit evidence, and tenant isolation tests for lifecycle/reconciliation records.
- PR #136 merged explicit pending → accepted → partial/filled/cancelled/rejected transitions through migration 0015 and an idempotent accepted-order command.
- PR #136 exact-head CI: all six required workflows succeeded. The full PostgreSQL integration command displayed 62 passing dots; the PostgreSQL 16 outbox command displayed 9 passing dots.
- The accepted event and cancellation/rejection events are emitted to the outbox in the same PostgreSQL transaction as the state transition. Outbox delivery remains at-least-once; database-local consumer effects are protected by the durable inbox.

### Priority 6 backend-core acceptance decision — 2026-12-09

**ACCEPTED for the PostgreSQL paper-execution backend and reconciliation scope.** This is not a production-readiness or live-trading approval.

- PR #133: durable accepted/cancel/reject lifecycle, same-transaction lifecycle outbox, consumer inbox and independent Decimal reconciliation.
- PR #134: multi-fill weighted-average/realized-P&L known answer and independent-connection fill/cancel race.
- PR #135: non-identity FX/fee reconciliation, missing accounting record detection and tenant RLS.
- PR #136: explicit pending → accepted → partial/filled/cancelled/rejected lifecycle via migration 0015.
- PR #138: short-to-long crossing, position-only break, fill/reject race, concurrent same-key/same-payload idempotency and conflicting-payload rejection.
- PR #138 exact-head CI: all six required workflows succeeded. Full PostgreSQL integration displayed 67 passing dots; PostgreSQL 16 outbox suite displayed 9 passing dots.
- Fill/accounting/outbox and lifecycle/outbox writes are atomic. Consumer database-local side effects are idempotent across crash-before-ack replay. External delivery remains at-least-once.

### Boundaries and follow-up work

- The high-level `PaperExecutionWorkflow` still uses `SQLitePaperLedger`. Its production application orchestration, signed approval persistence/consumption and durable kill-switch integration are Priority 7 work, now started after this backend-core acceptance.
- Linked correction/reversal is not part of this accepted backend-core scope. Original fills remain immutable; any future correction must be a new, approved, linked compensating event with a reproducible accounting effect. No UPDATE/DELETE of fills.
- No broker/custodian integration, broker dispatch, or live trading is enabled. No exactly-once external delivery is claimed.
- Priority 4 remains a parallel NOT ACCEPTED validation track; Priority 8 operational/security acceptance remains later.
