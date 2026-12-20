# Worker Pool Capacity, Soak and Resilience Acceptance

**Date:** 2026-12-20  
**Repository:** `blindmoon2020/NEXORA`  
**Pull request:** [#309](https://github.com/blindmoon2020/NEXORA/pull/309) — merged  
**Tested PR head:** `5b46c1c76fe67bb6d5ef2326c7e044a3dda815a9`  
**Merge commit:** `613612d259c18508af413b712d167427362002fe`

## Scope implemented

The PostgreSQL 16 integration suite gained three real database tests:

1. **Worker competition at pool sizes 8, 16 and 32**
   - Four synthetic tenants.
   - 32 events per tenant (128 events per capacity run).
   - One real `psycopg_pool.ConnectionPool` sized to the worker count.
   - Concurrent claims through the production Outbox claim function.
   - Assertions: complete expected event set, no duplicate claims, and multiple distinct PostgreSQL backend PIDs.

2. **Connection-pool exhaustion and recovery**
   - Pool maximum size: two connections.
   - Holds both checkouts and verifies a third checkout raises bounded `PoolTimeout`.
   - Returns both connections and verifies a subsequent checkout succeeds.

3. **Sustained pool reuse / Tenant Context soak**
   - 16 concurrent worker threads.
   - Real PostgreSQL pool with min size 8 and max size 16.
   - 12-second default sustained checkout loop; bounded override `NEXORA_SOAK_SECONDS` is clamped to 5–30 seconds.
   - Two synthetic tenants alternate across threads.
   - Every transaction verifies that no previous authenticated Tenant Context remains before establishing its own context.
   - Checks repeated successful work, backend reuse and pool bounds.

## Existing fencing and fault-injection coverage retained in the same suite

The PostgreSQL 16 integration run also executes existing tests covering:

- `test_stale_worker_is_fenced_from_renew_ack_reject_and_consume`
- `test_postgres_connection_termination_leaves_lease_recoverable`
- `test_z_postgres16_server_restart_recovers_committed_worker_lease`
- `test_sigkill_during_postgres_consumer_transaction_rolls_back_and_worker_recovers`
- `test_sigkill_after_consumer_commit_before_ack_replays_without_duplicate_effect`
- `test_sigkill_after_ack_sql_before_commit_rolls_back_ack_and_audit_then_recovers`
- `test_sigkill_after_outbox_insert_before_commit_leaves_no_visible_event`
- Concurrent audit hash-chain serialization and multi-tenant pool recovery tests.

These verify database transaction and lease boundaries. They do not prove exactly-once behavior for an external broker, custodian, bank, or payment rail.

## CI evidence

### Exact PR head

PostgreSQL 16 command:

```bash
python -m pytest -q -ra tests/test_postgres_outbox.py
```

Observed output on the exact PR head:

```
.......................................................                  [100%]
```

**55 successful test outcomes; no failure reported.**

All seven PR workflows passed on the exact tested head:

| Workflow | Result |
|---|---|
| PostgreSQL 16 Integration | Success |
| NEXORA PostgreSQL Integration | Success |
| NEXORA CI | Success |
| NEXORA Security Checks | Success |
| NEXORA OIDC JWT Verification | Success |
| NEXORA Browser E2E | Success |
| Stage 7 Ephemeral Worker Staging Smoke | Success |

### Post-merge verification on main

Merge commit: `613612d259c18508af413b712d167427362002fe`

All six workflows triggered by the push to `main` completed successfully:

| Workflow | Result |
|---|---|
| PostgreSQL 16 Integration | Success |
| NEXORA PostgreSQL Integration | Success |
| NEXORA CI | Success |
| NEXORA Security Checks | Success |
| NEXORA OIDC JWT Verification | Success |
| Stage 7 Ephemeral Worker Staging Smoke | Success |

The Browser E2E workflow passed on the PR head; it was not among the six workflows triggered by this merge push.

## Evidence boundary / remaining work

- PostgreSQL 16 ran in disposable GitHub Actions service containers. No persistent Staging host or managed database was provisioned.
- The 12-second soak is a bounded regression soak, not a multi-hour/day production soak or capacity certification.
- Pool competition tests use synthetic events and four tenants. They are not a benchmark of production throughput, tail latency, or saturation under real client traffic.
- Existing lease fencing and SIGKILL tests cover the named database boundaries; host power loss, storage corruption, kernel failure, regional outage, and external side-effect recovery remain outside this run.
- Existing Backup/Restore and isolated WAL/PITR drills passed in the post-merge PostgreSQL integration workflow. They remain disposable CI drills, not an independently witnessed production disaster-recovery exercise.
- No customer data, broker credentials, production secrets, paid services, or live trading were used.

## Decision

**Accepted for this scoped engineering test increment.** PR #309 is merged and all exact-head PR checks and post-merge main workflows listed above succeeded.

This result does **not** certify 99% completion of NEXORA, production readiness, an RPO/RTO SLA, or live-execution safety. The next acceptance gate is a longer-duration soak with recorded throughput/latency/error metrics, followed by independent Backup/Restore and disaster-recovery evidence on an explicitly approved persistent Staging environment.


## Follow-up soak duration extension

PR #312 extends the Tenant Context pool soak default from 12 seconds to 300 seconds (five minutes), with an explicit 60–600 second test override range. This is still a bounded CI soak, not a multi-hour/day production soak. The updated duration is accepted only after the exact PR-head PostgreSQL 16 workflow and post-merge main workflows pass.


## Five-minute soak deadlock finding and remediation

The first five-minute CI run exposed a real PostgreSQL deadlock in stale Tenant Context reclamation inside `establish_tenant_context_legacy`. Concurrent transactions selected overlapping completed context rows and attempted to delete them. The failure occurred during the call to `set_tenant`, not during pool checkout.

PR #312 now includes migration `0032_serialize_tenant_context_reclamation.sql`, which changes the bounded cleanup to select candidates in deterministic order with `FOR UPDATE SKIP LOCKED` before deletion. This avoids a global advisory-lock bottleneck while preventing concurrent transactions from claiming the same cleanup rows. **Verification outcome:** the revised PR #312 head 02cbd65f61a08313b4039e89eaaa8d2083abe9cb passed the PostgreSQL 16 Integration workflow. The corresponding merge commit 6b81977cf90ee6758ecfc44c46833db1b1ee4fb4 is the current main head, and all six workflows triggered by its push completed successfully, including PostgreSQL 16 Integration and NEXORA PostgreSQL Integration. The earlier failed run remains documented as a real defect discovery; the revised migration and five-minute soak passed on the updated head.


## Ten-minute CI soak extension

A follow-up CI change sets NEXORA_SOAK_SECONDS=600 for the PostgreSQL 16 integration step. The existing test clamps this value to the supported 60–600 second range, retaining 16 concurrent workers, the 8–16 connection pool and Tenant Context reset assertions. This 10-minute run is pending exact-head CI and must not be treated as accepted until the workflow succeeds. It remains a bounded CI soak, not a multi-hour/day production soak.


## Verified final status after PR #312

- PR #312 exact-head: all seven PR workflows successful, including PostgreSQL 16 Integration and NEXORA PostgreSQL Integration.
- Post-merge main at 6b81977cf90ee6758ecfc44c46833db1b1ee4fb4: all six push-triggered workflows completed successfully.
- The five-minute soak uses 16 concurrent threads and a pool configured for 8–16 connections. This is a bounded CI test, not a long-duration operational soak.
- Migration 0032 is included in the clean-install/repeat migration lifecycle expectation through version 0032.
