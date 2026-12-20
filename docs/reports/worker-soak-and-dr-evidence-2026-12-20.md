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

### Latest designated PR run (current head)

- Pull request: [#317](https://github.com/blindmoon2020/NEXORA/pull/317)
- Tested head SHA: `39c9228245553844363eecf76ffbade056c58a3a`
- Workflow run: [50654692611](https://github.com/blindmoon2020/NEXORA/actions/runs/50654692611)
- Job ID: `156303832783`
- Started: `2026-12-20T17:08:51Z`
- Completed: `2026-12-20T19:09:32Z`
- PostgreSQL service: `postgres:16` (server log reports 16.16)
- Configured and measured duration: 7,200 seconds (2 hours)
- Result: SUCCESS; test step and artifact upload both completed successfully.

The successful test job printed the following structured metrics line. The artifact was uploaded and its metadata/hash verified through the GitHub Actions API. The artifact ZIP contents were not independently downloaded and inspected in this review environment; therefore the values below are verified against the test log, not claimed as independently re-read from the JSON file.

| Metric | Measured result |
|---|---:|
| Duration | 7,200 seconds |
| Worker threads | 16 |
| Pool min / max | 8 / 16 |
| Successful operations | 4,757,993 |
| Failed operations | 0 |
| Error rate | 0.0 |
| Throughput | 660.832 operations/second |
| P95 latency | 31.802 ms |
| P99 latency | 35.722 ms |
| Maximum sampled latency | 138.425 ms |
| Unique PostgreSQL backend PIDs observed | 48 |
| Pool size at completion | 16 |
| Available connections at completion | 16 |
| Requests waiting at completion | 0 |
| Connection errors | 0 |

Acceptance assertions passed in the test job: zero operation errors; at least four distinct backend PIDs; pool size did not exceed 16; no pool connection errors; no queued waiters remained; and all pool connections were available after worker completion.

Artifact metadata:
- Name: `nexora-worker-soak-metrics`
- Artifact ID: `17382448029`
- Size: 460 bytes
- SHA-256: `8bd493daad5b4b353665613dcf873ef138a6544eb0a966d62049fdbdbe23f44b`
- Expiry: `2027-01-19T19:09:28Z`

All nine check runs on the tested head SHA completed successfully: `worker-soak`, `security`, `portfolio-optimizer`, `oidc-verification`, `worker-smoke`, `chromium-e2e`, `postgres-integration`, `test`, and `postgres16`.

### Earlier designated soak run (historical)

The earlier run [50635750389](https://github.com/blindmoon2020/NEXORA/actions/runs/50635750389), job `156244479867`, also completed successfully for 7,200 seconds. Its artifact (ID `17375531366`, SHA-256 `da9475a92f6a17f26d2e58ed731ade43840e280e71e26befa66ea3e953213a78`) was downloaded and inspected during the earlier review. It recorded 3,811,480 successful operations, 0 failures, 529.372 operations/second, P95 39.050 ms, P99 43.371 ms, max latency 85.981 ms, 48 backend PIDs, 16/16 available pool connections, zero waiters and zero connection errors. These are historical metrics and are not substituted for the latest run above.

### Interpretation and limitations

This is a successful two-hour, 16-worker sustained PostgreSQL 16 pool test under GitHub-hosted CI. It validates the tested code path and recorded metrics; it is not evidence of production capacity, availability, disaster recovery, or end-to-end external exactly-once delivery.

P95/P99 use the test's implemented sorted-sample percentile calculation with a floor-based index, not the Nearest-Rank convention. Treat these percentile values as measurements under that implementation, not as interchangeable with other percentile conventions.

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
- Latest two-hour measured Worker Soak on PR #317 (run 50654692611): PASS; metrics verified from the completed test log and artifact metadata verified. Latest artifact JSON contents were not independently inspected in this review environment.
- Duplicate Soak executions from the original triggers: both PASS; redundant trigger removed from the workflow definition in the follow-up commit.
- CI Backup/Restore and WAL/PITR drills: PASS with the synthetic measurements above.
- Independent production-like restore and approved operational RPO/RTO: NOT YET ACCEPTED.
