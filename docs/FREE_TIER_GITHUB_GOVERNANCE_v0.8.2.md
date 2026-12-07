# NEXORA GitHub Free Governance Controls — v0.8.2

## Scope and constraint
NEXORA is currently hosted in a private GitHub repository on the Free plan. GitHub returned HTTP 403 for the repository rulesets API with the message that an upgrade to GitHub Pro or making the repository public is required. Do not make NEXORA public and do not purchase an upgrade solely to enable rulesets.

This document defines compensating operational controls. These controls reduce risk but are not technically equivalent to enforced branch protection.

## Required operating procedure while on Free
1. Keep the repository private.
2. Do not push directly to `main`; create a dedicated branch for every change.
3. Open a Pull Request targeting `main` for every change.
4. Wait for all applicable GitHub Actions checks to complete successfully.
5. Review the complete diff, changed-file list, dependency changes, and security impact before merging.
6. Do not merge a PR with failed, pending, skipped-critical, or unexplained checks.
7. For security-sensitive changes, request an independent human review where available; if no independent reviewer exists, leave the PR open and record the single-reviewer limitation.
8. Do not use force-pushes to shared branches. Do not delete `main`.
9. Keep a written merge decision in the PR conversation, including test evidence and residual risks.
10. After merge, verify the resulting commit on `main` and confirm the CI run for the merged commit.

## CI controls already present in the remediation branch
- Main test workflow
- Optional optimizer test workflow
- Security workflow including Bandit, pip-audit, detect-secrets, license inventory, and CycloneDX SBOM

Workflow success is evidence for the commit tested; it does not prove that repository settings prevent bypass or direct pushes.

## Repository settings to use where available at no additional cost
- Keep GitHub Actions enabled.
- Enable Dependabot alerts and security updates if the repository UI offers them on the current plan.
- Enable private vulnerability reporting only if the UI offers it on the current plan.
- Do not expose the repository publicly to unlock features.
- Do not add bypass actors or tokens to bypass lists.

## Residual risks
- Native enforced branch protection / rulesets may be unavailable for this private repository on the current Free plan.
- Manual PR discipline can be bypassed by a user with sufficient repository permissions.
- Secret scanning, code scanning, and private vulnerability reporting availability depends on current GitHub plan and repository settings.
- This is a temporary governance workaround, not a production-grade substitute for enforced controls.

## Exit criteria
Reassess native branch protection only if the plan changes or GitHub makes the feature available without charge. Until then, retain this documented limitation in security reviews and release decisions.

## Release gate
NEXORA remains NOT PRODUCTION READY until identity, tenant isolation, egress enforcement, authenticated approval, encrypted storage/backup, and independent security validation are operationally implemented and verified. Paper trading only; live trading remains disabled.
