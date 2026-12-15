# Stage 6 — Focused Disposition of 105 Previously Unreviewed Files

**Initial review baseline:** `main` at `a3d0126a64605a32fe1bd62ad1fd3af4510c49aa`\n**Current matrix baseline after Stage 7 kickoff:** `main` at `ec0cf183230740ca38afee00722ff5f4145b77b8`  
**Date:** 2026-12-15  
**Review type:** focused repository review; not independent third-party or production certification.

## Inventory

All 105 paths previously marked `NOT_REVIEWED` were fetched and inspected at focused level. The group contains 98 Markdown records, one GitHub Actions workflow, one PostgreSQL migration, four Python test modules and one standalone Quant reference implementation. The full path-by-path register is the Stage 6 CSV matrix; this report records the common findings and dispositions.

## Confirmed findings

1. **P3-LIQ-001 — Repository gap closed.** Current `profiles.py` validates and preserves `liquidity_need_days`, includes it among mandatory facts, and flags liquidity review. With `SUITABILITY_POLICY_APPROVED=False`, all otherwise complete profiles remain `UNASSESSED`; provisional profile thresholds are not applied. Tests cover missing, zero and extreme liquidity needs. The older P3 audit's statement that liquidity is unused is superseded. The suitability policy itself remains unapproved.
2. **P2-KEY-001 — Repository tenant-key defect closed.** PR #281 and #282 are merged. The old P2 report's claim that tenant binding is absent is superseded. Production IdP, tenant directory, jti/session revocation, MFA and KMS/HSM operational gates remain open.
3. **P4-ECB-001 — Live reference smoke test evidence exists.** Dedicated ECB workflow run [#49240429137](https://github.com/blindmoon2020/NEXORA/actions/runs/49240429137) passed on exact head `4b6de027861439340b58c9740c5e9eecb29fd3cd`. It validates a daily statistical USD/EUR reference rate only, not executable FX quotes, intraday prices, bid/ask, liquidity or commercial client data rights.
4. **P4-QUANT-001 — Standalone reproduction re-executed.** A separate Python calculation reproduced two-asset volatility `0.09309493362512627`, three-asset/two-FX volatility `0.005580467983661091`, risk contribution sum approximately `1.0`, and compounded FX returns `0.01505` and `-0.01495`. This is a second calculation by the current reviewer, not external independent Quant sign-off; data are synthetic.
5. **P4-INGEST-0029 — Least-privilege writer present.** Migration 0029 defines a NOLOGIN owner/runtime split and a fixed SECURITY DEFINER ingestion function that checks signed tenant context, `market_data:write`, provider/instrument/territory/purpose/storage/validity/retention rights, locks entitlement `FOR SHARE`, and writes provenance atomically. PR #278 exact-head PostgreSQL 16 tests passed. No approved Staging composition currently uses this writer.
6. **ST7-APP-COMPOSITION-001 — Stage 7 deployment gap remains.** PostgreSQL composition and supervised DB-local worker code exist, with real PostgreSQL tests for role constraints, idempotency, rollback, retry/dead-letter and crash recovery. Deployed entry-point wiring, actual Staging identities, production signer/KMS, external reconciliation and independent reviews remain open.
7. **DOC-DRIFT-001 — Historical status drift.** Several older documents contain pre-merge or pre-repository-creation claims, including private/single-repository assumptions, PR #41 pending, tenant-key finding open, and obsolete test counts. Historical documents are retained; README, Master Roadmap and dated audit addenda are the current status sources.

## Executable-file review

- `.github/workflows/p4-ecb-live-data.yml`: manual, scheduled and push-triggered opt-in live smoke test; no credentials; dedicated workflow only.
- `db/postgresql/0029_least_privilege_market_ingestion.sql`: constrained role and SECURITY DEFINER write boundary; no direct runtime table grants.
- `tests/integration/test_ecb_live_reference_data.py`: bounded network retries, response cap, CSV schema/series identity, finite positive values, unique ascending dates and seven-day freshness.
- `tests/test_data_entitlement_rights_matrix.py`: inactive status, separate display/redistribution/external-AI/storage rights and time-window boundary tests.
- `tests/test_entitlement_aware_candle_store.py`: denied rights never reach storage; tenant/provider/retention mismatch rejection; raw non-tenant store incompatibility.
- `tests/test_p4_external_reference_reproduction.py` and `tools/independent_quant/p4_reference_reproduction.py`: standalone standard-library reproduction with fixed known answers; no production-package imports.

## Remaining Stage 6 gates

P1 trusted egress evidence and external immutable audit; P2 production IdP/membership and session revocation; P3 approved suitability policy; P4 licensed market-price source, authoritative calendar/instrument master, independent Quant sign-off and approved Staging; P5 production KMS/HSM and off-database audit anchor; P6 external accounting/reconciliation; P7 deployed worker/approval operations and independent Risk/Security; P8 off-site immutable backup, witnessed restore and measured RPO/RTO.

## Test accounting and decision

Latest verified main CI before this review: 1,021 passed / 149 skipped. Skipped tests are not counted as passed. PostgreSQL Integration, PostgreSQL 16 Integration, Security, Browser E2E and OIDC/JWT passed on the last verified main commit. The ECB live run passed on its own exact workflow head. No source-line coverage percentage is measured.

**Stage 6 remains OPEN / NOT ACCEPTED at 99%.** Focused review of the 105-file pending inventory is complete; that is not equivalent to engineering completion, external data approval, independent sign-off or 99% source coverage. Paper-only; live trading disabled.


## Test observability hardening on this review branch

The six primary GitHub Actions workflows were updated to invoke pytest with `-ra` so skipped-test reasons appear in exact-head logs rather than only an aggregate skip count. This does not change skip behavior or weaken tests. It is intended to identify which skips are covered by separate PostgreSQL 16/Browser/OIDC workflows and which remain unexecuted. The final acceptance report must keep skipped cases separate from passed cases.


## Exact-head skip-reason audit and corrective workflow inclusion

The NEXORA CI log on this branch's prior head listed the 149 skips with reasons. The categories are:
- Browser E2E tests: run in the dedicated Browser E2E workflow.
- OIDC/JWT tests: run in the dedicated OIDC workflow.
- PostgreSQL API, outbox, runtime-role, approval-race, backup/restore, migration lifecycle and integration tests: run in the dedicated PostgreSQL Integration and PostgreSQL 16 workflows.
- Optional CVXPY optimizer tests: run in the separate optional optimizer job.
- Live ECB smoke test: opt-in and run in its dedicated scheduled/manual workflow (successful run #49240429137).
- One PostgreSQL storage TLS-factory test was skipped in the base job because psycopg was not installed and was not in the dedicated PostgreSQL test command. The PostgreSQL Integration workflow is now updated on this branch to include `tests/test_postgres_storage.py`, so that case executes with the PostgreSQL dependency installed. Exact-head PostgreSQL workflow evidence is pending.

No skip has been relabeled as pass. The final Stage 6 PR must be rechecked after the new PostgreSQL integration command completes.


## P1/P2 cross-module recheck — 2026-12-15

- Current `evaluate_data_egress()` denies every non-public external destination regardless of caller-supplied flags. `EgressGateway` requires a trusted external-approval verifier even for public external-AI use; missing/unverified approval and audit failure block transmission.
- `PostgresEgressAuditSink` and real PostgreSQL integration tests exist. The tests verify authenticated tenant context, RLS isolation, append-only mutation denial and persistence under a non-owner role. Production orchestration wiring and production entitlement/approval verifier remain unproven.
- `AuthenticationBoundary` requires a revocation store and checks issuer-scoped `jti` on every authentication. PostgreSQL membership and token-revocation stores have integration tests. Production IdP, account-disable/logout propagation, revocation SLA, role-specific MFA and operational security remain open.


## Matrix refresh after Stage 7 kickoff

PR #284 and PR #286 merged two additional tracked files into current main: `docs/STAGE7_DECISION_PAPER_EXECUTION_ACCOUNTING_PLAN.md` and `tests/test_paper_execution_runtime_composition.py`. The current recursive tree now contains 376 tracked files and 375 audit targets. Both Stage 7 files and this focused disposition report were inspected and added to the Stage 6 matrix. Current matrix: 375 unique paths, 366 REVIEWED_FOCUSED, 9 REVIEWED, 0 NOT_REVIEWED; exact path-set equality is rechecked on this branch.


## PR #287 exact-head verification

PR #287 merged at `7f1dfc321454342d9b752ad094809b2ad1a3ee52`. On the exact PR head `b184ffbfb4a524ecb28dd1cbaaed6830d456aa8e`, all six required workflows passed: NEXORA CI, Security Checks, PostgreSQL Integration, PostgreSQL 16 Integration, Browser E2E and OIDC/JWT. NEXORA CI reported 1,029 passed / 149 skipped. PostgreSQL Integration ran the expanded test command including `tests/test_postgres_storage.py`; the workflow completed successfully. Skips in the base suite remain disclosed and are not counted as passes.
