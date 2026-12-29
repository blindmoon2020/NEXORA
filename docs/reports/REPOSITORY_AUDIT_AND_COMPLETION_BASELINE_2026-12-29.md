# NEXORA Repository Audit and Completion Baseline — 2026-12-29

## Executive decision

This is a repository-state and delivery baseline based on the live GitHub repository, the current `main` tree, the existing audit register, current open pull requests, and exact-head CI evidence available on 2026-12-29.

**Overall product completion estimate: 42.5%** under the explicit equal-weight eight-stage model in Section 4. This is a planning baseline, not a mathematically exact or independently certified percentage. No approved weighted work-breakdown structure currently exists; therefore a claim of exact completion would be misleading.

**Repository-wide audit status: IN PROGRESS, not closed.** The current repository contains 488 tracked files. The legacy Stage 6 matrix contains 383 file records; 104 current files (excluding the matrix file itself) are not represented. 322 of the 383 matrix records still have `PENDING_INDEPENDENT` reviewer status. A recorded/model review is not an independent sign-off.

No merge, production migration, customer onboarding, or live execution is authorized by this report.

## 1. Repository snapshot

- Repository: `blindmoon2020/NEXORA`
- Default branch: `main`
- Visibility: public
- Current main SHA at audit: `aec7392cd9d9d7de43ff2cbaa9e51ae52b884d77`
- Main commit date: 2026-12-28
- Main tracked blobs: 488
- Source files under `src/`: 115
- Test files under `tests/`: 116
- SQL files: 38 (36 PostgreSQL migrations plus two operational SQL files)
- Documentation files under `docs/`: 161
- GitHub Actions workflow files: 14
- Operational files under `ops/`: 24

The current main README still describes NEXORA v0.8.2 and a dashboard prototype. It is not a complete reflection of the current open PR chain and the latest December 29 evidence. The master roadmap in main also contains older checkpoints and must be reconciled with current PR and CI evidence.

## 2. File-level audit coverage

The existing file matrix `docs/audits/STAGE6_331_FILE_AUDIT_MATRIX.csv` contains 383 file rows (the filename is historical; it is not the current row count).

Comparison against the current main tree:
- Current tracked blobs: 488.
- Matrix records: 383.
- Stale matrix paths: 0.
- Current files not represented in the matrix: 105, of which one is the matrix file itself.
- New/current files requiring disposition: 104.

Reviewer-status distribution across the 383 matrix records:
- `PENDING_INDEPENDENT`: 322
- `PENDING_OWNER_APPROVAL`: 11
- `MODEL_REVIEWED_STATIC_RLS_SWEEP_CI_PASS`: 23
- `MODEL_REVIEWED_CI_PASS`: 8
- `MODEL_REVIEWED_EXTERNAL_SIGNOFF_PENDING`: 1
- `MODEL_REVIEWED_EXTERNAL_REVIEW_PENDING`: 3
- `MODEL_REVIEWED_PRIOR_AUDIT`: 15

These statuses do not imply that 322 files are defective; they mean that the matrix itself does not contain independent acceptance for those records. The 104 uncovered files require classification and file-by-file disposition before the repository-wide audit can be called complete.

## 3. Branch and pull-request audit

At the time of this snapshot, the repository had 15 open PRs; PR #412 was subsequently opened for the workflow action update, bringing the open total to 16.

### Stacked temporal / backup-rewrap chain

| PR | Base | Head | Exact-head evidence known in this audit | State |
|---:|---|---|---|---|
| #391 | main | p4/postgres-temporal-provenance-main-v2-2026-12-28 | PostgreSQL 16 push + PR passed; two-hour Worker Soak passed; 85/85 in each PG16 run | Open, ready |
| #401 | #391 branch | security/backup-rewrap-persistence-2026-12-29 | CI, Security, PostgreSQL Integration, OIDC/JWT and PG16 passed; 126/126 PG16 | Open, Draft |
| #409 | #401 branch | security/rewrap-crash-recovery-2026-12-29 | CI, Security and PG16 passed; 126/126 PG16 | Open, Draft |
| #410 | #409 branch | security/rewrap-kms-context-recovery-2026-12-29 | CI, Security and PG16 passed; 126/126 PG16 | Open, Draft |
| #411 | #410 branch | security/rewrap-pg16-s3-e2e-2026-12-29 | CI, Security and PG16 passed; 126/126 PG16; PG16 + versioned S3 crash/recovery E2E passed | Open, Draft |

