# Priority 7 — Kill Switch and Human Approval Concurrency Audit

**Snapshot:** 2026-12-09  
**Base:** `main` after Priority 6 backend-core acceptance (PR #138)  
**Status:** Concurrency test candidate; Priority 7 is not accepted.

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
