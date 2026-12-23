# Recovery / Fault Injection — Measured Evidence Plan

**Date:** 2026-12-23  
**Base:** `main` at `69d79f8e73e7eb3cc96067fbe6392926dac32fc1`  
**Branch:** `feature/recovery-fault-injection-metrics-2026-12-23`

## Scope

Instrument the existing PostgreSQL 16 Outbox/Inbox and connection-pool integration tests. Do not replace real database tests with synthetic benchmark loops and do not invent performance targets.

## Required measurements

1. **Throughput:** successfully acknowledged benchmark events divided by the summed duration of the capacity-matrix and concurrent producer/consumer soak test calls. The denominator intentionally includes setup and assertions and is therefore a conservative whole-test throughput measure.
2. **Latency:** event claim-to-ACK latency and instrumented operation latency, each with sample count and P50/P95/P99. Use monotonic time.
3. **Errors:** unexpected operational exceptions / instrumented operations; expected negative-path outcomes are whitelisted by exact exception type and exact test case; pytest test failures and test-failure rate are reported separately.
4. **Pool wait:** ConnectionPool checkout wait sample count, P50/P95/P99/max and PoolTimeout count.
5. **Recovery counters:** retries accepted back to pending, lease takeovers observed through attempts greater than one, Inbox replays, Outbox enqueue idempotency suppressions and Inbox duplicate suppressions.
6. **Evidence:** JSON, Markdown summary, detached SHA-256 file, CI validation and downloadable artifact.

## Measurement boundaries

- The observed worker matrix must include actual test executions at 8, 16 and 32 workers.
- The current ten-minute soak remains enabled; it is not represented as a multi-hour soak.
- Only explicitly asserted negative-path exceptions are classified as expected, using an exact exception-type/test-case allowlist. Broad test-name heuristics are prohibited; an unknown exception or an exception from an unlisted test remains an unexpected operational error.
- Production RPO/RTO, production throughput and off-site immutable backup remain NOT MEASURED / BLOCKED.
- No performance acceptance threshold is invented. First establish a reproducible baseline, then approve any SLO separately.

## Existing correctness coverage retained

The existing PostgreSQL 16 suite continues to cover claim/consume/ACK/commit crash boundaries, lease expiry and fencing, worker reconnect, pool exhaustion/recovery, retry/dead-letter, tenant isolation, replay and duplicate financial-effect prevention. This branch adds instrumentation and artifact validation; it does not weaken those assertions.

## Exit criteria

- Exact PR-head PostgreSQL 16 Integration passes.
- JSON and Markdown artifacts are present and schema-validated.
- Detached SHA-256 verifies against the exact JSON bytes.
- Throughput, event latency, pool wait and 8/16/32 worker observations are non-empty.
- Test failures are zero.
- Final PR diff and all required exact-head CI workflows pass before merge.


## Classification correction — 2026-12-23

The first diagnostic artifact exposed ten expected negative-path exceptions that the earlier broad classifier labelled as unexpected: one idempotency conflict, three handler/backoff `RuntimeError` outcomes, one worker-scope `PermissionError`, and five `PermanentEventError` outcomes for quarantine/cross-tenant forgery. The revised schema v2 uses exact exception-type and test-case pairs, records exception/test/thread diagnostics, and makes CI fail if any unclassified operational error remains. This is a measurement-classification correction only; it does not suppress pytest failures or alter application behavior.
