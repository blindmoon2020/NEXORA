# Phase 9 — Operational Resilience and Security Controls

**Branch:** `phase9/operational-resilience-security`  
**Status:** 99% repository engineering implementation verified after PRs #50 and #52; staging verification and external provider/independent operational gates remain open.  
**Baseline:** Phase 8 squash merge `613eb3e077bbe7fcbb2c8efe734a8820dfc0a987`.

## Scope delivered in this branch

1. **Managed signing / KMS-HSM boundary:** `ManagedSigner` protocol requires provider-managed, non-exportable signing keys. Rotation and revocation metadata are validated and recorded through a durable store contract. No homemade cryptography or fake production provider is included.
2. **Atomic human approval + paper order:** migration 0006 adds `nexora.create_approved_paper_order`. It locks the approval row, validates tenant, initiator, decision digest, scope, expiry and recent MFA, consumes approval and inserts the paper order in one PostgreSQL transaction. RLS remains enforced through SECURITY INVOKER.
3. **Emergency stop:** tenant-scoped kill-switch service uses generation-based compare-and-set. Store errors propagate so execution callers must fail closed. Resume requires independent clearance evidence.
4. **Reconciliation breaks:** tenant-scoped persistent break schema records expected/observed digests, severity and controlled resolution state.
5. **Encrypted backup / restore evidence:** provider-neutral evidence model requires provider, immutable reference, encryption key ID, manifest digest, integrity verification and tenant-scope verification. Actual encryption/immutability must be delivered by an approved external provider adapter; this branch does not claim that a local file is encrypted.
6. **RPO/RTO:** measured RPO derives from source watermark to completed recovery evidence; measured RTO uses restore-drill duration. Objective compliance is calculated, not assumed.

## Mandatory production blockers

- Select and independently approve a KMS/HSM provider, configure tenant IAM/key policies, non-exportable signing keys, rotation schedule, revocation propagation, audit export and disaster recovery.
- Validate the implemented PostgreSQL adapters for key metadata, kill-switch state and reconciliation evidence in isolated staging.
- Apply migration 0006 in isolated staging and test RLS with a non-owner runtime role that does not have BYPASSRLS.
- Add a production encrypted backup provider, immutable/off-site retention, independent restore drills and measured RPO/RTO evidence.
- Validate the mandatory durable kill-switch check in `PaperExecutionWorkflow` against the production PostgreSQL store in staging; any future execution adapter must adopt the same interlock. Broker adapters remain disabled.
- Review SQL function grants, role ownership, transaction isolation, approval expiry and idempotency behavior before deployment.

## Safety posture

No KMS credentials, private keys, provider secrets, broker connectivity or live trading are introduced. Paper execution remains the only supported mode. No live order path is authorized.

## Independent acceptance still required

- Independently approve KMS IAM, key policy, rotation, revocation and disaster recovery.
- Apply migration 0006 in staging with a non-owner `NOBYPASSRLS` runtime identity and least-privilege grants.
- Provision encrypted immutable off-site backups and conduct independently witnessed restore drills with measured RPO/RTO.
- Verify the production PostgreSQL kill-switch interlock and action scopes in staging.
- Complete independent security, operational and quantitative review before any production deployment.


## Final automated validation — code head `3394f42d60359732cbb4fa4c07ac113032aa9e8b`

All four GitHub Actions workflows completed successfully on the same Phase 9 head:

