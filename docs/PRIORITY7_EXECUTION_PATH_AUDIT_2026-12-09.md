# Priority 7 — Execution Path Audit and SQLite Isolation

**Date:** 2026-12-09  
**Branch:** `priority7/sqlite-isolation-security-audit`  
**Status:** PR #144 merged; implementation and regression tests passed exact-head CI. Priority 7 is not accepted until deployment/composition enumeration, independent Security/Risk review and remaining gates pass.  
**Execution mode:** Paper Trading only. No broker dispatch or Live Trading.

## 1. Scope inspected

Reviewed the current `main` versions of:

- `src/nexora/api/app.py`
- `src/nexora/execution/workflow.py`
- `src/nexora/execution/postgres_store.py`
- `src/nexora/execution/postgres_approval.py`
- `src/nexora/execution/sqlite_ledger.py`
- `tests/test_postgres_integration.py`
- `tests/test_postgres_paper_order_store.py`
- `tests/test_paper_execution_workflow.py`

This is a repository source review and authored regression suite, not an external penetration test or independent third-party sign-off.

## 2. Execution entry-point inventory

### WSGI/API boundary

The WSGI dispatcher currently exposes health, session introspection, market-data reads and portfolio reads. It rejects non-GET methods globally and returns 404 for unknown GET paths. No order, paper-order, execution or trading route is present. Health reports `live_execution: false`.

A new independent regression module tests the absence of common order/execution paths for GET and POST and verifies the health response. These tests protect the current no-trading-route boundary; they do not prove that future API/mobile/worker code cannot bypass it.

### PostgreSQL service boundary

`PostgresPaperExecutionWorkflow` is the only reviewed PostgreSQL workflow service for risk-gated paper order admission. Its constructor requires concrete PostgreSQL order, approval and operations stores, a verifier, and the same tenant-database object for all three stores. It does not accept a SQLite ledger.

Submission validates paper mode, order/tenant inputs, optional FX evidence, durable halt state, the Risk Gate decision, and signed human approval. It resolves the instrument under authenticated tenant context, persists approval evidence, then calls the PostgreSQL order store. The order store performs signed-evidence binding, kill-switch interlock and approval consumption with order insertion atomically.

The initial workflow halt read is a fail-fast pre-check; the authoritative admission interlock remains inside PostgreSQL order creation. A failed order insert can leave a valid but unconsumed approval row; this is fail-closed for execution, but should be monitored/expired and is not a partially created order.

Fill recording requires matching fill/accounting evidence and delegates the durable fill plus accounting operation to the PostgreSQL store. No broker/custodian dispatch is implemented in this workflow.

### Legacy SQLite path

The legacy `PaperExecutionWorkflow` directly uses `SQLitePaperLedger` and the older replay-store interface. It is not the PostgreSQL execution service and must not be selected by production composition.

This branch changes its constructor to require explicit `legacy_mode=True`; the default now raises immediately. Existing SQLite workflow tests opt in explicitly. The SQLite ledger remains available for isolated legacy tests/local exercises and is not wired into the WSGI API. This is a compatibility isolation guard, not removal of the SQLite module.

## 3. Threat/control matrix

| Threat / bypass | Current control | New regression coverage | Remaining work |
|---|---|---|---|
| Accidental production selection of SQLite workflow | Constructor fails unless explicit legacy opt-in | Default-deny constructor test | Search/deployment composition audit and remove legacy production dependency |
| API order submission | No route; all non-GET methods rejected | GET 404 / POST 405 route probes | Repeat against deployed reverse proxy, gateway and future API/mobile endpoints |
| Live execution activation | Execution policy validates mode; API health says false; no broker dispatch in reviewed workflow | Health response test and existing live-mode rejection test | Runtime config, credential and network egress audit |
| SQLite fallback from PostgreSQL workflow | PostgreSQL workflow requires PostgreSQL store classes and shared database identity | Existing PostgreSQL workflow integration tests | Add explicit constructor negative tests with SQLite/mixed stores |
| Approval replay / tampering | Signed evidence verifier, DB evidence digest, nonce uniqueness, atomic consume | Existing approval replay, binding, revocation and concurrency integration tests | Independent verifier/trust-root review |
| Halt/admission race | PostgreSQL order transaction locks durable halt state | Existing independent-connection race tests | Expand to all future application entry points |
| Tenant cross-access | Authenticated tenant transaction and RLS | Existing tenant/RLS integration tests | Independent review of production DB roles, grants and deployed RLS |
| Crash / duplicate processing | Durable outbox/inbox/idempotency controls | Existing PostgreSQL concurrency/recovery suites | Operational crash drills and restore tests in Priority 8 |

## 4. Changes in this branch

1. `PaperExecutionWorkflow` is explicitly documented as legacy SQLite-only and now requires `legacy_mode=True`; default construction fails closed.
2. Existing SQLite workflow fixtures opt in explicitly.
3. New `tests/test_phase7_execution_boundary.py` probes common order/execution paths and verifies that the WSGI API exposes no trading routes and that health reports live execution disabled.

## 5. Acceptance gates

Priority 7 is **not yet accepted**. Required before closure:

- Exact-head required GitHub workflows pass, including PostgreSQL 16 integration and security checks.
- Add negative tests that instantiate `PostgresPaperExecutionWorkflow` with SQLite or mixed-store dependencies and verify rejection.
- Review all repository deployment/composition roots, worker entry points, CLI commands and scheduled jobs for direct SQLite ledger construction. The current API route audit alone is not sufficient.
- Run deployed gateway/proxy route probes and confirm no alternate method/path reaches an order handler.
- Independent Security and Risk reviewers inspect signed-approval trust binding, RLS/grants, kill-switch locking, runtime identity and paper-only network/credential boundary.
- Record any accepted exception or unresolved risk in the risk register with owner and expiry.

## 6. Explicit non-goals / safety

- No Live Trading, broker, custodian or exchange dispatch.
- No new order HTTP route.
- No changes to signature format, cryptographic algorithms, trust roots, trusted key material, KMS or HSM.
- No claim of production readiness, external penetration testing, or independent third-party approval.
- Priority 8 still owns deployed KMS/HSM, secrets rotation, TLS, backup/restore, measured RPO/RTO, worker supervision, observability and penetration testing.


## 7. Verified merge and CI evidence

- PR #144 merged to `main` at merge commit `8c465966e7bf69af1c2a6a055a561088f436db8e`.
- Tested PR head: `cb8b81f745f426bcba0602ed7488551e31ad0be9`.
- All six exact-head workflows passed: NEXORA CI, PostgreSQL 16 Integration, NEXORA PostgreSQL Integration, Security Checks, Browser E2E and OIDC/JWT.
- NEXORA CI and Security Checks each reported 839 passed / 81 skipped.
- Post-merge main workflows for NEXORA CI, Security Checks and OIDC/JWT also passed; post-merge test and security logs each reported 839 passed / 81 skipped.
- This is GitHub CI evidence, not a substitute for external penetration testing or independent human Security/Risk sign-off.

## 8. Repository enumeration limitation

The inspected package manifest defines no CLI entry point or console script. The common deployment entry files checked (Dockerfile, compose file, Procfile, Python module entry point, CLI and worker module locations) were not present at those paths. However, a complete repository-wide source-tree enumeration and all worker/deployment composition roots have not yet been conclusively verified. Therefore, do not interpret the API and workflow inventory in this report as proof that no other internal caller exists. Complete this enumeration before declaring all execution paths audited.
