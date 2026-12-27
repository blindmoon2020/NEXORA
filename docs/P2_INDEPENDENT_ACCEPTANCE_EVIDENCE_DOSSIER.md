# P2 evidence status update — 2026-12-27

**Decision:** P2 remains **OPEN / NOT ACCEPTED FOR PRODUCTION**.  
**Main commit at review:** `a61f13ab96788a53d6f4a84ea9de8aafc7b1a161` (post-merge CI: 7/7 workflows passed).  
**Tracking:** [Issue #337](https://github.com/blindmoon2020/NEXORA/issues/337), [Issue #155](https://github.com/blindmoon2020/NEXORA/issues/155), [Issue #320](https://github.com/blindmoon2020/NEXORA/issues/320).

## New repository evidence since the previous dossier checkpoint

- PR #369 merged at `12c0889524da4228655c1582471fe0f781bdf7ca`; exact-head CI 12/12 and post-merge main workflows 7/7 passed. Its ephemeral Free Staging Compose workflow validated PostgreSQL 16.16, 36 migrations, runtime role provisioning and a separate non-superuser read-only catalog/ACL audit.
- PR #370 merged at `a61f13ab96788a53d6f4a84ea9de8aafc7b1a161` after 11/11 exact-head checks passed. It adds a PostgreSQL monitoring snapshot collector, ephemeral Compose monitoring smoke, and fail-closed KMS outage tests using test-only FakeKMS.
- PR #370 PostgreSQL 16 artifact: run [52059991066](https://github.com/blindmoon2020/NEXORA/actions/runs/52059991066), artifact `17956541745`, GitHub digest `sha256:453f9ef847227b30bb5e62f9c3a1508daa730e5ae288555913b4783e9ce1746b`.
- PR #369 merge-commit PostgreSQL 16 artifact: run [52059881091](https://github.com/blindmoon2020/NEXORA/actions/runs/52059881091), artifact `17955953871`, GitHub digest `sha256:bf9e082d2002a0c06ec0292ee113162df0bdefa8044863e52bdb77fd5bbfbcf5`.

## What this evidence does not establish

- The PR #370 KMS tests use FakeKMS. They do not prove production KMS/HSM custody or key-admin/workload separation.
- KMS unwrap currently lacks an authenticated backup-purpose/backup-identity context. Passing purpose during DEK generation is not equivalent to enforcing purpose authorization during unwrap. This remains a security-critical open design and test gap.
- The Compose workflow is ephemeral. It does not establish persistent Staging, continuous monitoring, alert delivery, paging, named on-call coverage or witnessed incident response.
- Existing backup/PITR evidence is synthetic/local. It does not establish encrypted off-site backup, separate-target independent restore, production KMS/HSM or approved production RPO/RTO.
- Post-merge main CI for the #370 merge commit completed successfully: all 7/7 workflows passed (runs: 52071742200, 52071742245, 52071742331, 52071742382, 52071742392, 52071742428 and 52071742441).

## Independent review status

No qualified independent Security reviewer, qualified Legal/Compliance reviewer, or independent Database/Operations witness has supplied a signed decision or findings in the repository as of this checkpoint. AI analysis, author self-review, green CI and synthetic test identities are not independent acceptance.

All gates in Section 3 of this dossier remain OPEN unless and until the corresponding evidence and independent sign-off are recorded. In particular, production IdP trust, key custody and lifecycle, witnessed membership/recovery/dual-admin drills, revocation governance, approved session retention, emergency authority, persistent Staging, backup/restore, monitoring/on-call, independent Security review and Legal/Compliance review remain unresolved.

## Decision and operating restrictions

- Keep Issue #337 OPEN.
- Keep production investor identity onboarding and real investor data disabled.
- Keep P3 synthetic-only.
- Do not activate retention cleanup without an approved policy.
- Do not claim production KMS/HSM, external witnessed restore, operational monitoring or production RPO/RTO.
- Keep broker dispatch and Live Trading disabled.

---

# P2 Independent Acceptance Evidence Dossier

**Status:** PREPARED FOR INDEPENDENT REVIEW — NOT ACCEPTED  
**Date:** 2026-12-26  
**Tracking issue:** [#337](https://github.com/blindmoon2020/NEXORA/issues/337)  
**Related Staging / independent review:** [#155](https://github.com/blindmoon2020/NEXORA/issues/155)  
**Related backup / restore / KMS evidence:** [#320](https://github.com/blindmoon2020/NEXORA/issues/320)

## 1. Decision boundary

P2 remains **OPEN / NOT ACCEPTED FOR PRODUCTION**. This dossier organizes repository evidence and the remaining independent review. It does not assert that external identity operations, production key custody, legal approval, or independent reviews have occurred.

P3 may continue only with synthetic data until P2 is independently accepted. No real investor data, production identity onboarding, client-facing suitability determination, allocation or execution authority is enabled by this dossier.

## 2. Implemented repository evidence

The following PRs are merged in the repository history; reviewers must independently inspect the exact merge commits and rerun relevant tests against the current main commit.

| PR | Scope | Evidence boundary |
|---|---|---|
| #344 | Migration 0035; governed role/scope changes; invitation cancellation; dual-admin privilege escalation; recovery and appeal | Code and PostgreSQL test evidence; does not prove production IdP trust or operational lifecycle |
| #346 | Live HTTPS JWKS verification with ephemeral Keycloak 26.3.3 | Disposable CI identity provider; not a production issuer or production key custody |
| #347 | Migration 0036 session-retention guard | Fail-closed retention contract; no retention policy is active and no cleanup scheduler is enabled |
| #348 | OIDC signing-key rotation and overlap | Ephemeral Keycloak rotation/overlap integration; not HSM/KMS custody or compromise response |
| #349 | P2 architecture and governance records | Documentation; no external legal or security approval |

Key design records:
- docs/STAGE6_PRIORITY2_IDENTITY_AUTH_AUDIT.md
- docs/architecture/ADR-0035-governed-membership-changes-recovery-appeal.md
- docs/ADR-0036-SESSION-REGISTRY-RETENTION.md
- docs/ADR-0037-OIDC-SIGNING-KEY-ROTATION.md

## 3. Open acceptance gates

Each gate requires an evidence artifact and an independent reviewer. A code test cannot substitute for an operational drill or external approval.

| Gate | Required evidence | Owner / reviewer | Status |
|---|---|---|---|
| Production IdP trust | Approved issuer, audience, JWKS endpoint, TLS trust, egress restrictions, tenant mapping and protected deployment config | Security + Identity Operations | OPEN |
| Signing-key custody | Production KMS/HSM or approved equivalent, key-admin/workload separation, access policy, key inventory and audit export | Security | OPEN |
| Key lifecycle | Witnessed planned rotation, overlap, rollback, compromise/revocation drill and evidence of denied use after revocation | Independent Security | OPEN |
| Membership lifecycle | Witnessed invitation, cancellation, role/scope change, suspension, offboarding, recovery and appeal using two independent tenant identities | Security + Database Operations | OPEN |
| Privilege escalation | Witnessed two-admin approval with distinct active admins, fresh MFA, replay rejection, expiry and rollback evidence | Independent Security | OPEN |
| Revocation semantics | Explicit approved policy for tenant-scoped versus global emergency revocation; test target binding and cross-tenant denial | Security + Risk + Legal/Privacy | OPEN |
| Session retention | Qualified Legal/Privacy approval of exact retention policy, version, approver, evidence digest and operational control; no invented duration | Qualified Legal/Privacy + Security | OPEN |
| Emergency authority | Governance decision defining whether global emergency revocation exists, its authority, scope, dual control and audit requirements | Product Governance + Security + Legal | OPEN |
| Independent security review | Threat model, exact commit, test evidence, findings/severity, remediation and signed reviewer decision | Reviewer independent of implementation | OPEN |
| Legal / compliance review | Jurisdiction and service-scope determination; privacy, identity, KYC/KYB and retention obligations as applicable | Qualified Legal/Compliance | OPEN |
| Persistent Staging | Deployed isolated PostgreSQL 16, TLS, dedicated least-privilege app/worker identities, RLS tests and migration evidence | Database + Security Operations | OPEN |
| Backup / restore | Encrypted external backup, separate restore target, witnessed integrity/tenant checks and measured RPO/RTO | Independent Database / Operations + Security | OPEN |
| Monitoring / incident response | Persistent alerts, tested delivery, named on-call owner, escalation and witnessed incident drill | Operations + Security | OPEN |

## 4. Minimum independent review protocol

For every reviewer submission, preserve:
1. Reviewer identity, employer/role and independence declaration.
2. Review scope and exact main commit SHA.
3. Environment, workflow run IDs, commands, artifact IDs and SHA-256 digests.
4. Findings with severity, affected component, exploit/failure scenario and reproducibility.
5. Required remediation, owner and closure evidence.
6. Explicit decision: APPROVE, APPROVE WITH CONDITIONS, or REJECT; list all conditions.
7. Timestamp and tamper-evident signature or approved organizational record.

AI-generated analysis, author self-review, green CI, and synthetic test identities are not independent approval.

## 5. P2 release decision checklist

P2 can be considered for production only when every applicable gate above has evidence, all critical/high findings are closed or formally risk-accepted by an authorized independent owner, and Security plus qualified Legal/Compliance explicitly approve the production scope. Database/Operations must separately attest Staging, recovery and operational readiness.

Until then:
- Keep Issue #337 OPEN.
- Keep production investor identity onboarding disabled.
- Keep P3 synthetic-only.
- Do not activate production retention cleanup without an approved policy.
- Do not claim production KMS/HSM, witnessed off-site restore, or operational monitoring.
- Do not enable broker dispatch or live trading.

## 6. Reviewer submission template

### Reviewer
- Name / organization:
- Role and competence:
- Independence from implementation (yes/no; explanation):
- Review date:

### Scope
- Exact main commit SHA:
- Components / workflows reviewed:
- Environment and configuration evidence:

### Findings
| ID | Severity | Finding / reproducible evidence | Required remediation | Status |
|---|---|---|---|---|

### Decision
- [ ] APPROVE
- [ ] APPROVE WITH CONDITIONS
- [ ] REJECT
- Conditions / exclusions:
- Evidence bundle SHA-256:
- Signature / approved organizational record:

---
**Current decision: NOT ACCEPTED.** This is an evidence index and review template, not an independent review report.