The exact-head two-hour Worker Soak for #391 completed successfully:
- 7,200 seconds; PostgreSQL 16.
- 3,901,130 successful operations; zero failed operations.
- 541.824 operations/second.
- P95 38.132 ms; P99 42.332 ms.
- Artifact ID 18151646859; ZIP SHA-256 `a3427bd0058b05727af60df88f51ba18c8da303a3ec7665d04ab48111f7b680f`, matching the GitHub artifact digest.

This is synthetic CI evidence only; it is not a production SLO or capacity guarantee. The KMS adapter used by #411 is in-process/test-only, not production KMS/HSM.

The chain is correctly stacked by base SHA. It must be integrated in dependency order, not as five independent PRs. #401 depends on migration 0037 in #391; migration 0038 is in #401; #409/#410/#411 progressively add recovery, purpose-bound KMS context and end-to-end crash acceptance.

### Other open PR workstreams

- #393 dashboard prototype; #404 is stacked on #393 and connects the portfolio view to an authenticated API.
- #399 roadmap/status documentation update.
- #398 PostgreSQL monitoring snapshot CI.
- #394–#396 legacy backup recovery design/inventory/rewrap work.
- #397, #400 and #407 contain overlapping KMS v2 reconciliation/port work and need one canonical integration path.
- #412 updates GitHub Actions to Node 24-compatible pinned releases.

Branch comparisons returned no behind commits for the reviewed open PR heads relative to their stated bases. This does not mean they are merge-ready: dependency ordering, review, checks and safety gates still apply.

No independent PR reviews were present on the five PRs #391/#401/#409/#410/#411 at the time checked. Do not treat author comments or AI review as independent approval.

## 4. Product completion model

There is no approved weighted work-breakdown structure in the repository. To give a transparent planning estimate, this baseline assigns equal weight (12.5 points) to each of the eight product stages. Stage percentages reflect implementation, automated tests, documentation and operational/independent acceptance evidence; external gates are not counted as complete merely because interfaces or synthetic tests exist.

| Product stage | Estimated completion | Evidence / principal remaining work |
|---|---:|---|
| 1. Cybersecurity and data protection | 45% | Strong code and CI foundations; production egress governance, KMS/HSM custody, pen test, incident response and operational monitoring remain |
| 2. Identity, KYC/KYB and jurisdiction compliance | 35% | Membership, session and revocation foundations exist; production IdP/MFA, real KYC/KYB, legal scope, witnessed dual-control/recovery drills and retention approval remain |
| 3. Investor suitability and behavioral profiling | 60% | Synthetic policy/consent/evidence/contradiction/review/appeal workflow and regression tests accepted; validated questionnaire, approved thresholds, durable persistence, API/UI and P2 approval remain |
| 4. Data Gateway and data quality | 45% | Entitlement/provenance/temporal foundations exist; PR #391 is not merged, broad authorized tradable data, persistent ingestion Staging and independent Quant/data-rights review remain |
| 5. Research and AI intelligence | 30% | Orchestration and research foundations exist; governed live provider integrations, privacy review, evaluations, drift monitoring and independent validation remain |
| 6. Portfolio construction and independent risk | 45% | Portfolio/risk models and deterministic tests exist; independent model validation, liquidity/nonlinear/market-impact breadth, authorized data and approved risk/suitability integration remain |
| 7. Decision, paper execution and accounting | 55% | PostgreSQL paper order/fill/outbox/reconciliation foundations and recovery tests exist; full accounting lifecycle, settlement, correction/reversal, external reconciliation and persistent operational supervision remain |
| 8. Web, API, mobile and localization | 25% | Prototype/dashboard and API foundations exist; #393/#404 remain open; production auth/BFF, complete workflows, mobile, accessibility and expert-reviewed localization remain |

Equal-weight result: (45 + 35 + 60 + 45 + 30 + 45 + 55 + 25) / 8 = **42.5%**.

This estimate is more honest than the earlier 70–80% infrastructure estimate being applied to the whole product. It is a stage-level planning score, not code coverage, test coverage, legal readiness, or production certification. The score should be recalculated after the 104 uncovered files are reviewed and the product-owner approves the work-breakdown weights.

## 5. Engineering and operational acceptance boundary

The current repository and CI provide substantial evidence for:
- Python domain logic and regression tests.
- PostgreSQL migrations, tenant context, RLS foundations and least-privilege patterns.
- Transactional Outbox/Inbox, idempotency, lease fencing and crash/replay tests.
- Paper execution and Decimal reconciliation foundations.
- Local S3-compatible backup and PostgreSQL 16 synthetic recovery.
- P3 synthetic suitability orchestration.

