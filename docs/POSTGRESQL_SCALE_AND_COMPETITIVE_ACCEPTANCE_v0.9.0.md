# NEXORA — PostgreSQL Scale & Data Architecture

## Decision
PostgreSQL is the target transactional database for multi-tenant production workloads. SQLite remains a local-development, deterministic test and single-node prototype adapter; it is not the scale-out production database.

## Why PostgreSQL
- MVCC and concurrent readers/writers with transactional consistency.
- Composite tenant keys and Row-Level Security (RLS) as defense in depth.
- B-tree, GIN and BRIN indexing; JSONB for bounded metadata, not as a substitute for relational constraints.
- Partitioning for high-volume time-series observations and operational retention.
- Constraints, transactions, advisory locks and optimistic version checks for ledger/risk workflows.
- Mature replication, point-in-time recovery, monitoring and managed or self-hosted deployment options.

## Initial relational model
Migration `db/postgresql/0001_core.sql` defines tenants, memberships, canonical instruments, partitioned market observations, portfolios, positions and append-only audit events. Tenant-owned tables enforce RLS using a transaction-local `nexora.tenant_id` set only by trusted server-side authentication code. Missing tenant context returns no tenant rows / rejects writes. Never trust a client-supplied tenant id.

## Performance and scale rules
1. Use connection pooling (PgBouncer or managed equivalent) with bounded pool sizes and transaction pooling compatibility tested before deployment.
2. Keep transactions short; never hold DB transactions open across network/model calls.
3. Use parameterized SQL only; prohibit string-concatenated query construction.
4. Paginate with stable keyset cursors, not large OFFSET scans.
5. Index measured query patterns; verify with EXPLAIN (ANALYZE, BUFFERS) on representative data.
6. Partition time-series tables by event/observation time; create future partitions automatically and alert on default-partition growth.
7. Use numeric types for money/quantity; define currency, precision, rounding and FX provenance explicitly.
8. Enforce idempotency keys and unique constraints for order/fill/approval events.
9. Use optimistic concurrency/version columns for portfolio and risk-state writes.
10. Separate OLTP from analytics: use read replicas/columnar warehouse only after measured need; never run unbounded analytics on the transactional primary.
11. Apply tenant quotas, statement timeouts, work_mem limits, query budgets and per-tenant workload monitoring.
12. Backups must be encrypted, tested by restore drills and protected by independent credentials.

## Security / operations gates
- Create a non-owner runtime role with least privilege and no BYPASSRLS; table owner and migration role are separate.
- Apply grants only after review; no credentials in repository.
- Set `SET LOCAL nexora.tenant_id = '<verified-uuid>'` inside each transaction after token verification and server-side membership lookup.
- Verify RLS with positive and cross-tenant negative integration tests using the real runtime role, not a superuser.
- Add TLS, secret rotation, audit export, PITR, replica lag alerts and connection exhaustion alarms.
- The migration is a reviewed starting point, not production deployment. It has not been executed against a live PostgreSQL server in this repository workflow.

## Seven workstreams: competitor-led acceptance
Each workstream is benchmarked against relevant institutional portfolio, data, risk, execution, AI and wealth platforms. Competitor capabilities are treated as hypotheses until verified from product documentation, independent reviews and customer interviews. NEXORA should adopt proven strengths and address validated gaps without copying unsafe or legally restricted features.

| Workstream | Differentiation acceptance evidence |
|---|---|
| Security | Independent tenant-isolation, egress, key-management and penetration tests; auditable access decisions |
| Data | Licensed source coverage, lineage, freshness, conflict resolution, corporate actions and entitlement checks |
| Quant/Portfolio | Reproducible point-in-time research, realistic costs, stress/liquidity and independent replication |
| AI | Model evaluation, disagreement, correlated-evidence controls, privacy, prompt-injection defense and transparent uncertainty |
| Execution | Atomic approval/order/fill accounting, idempotency, reconciliation and paper-first controls |
| Web/API | Fast accessible multilingual UX, stable APIs, SLOs, rate limits and tested tenant authorization |
| Pilot | Design-partner validation, legal/data approvals, independent signoff, incident and restore drills |

## Completion measurement
A 98% score is not assigned by subjective estimate. Each workstream requires a weighted evidence checklist, reproducible tests, independent review and closure of critical blockers. Any unresolved critical security, legal, data-rights or live-execution gate prevents a 98% or production-ready designation.
