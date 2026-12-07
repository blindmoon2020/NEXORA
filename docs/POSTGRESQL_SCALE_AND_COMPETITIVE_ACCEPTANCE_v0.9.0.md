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
Migration `db/postgresql/0001_core.sql` defines tenants, memberships, canonical instruments, partitioned market observations, portfolios, positions and append-only audit events. Migration `db/postgresql/0002_data_entitlements.sql` adds tenant-scoped data licensing rights and forced RLS. Tenant-owned tables enforce RLS using a transaction-local `nexora.tenant_id` set only by trusted server-side authentication code. Missing tenant context returns no tenant rows / rejects writes. Never trust a client-supplied tenant id.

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


## Extended OLTP schema coverage
The initial migration also includes:
- Research run hashes and immutable model decision evidence, including model disagreement metadata.
- Versioned risk snapshots.
- Tenant-scoped human approval records with hashed one-time nonce, initiator/approver separation, MFA evidence timestamps and expiry.
- Paper orders with approval linkage and tenant-scoped idempotency keys.
- Paper fills with tenant-scoped uniqueness and immutable fill evidence.
- RLS policies for every tenant-owned table.

The database constraints provide structural defense, not a complete authorization protocol. The service must verify identity and membership before setting tenant context; consume approval and create the corresponding paper order in one database transaction; compare the exact decision hash; reject expired/replayed approvals; and never expose live broker execution. Runtime roles must not own tables, bypass RLS or accept client-controlled tenant context.

The `fetched_at` timestamp must not precede the market observation timestamp. Historical data may be ingested long after observation; no arbitrary 365-day ingestion window is imposed at the schema layer. Freshness acceptance remains a Data Gateway policy, distinct from storage validity.

## Competitor capability assumptions — provisional design inputs
The following are working hypotheses based on visible product positioning and common enterprise platform patterns. They are **not verified findings about every named competitor**. They will guide feature design until customer interviews, product documentation and independent testing validate or reject them.

| Competitor archetype | Assumed strengths to adopt | Assumed weaknesses / friction to design against | NEXORA implementation response |
|---|---|---|---|
| Institutional portfolio platforms | Whole-portfolio visibility, holdings aggregation, risk and scenario workflows | High implementation complexity, specialist training burden, opaque configuration | Modular onboarding, explainable risk decomposition, guided workflows and evidence-linked reports |
| Large asset managers' technology stacks | Mature governance, investment process discipline, operational controls | Internal tooling may be difficult for smaller institutions to access or tailor | Configurable controls and smaller deployment footprint without weakening governance |
| Market-data terminals and analytics suites | Broad data coverage, fast search, deep analytics and ecosystem integrations | High total cost, licensing restrictions, dense UX, source entitlement complexity | Multi-provider gateway, explicit entitlement/provenance, transparent data quality and tiered UX |
| Quant research platforms | Flexible research, backtesting and model experimentation | Leakage/overfit risk, hidden cost assumptions, weak production handoff | Registered experiments, point-in-time datasets, embargoed walk-forward, costs and reproducible promotion gates |
| Risk analytics vendors | Factor models, stress testing and scenario analysis | Model dependence, explainability gaps, customer suitability not always integrated | Independent Risk Gate, suitability constraints, model limitations and scenario lineage |
| Wealth/advisor platforms | Client reporting, onboarding and advisor workflow | Fragmented cross-asset risk, localization and evidence lineage gaps | Investor profile linked to portfolio limits, multilingual evidence reports and audit trail |
| Execution/OMS platforms | Order lifecycle, controls, reconciliation and integrations | Integration complexity, operational lock-in and limited transparency across upstream research | Broker-neutral paper workflow, decision-to-order lineage and portable APIs |

### Initial feature-priority order
1. Adopt institutional strengths first: consolidated portfolio view, dependable data integrations, risk/scenario analytics, reliable order/accounting lifecycle and clear reporting.
2. Differentiate through controls: tenant isolation, independent Risk Gate, suitability, evidence lineage, transparent uncertainty and approval integrity.
3. Reduce friction: Persian/Arabic/English-first workflows, accessible UX, modular rollout, explainable configuration and predictable operating cost.
4. Avoid premature breadth: no feature is promoted to production until licensing, security, independent tests and customer value are evidenced.

## Evidence-based 85% workstream target
The 85% target is a **software-foundation target**, not a production-readiness score. A workstream may be reported at or above 85% only when:
- Its defined code and documentation deliverables are implemented.
- Unit, integration and negative-path regression tests pass on the exact commit.
- Security-critical controls have independent or separately authored verification.
- No unresolved critical defect remains in the measured software scope.
- External blockers (legal review, data licences, managed services, customer pilot) are reported separately and never hidden in the percentage.

The following evidence gates remain mandatory before production: real OIDC/JWKS and MFA; production KMS/signatures; encrypted storage and tested restore; licensed market data; independent quant validation; provider DPAs and model evaluation; real PostgreSQL integration and load tests; deployed API hardening; legal and customer pilot approvals.


