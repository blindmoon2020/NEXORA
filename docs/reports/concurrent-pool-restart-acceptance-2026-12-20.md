# Concurrent Tenant Pool and PostgreSQL Restart Acceptance

**Date:** 2026-12-20  
**Repository:** `blindmoon2020/NEXORA`  
**Pull request:** #306 (Draft; not merged)  
**Branch:** `test/concurrent-pool-worker-restart-2026-12`  
**Tested commit:** `860fe746a5b8220e104d9a21e63e82a66f9df1d3`

## Scope

This change adds two PostgreSQL integration tests to `tests/test_postgres_outbox.py`.

1. **Real connection-pool Tenant Isolation**
   - Uses `psycopg_pool.ConnectionPool`, with four physical connections and four concurrent threads.
   - Reuses pool checkouts repeatedly across Tenant A and Tenant B.
   - Requires an empty authenticated Tenant Context at each new transaction.
   - Establishes the requested tenant context and verifies Row-Level Security exposes only that tenant's Outbox row.
   - Records backend PIDs and requires more than one physical backend to be exercised.

2. **Concurrent Worker Recovery after PostgreSQL restart**
   - Creates eight synthetic events across two tenants.
   - Uses four concurrent pool workers to claim and durably commit all leases.
   - Restarts the disposable PostgreSQL 16 service while the pre-restart pool still owns physical sessions.
   - Opens a fresh real connection pool and concurrently reclaims expired leases.
   - Runs `consume_once` with a database-local idempotent effect and acknowledges each event.
   - Verifies Outbox, Inbox, domain-effect probe, and per-tenant Audit hash chain after restart.

## Observed CI evidence

Test command:

```bash
python -m pytest -q -ra tests/test_postgres_outbox.py
```

The PostgreSQL 16 job completed with **48 successful test outcomes** and displayed the full progress line `................................................ [100%]`. No failure or skip report was emitted.

All seven GitHub Actions workflows completed successfully on the tested commit:

| Workflow | Result |
|---|---|
| PostgreSQL 16 Integration | Success |
| NEXORA PostgreSQL Integration | Success |
| NEXORA CI | Success |
| NEXORA Security Checks | Success |
| NEXORA OIDC JWT Verification | Success |
| NEXORA Browser E2E | Success |
| Stage 7 Ephemeral Worker Staging Smoke | Success |

## Recovery invariants verified

For each tenant after PostgreSQL restart:

- Four Outbox events are in `delivered` state.
- Four matching Inbox idempotency records exist for the recovery consumer.
- Each synthetic database-local effect has `applied_count = 1`.
- Twelve Audit rows exist: eight `claimed` transitions and four `delivered` transitions.
- Every Audit hash-chain link is recomputed and validated using hash version 2.

## Evidence boundary and remaining risks

- PostgreSQL 16 ran as a disposable GitHub Actions service container. This is not persistent Staging.
- The restart drill exercises a container-level PostgreSQL service restart and connection loss. It does not simulate host power loss, storage corruption, kernel failure, or cloud-zone outage.
- Pool concurrency is bounded to four threads and four physical connections. It is not a production-scale load or soak test.
- The test validates database-local effects only. External side effects require their own outbox/idempotency design and are not covered here.
- No customer data, broker credentials, production secrets, paid services, or live trading were used.
- This result is evidence for these test paths only; it is not a 99% platform acceptance or Production Readiness certification.

## Decision

The new tests and the seven CI workflows passed on the recorded commit. PR #306 remains Draft and unmerged pending owner review. No paid infrastructure was provisioned.
