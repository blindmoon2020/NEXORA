# NEXORA Worker Soak and Disaster-Recovery Evidence — 2026-12-20

## Scope and evidence policy

This report separates completed CI evidence from work that still requires an independently controlled Staging environment. It does not declare production readiness or 99% completion.

## PostgreSQL 16 Integration #787 — completed

- Repository: `blindmoon2020/NEXORA`
- Main commit: `480a570c5986f1bd67e837a14bfb9e18abb4f156`
- Workflow run: [#787](https://github.com/blindmoon2020/NEXORA/actions/runs/50631772203)
- Job: `postgres16`, job ID `156231947298`
- PostgreSQL: 16.16
- Result: success; the step `Run PostgreSQL 16 outbox integration tests (10-minute worker pool soak)` completed successfully.
- All six push-triggered workflows for this main commit completed successfully.

The 10-minute soak uses 16 threads and a pool configured for 8–16 connections. The suite also contains PostgreSQL tests for worker capacity at 8, 16 and 32; pool exhaustion and reuse; stale-lease fencing after expiry and re-claim; process termination and lease recovery; SIGKILL after consumer commit but before acknowledgement; SIGKILL after acknowledgement SQL but before commit; and uncommitted outbox rollback.

The pytest step for that earlier 10-minute run did not emit structured throughput/P95/P99/error-rate metrics, so no such values are inferred from its green check.

## Two-hour measured PostgreSQL 16 worker soak — PASS

- Pull request: [#317](https://github.com/blindmoon2020/NEXORA/pull/317)
- Tested head SHA: `1882b2a27a582fe9b7f9a0e7b6192b4f7c13c7ff`
- Merge-test SHA: `78009bf8b9ce49c7fa2e90d7b5f588e8500feb17`
- Workflow run (pull_request): [50635750389](https://github.com/blindmoon2020/NEXORA/actions/runs/50635750389)
- Job ID: `156244479867`
- Started: `2026-12-20T14:12:06Z`
- Completed: `2026-12-20T16:12:43Z`
- PostgreSQL service: `postgres:16`
- Python: 3.12.16
- Configured and measured duration: 7,200 seconds (2 hours)
- Result: SUCCESS; the soak step and artifact upload both completed successfully.

### Independently inspected artifact

Artifact `nexora-worker-soak-metrics`, ID `17375531366`, SHA-256 `da9475a92f6a17f26d2e58ed731ade43840e280e71e26befa66ea3e953213a78`. The ZIP was downloaded and its `worker-soak-metrics.json` extracted and inspected. Its values match the metrics line printed by the successful test job.

| Metric | Measured result |
|---|---:|
| Duration | 7,200 seconds |
| Worker threads | 16 |
| Pool min / max | 8 / 16 |
| Successful operations | 3,811,480 |
| Failed operations | 0 |
| Error rate | 0.0 |
| Throughput | 529.372 operations/second |
| P95 latency | 39.050 ms |
| P99 latency | 43.371 ms |
| Maximum sampled latency | 85.981 ms |
| Unique PostgreSQL backend PIDs observed | 48 |
| Pool size at completion | 16 |
| Available connections at completion | 16 |
| Requests waiting at completion | 0 |
| Connection errors | 0 |

Acceptance assertions passed: zero operation errors; at least four distinct backend PIDs; pool size did not exceed 16; no pool connection errors; no queued waiters remained; and all pool connections were available after the worker threads completed.

Two additional runs were created by the original push plus pull_request triggers. Both also completed successfully on the same tested head SHA (run IDs `50635741624` and `50635692399`). They are duplicate executions, not additional independent acceptance criteria. The PR-triggered run above is the designated artifact reviewed for this report.

### Interpretation and limitations

This is a successful two-hour, 16-worker sustained PostgreSQL 16 pool test under the GitHub-hosted CI environment. It validates the tested code path and its recorded metrics; it is not evidence of production capacity, availability, disaster recovery, or end-to-end external exactly-once delivery. P95/P99 use the test's implemented sorted-sample percentile calculation.

## Lease Fencing and Crash/Replay

Existing tests in `tests/test_postgres_outbox.py` cover:
- expiry and re-claim by a second worker, with a different lease token;
- rejection of stale-worker renew, acknowledge, reject and consume operations;
- connection termination and worker restart recovery;
- worker death after consumer transaction commit but before acknowledgement, with inbox idempotency preventing a duplicate database effect;
- worker death after acknowledgement SQL but before commit, proving the acknowledgement and audit row roll back and can be recovered;
- process death before outbox insert commit, proving no visible event remains.

These are software-level PostgreSQL integration tests. They do not prove exactly-once behavior for an external broker, custodian, bank, or payment rail.

## Connection Pool

Existing tests cover real PostgreSQL pool competition at capacities 8, 16 and 32, bounded exhaustion at a pool size of two, and successful checkout after both held connections are returned. The sustained pool test checks tenant-context reset and pool-size bounds. The two-hour test adds operation-level latency/throughput/error metrics and verifies pool availability after worker completion.

## Backup / Restore and WAL / PITR — completed CI drills

Evidence from [NEXORA PostgreSQL Integration run #1666](https://github.com/blindmoon2020/NEXORA/actions/runs/50631771679), job `156231986017`, on the same main commit:

### Logical backup/restore
- PostgreSQL 16.16
- custom `pg_dump` archive: 1,894 bytes
- backup duration: 0.082498 seconds
- restore duration: 0.063277 seconds
- restored synthetic rows: 1
- simulated RPO window: 0.135847 seconds
- post-backup committed marker excluded: true
- restore validation: passed

### Physical backup and WAL/PITR
- base backup: 40,401,472 bytes
- WAL segments archived: 4
- backup manifest verification: passed
- source setup + base backup: 1.573269 seconds
- recovery start to queryable promotion: 0.618630 seconds
- restored markers: A and B; post-target marker C excluded
- promotion: passed

These are measured disposable CI synthetic-database results. The simulated RPO and recovery-to-query time are not production RPO/RTO commitments or representative-volume guarantees.

## External operational gates still open

1. Independent restore witness in a separate administrative trust domain.
2. Real off-site encrypted immutable storage and provider durability receipts.
3. Production KMS/HSM custody, key rotation/revocation and IAM evidence.
4. Persistent Staging restore target and representative data volumes.
5. Host/storage/regional fault tests and independent Security/Risk/Database sign-off.
6. Approved and monitored RPO/RTO objectives.

## Final status

- PostgreSQL 16 Integration #787: PASS.
- Six post-merge main workflows: PASS.
- Existing Lease Fencing / Crash-Replay / Pool tests: included in the passing PostgreSQL 16 suite.
- Two-hour measured Worker Soak on PR #317: PASS; metrics artifact downloaded and inspected.
- Duplicate Soak executions from the original triggers: both PASS; redundant trigger removed from the workflow definition in the follow-up commit.
- CI Backup/Restore and WAL/PITR drills: PASS with the synthetic measurements above.
- Independent production-like restore and approved operational RPO/RTO: NOT YET ACCEPTED.
