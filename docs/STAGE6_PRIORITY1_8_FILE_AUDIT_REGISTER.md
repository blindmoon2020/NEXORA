# Stage 6 — Comprehensive File-by-File Audit of Priorities 1–8

**Status:** IN PROGRESS — baseline established; source inventory and per-file evidence review are pending.  
**Started:** 2026-12-13  
**Base:** `main` at `f1c3ce0dbcebd0d9666a9439f44f40b1ff36b8dd`  
**Audit branch:** `audit/stage6-priority1-8-file-audit`  
**Policy:** no direct edits to `main`; no destructive changes; paper execution only; no customer data, production secrets, or paid services assumed.

## 1. Purpose

Perform a complete, evidence-based audit of every in-scope source, test, migration, workflow, configuration, operational script, and architecture document for NEXORA Priorities 1–8. Record each finding, severity, affected path, reproducible evidence, corrective decision, owner/action, and verification result. This document is the durable audit register; it is not a declaration that the audit is complete.

## 2. Verified repository baseline

- Repository: `blindmoon2020/NEXORA`; visibility: public; default branch: `main`.
- Latest observed main commit: `f1c3ce0dbcebd0d9666a9439f44f40b1ff36b8dd` (2026-12-13).
- The commit's five push workflows completed successfully: NEXORA CI, NEXORA Security Checks, PostgreSQL 16 Integration, NEXORA PostgreSQL Integration, and NEXORA OIDC JWT Verification.
- GitHub combined commit status endpoint returned no legacy status entries; the five completed Actions runs above are the CI evidence used here.
- Stage 5 was documented closed for repository implementation and CI-verifiable behavior after PRs #205, #207, #210 and #211. Its record reports PR #211 at 934 passed / 131 skipped and five successful post-merge workflows. Skipped tests are not passed tests.
- Stage 5 explicitly does **not** certify production readiness. Outstanding external controls include production KMS/HSM and signer custody, off-database immutable audit anchoring, persistent Staging, real IAM/LOGIN lifecycle, TLS/ingress, monitoring/incident response, and independent Security/Database/Risk sign-off.
- Priority 8's backup/recovery record distinguishes repository-level PostgreSQL 16 CI implementation from external production acceptance: remote immutable/off-site storage, real KMS/HSM, independent restore witness, operational RPO/RTO, Staging, and independent sign-offs remain open.
- No source-line coverage percentage is claimed. No 99% engineering score is assigned until the denominator, test inventory, skipped-test treatment, and acceptance criteria are explicitly measured.

## 3. Audit rules and evidence standard

For every file, record:
1. Path, file role, owning Priority, dependency/interface links, and whether active, deprecated, duplicated, or dead.
2. Security and tenant boundaries; input validation; failure behavior; secrets/data handling; authorization; auditability.
3. Correctness, numerical/accounting invariants, concurrency/transaction semantics, idempotency, recovery and migration safety where applicable.
4. Test mapping: unit, property/known-answer, integration, PostgreSQL 16, adversarial/negative, regression, E2E and CI workflow evidence.
5. Findings with severity: **Critical / High / Medium / Low / Informational**.
6. Decision: **Keep / Fix / Refactor / Replace / Remove / Defer (external gate)**, with rationale and evidence.
7. A corrective PR and exact-head test evidence for accepted code changes. No change is accepted based only on documentation or a green unrelated workflow.

Tests must be real and reproducible in the declared environment. PostgreSQL-specific claims require PostgreSQL integration evidence. Synthetic fixtures are engineering evidence only and must never be represented as licensed real-market or production data. Skips are reported separately. A test pass count is not code coverage; coverage must be measured independently if used.

## 4. Priority-by-priority audit register

| Priority | Audit focus | Initial disposition |
|---|---|---|
| 1 | Cybersecurity, client-data protection, identity/security foundations | Source inventory and file-level audit pending |
| 2 | Identity verification, authentication, authorization and onboarding controls | Source inventory and file-level audit pending |
| 3 | Investor suitability, behavioral/psychological profiling and consent/data governance | Source inventory and file-level audit pending |
| 4 | Market data, technical/fundamental/quantitative research, provenance, FX/calendar and validation | Previously documented as not accepted at 99%; independent Quant/Security review, approved free/licensed provider and Staging evidence remain unverified |
| 5 | Concurrency, transactions, tenant isolation, runtime permissions and audit integrity | Stage 5 repository/CI scope documented closed; independently re-audit implementation and regression dependencies |
| 6 | Portfolio/order/fill lifecycle, accounting and reconciliation | Previously documented backend-core acceptance is not assumed to equal end-to-end product acceptance; re-audit application workflow wiring and accounting lifecycle |
| 7 | Risk Gate, approvals, kill switch, suitability propagation and paper execution admission | Re-audit all entry points, persistence/workflow wiring, race/revocation/dual-control behavior and independent Risk/Security gates |
| 8 | Backup, encryption, key lifecycle, restore, crash recovery and operational resilience | Repository CI scope has substantial evidence; production/external gates remain open as documented |

