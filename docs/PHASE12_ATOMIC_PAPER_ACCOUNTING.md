# Phase 12 — Atomic Paper Execution and Accounting

**Branch:** `phase12/atomic-paper-accounting`  
**Base:** `main` after PR #42 merge (`327ae792337839254a2ebd051f997fdc6d0588dd`)  
**Status:** exact-head automated validation passed on `2b4705fa5080060095d62214a9557ed41e41b517`; independent review and operational acceptance remain pending  
**Execution safety:** paper-only; no broker connectivity or live trading.

## Objective

Close the P0 cross-phase gap recorded in the Phase 1–10 audit: the paper order/fill ledger and accounting ledger were separate persistence systems. A fill could therefore update order state without atomically updating cash, positions, fees and accounting evidence.

## Implementation

- Extend `SQLitePaperLedger` with a unified paper-accounting state, applied-fill table and append-only accounting audit table in the same SQLite database.
- Add `apply_fill_and_accounting(fill, accounting_fill)`, which validates that both representations describe the same economic event.
- In one `BEGIN IMMEDIATE` transaction, update the order, persist the order fill, persist the accounting fill, update cash/positions/realized P&L/fees and append a SHA-256-linked audit event.
- Reject conflicting duplicate fill IDs and inconsistent partial legacy records.
- Add `PaperExecutionWorkflow.record_fill` as the workflow-facing atomic entry point.
- Preserve pure accounting primitives for deterministic calculations; they do not persist order state and are not an execution-ledger substitute.

## Safety and failure behavior

- Invalid fill identity, side, quantity, price, fee, FX or timestamp fails closed.
- A failure at any point in the write path rolls back order, fill, accounting state and audit changes together.
- Duplicate identical fills are idempotent; reuse of a fill ID with different economics is rejected.
- SQLite write serialization and busy timeout are used for local paper-mode concurrency.
- Existing legacy order fills without matching accounting evidence are not silently backfilled; they are rejected by the combined path and require separately reviewed reconciliation.\n- Existing audit rows are migrated only if their stored event hashes validate; mismatches stop initialization for manual reconciliation.\n- SQLite triggers and a local hash chain detect/prevent ordinary application-level mutation; they are not tamper-proof against an actor with direct privileged access to the database file. External immutable/WORM storage and independent backup remain separate operational controls.

## Automated acceptance tests

- Atomic order + accounting update.
- Duplicate fill idempotency.
- Conflicting duplicate and mismatched economic fill rejection.
- Simulated audit-write failure rolls back every table.
- Unknown order fails closed.
- State and order survive ledger restart.
- Concurrent duplicate submissions produce exactly one accounting effect.

## Important scope limitation

This phase closes the atomicity gap for the local SQLite paper ledger. It does **not** yet prove PostgreSQL production parity, multi-process deployment suitability, tenant-scoped accounting in PostgreSQL, broker settlement, tax-lot accounting, or production financial reconciliation. Those require separate PostgreSQL schema/store work and independent operational review.

## Acceptance criteria

- [x] Full unit suite passes on exact Phase 12 head: 485 passed, 29 skipped.
- [x] PostgreSQL Integration (25 passed), Security, Browser E2E and OIDC/JWKS workflows pass on exact Phase 12 head.
- [x] Failure injection proves rollback of order, fill, accounting and audit.
- [x] Restart and concurrent duplicate tests pass.
- [x] Documentation accurately describes SQLite-only scope and legacy-fill migration requirement.
- [x] Exact-head CI, including the full unit suite and PostgreSQL 16 integration suite, passes on remediation commit `72761c100d331174a3003cc309736dc2abeb0dc7`.\n- [ ] Independent reviewer confirms transaction boundaries, compatibility behavior, migration safety and idempotency semantics.\n- [ ] Operational owner accepts the documented legacy-fill reconciliation policy and the limits of local SQLite audit immutability.

**Engineering status: not yet certified at 100%.** Exact-head automated tests pass, but the phase remains open pending independent code review, documented migration-policy acceptance, and review of the public-repository secret-scan findings. This is not PostgreSQL production parity or production readiness. This is not PostgreSQL production parity or production readiness.

