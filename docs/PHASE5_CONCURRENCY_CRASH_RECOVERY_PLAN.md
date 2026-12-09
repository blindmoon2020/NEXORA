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


## 6. Execution review update — 2026-12-09

### Verified from the repository
- PR #108 is open and targets `main`; its branch is six commits ahead and zero commits behind the verified main base.
- The added regression module contains three file-backed SQLite tests: concurrent duplicate fill, injected audit-insert failure with rollback/replay, and restart with conflicting duplicate rejection.
- These tests exercise SQLite only. They do not constitute PostgreSQL 16 concurrency evidence, process-kill recovery, outbox delivery, lease reclamation, or backup/restore evidence.
- PR #108's exact head workflow result has not been verified in this review. Do not merge until the exact PR head has all required checks green.

### Implementation status — not yet delivered
- PostgreSQL 16 multi-connection race/fault tests: **open**.
- Transactional outbox schema, repository, dispatcher contract and idempotent consumer: **open**.
- Worker lease claim/renew/expiry/reclaim and dead-worker recovery: **open**.
- Process-level crash/restart and backup/restore drills: **open**.
- Runtime-role RLS concurrency tests and independent Security sign-off: **open**.

### Mandatory next sequence
1. Inspect the existing PostgreSQL execution schema, transaction boundaries, migrations and CI service configuration before designing additions.
2. Implement the outbox and lease state machine in a dedicated Priority 5 branch, with tenant isolation, immutable event identity, payload digest, bounded attempts and quarantine for ambiguous states.
3. Add PostgreSQL 16 integration tests using separate connections/processes; include same-key/same-payload replay, same-key/different-payload conflict, rollback, deadlock/serialization handling, lease expiry/reclaim and worker crash windows.
4. Run tests against PostgreSQL 16 in GitHub Actions on the exact branch head. SQLite tests remain useful regression tests but cannot substitute for PostgreSQL evidence.
5. Close Priority 5 only after exact-head CI, restore evidence, RLS/runtime-role checks and independent Engineering/Security review.

### Safety and reporting rule
Paper execution only. Do not enable broker dispatch. Do not claim exactly-once delivery across external systems; use at-least-once delivery plus idempotent consumers. Do not report a percentage or acceptance state without recorded test and review evidence.


## 7. PostgreSQL outbox/lease implementation — submitted for exact-head CI

The dedicated follow-up branch `phase5/postgres-outbox-lease-recovery` adds:
- A tenant-scoped transactional outbox API. `enqueue()` must use the same caller-owned PostgreSQL transaction as the domain write; event IDs are idempotent and conflicting payload reuse is rejected.
- Worker claims use `FOR UPDATE SKIP LOCKED`, bounded leases, unique lease tokens, expiry-based reclamation and attempt counters.
- Lease renewal, acknowledgement and retry/dead-letter transitions require the current worker/token and an unexpired lease; stale workers are rejected.
- Append-only outbox audit with a per-tenant serialized SHA-256 hash chain.
- RLS policies on outbox and audit tables; the integration tests execute under a non-superuser, non-BYPASSRLS runtime role.
- A PostgreSQL 16 GitHub Actions service workflow and integration tests for independent-connection claims, atomic rollback, idempotent replay/conflict, lease recovery after worker restart, stale-worker rejection, tenant isolation and audit immutability/hash linkage.

### Evidence boundary
- These changes are committed on the dedicated follow-up branch and await GitHub Actions execution on the exact PR head.
- The current session has not run PostgreSQL locally; no test pass is claimed until the PostgreSQL 16 workflow completes successfully.
- The module provides at-least-once delivery semantics. Consumers must be idempotent; exactly-once delivery to an external system is not claimed.
- This implementation is an isolated outbox foundation. It is not yet wired into every order/fill/accounting domain write, and no broker dispatch is enabled.
- Runtime grants, production migration ownership/rollback, external worker supervision, independent Security review and process-level kill/restore drills remain acceptance items.


## 8. Merged implementation and exact-head evidence — PR #114

- PR #114 merged to main as `2b49c6744061151c9a3f7a7b070e8ef06a1c2aff`.
- Exact tested head: `d64c70197d00eeeca3ae5140849d5606d577c812`.
- PostgreSQL 16.16 integration workflow: **8 tests passed** on a real disposable PostgreSQL 16.16 service.
- NEXORA CI: **833 passed, 54 skipped**.
- NEXORA PostgreSQL Integration, Security Checks, Browser E2E and OIDC/JWT Verification: successful on the exact PR head.
- The first two PostgreSQL test attempts exposed three clock-fixture failures and one savepoint exception-handling failure; fixes were applied and the final exact-head run passed. Earlier failures are retained as development evidence and are not counted as passes.

### Still open before Priority 5 acceptance
1. Integrate `enqueue()` into each actual paper order/fill/accounting domain transaction; current repository has no PostgreSQL execution ledger path wired to it.
2. Add process-level kill tests around durable commit boundaries and verify restart/replay against persisted state, not only connection-close simulation.
3. Add backup/restore and measured RPO/RTO evidence.
4. Add a worker supervisor/runbook, bounded crash-attempt reaper, monitoring and dead-letter operational procedure.
5. Validate grants and RLS under the intended deployed runtime role, including independent Security review.
6. Run full exact-head regression after integration and independent Engineering/Security review.

The current result is a merged, CI-tested PostgreSQL outbox/lease foundation, **not full Phase 5 acceptance**. Delivery semantics remain at-least-once; consumers must be idempotent. No broker or live trading path is enabled.
