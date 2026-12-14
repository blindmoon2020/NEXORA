# Root, Security and CI Configuration Review — 2026-12-14

**Scope:** 11 baseline files inspected directly on `main`: `.env.example`, `.github/dependabot.yml`, six workflow files, `.gitignore`, `SECURITY.md`, and `benchmarks/phase7/v0.1.0/README.md`.
**Review type:** focused static file review. No local execution was performed as part of this review. Exact-main CI evidence is tracked separately.
**Decision:** focused review complete; independent reviewer and operational settings verification remain open.

## File-by-file results

| File | Result | Evidence / limitation |
|---|---|---|
| `.env.example` | PASS — safe placeholders | No secret material; OIDC/KMS references empty; external AI disabled by default. |
| `.github/dependabot.yml` | PASS — update automation configured | Weekly pip and GitHub Actions checks; maximum five open PRs per ecosystem. |
| `.github/workflows/ci.yml` | PASS with scope note | Read-only contents permission, pinned checkout/setup-python SHAs, checkout credentials disabled, separate core and optimizer jobs. Pull-request target patterns do not include phase11/phase12; main-targeted PRs are covered. |
| `.github/workflows/oidc-verification.yml` | PASS with scope note | Read-only permission, pinned actions, credentials disabled, dedicated JWT verifier tests. Pull requests to main are covered; branch push filters are narrower than the complete development branch set. |
| `.github/workflows/postgres-integration.yml` | PASS | PostgreSQL 16 service, health check, test-only credentials, migration/RLS/backup/restore/PITR test groups. This is CI evidence, not deployed Staging evidence. |
| `.github/workflows/postgres16-integration.yml` | PASS | PostgreSQL 16 service and outbox integration tests; test-only password is scoped to the ephemeral service container. |
| `.github/workflows/security.yml` | PASS with reproducibility note | Read-only permissions, pinned actions, unit tests, Bandit, pip-audit, secret scan, license inventory and CycloneDX SBOM. Security tools and pip are installed without a committed hash-locked toolchain; dependency resolution can vary over time. |
| `.github/workflows/web-e2e.yml` | PASS with scope note | Chromium E2E and keyboard accessibility run on main PRs and phase8–12 pushes. It does not trigger on every arbitrary feature branch push, but PR-to-main is covered. |
| `.gitignore` | PASS | Ignores local env files, keys/certificates, databases, WAL, backups and build/cache artifacts; explicitly retains `.env.example`. Ignore rules do not prevent already tracked secrets. |
| `SECURITY.md` | PARTIAL — operational gate | Correctly prohibits public vulnerability disclosure and sensitive-data/prod use. Private vulnerability reporting and a verified security contact are explicitly required but not evidenced as enabled/configured. |
| `benchmarks/phase7/v0.1.0/README.md` | PASS — limitations stated | 40 synthetic cases; clearly disclaims expert adjudication, external validation and 99% accuracy claims. Human labeling and independent review remain required before model promotion. |

## Findings

1. **ROOT-CI-001 — Medium, reproducibility:** CI installs pip and security tools dynamically and resolves package extras without a repository-wide hash-locked dependency set. Pin or lock the build/test toolchain and dependencies before claiming reproducible supply-chain builds.
2. **ROOT-SEC-002 — Medium, operational:** GitHub private vulnerability reporting and a verified security contact are not proven enabled. Verify repository settings through an authorized administrative view and record evidence before external onboarding.
3. **ROOT-CI-003 — Low, workflow coverage:** push filters differ between workflows and omit some development branch patterns. Main-targeted PRs are covered; document the intended branch policy or normalize filters so pre-PR branch pushes receive consistent checks.
4. **ROOT-BENCH-004 — High, model promotion gate:** benchmark cases are synthetic and not expert-adjudicated. No model/provider performance or accuracy claim is permitted until independent labeling, dual review, frozen manifest and repeatable adjudication are complete.

## CI evidence boundary

The latest merged change associated with this review sequence is commit `e0d4cd4ed651f7687d6b7a74c924d65e05a4fb8a` (PR #239). Its five post-merge workflows were still running when this report was prepared; their final result must be checked before declaring this commit green. The PR #239 exact-head six workflows were all successful.

## Acceptance

- These 11 files are marked `REVIEWED_FOCUSED`, not independently approved.
- This review does not certify GitHub repository settings, secret scanning of historical Git objects, production IdP/KMS, Staging role grants, or operational incident response.
- Stage 6 remains open; 99% engineering acceptance is not established; Stage 7 must remain blocked.
- Paper-only mode and the prohibition on restricted/client-data external egress remain in force.