## 5. Audit sequence

- **6.1 Inventory:** obtain the authoritative repository file tree and map all files to Priorities 1–8, shared infrastructure, tests, migrations, workflows and docs.
- **6.2 Architecture and dependency map:** identify trust boundaries, data flows, persistence paths, entry points and cross-priority dependencies.
- **6.3 File-level review:** inspect each in-scope file and its tests; log findings with exact paths and evidence.
- **6.4 Adversarial validation:** add/run negative, boundary, concurrency, migration, crash and cross-tenant tests where evidence is missing.
- **6.5 Remediation decisions:** prioritize Critical/High findings; create isolated corrective branches/PRs; do not rewrite sensitive trust roots without explicit review.
- **6.6 Verification:** run exact-head required workflows, targeted tests and post-merge regression only after review; record counts, skips, versions and commit hashes.
- **6.7 Acceptance:** score each Priority against predeclared measurable gates. A Priority cannot be called 99% complete based on subjective judgment or aggregate test counts.

## 6. Initial decisions

- **D-001 — Stage 5 boundary:** retain the repository/CI closure as a scoped engineering milestone; do not promote it to production security acceptance. Evidence: Stage 5 closure record and exact post-merge workflow history.
- **D-002 — Priority 8 boundary:** retain CI-verifiable backup/recovery engineering as a separate scope from production backup/restore acceptance. External KMS, object storage, independent witness, Staging and RPO/RTO remain blockers.
- **D-003 — 99% measurement:** do not report an overall engineering percentage until all files and acceptance controls have a measured denominator, severity-weighted findings, test evidence, and explicit treatment of skips/external gates.
- **D-004 — Change control:** all Stage 6 remediation is isolated on dedicated branches and proposed through PRs. Preserve original repositories and avoid direct `main` edits.

## 7. Findings log

No file-level finding is recorded as confirmed yet. Findings will be added only after the relevant source and test files are fetched and inspected. The absence of findings in this initial register is not evidence that the code is defect-free.

## 8. Repository inventory — completed 2026-12-13

The recursive Git tree was retrieved directly from GitHub for `main`; GitHub returned `truncated=false`.

- Tree SHA: `b414de993c141ca2bb8821274dcd2cf29dfeef6d` (tree root).
- Total entries: **360** = **325 files (blobs)** + **35 directories**.
- Top-level file counts: `.github` 7; benchmarks 2; database/migrations 24; docs 90; education 8; ops 9; scripts 1; source 91; tests 84; web 3; root files 6.
- Source inventory: 91 files under `src/`.
- Test inventory: 84 files under `tests/`.
- Documentation inventory: 90 files under `docs/`.
- PostgreSQL SQL inventory: 24 files under `db/` (includes migration SQL).
- CI workflows: 6 files under `.github/workflows/`.
- Root files include `.env.example`, `.gitignore`, `CHANGELOG.md`, `README.md`, `SECURITY.md`, and `pyproject.toml`.

The complete file list is available from the GitHub tree response for the base commit. Inventory completion does **not** mean all 325 files have been individually reviewed.

## 9. Preliminary file-level observations (not final findings)

These observations are limited to the exact files fetched during the initial audit slice. They must be cross-checked against all callers, migrations, tests and runtime configuration before remediation decisions.

