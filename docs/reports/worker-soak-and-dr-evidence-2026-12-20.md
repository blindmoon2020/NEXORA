# NEXORA Worker Soak and Disaster-Recovery Evidence — 2026-12-20

## Scope and evidence policy

This report separates completed CI evidence from work that is still running or requires an independently controlled Staging environment. It does not declare production readiness or 99% completion.

## PostgreSQL 16 Integration #787 — completed

- Repository: `blindmoon2020/NEXORA`
- Main commit: `480a570c5986f1bd67e837a14bfb9e18abb4f156`
- Workflow run: [#787](https://github.com/blindmoon2020/NEXORA/actions/runs/50631772203)
- Job: `postgres16`, job ID `156231947298`
- PostgreSQL: 16.16
- Result: success; the step `Run PostgreSQL 16 outbox integration tests (10-minute worker pool soak)` completed successfully.
- All six push-triggered workflows for this main commit completed successfully.

The 10-minute soak uses 16 threads and a pool configured for 8–16 connections. The suite also contains PostgreSQL tests for worker capacity at 8, 16 and 32; pool exhaustion and reuse; stale-lease fencing after expiry and re-claim; process termination and lease recovery; SIGKILL after consumer commit but before acknowledgement; SIGKILL after acknowledgement SQL but before commit; and uncommitted outbox rollback.

The job succeeded. The pytest step does not currently emit a structured throughput/P95/P99/error-rate result for the 10-minute CI run, so no such metrics are inferred from the green check.

## Two-hour soak instrumentation — implementation under review

A dedicated branch `soak/metrics-and-resilience-2026-12-20` adds:
- a two-hour PostgreSQL 16 soak job;
- per-operation latency sampling and P95/P99 calculations;
- successful/failed operation counts, error rate and throughput;
- backend PID count and pool health/leak checks;
- a JSON metrics artifact.

**Acceptance status: pending execution.** The two-hour run must complete and its artifact must be inspected before any measured values are accepted. A configured duration is not evidence that the soak completed.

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

Existing tests cover real PostgreSQL pool competition at capacities 8, 16 and 32, bounded exhaustion at a pool size of two, and successful checkout after both held connections are returned. The sustained pool test checks tenant-context reset and pool-size bounds. The new two-hour test adds explicit operation-level latency/throughput/error metrics and checks that all pool connections are available after worker completion.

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
- Two-hour measured soak: pending execution and artifact review.
- CI Backup/Restore and WAL/PITR drills: PASS with the synthetic measurements above.
- Independent production-like restore and approved operational RPO/RTO: NOT YET ACCEPTED.