Exact final-head validation on `5dd92d5f88c9208ce86c689a7c77187dbab91f17` (code unchanged after the earlier test run; documentation-only commits were revalidated):

- [NEXORA CI #47813649390](https://github.com/blindmoon2020/NEXORA/actions/runs/47813381716) — success; 485 passed, 29 skipped.
- [Security #47813649461](https://github.com/blindmoon2020/NEXORA/actions/runs/47813381713) — success.
- [PostgreSQL Integration #47813649467](https://github.com/blindmoon2020/NEXORA/actions/runs/47813381835) — success; 25 tests passed on PostgreSQL 16.
- [Browser E2E #47813649623](https://github.com/blindmoon2020/NEXORA/actions/runs/47813381639) — success.
- [OIDC/JWKS #47813649482](https://github.com/blindmoon2020/NEXORA/actions/runs/47813381738) — success.
- Optional portfolio optimizer — 6 passed.

Passing CI does not authorize production deployment. Live execution remains disabled.


## Remediation record — 2026-12-08

Branch: `phase12/close-engineering-gaps`

- Closed the legacy `SQLitePaperLedger.apply_fill(fill)` accounting bypass: accounting data is mandatory and the compatibility method delegates to the atomic operation.
- Added append-only SQLite triggers and a verifiable SHA-256 audit chain.
- Added a migration that validates legacy event hashes before backfilling chain metadata; inconsistent legacy audit evidence fails initialization rather than being rewritten silently.
- Added targeted regression tests for bypass rejection, compatibility routing, update/delete rejection, privileged tampering detection, legacy fill mismatch and pre-chain audit migration.

No percentage is promoted until the branch's exact-head CI and independent review are complete.


## Exact-head validation — 2026-12-08

Commit: `2b4705fa5080060095d62214a9557ed41e41b517`

All five push workflows and all five pull-request workflows completed successfully on this exact commit (both push and pull-request events):

- NEXORA CI: 497 passed, 29 skipped; optional portfolio optimizer: 6 passed.
- PostgreSQL 16 integration: passed.
- Security: unit suite, Bandit SAST, pip-audit, detect-secrets scan, license inventory and CycloneDX SBOM generation all completed successfully.
- Browser E2E: passed.
- OIDC/JWT verification: passed.

Security scan review note: detect-secrets emitted heuristic findings for GitHub checkout metadata, pytest cache metadata and hard-coded local-only PostgreSQL test credentials in the workflow. These are not verified production credentials; however, the scan is not a historical Git-object scan and must not be interpreted as proof that no secret was ever committed. A separate history-wide scan and manual review are required because the repository is public.

CI evidence:
- [Push CI #48007957312](https://github.com/blindmoon2020/NEXORA/actions/runs/48007957312)
- [Push Security #48007957408](https://github.com/blindmoon2020/NEXORA/actions/runs/48007957408)
- [Push PostgreSQL #48007957509](https://github.com/blindmoon2020/NEXORA/actions/runs/48007957509)
- [Push Browser E2E #48007957384](https://github.com/blindmoon2020/NEXORA/actions/runs/48007957384)
- [Push OIDC #48007957377](https://github.com/blindmoon2020/NEXORA/actions/runs/48007957377)
- [PR checks on same head](https://github.com/blindmoon2020/NEXORA/pull/45)

Automated validation is not a substitute for independent review. Phase 12 is not yet certified at 100%.


Pull-request event validation for the same head:
- [PR CI #48007962920](https://github.com/blindmoon2020/NEXORA/actions/runs/48007962920)
- [PR Security #48007962851](https://github.com/blindmoon2020/NEXORA/actions/runs/48007962851)
- [PR PostgreSQL #48007962873](https://github.com/blindmoon2020/NEXORA/actions/runs/48007962873)
- [PR Browser E2E #48007962982](https://github.com/blindmoon2020/NEXORA/actions/runs/48007962982)
- [PR OIDC #48007962904](https://github.com/blindmoon2020/NEXORA/actions/runs/48007962904)

Latest test summary on this head: 497 passed, 29 skipped, plus 6 optional optimizer tests passed. All five push workflows and all five PR workflows passed.
