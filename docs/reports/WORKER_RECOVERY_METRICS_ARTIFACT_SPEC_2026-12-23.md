# Worker Recovery Metrics — Artifact Contract (2026-12-23)

- Status: Proposed implementation in the Recovery/Fault Injection PR.
- Environment: Ephemeral PostgreSQL 16 CI only.
- No production traffic, credentials, or live execution.

## What is measured

The PostgreSQL 16 integration suite emits one JSON artifact containing four run records:

1. **16-worker tenant-context soak** — configured for 600 seconds in CI. Records context operations/second, pool checkout wait, transaction latency, P50/P95/P99, pool statistics, backend count, and worker errors.
2. **8-worker outbox capacity run** — real PostgreSQL claim/consume/ACK processing across four tenants.
3. **16-worker outbox capacity run** — same contract at a larger connection-pool capacity.
4. **32-worker outbox capacity run** — same contract at the highest current CI capacity.

Each capacity run records:
- expected and completed events;
- delivered events per second;
- end-to-end event latency P50/P95/P99;
- pool checkout wait P50/P95/P99;
- claim latency P50/P95/P99;
- consume-plus-ACK latency P50/P95/P99;
- operation attempts, worker-task errors, and error rate with an explicit denominator (failed worker tasks divided by attempted operations);
- pool counters, PostgreSQL version, commit SHA and workflow run ID;
- duplicate financial effects and tenant-scoped outbox/inbox/audit invariant counts.

The capacity tests require every expected event to be delivered exactly once and every consumer probe to have one applied effect. Any worker error, missing event, duplicate effect, or non-zero error rate fails the test.

## Artifact integrity

The workflow writes `artifacts/worker-recovery-metrics.json`, validates it as JSON, creates a SHA-256 sidecar, and uploads both files as a GitHub Actions artifact with a bounded retention period. The artifact is evidence for the exact tested commit; it is not a production benchmark.

## Existing fault-injection coverage retained

The existing PostgreSQL outbox suite continues to exercise:
- worker/process termination around claim and transaction commit boundaries;
- consumer-side commit/replay and acknowledgement recovery;
- lease expiry, takeover and stale-worker fencing;
- pool exhaustion, bounded timeout and checkout recovery;
- tenant isolation and cross-tenant event rejection;
- idempotent Paper event replay without repeated financial effects.

The metrics work must not weaken or replace these correctness tests.

## Interpretation limits

- Throughput and latency are measured on ephemeral GitHub-hosted PostgreSQL 16 and must not be presented as production capacity guarantees.
- The 16-worker tenant-context soak is not a market-data or trade-execution benchmark.
- The 8/16/32 runs are finite outbox capacity tests; they are not multi-hour production soak tests.
- Synthetic recovery markers and local restore timings remain distinct from production RPO/RTO.
- Independent restore witness, remote IAM/KMS separation, off-host audit anchoring and human Security/Risk/Database approvals remain separate acceptance gates.
