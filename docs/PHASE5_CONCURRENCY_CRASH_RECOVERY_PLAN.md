# Priority 5 — Concurrency and Crash Recovery

**Branch:** `phase5/concurrency-crash-recovery-foundation`  
**Status:** implementation started; first SQLite concurrency/crash regression package added; awaiting CI  
**Execution boundary:** paper ledger only; no broker or live trading.

## 1. Baseline audit

Existing foundations inspected before changes:

- `SQLitePaperLedger` opens independent SQLite connections, uses WAL, foreign keys and `BEGIN IMMEDIATE` for fill/accounting updates.
- Fill application, accounting state, fill records and hash-chained audit evidence are committed in one SQLite transaction.
- Identical duplicate fill IDs with identical payloads return the existing state; conflicting duplicates are rejected.
- PostgreSQL paper order creation consumes approval and inserts the order in one tenant-scoped transaction with `SELECT ... FOR UPDATE` and an idempotency key.
- PostgreSQL fill/accounting work is delegated to a database function intended to persist the fill and accounting effects atomically.
- PostgreSQL Risk State uses row locks, expected versions, atomic snapshot/audit/head writes and immutable audit history.

These are valuable foundations, but existing unit tests and transaction code do not prove crash recovery across all commit boundaries or concurrent multi-process operation against a real PostgreSQL server.

## 2. First executable deliverable

Added `tests/test_phase5_concurrency_crash_recovery.py`:

1. **Concurrent duplicate fill:** two independent ledger instances/connections submit the same fill simultaneously. Exactly one fill, accounting record and audit event must exist.
2. **Injected crash/failure before audit commit:** a SQLite trigger aborts the audit insert after preceding order/fill/accounting writes have been attempted. The whole transaction must roll back. After removing the injected failure, replay must complete exactly once.
3. **Restart and conflicting replay:** reopen the ledger from disk; identical evidence remains durable, while reusing the same fill ID with altered quantity is rejected without mutation.

These are real SQLite file-backed tests, not in-memory mocks. The CI run on the exact branch/PR head is the required execution evidence.

## 3. Remaining Priority 5 engineering work

### P5.1 — Idempotency and concurrent command handling
- Define a canonical request digest for every durable command.
- Enforce unique tenant-scoped idempotency keys at the database layer.
- Distinguish same-key/same-payload replay from same-key/different-payload conflict.
- Test simultaneous insert, duplicate retry, transaction timeout, serialization/deadlock retry and tenant isolation.
- Verify that approval consumption, order creation and idempotency outcome share one atomic transaction.

### P5.2 — Transaction boundaries and outbox
- Map all durable writes across order, approval, fill, accounting, risk state and audit.
- Identify any cross-store operation that cannot be one transaction.
- Where required, introduce a tenant-scoped transactional outbox with immutable event ID, payload hash, attempt count, lease and delivery status.
- Ensure dispatch is at-least-once and consumers are idempotent; never claim exactly-once delivery across external systems.
- No broker dispatch is enabled in this phase.

### P5.3 — Lease and worker recovery
- Claim work using atomic row locks/leases and bounded lease expiry.
- Recover expired in-progress work without duplicating effects.
- Enforce monotonic attempts and immutable event identity.
- Test worker death before dispatch, after dispatch/before acknowledgement, during renewal and after lease expiry.
- Quarantine ambiguous or hash-mismatched records for manual review; fail closed.

### P5.4 — PostgreSQL real integration
- Use PostgreSQL 16 integration workflow and independent connections.
- Run race tests for approval consumption, order idempotency, fills, risk-state version updates and outbox claims.
- Verify forced RLS under the actual non-owner runtime role, not only migration owner.
- Test rollback, connection loss, deadlock/serialization handling and migration upgrade/rollback safety.

### P5.5 — Crash/restart and restore
- Inject failure before and after each durable write and commit boundary.
- Kill/restart worker processes during operations.
- Reconcile persisted order/fill/accounting/risk/audit views after restart.
- Run backup/restore and verify audit chain, row counts, tenant isolation and replay behavior.
- Record RPO/RTO only from measured drills; do not invent targets.

### P5.6 — Independent acceptance
- Deterministic known-answer and property tests.
- Race/replay/fault-injection test report with exact environment and commit.
- Independent engineering/security review.
- No unresolved Critical/High findings.
- All required CI checks green on exact PR head and post-merge main.

## 4. Acceptance criteria

Priority 5 is complete only when:
- simultaneous same-key requests create one durable logical effect;
- conflicting reuse is rejected;
- no partial order/fill/accounting/audit state survives injected rollback;
- process restart and replay produce deterministic reconciled state;
- lease expiry/reclaim cannot double-apply a side effect;
- PostgreSQL race tests run against a real PostgreSQL instance and supported runtime role;
- tenant boundaries and audit integrity hold under concurrency;
- backup/restore evidence is verified;
- independent review and all required CI checks pass.

A successful SQLite test suite alone does not close Priority 5.

## 5. Safety boundary

- Paper execution only.
- No broker credentials, broker adapter activation or live order path.
- Risk Gate and kill switch remain mandatory.
- Unknown or ambiguous recovery state is quarantined and halted, not guessed or automatically replayed.
