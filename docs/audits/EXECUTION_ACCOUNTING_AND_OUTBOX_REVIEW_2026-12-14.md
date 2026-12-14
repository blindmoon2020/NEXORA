# Execution, Accounting, Approval and Outbox Review — 2026-12-14

**Scope:** 11 execution source modules and 10 focused test files inspected on main. Targeted PostgreSQL integration sections were cross-checked, but the large integration file is not marked fully reviewed.
**Review type:** focused static code/test review. This does not certify production KMS/HSM, worker deployment, broker delivery or live execution.
**Decision:** PostgreSQL paper-order and reconciliation controls are substantially fail-closed; production approval cryptography and worker operations remain external blockers.

## File-by-file results

| File | Result | Evidence / limitation |
|---|---|---|
| src/nexora/execution/accounting.py | PASS — immutable accounting facts | Validates finite economic inputs, currency/FX/multiplier and monotonic fill application; tracks cash, positions, average cost, fees and realized P&L. Float arithmetic is confined to the legacy/local accounting model. |
| src/nexora/execution/orders.py | PASS — order/fill lifecycle | Immutable order/fill models, monotonic events, idempotent fill replay, overfill and mismatched-order rejection. No broker connectivity. |
| src/nexora/execution/policy.py | PASS — live execution disabled | Only PAPER mode is accepted; unsupported/live mode is rejected. |
| src/nexora/execution/postgres_approval.py | PASS with crypto gate | Tenant-scoped approval issuance/revocation, separation of duties, active risk_officer/tenant_admin membership, recent MFA, decision/action binding, signed evidence digest and audit events. Requires injected trusted signature verifier. |
| src/nexora/execution/postgres_store.py | PASS — atomic paper order | Signed approval, one-time consumption, idempotency and paper order insert share one tenant transaction; legacy unsigned rows default disabled; Decimal quantities are bounded. |
| src/nexora/execution/postgres_outbox.py | PASS — recoverable transactional outbox | Same-transaction enqueue, canonical payload digest, leases, SKIP LOCKED claim, lease-token ownership, retry/dead-letter quarantine, tenant audit triggers and DB-local inbox idempotency. Delivery is at-least-once; this module deliberately does not dispatch to brokers. |
| src/nexora/execution/postgres_reconciliation.py | PASS — independent Decimal replay | Recomputes cash, positions, fees and realized P&L from fills; checks immutable audit chain and persists matched/break reports. Historical cutoff before later fills produces a break rather than a clean historical snapshot. |
| src/nexora/execution/reconcile.py | LEGACY / NOT FOR PRODUCTION | Float-based comparison utility; use PostgreSQL Decimal reconciliation for persisted paper accounting. |
| src/nexora/execution/sqlite_accounting.py | LEGACY / NOT FOR PRODUCTION | Atomic SQLite fill/state/audit transaction, but float-based and not tenant-RLS protected. |
| src/nexora/execution/sqlite_ledger.py | LEGACY / NOT FOR PRODUCTION | Local compatibility ledger with append-only audit chain; must not be instantiated by deployed services. |
| src/nexora/execution/workflow.py | PASS with deployment gate | SQLite workflow requires explicit legacy_mode=True; PostgreSQL workflow requires PostgreSQL order, approval and operations stores sharing one database identity. Risk Gate and durable kill switch run before order creation. No live route is exposed. |
| tests/test_atomic_paper_accounting.py | PASS — atomicity/concurrency | Covers order-fill-accounting atomicity, rollback, idempotency, restart and concurrent duplicate application on legacy SQLite. |
| tests/test_paper_accounting.py | PASS — accounting math | Covers long/short, partial close, weighted average, reversal, FX/multiplier, fees, duplicates and invalid values. |
| tests/test_paper_execution_workflow.py | PASS — legacy workflow guardrails | Covers risk rejection, approval binding/replay, kill switch, FX evidence and live-mode denial; fake verifier is test-only. |
| tests/test_phase12_legacy_reconciliation.py | PASS — legacy migration controls | Unaccounted legacy fills block further execution until reviewed; audit-chain tampering blocks later fills. |
| tests/test_phase7_execution_boundary.py | PASS — API/runtime boundary | No order/trading routes are exposed; live execution health flag remains false; PostgreSQL workflow rejects SQLite stores and mixed database identities. |
| tests/test_portfolio_execution.py | PASS — deterministic unit cases | Covers covariance, stress, fill transitions and reconciliation break behavior; not an independent external Quant benchmark. |
| tests/test_postgres_approval_races.py | PASS — two-connection race tests | PostgreSQL row-lock tests prove revoke-wins and consume-wins serialization. They exercise database races directly and do not replace full production IdP/signature verification. |
| tests/test_postgres_outbox.py | PASS — PostgreSQL worker tests | Uses PostgreSQL roles, tenant context, worker leases, retries, dead-letter quarantine and inbox idempotency. CI role identities are test-only. |
| tests/test_postgres_paper_order_store.py | PASS — store contract tests | Covers atomic consumption, decision binding, scope, Decimal precision, MFA and idempotency using a scripted connection; actual PostgreSQL workflow is additionally exercised in the integration suite. |
| tests/test_security_approval.py | PASS — approval negative cases | Covers fake-signature rejection, replay, tenant/initiator/scope mismatch and MFA freshness. It is not a production cryptographic implementation. |

## Findings

1. **EXEC-APPROVAL-001 — Critical production gate:** ApprovalSignatureVerifier is an interface injected into the workflow/store; no concrete production key-backed verifier or KMS/HSM integration is present in the inspected source tree. PostgreSQL integration uses a fixed test signature. Do not enable sensitive approval issuance/consumption in production until a managed signing/verification key lifecycle, rotation, revocation and independent security review exist.
2. **EXEC-OUTBOX-002 — High operational gate:** transactional outbox, lease recovery and inbox idempotency are implemented, but no production broker dispatcher/worker deployment or external consumer idempotency evidence is established. Do not claim external event delivery or crash recovery in Staging until the worker is deployed and fault-tested.
3. **EXEC-LEGACY-003 — High deployment guard:** SQLite workflows/accounting/reconciliation remain in the codebase for local exercises and compatibility. Constructor guards and API route tests are positive; production composition must continue to instantiate only PostgreSQL workflow/stores.
4. **EXEC-RECON-004 — Medium reporting boundary:** reconciliation at a historical cutoff is deliberately marked as a break if later fills exist and compares the current account snapshot. It does not reconstruct historical account snapshots. Do not represent such a report as a clean as-of historical reconciliation.
5. **EXEC-POLICY-005 — High governance gate:** the approval digest binds the concrete decision/order inputs, but versioned maker-checker Risk Policy governance and emergency policy-change evidence remain separate open acceptance requirements.

## Acceptance

- Paper execution is the only supported mode; no live broker route is exposed.
- PostgreSQL paper order creation consumes approval and inserts the order atomically.
- PostgreSQL reconciliation is Decimal-based and persists break evidence.
- Approval cryptography, KMS/HSM, production worker deployment, external delivery and operational crash drills remain unverified.
- This review covers the listed 21 files only and does not complete the 344-file Stage 6 inventory.
- Stage 6 remains open; 99% engineering acceptance is not established; Stage 7 remains blocked.