The following remain open and must not be reported as completed:
- Independent Security, Risk, Database and Operations sign-offs.
- Production KMS/HSM, key custody, rotation and compromise-response drills.
- Persistent isolated Staging with actual runtime identities, TLS, monitoring and incident ownership.
- Off-database immutable audit anchoring and independently witnessed external backup restore.
- Measured operational RPO/RTO at agreed data volumes.
- Licensed market-data rights and authorized real-data Staging.
- Expert-approved suitability policy and validated questionnaire/psychometrics.
- Independent Quant validation and broader portfolio-risk acceptance.
- Complete decision-to-accounting workflow and operational reconciliation.
- Production-grade web/API/mobile workflows and localization.
- Jurisdiction-specific legal/compliance approvals and commercial operating model.

Paper Trading remains the default. Live execution remains disabled.

## 6. GitHub Actions and repository governance findings

The workflow audit found older Node.js 20-targeting action revisions in CI, free lab, free staging and the two-hour Worker Soak workflows, plus a floating `actions/checkout@v7` reference in the P4 ECB workflow.

PR #412 replaces these with immutable SHA pins for:
- checkout v7.0.1
- setup-python v7.1.0
- upload-artifact v7.0.2

The five modified files were re-fetched from the PR branch and checked for the old action SHAs and floating checkout reference. **Important branch-chain finding:** PR #391's current head still contains old checkout/setup-python/upload-artifact references in its free-lab, free-staging and two-hour soak workflows, and a floating checkout tag in P4 ECB. PR #412 targets main only; it does not yet update the stacked #391 → #401 → #409 → #410 → #411 chain. The action update must be ported/reconciled into that chain and exact-head CI rerun before the Node 20 warning can be called closed across the active PRs.

The GitHub repository has an active main-branch ruleset (`NEXORA-main-protection`, enforcement `active`). It blocks branch deletion and non-fast-forward updates and requires status contexts `test` and `security`. However, the ruleset currently requires **zero approving reviews**, does not require code-owner review, does not require last-push approval, does not require review-thread resolution, and sets `strict_required_status_checks_policy=false`. Therefore the ruleset is active, but the independent human-review and strict up-to-date-branch gates are not enforced. Expand the ruleset to require at least one independent approval and the complete exact-head CI/Security/PostgreSQL 16/integration checks before production-sensitive merges.

For main SHA `aec7392cd9d9d7de43ff2cbaa9e51ae52b884d77`, eight workflow runs were retrieved as successful in the latest completed successful group. Later runs on the same SHA included cancelled attempts. Cancelled is not passed; the current branch rules should require successful exact-head checks.

## 7. Ordered remediation and completion plan