- [NEXORA CI #501](https://github.com/blindmoon2020/NEXORA/actions/runs/47797491860): **451 passed, 19 skipped**; optional portfolio optimizer **6 passed**.
- [Security Checks #314](https://github.com/blindmoon2020/NEXORA/actions/runs/47797491772): **451 passed, 19 skipped**; Bandit: **No issues identified**; pip-audit: **No known vulnerabilities found**; secret scan, license inventory and CycloneDX SBOM verification passed.
- [PostgreSQL Integration #190](https://github.com/blindmoon2020/NEXORA/actions/runs/47797491893): **15 passed**, including migration 0006, forced RLS, atomic approval/order idempotency and rollback checks.
- [Browser E2E #47](https://github.com/blindmoon2020/NEXORA/actions/runs/47797491655): **2 passed**.

## Phase 9 engineering acceptance status — 98%

- [x] Managed signer / KMS-HSM contract; no homegrown production cryptography.
- [x] Tenant-bound key metadata, rotation and revocation lifecycle validation.
- [x] Atomic PostgreSQL approval consumption and paper-order creation, with database-clock checks and idempotent retry.
- [x] Tenant-scoped kill-switch persistence contract with generation-based compare-and-set and fail-closed read behavior.
- [x] Action-specific authorization scopes and authenticated actor binding for operational persistence.
- [x] Reconciliation-break persistence and resolution evidence schema.
- [x] Backup/restore evidence schema and strict recovery evidence validation.
- [x] RPO/RTO measurement and objective assessment.
- [x] Unit, PostgreSQL integration, security and browser workflows pass on the same head.
- [ ] Production KMS/HSM provider and tenant IAM policy independently selected and tested.
- [ ] Encrypted immutable backup provider provisioned; off-site restore drills independently witnessed.
- [x] Durable kill-switch interlock wired into `PaperExecutionWorkflow`; negative tests cover active halt and unavailable-state storage.
- [ ] Staging verification with the production PostgreSQL store and coverage of any future execution entry points.
- [ ] Staging migration 0006, runtime grants and non-owner NOBYPASSRLS validation completed.

**Engineering foundation estimate: 98%.** The remaining engineering acceptance is staging verification of the production PostgreSQL kill-switch interlock and non-owner runtime grants. Production KMS/HSM provisioning, encrypted immutable backups, witnessed restore drills and independent operational review remain external deployment blockers. Passing CI does not authorize live trading.


## Engineering acceptance update — 99% target

**Status:** 99% engineering implementation target, pending exact-head CI and merge verification.

Two real PostgreSQL integration cases were added to tests/test_postgres_integration.py:

- A generation-based kill-switch compare-and-set (CAS) creates a halt state and proves that a stale writer receives no updated row and cannot clear or overwrite the halt.
- A resume transition requires the expected current generation, clears the halt reason, increments the generation, and rejects a repeated stale resume.

These tests run against the PostgreSQL 16 service in the repository's integration workflow; they are not SQLite mocks. They exercise persisted state and PostgreSQL conflict-update and conditional-update behavior.

### Remaining 1% and deployment gates

- Apply migration 0006 in an isolated staging environment using the actual non-owner NOBYPASSRLS runtime identity and least-privilege grants.
- Exercise the complete application path from PaperExecutionWorkflow through the durable PostgreSQL kill-switch adapter under staging failure and recovery.
- Provision and independently validate the selected KMS/HSM provider, tenant IAM/key policy, rotation and revocation propagation.
- Provision encrypted immutable off-site backups and complete witnessed restore drills with measured RPO/RTO.
- Record independent security/operational review and close any findings.

The 99% score is limited to repository engineering implementation and automated PostgreSQL behavior. It is not a production-readiness certification. Paper-only execution remains mandatory; broker connectivity and live trading remain disabled.


## PostgreSQL kill-switch adapter audit — new remediation

A real adapter-path audit found that the PostgreSQL compare-and-set statement only attempted an INSERT when the expected generation was zero. That meant an existing halted row could not be resumed through the production adapter, even though a lower-level SQL test of UPDATE behavior passed.

The adapter now reads the requested tenant/generation inside the authenticated tenant transaction; permits initial insertion only for generation zero; permits conflict-update only when the persisted generation still equals the expected generation; rejects stale writers through an empty RETURNING result and explicit conflict error; and validates expected_generation as a strict non-negative integer.

A PostgreSQL 16 integration test now exercises the actual application chain: KillSwitch -> PostgresOperationsStore -> PostgresTenantDatabase -> PostgreSQL. It verifies initial state, halt persistence, read-after-write, idempotent repeated halt, generation-checked resume, persisted state, and rejection of a read-only principal attempting a write.

**Acceptance status:** PR #52 is merged as `d945ff507ae054e474905cc701df5adff06aae0c`. Its exact-head NEXORA CI, Security, PostgreSQL Integration, Browser E2E and OIDC/JWT workflows all completed successfully. The subsequent exact-main push CI and Security/OIDC workflows also passed.

Paper-only operation remains mandatory. This code and CI do not establish provisioned KMS/HSM, immutable encrypted backups, witnessed restore drills, staging runtime identity, or authorization for live execution.


## Final Phase 9 engineering audit — 99% verified

**Main commit:** `d945ff507ae054e474905cc701df5adff06aae0c`

Verified evidence after PR #52:
- Main NEXORA CI: **504 passed, 34 skipped**.
- Optional Portfolio Optimizer: **6 passed**.
- Main Security Checks: success; Bandit reported no issues and pip-audit reported no known vulnerabilities; secret scan, license inventory and SBOM generation completed.
- Main OIDC/JWT verification: success.
- PR #52 exact-head PostgreSQL Integration, Browser E2E and all other required PR workflows: success.
- PostgreSQL adapter regression now covers the actual authenticated application path, including persisted halt, idempotent halt, independent-clearance resume, generation increment and read-only scope denial.

**Engineering decision: 99%** for repository implementation and automated acceptance. The final 1% is not assigned until the production-like staging interlock and non-owner runtime role are verified and independent operational/security review findings are closed.

### Remaining blockers — not represented as completed
1. Staging deployment using the actual non-owner `NOBYPASSRLS` runtime identity and least-privilege grants.
2. End-to-end `PaperExecutionWorkflow` kill-switch interlock test against the deployed PostgreSQL adapter under database outage, stale generation, timeout and recovery conditions.
3. Approved KMS/HSM provider, tenant IAM/key policies, non-exportable keys, rotation and revocation propagation.
4. Encrypted immutable off-site backup provider and independently witnessed restore drills with measured RPO/RTO.
5. Independent security and operational review with findings and closure evidence.

Passing automated tests does not establish production readiness or authorize live trading. Paper-only execution remains mandatory.

## Database transition-guard audit — migration 0010

The Phase 8–12 database/RLS audit found that Phase 9 recovery evidence was tenant-isolated but could still be updated or deleted by a sufficiently privileged database role. Kill-switch state, managed-key lifecycle and reconciliation-break terminal transitions also relied primarily on application-layer discipline.

Migration `0010_phase9_operational_evidence_guards.sql` closes these database-boundary gaps:
- backup/restore evidence is immutable after insertion;
- kill-switch updates require exactly the next generation; resume requires an active halt and a separate SHA-256 clearance marker; delete is rejected;
- managed keys can only transition from active to retired/revoked with a reason and timestamps; delete is rejected;
- reconciliation breaks can only move from open/investigating to resolved/accepted_risk with a resolution-evidence digest; identity mutation and deletion are rejected.

These controls supplement, not replace, authenticated tenant transactions and forced RLS. They do not prove an external backup provider, KMS/HSM or restore drill exists. `RecoveryEvidence` remains a structured attestation supplied by the caller and requires independent operational evidence.

## Phase 8–12 database audit remediation — PR #70

- PR #70 merged as `b6ea7f1d5b23287a3cdd35a81c872006f4a26ec2`.
- Exact PR head: `ff26415f64d6614c473bc80bc2f2a0aaa3b4425`.
- NEXORA CI: 658 passed, 43 skipped.
- Security Checks, PostgreSQL Integration (PostgreSQL 16), Browser E2E and OIDC/JWT: all successful on the exact PR head.
- Migration 0010 guards backup evidence immutability, kill-switch generation and clearance-gated resume, managed-key lifecycle, and reconciliation resolution.
- Migration 0011 makes tenant territory mandatory and fails closed if any existing tenant is unprovisioned.
- The dedicated Phase 12 function-owner role and PUBLIC EXECUTE revocation are checked by runtime-role tests.

The merged main commit `b6ea7f1d5b23287a3cdd35a81c872006f4a26ec2` also passed main NEXORA CI, Security Checks and OIDC/JWT push workflows. PostgreSQL and Browser acceptance were successful on the exact PR head.
