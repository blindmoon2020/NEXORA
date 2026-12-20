# Worker Pool Soak and Capacity Acceptance

**Branch:** `test/worker-soak-pool-fencing-2026-12`  
**Scope:** PostgreSQL 16 integration tests for pool capacities 8/16/32, pool exhaustion/recovery, and a 12-second concurrent producer/consumer soak.

## Test design

1. **Capacity matrix (8, 16, 32):** four isolated synthetic tenants, real `psycopg_pool.ConnectionPool`, concurrent worker threads, durable Outbox claims, Inbox idempotency, database-local effect rows, acknowledgements, and per-tenant Audit transition counts.
2. **Pool exhaustion:** occupy all eight physical pool checkouts, require a bounded ninth checkout to raise `PoolTimeout`, return all checkouts, and verify a subsequent checkout succeeds.
3. **Sustained soak:** one producer and seven consumers share an eight-connection pool for 12 seconds. The producer continuously enqueues synthetic events across four tenants; consumers claim, apply, and acknowledge. The test verifies complete delivery, no duplicate handling, Inbox cardinality, and one database-local effect per event.
4. **Existing safety regression coverage:** the PostgreSQL suite already includes stale-lease fencing across renew/ack/reject/consume, SIGKILL around transaction commit boundaries, connection termination, PostgreSQL service restart recovery, cross-tenant source-reference forgery, and Paper event replay.

## Evidence status

The tests and this report are committed to this branch. They are **not accepted** until the exact PR head completes the PostgreSQL 16 integration workflow and all required repository checks. The measured CI result, test count, duration, and any failures must be recorded after the run.

## Boundaries

- Synthetic data only; no customer records, broker credentials, production secrets, paid services, or live trading.
- The 12-second soak is a deterministic CI regression/stability check, not a multi-hour production soak.
- Pool capacities test application-level concurrent PostgreSQL sessions; they do not prove host/network/cloud failure tolerance.
- Lease fencing and fault-injection tests remain scoped to database-local state and do not establish exactly-once behavior for external systems.
- This report is not a platform-wide 99% acceptance or Production Readiness certification.
