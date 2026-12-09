# Phase 3 — PostgreSQL Migration and Tenant-Isolation Acceptance

**PR:** #78  
**Exact PR #78 head validated by all required workflows:** `ef496ed07f918916f13d10c5a0eea914958d71f8`  
**Database:** disposable PostgreSQL 16 service and uniquely named temporary databases  
**Mode:** schema-owner test role only; no production/customer database

## Implemented controls

- `src/nexora/storage/migrations.py` adds ordered version discovery, SHA-256 checksums, a PostgreSQL session advisory lock, per-migration atomic transactions, contiguous-version validation, checksum drift rejection, and migration history in `nexora.schema_migrations`.
- The migration runner requires `autocommit=True` so every migration has a separate explicit transaction.
- Existing NEXORA application schemas without a migration ledger are rejected; there is no silent baseline/adoption. Existing installations require a separately reviewed baseline process.
- `tests/test_postgres_migration_lifecycle.py` creates disposable databases and verifies clean migration install (0001–0012), repeat application, checksum drift rejection, legacy retention failure and rollback for 0008, territory failure and rollback for 0011, and success only after explicit backfill.
- `tests/test_postgres_integration.py` verifies actual PostgreSQL RLS prevents a tenant from inserting another tenant's rate-limit counter.
- `.github/workflows/postgres-integration.yml` runs the new lifecycle tests against PostgreSQL 16.

## Exact-head CI evidence

At head `ef496ed07f918916f13d10c5a0eea914958d71f8`:

| Workflow | Result |
|---|---|
| NEXORA CI | 675 passed, 49 skipped |
| PostgreSQL Integration (PostgreSQL 16) | Success |
| Security Checks | Success |
| Browser E2E (Chromium) | Success |
| OIDC/JWT Verification | Success |
| Optional Portfolio Optimizer | Success |

The skipped tests are dependency/target-specific and run in their dedicated workflows. PostgreSQL Integration executed the disposable-database migration lifecycle and RLS tests on PostgreSQL 16.

## Engineering decision

**Phase 3 engineering implementation: 99%.** The exact-head implementation, negative paths, PostgreSQL integration, security checks and documentation are present and passed. The remaining 1% is reserved for independent review and closure of any findings.

This is not a production-readiness or operational authorization score.

## External operational gates still open

1. Baseline/adoption of any existing database only after schema fingerprint and migration-history review.
2. Actual staging non-owner runtime identity, effective least-privilege grants and RLS adversarial tests.
3. Contract-backed territory and retention backfill for all existing tenant/entitlement records; never infer or default values.
4. Actual `sslmode=verify-full` with trusted CA, private network and certificate rotation.
5. EXPLAIN/ANALYZE, partition lifecycle, representative data-volume, concurrency and failover tests.
6. Encrypted immutable offsite backup, witnessed restore drills and measured RPO/RTO.
7. Independent security review and penetration test.

Paper Trading remains the only execution mode. No live broker route or customer data was used.


## Risk State Store extension — PR #86

PR #86 adds migration 0012 and `PostgresRiskStateStore` on top of the Phase 3 migration foundation. It preserves `nexora.risk_snapshots` as immutable version history and adds a locked per-account head plus append-only hash-chained audit.

The exact-head acceptance evidence is recorded in [PHASE3_POSTGRES_RISK_STATE_STORE_ACCEPTANCE.md](PHASE3_POSTGRES_RISK_STATE_STORE_ACCEPTANCE.md). PostgreSQL 16.16 integration passed on the PR head, including concurrent first-write serialization, version conflict, monotonic timestamp, tenant isolation, immutable audit/snapshot and injected atomic-rollback checks. Migration lifecycle verification now covers 0012.

The PR's implementation acceptance remains 99% pending independent code/security review. Staging least-privilege grants, real external account-source adapters, TLS/backup/restore drills and independent penetration testing remain separate operational gates. Paper-only; live execution disabled.