1. Finish the 104-file gap review and refresh the audit matrix against current main.
2. Establish enforceable main-branch rules: required exact-head CI, Security, PostgreSQL 16, integration and review checks; verify the rules by a controlled test PR.
3. Complete PR #412 checks and independent review, then integrate the action update only through the approved PR process.
4. Reconcile duplicate KMS PRs (#397/#400/#407) into one canonical dependency chain; retain the backup chain order #391 → #401 → #409 → #410 → #411.
5. Obtain independent Security/Database/Risk review; complete production KMS/HSM and witnessed restore evidence before production acceptance.
6. Continue P3 only within the approved synthetic lane until P2 is independently accepted; do not enable real investor data or customer-facing suitability.
7. Complete Data Gateway/Quant and Portfolio/Risk with approved data rights, independent quantitative reproduction and policy sign-off.
8. Complete Paper Execution, Reconciliation, Accounting, product UI/API/mobile and operational readiness; retain paper-only mode until all independent gates are approved.

## 8. Audit limitations

This report is based on GitHub repository metadata, current tree inventory, selected critical source/test files, existing audit documents, open PR metadata, workflow definitions and CI evidence. It is not a full line-by-line review of all 488 files, a penetration test, legal opinion, independent model validation, production deployment assessment or external certification.

The repository-wide audit remains OPEN until:
- all 488 current files have an explicit current-SHA disposition;
- all critical/high findings have reproducible remediation or an authorized risk decision;
- independent reviewers provide signed findings;
- branch protection and exact-head CI gates are enforced;
- all external and operational acceptance evidence is attached.

**Decision:** Continue engineering and synthetic testing. Do not merge the stacked security/data PRs or enable production investor data, production backup custody, or live trading solely on the basis of CI success.


## Live verification addendum — 2026-12-29 (17:15 UTC)

### Actions pin propagation

The Node 24-compatible action revisions from PR #412 were propagated into the five workflow files on the stacked branches for PRs #391, #401, #409, #410 and #411. The changes were committed on each branch; the branch heads have changed and must be treated as new CI subjects.

- PR #391 head: `037a0e4ddbe2de8f99a87fd067ce764ff9acb567`
- PR #401 head: `8884dcd19e08d8d1ea76cc8ae47e7e6b9150c5e5`
- PR #409 head: `13c9a883aa2d747aa1a777e7b4e7b8398dd98d6b`
- PR #410 head: `857cc17b6286673a147ac569efc742f761ce1eca`
- PR #411 head: `80f6ab95d95a3b6290126e7334cf7549f31a746b`

The new exact-head runs are not all complete. At this snapshot, #391 and #401 have fresh CI in progress; #411 has fresh CI pending/in progress. The PR-event query returned no runs for #409 and #410, so their fresh push-triggered workflow results still need to be inspected. Do not treat the pin propagation as fully CI-accepted yet.

### Latest PostgreSQL 16 / Worker Soak results

- PR #412 PostgreSQL 16 run `52568807506`: success; artifact `postgres16-worker-recovery-metrics-52568807506`, digest `sha256:53973a063316abb1d30bad2b58b4fc2cd0a49ce79ef8cc352d5811935d65a141`.
- PR #413 PostgreSQL 16 run `52569024030`: success; artifact `postgres16-worker-recovery-metrics-52569024030`, digest `sha256:f375ca33682301668cf7f2df173870c2d6e7be6a51d2dba008826c5b1add38f5`.
- PR #412 Worker Soak run `52568807568`: still executing the two-hour PostgreSQL 16 worker-pool soak step at the time of this snapshot. No final metrics artifact exists yet. The workflow has already completed checkout, Python setup and dependency installation successfully.

### Branch protection / independent review

The active main ruleset `NEXORA-main-protection` (ID `28909380`) currently:
- blocks branch deletion and non-fast-forward updates;
- requires status contexts `test` and `security`;
- sets required approving reviews to **0**;
- does not require code-owner approval, last-push approval or review-thread resolution;
- sets strict required-status-check policy to false.

Recommended controls for owner/admin approval:
1. Require at least one independent approving review for ordinary changes and two for security, identity, tenant isolation, migrations, backup/KMS and execution-critical changes.
2. Require CODEOWNERS review for protected security, SQL/migration, risk and execution paths.
3. Dismiss stale approvals on new commits; require approval of the latest push by someone other than the pusher.
4. Require review-thread resolution and strict up-to-date status checks.
5. Keep bypass actors empty or tightly restricted, and document emergency bypass with an audit record.
6. Make required check names stable and ensure every protected PR branch actually reports them.

No ruleset settings were changed in this audit.

### Remaining audit boundary

The main tree still contains 488 tracked blobs. The legacy matrix has 383 data rows plus its header; 104 current tracked paths remain outside that matrix. This addendum does not claim that those 104 files have received complete line-by-line review. The matrix and repository report remain OPEN until every current path is assigned a current-SHA disposition, findings and test evidence, and independent reviewers approve the applicable changes.


### P3 synthetic implementation review

A targeted source review was performed on the current-main P3 suitability modules and lifecycle integration test. The modules explicitly describe themselves as synthetic-only and in-memory. Policy/consent/evidence checks, contradiction detection, human review/appeal transitions and a hash-linked audit chain exist as domain primitives. The code itself also documents that reviewer identity/role metadata is caller-supplied, the audit chain is not durable or externally anchored, and the implementation does not provide production persistence, authenticated reviewer authority, customer data handling or recommendation/execution integration. Therefore P3 is **a useful synthetic prototype, not an accepted production suitability service**. Production acceptance requires authenticated identities and entitlements, durable tenant-isolated storage, independently approved policy rules, consent lifecycle/API/UI, audit anchoring/retention, privacy review and independent Suitability/Risk/Legal sign-off.

### Current-file gap register

A supplemental file-level register was created at `docs/audits/UNMAPPED_104_FILES_REGISTER_2026-12-29.csv` on this audit branch. It records the exact current-main blob SHA, size, coarse file area and an explicit pending review state for each path missing from the legacy matrix. This is an inventory to drive the audit, **not evidence that the files have been reviewed**. The register must be reconciled to the latest main SHA before final audit closure.