| ID | Priority | Paths inspected | Observation / evidence | Preliminary severity | Decision |
|---|---|---|---|---|---|
| OBS-001 | 1 | `docs/STAGE1_SECURITY_FILE_LEVEL_AUDIT_v0.7.0.md` | This is explicitly dated 2026-12-06 and uses an earlier baseline. Its statements that there is no OIDC/JWT verification are historical; current `src/nexora/security/identity.py` and `oidc.py` now contain token-verification and tenant-membership contracts/adapters. | Informational (documentation freshness) | Keep as historical evidence; do not use as current-state description. Update current audit/architecture index to point to later evidence, without rewriting historical findings. |
| OBS-002 | 2 | `src/nexora/security/identity.py`, `src/nexora/security/oidc.py`, `src/nexora/api/app.py`, `pyproject.toml` | OIDC verification is implemented through injected JWKS resolver / optional PyJWT dependency; deployment issuer, audience, JWKS endpoint, TLS/network, token key lifecycle and real identity-provider operation are not established by source alone. API docstring limits routes to health, session introspection and licensed market-data reads. | High (operational acceptance gap; not a confirmed code defect) | Defer external production identity-provider and deployment proof; audit config, tests, route inventory and fail-closed behavior next. |
| OBS-003 | 3 | `src/nexora/portfolio/profiles.py` | Module explicitly labels five profile thresholds provisional product-policy inputs, not validated risk advice or automatic allocations. The code assesses mandate constraints and returns human-review eligibility; it does not evidence a validated psychometric/behavioral instrument. | High (product/suitability acceptance gap) | Keep as a limited mandate comparison primitive; do not market as a validated psychological test or automatic suitability determination. Require approved questionnaire, validation, consent/privacy, jurisdictional review and human governance before customer use. |
| OBS-004 | 6–7 | `src/nexora/execution/workflow.py`, `src/nexora/runtime/paper_execution.py`, `src/nexora/execution/postgres_store.py`, `src/nexora/execution/postgres_approval.py` | Legacy `PaperExecutionWorkflow` is explicitly SQLite-only and requires `legacy_mode=True`; the production-intended composition root builds `PostgresPaperExecutionWorkflow` with PostgreSQL approval/order/operations/reconciliation stores. Both paths and all entry points must be audited to ensure the legacy path cannot be selected in deployed composition. | Medium (boundary/regression risk to validate) | Keep compatibility path only if every production entry point fails closed and tests prove no SQLite ledger is wired into deployed runtime. |
| OBS-005 | 4 | `docs/PRIORITY4_ENGINEERING_ACCEPTANCE_STATUS_2026-12-09.md` | Prior evidence documents strong synthetic multi-asset/FX/quant CI but explicitly withholds 99% acceptance pending independent Quant/Security review, authorized provider rights and Staging validation. | High (external validation gate) | Retain NOT ACCEPTED until the missing independent and licensed-data evidence exists; do not treat synthetic benchmark success as real-market validation. |
| OBS-006 | 8 | `src/nexora/security/backup_encryption.py`, `docs/PRIORITY8_BACKUP_RECOVERY_SECURITY_ACCEPTANCE.md` | Encryption uses AES-256-GCM and delegates DEK generation/wrapping/rotation/revocation to KMS contract; documentation says no real KMS/HSM provider is configured. | High (external production gate) | Keep provider-neutral contract; do not enable production backup encryption claims until a real approved KMS/HSM adapter, IAM/custody and independent evidence exist. |

### Exact paths fetched in this initial slice

- Documentation: `docs/STAGE1_SECURITY_FILE_LEVEL_AUDIT_v0.7.0.md`, `docs/PHASE1_3_COMPLETE_ENGINEERING_AUDIT.md`, `docs/PHASE1_CORE_RISK_ENGINEERING_ACCEPTANCE.md`, `docs/PHASE2_AI_INTELLIGENCE_ACCEPTANCE.md`, `docs/PHASE3_POSTGRES_RISK_STATE_STORE_ACCEPTANCE.md`, `docs/PRIORITY4_ENGINEERING_ACCEPTANCE_STATUS_2026-12-09.md`, `docs/PRIORITY6_FILE_LEVEL_AUDIT_2026-12-09.md`, `docs/PRIORITY7_EXECUTION_PATH_AUDIT_2026-12-09.md`, `docs/PRIORITY8_BACKUP_RECOVERY_SECURITY_ACCEPTANCE.md`.
- Runtime/source: `src/nexora/security/identity.py`, `src/nexora/security/oidc.py`, `src/nexora/api/app.py`, `src/nexora/portfolio/profiles.py`, `src/nexora/execution/workflow.py`, `src/nexora/runtime/paper_execution.py`, `src/nexora/portfolio/risk_gate.py`, `src/nexora/execution/postgres_store.py`, `src/nexora/execution/postgres_approval.py`, `src/nexora/security/backup_encryption.py`.
- Tests/config: `tests/test_paper_execution_workflow.py`, `tests/test_postgres_paper_order_store.py`, `pyproject.toml`.

## 10. Current blockers to full audit execution

- The recursive repository inventory is now complete, but 325 individual files still require systematic disposition; the initial slice above is not exhaustive.
- Need a dependency-aware mapping from all source files to all tests, migrations, workflows and priorities.
- Need exact test runs for uncovered behavior and independent evidence for all external gates. This connected GitHub surface can inspect source and GitHub Actions evidence, but it does not provide a local PostgreSQL instance or independent human reviewer.
- The PR #213 exact-head Actions workflows have not started/returned yet; no PR CI pass is claimed.

---
**Last updated:** 2026-12-13 — recursive inventory completed; initial cross-priority source review started.
