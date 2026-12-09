# Priority 7 — Kill Switch and Human Approval Concurrency Audit

**Snapshot:** 2026-12-09  
**Base:** `main` after Priority 6 backend-core acceptance (PR #138)  
**Status:** Historical pre-PR #142 findings; signed-approval backend and PostgreSQL paper workflow service are now merged. Priority 7 remains in progress.

## 1. Verified strengths in the current source

1. `PostgresOperationsStore.compare_and_set` uses tenant-scoped generation compare-and-set. It requires the authenticated actor to match the principal and requires a SHA-256 independent-clearance digest before resuming.
2. `PostgresPaperOrderStore.create_approved_order` reads `tenant_control_state` under `FOR SHARE` in the same authenticated transaction as order admission. Missing or active halt state fails closed.
3. Approval consumption uses `human_approvals ... FOR UPDATE`, checks decision hash, action scope, strong-authentication evidence and MFA age, then consumes the approval and inserts the order in one PostgreSQL transaction.
4. Existing PostgreSQL integration tests cover active/missing kill-switch state, approval non-consumption on blocked/failed order creation, and idempotent order retry after halt.

## 2. Material gaps found

1. Existing tests did not prove the linearization boundary between a concurrent halt transition and order admission using independent PostgreSQL connections.
2. Existing tests did not race two halt writers against the same generation to prove exactly one compare-and-set winner.
3. Existing tests did not race two order creations against the same approval ID to prove single-use consumption under independent connections.
4. `PaperExecutionWorkflow` still uses `SQLitePaperLedger`; the PostgreSQL order store is not yet the high-level application workflow backend.
5. `ApprovalEvidence` verification and `authorize_sensitive_action` are separate from the PostgreSQL order transaction; the default replay store shown in the source is SQLite. The PostgreSQL order store currently reads initiator, decision hash, consumed time, expiry, action scope, authentication strength and MFA timestamp, but does not itself compare the stored approver subject or nonce hash to a signed evidence object.
6. No PostgreSQL approval-issuance service was found in the inspected source. The application must not accept a client-created approval row as proof of a valid signature.

## 3. Merged concurrency evidence — PR #140

- Two independent connections attempt the same kill-switch generation transition; exactly one may advance generation.
- A halt transition races order admission; after halt commits, a fresh approval must not create an order and must remain unconsumed.
- Two independent connections attempt to consume the same approval for different orders; exactly one order may be created.

All tests use PostgreSQL runtime roles and tenant-scoped transactions. PR #140 merged after all six exact-head workflows passed. The full PostgreSQL integration command displayed 70 passing dots. These tests establish the concurrency gate only; they do not complete the application approval workflow.

## 4. Recommended implementation boundary

After concurrency evidence is green, implement a PostgreSQL approval service that:
- verifies signed `ApprovalEvidence` against a managed key before persistence;
- stores approver, initiator, nonce hash, decision hash, action scope, MFA timestamp and expiry under tenant RLS;
- enforces separation of duties and a one-time approval ID/nonce;
- consumes the approval in the same PostgreSQL transaction as order creation;
- never uses SQLite nonce consumption as a production fallback.

Then adapt the high-level paper execution workflow to use the PostgreSQL order store and durable kill switch. Keep paper-only mode; do not enable broker dispatch or live trading.

**Sensitive-change gate:** This audit and test work do not change signature formats, trust roots, approval policy or KMS/HSM behavior. Those changes require a separate reviewed implementation plan and explicit owner approval.


## 5. Follow-up implementation merged — PR #142 (2026-12-09)

The earlier gaps above describe the source snapshot before PR #142. The following are now implemented and merged:

- `PostgresApprovalStore` verifies existing signed `ApprovalEvidence` through the configured verifier and persists a digest of the signed evidence without changing its signature format.
- Approval issuance checks active tenant membership for a `risk_officer` or `tenant_admin`, enforces initiator/approver separation, and persists nonce hash, decision hash, action scope, MFA time, issue time and expiry under tenant RLS.
- One-time revocation is supported with actor/reason metadata and immutable audit event. Consumed approvals cannot be revoked; revoked approvals cannot be consumed.
- `PostgresPaperOrderStore` re-verifies and binds the signed evidence to the stored approval row. Approval consumption and order insertion remain atomic with the durable kill-switch lock.
- Unsigned approval-row admission now fails closed by default. Legacy unsigned admission is available only through an explicit opt-in used in legacy test fixtures.
- `PostgresPaperExecutionWorkflow` is available as a PostgreSQL-only paper workflow service. The existing `PaperExecutionWorkflow` remains the SQLite legacy implementation; the WSGI API currently has no trading routes, so no HTTP execution route was introduced.
- Tests cover invalid signatures, expired evidence, unauthorized approver, nonce replay, one-time revocation, revoked-order rejection, and an independent-connection revocation-vs-order-consumption race.

**PR #142 evidence:** merged at `2ebbde3f8bfb91c3620a7623a0894df92bc09c87`; exact tested head `9c86206e6f53f81efbbfd34d72299feddc9df971`; all six required workflows passed; NEXORA CI reported 834 passed / 81 skipped; PostgreSQL 16 and full PostgreSQL integration passed.

## 6. Remaining Priority 7 gates

1. Reviewed application composition when an execution API/worker boundary is approved; no trading HTTP routes currently exist.
2. Retire or isolate the SQLite workflow so it cannot be a production fallback.
3. Broaden entry-point/bypass, rollback, expiry-boundary and connection-loss tests.
4. Independent Security/Risk review of deployed runtime identity, RLS/grants and approval trust boundary.
5. Keep Priority 8 production operational assurance separate: KMS/HSM deployment, secret rotation, backup/restore, RPO/RTO, worker supervision, observability and penetration testing.

PR #142 does not authorize live trading or customer asset handling.