## Python PostgreSQL adapter
`src/nexora/storage/postgres.py` adds an optional psycopg 3 connection-pool adapter. It authenticates the bearer token and resolves tenant membership through the configured `AuthenticationBoundary` before checking out a connection. Within a single database transaction it sets `nexora.tenant_id` using parameterized `set_config(..., true)`, so the setting is transaction-local and is cleared on commit/rollback. The pool is bounded by configurable min/max sizes and PostgreSQL support is an optional dependency; SQLite-only users do not need to install it.

Unit tests use fake verifier, membership store and connection pool to verify that tenant context is set before queries and unauthorized tenants are rejected before pool checkout. These tests do not replace integration tests against PostgreSQL using the actual non-owner runtime role. The API does not yet route business endpoints through this adapter; service integration remains a subsequent step.


## Atomic paper approval-to-order service
`src/nexora/execution/postgres_store.py` adds a PostgreSQL paper-order service that:
- Authenticates the request through the configured tenant boundary and requires the `paper_order:create` scope.
- Locks the approval row within the tenant transaction.
- Binds the authenticated initiator and exact SHA-256 decision hash to the approval.
- Returns an identical pre-existing order for a matching idempotency key; rejects conflicting reuse.
- Consumes an unused, unexpired approval and inserts the paper order in the same transaction. An insert failure rolls back approval consumption.
- Relies on database triggers to prevent approval evidence mutation and invalid paper-order state transitions.

The service does not connect to a broker and does not create live orders. A production cryptographic approval issuance/verification adapter, real identity provider, runtime DB role and PostgreSQL integration evidence are still required.


## AI model evaluation
`src/nexora/ai/evaluation.py` adds deterministic promotion gates for sample size, pass rate, p95 latency, average cost, required evaluation categories and shared-evidence overlap. Only hashes, identifiers and metrics are retained; raw prompt/output content is excluded. The code is covered by unit tests. A curated, independently labeled domain evaluation corpus and live provider telemetry remain outstanding.


## Runtime transaction guardrails — Phase 4
`PostgresTenantDatabase` now applies transaction-local PostgreSQL controls immediately after setting the verified tenant context:
- `statement_timeout` bounds runaway statements.
- `lock_timeout` bounds lock waits and reduces request pile-ups.
- `idle_in_transaction_session_timeout` limits abandoned open transactions.
- Values are strict positive integer milliseconds with an upper bound.

The optional `from_dsn` factory bounds the connection pool (maximum 100), caps waiting clients, sets an application name and requires `sslmode=verify-full` by default. Local test deployments may explicitly opt out of TLS only in isolated environments. Pool sizing must be load-tested against the database connection budget before production.

## Fresh human-approval MFA evidence
The PostgreSQL paper-order service now rejects missing, naive-timezone, stale or future-dated MFA evidence. Default freshness is five minutes with a 30-second clock-skew allowance; both are configurable and strictly validated. A stale approval cannot create a paper order. This supplements (and does not replace) the upstream identity provider's MFA assurance and cryptographic approval issuance.

## Integration evidence added
PostgreSQL integration tests exercise the real transaction path using a non-owner, non-BYPASSRLS runtime role:
- Consume the approval and insert the paper order in one transaction.
- Retry the same idempotency key and receive the same order identifier.
- Force an order insert foreign-key failure after approval consumption and verify transaction rollback restores the approval to unconsumed.
- Verify tenant RLS context and statement/lock/idle transaction timeouts are applied inside the transaction.

The ephemeral CI PostgreSQL instance is not a production load test, managed service deployment, or independent security review.


## High-volume market-data read path — Phase 4
`src/nexora/data/postgres_store.py` adds a tenant-authenticated, RLS-scoped read adapter for market observations:
- Stable descending keyset pagination on `(observed_at, observation_id)`; no unbounded OFFSET pagination.
- Strict page-size bound of 1–1,000 records and timezone-aware range/cursor validation.
- Only `quality_status='accepted'` observations are returned; unverified and quarantined rows are excluded.
- Each returned row must also match an active tenant entitlement for the provider/source and canonical instrument, with valid time window, non-expired retention, storage permission and the requested purpose.
- Display, redistribution and external-AI purposes additionally require their specific entitlement flags; a generic `market_data:read` scope alone is not sufficient.
- Database `numeric` values remain Python `Decimal`; no conversion to binary float occurs in the storage adapter.
- Tenant context is set by the authenticated PostgreSQL transaction boundary; tenant ID is also bound as a parameter for defense in depth. The service additionally requires the tenant's `market_data:read` scope.
- Migration `0003_market_keyset_indexes.sql` adds a composite index matching the tenant/instrument/interval/time/cursor access pattern.

Unit tests cover bounded pages, stable cursor continuation, accepted-only filtering, Decimal preservation and invalid inputs. PostgreSQL integration tests exercise the adapter under the non-owner runtime role and verify the index is installed. This is a query-path foundation, not a representative-volume benchmark; production EXPLAIN/ANALYZE, load, pool-saturation and partition-maintenance tests remain required.


## Tenant portfolio read path — Phase 5
Migration `0004_portfolio_keyset_index.sql` adds a composite index on `(tenant_id, updated_at DESC, portfolio_id DESC)`. The read-only `PostgresPortfolioStore` enforces tenant RLS and `portfolio:read`, caps pages at 100 and uses stable keyset pagination. The API exposes only summary fields; portfolio mandates, positions and write operations are not exposed by this route.
