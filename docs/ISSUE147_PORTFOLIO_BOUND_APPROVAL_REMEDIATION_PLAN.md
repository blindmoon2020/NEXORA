# Issue #147 — Portfolio-Bound Human Approval Remediation Plan

**Date:** 2026-12-09  
**Issue:** https://github.com/blindmoon2020/NEXORA/issues/147  
**Branch:** `security/issue147-portfolio-bound-approval`  
**Status:** Implemented and merged in PR #148; exact-head CI and post-merge main CI passed. Independent Security/Risk/Database review remains pending.

## 1. Security objective

A signed human approval for a paper order must authorize one exact subject, not a generic risk decision reusable across a tenant's portfolios.

The approval subject is bound to:

- tenant ID;
- portfolio ID;
- canonical instrument ID;
- risk decision SHA-256 digest (which already covers order intent, sizing, FX evidence and risk-state snapshot);
- action scope;
- a versioned subject schema identifier.

A mismatch must be rejected before approval consumption and before any paper order row is created.

## 2. Design decision — preserve the existing signature contract

Do **not** add fields to `ApprovalEvidence`, change its serialization, replace the signature verifier, alter cryptographic algorithms, or change trust roots/KMS/HSM.

Instead, compute a deterministic SHA-256 approval-subject digest:

`SHA256(canonical_json(schema, tenant_id, portfolio_id, instrument_id, risk_decision_sha256, action_scope))`

The existing `ApprovalEvidence.decision_sha256` field already participates in the trusted signature-verification boundary. The approver signs the new subject digest in that existing field. This changes the value being approved, not the signature envelope or cryptographic format.

The helper is versioned as `nexora.paper_order_approval_subject.v1` so future contract changes can be reviewed explicitly.

## 3. Persistence and atomic admission

Migration `0017_approval_portfolio_binding.sql` adds `portfolio_id` and `instrument_id` to `nexora.human_approvals`.

- New strict approvals must persist both IDs.
- A pair-consistency check prevents one ID from being null while the other is present.
- A signed-evidence constraint requires both target IDs whenever `evidence_sha256` is present.
- Composite tenant/portfolio FK and instrument FK prevent dangling or cross-tenant portfolio references.
- Historical rows remain NULL and are not silently backfilled or promoted into the strict signed path.

At issuance, `PostgresApprovalStore.issue()` computes the subject digest from the risk digest and target IDs, verifies the existing signed evidence against that digest, and persists the IDs and bound digest.

At admission, `PostgresPaperOrderStore.create_approved_order()` independently recomputes the expected subject digest, verifies the supplied decision hash, locks the approval row, and compares the persisted portfolio/instrument IDs to the requested IDs. Any mismatch is rejected before the approval-consumption UPDATE. Approval consumption and order insertion remain in the same PostgreSQL transaction.

The high-level PostgreSQL workflow resolves the canonical instrument first, then issues and consumes the approval for the exact tenant/portfolio/instrument tuple.

## 4. Compatibility and rollout

- No automatic backfill of legacy approval rows.
- Legacy rows with NULL target IDs remain historical/legacy-only and cannot satisfy strict signed admission.
- No silent fallback to SQLite.
- The new migration is forward-only and is included in checksum/contiguous-version migration tests.
- Existing signed approvals created under the previous unbound subject are not upgraded or reinterpreted as portfolio-bound. They must expire or be reissued under the new subject contract.
- The database migration must be applied before deploying code that requires the new columns.

## 5. PostgreSQL 16 regression matrix

The added integration test uses a real PostgreSQL connection and two portfolios under the same tenant:

1. Issue a signed approval for portfolio A and instrument X.
2. Construct a different signed subject for portfolio B using the same approval ID.
3. Attempt order admission for B.
4. Require a target-binding rejection.
5. Verify approval A remains unconsumed and no order exists.
6. Retry with the exact portfolio A/instrument X subject.
7. Require one order and one-time approval consumption.

Existing PostgreSQL workflow success, revocation, replay, and revocation-vs-consumption race tests are updated to use the new subject digest and target columns.

The CI integration must run against PostgreSQL 16; skipped tests do not count as evidence.

## 6. Required independent review

Before closing Issue #147 or accepting Priority 7:

- Security reviewer: confirm signed subject completeness, trusted verifier path, target mismatch rejection and no-consume-on-failure.
- Risk reviewer: confirm the risk snapshot and policy context represented by the base risk digest are sufficient for the approved portfolio.
- Database reviewer: review migration constraints, tenant composite FK, RLS behavior, historical NULL rows, and runtime-role grants.
- Operations reviewer: verify migration-before-deploy sequencing and rollback/restore procedure.

## 7. Acceptance gates

- PostgreSQL 16 cross-portfolio negative test passes.
- Exact same-portfolio positive test passes.
- Rejected mismatch leaves approval unconsumed and creates no order.
- Existing revocation/replay/concurrency and tenant isolation tests pass.
- Migration clean-install, repeat and checksum-drift tests pass with version 0017.
- All exact-head CI checks pass. PR #148 exact-head Test, PostgreSQL Integration, PostgreSQL 16, Security, OIDC/JWT, Browser E2E and Portfolio Optimizer checks passed; main CI, Security, OIDC/JWT and Portfolio Optimizer checks also passed after merge.
- Independent Security and Risk review is recorded.

Paper Trading only. No broker dispatch, custodian connectivity or Live Trading is introduced by this remediation.
