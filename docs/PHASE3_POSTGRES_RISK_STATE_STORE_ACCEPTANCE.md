# Phase 3 — PostgreSQL Risk State Store Acceptance

**PR:** #86 — Phase 3: add atomic PostgreSQL Risk State Store  
**Exact code head validated by all required workflows:** `91209139b2f3853ef1096c21f35fb7f4c0e26c3b`  
**Database:** GitHub Actions disposable PostgreSQL 16.16 service  
**Execution mode:** Paper-only; no production/customer database or external broker/custodian connection

## Delivered implementation

- Migration `0012_risk_state_store.sql` reuses `nexora.risk_snapshots` as immutable version history and adds tenant-scoped `risk_state_heads` and `risk_state_audit`.
- `PostgresRiskStateStore` writes a snapshot, its audit event and the account head in one authenticated tenant transaction.
- A per-account head row is created and locked with `SELECT ... FOR UPDATE`; concurrent first writers serialize. Expected-version mismatch raises `RiskStateVersionConflict`.
- Persisted `RiskState` requires `as_of_ts`; timestamps cannot move backwards.
- Snapshot and audit rows reject UPDATE/DELETE. The mutable head can only start at version zero or advance exactly one version to an existing snapshot and audit event.
- Audit events carry actor, event, source digest, previous hash, event hash, JSON payload and the exact canonical payload string. Hash-chain verification checks every version, payload/snapshot equality and the final head.
- Tenant RLS is enabled and forced on the new tables. The existing risk snapshot table retains its tenant RLS policy.
- Database-side audit insert guards require the new audit event to extend the locked head and match the corresponding immutable snapshot.
- Migration lifecycle verification now expects migrations 0001–0012.

## Real PostgreSQL 16 verification

The PostgreSQL Integration workflow used PostgreSQL 16.16 and ran the selected integration/migration suite successfully:

- 48 integration tests passed (48 successful test indicators; no failures).
- Covered version increments, optimistic conflict, monotonic timestamp rejection, concurrent first-write serialization, tenant isolation, immutable snapshot/audit rows and rollback of snapshot + audit + head after an injected audit-write failure.
- The migration lifecycle test verifies clean install through 0012, repeat application and checksum drift rejection using disposable databases.

At the same code head, all required GitHub workflows succeeded:

| Workflow | Result |
|---|---|
| NEXORA CI | 756 passed, 53 skipped |
| PostgreSQL Integration — PostgreSQL 16 | Success |
| Security Checks | Success |
| Browser E2E — Chromium | Success |
| OIDC/JWT Verification | Success |
| Optional Portfolio Optimizer | Success |

The skipped tests are dependency/target-specific and run in their dedicated workflows. No skipped test is represented as a pass.

## Acceptance decision

**PostgreSQL Risk State Store implementation: 99% engineering acceptance.** The exact-head automated suite and real PostgreSQL 16 integration passed. The remaining 1% is reserved for independent code/security review and closure of any findings. This is not a production-readiness or operational authorization score.

## Remaining operational gates

1. Review and provision the actual non-owner runtime role with least-privilege grants; verify effective RLS using the deployed identity.
2. Connect only approved account, positions and fills adapters with independent identity, currency, valuation and timestamp semantics. PR #85 validates evidence contracts but uses synthetic fixtures.
3. Validate source digest lineage against permitted custodian/broker statements in a controlled paper environment.
4. Verify TLS `sslmode=verify-full`, trusted CA, private network, connection rotation and failure recovery in Staging.
5. Perform representative concurrent-load, failover, backup/restore and measured RPO/RTO exercises.
6. Obtain independent security review and penetration-test evidence.

The hash chain is tamper-evident and ordinary runtime UPDATE/DELETE is blocked by database triggers; a privileged database administrator capable of altering schema/triggers or rewriting the entire database remains outside this trust boundary.

No live broker route is enabled. Paper Trading remains the only execution mode.
