# Phase 10 — Quantitative and Data Validation

**Branch:** `phase10/quant-data-validation`  
**Base implementation:** PR #41 merged into `main`; merge commit `d2775e4b9db1ff81ada094e0b366e748e8fe313d`.  
**Audit remediation:** PR #48 merged into `main`; merge commit `0422416b22ae1c9b1138049b44c279e6498f8342`.  
**Scope:** Point-in-time research integrity, reproducible datasets, leakage prevention, complete execution-cost assumptions, and portfolio liquidity/correlation stress.  
**Safety:** Research and paper-mode validation only. No profitability claim, broker connection, or live execution path is introduced.

## Engineering delivered

1. **Point-in-time dataset snapshots** — deterministic SHA-256 snapshot manifests bind dataset identity, as-of timestamp, sources, instruments and selected observation revisions. Future events, unpublished observations and future revisions are excluded. Duplicate observation and revision identities are rejected.
2. **Survivorship-bias controls** — historical universe membership is selected using valid-from/valid-to and the timestamp at which membership information became known. Later additions and delistings cannot rewrite an earlier universe snapshot.
3. **Look-ahead controls** — feature availability must precede the decision timestamp; label windows must start strictly after the decision. Research registration must precede the sample start.
4. **Corporate-action point-in-time adjustment** — split/dividend action revisions are applied only when announced and revised by the requested as-of time and effective after the historical observation. Vendor factor convention remains explicit and requires provider-specific verification.
5. **Reproducible research manifest** — pre-registration, dataset snapshot, code commit, canonical configuration and explicit cost assumptions are bound into a deterministic run hash.
6. **Execution-cost model** — spread, slippage, commissions, financing, borrow, nonlinear market impact and currency conversion costs are included. Cost inputs are explicit; defaults do not assert that a venue has zero actual costs.
7. **Portfolio stress** — correlation breakdown is stressed toward +1, concentration is summarized by HHI/effective positions, and liquidation days are estimated under an explicit ADV participation cap.
8. **PostgreSQL evidence persistence** — `PostgresResearchStore` persists verified snapshot manifests idempotently, binds experiment registration to the exact snapshot hash, and records evaluation evidence through authenticated tenant transactions and action-specific scopes. Raw licensed observations are not copied into metadata manifests. Migration 0007 adds tenant-isolated point-in-time universe, corporate-action revisions, immutable dataset snapshots, pre-registered experiments and walk-forward/OOS/replication evaluation records. Forced RLS and append-only triggers protect evidence. Replication rows require a named reviewer distinct from the author and an explicit independent-reproduction attestation.
9. **Regression and integration tests** — point-in-time selection, look-ahead rejection, survivorship, corporate-action timing, manifest tampering, cost components, correlation stress, liquidity, authenticated persistence scopes, tenant RLS, append-only evidence and independent replication constraints.

## Acceptance evidence

- All dataset and experiment identities are content-hashed.
- Future-known observations and revisions are not included in historical snapshots.
- Research registration after sample start is rejected.
- Feature/label temporal alignment is enforced before evaluation.
- Execution costs include all supported cost categories, with venue calibration still required.
- PostgreSQL migration applies in CI and tests forced RLS, tenant isolation, append-only behavior and independent-replication evidence constraints.
- Unit, security, PostgreSQL and browser workflows must pass on the same PR head.

## External / independent gates not represented as completed

- Licensed point-in-time vendor datasets, complete historical security master, delisted constituents and corporate-action reference feeds.
- Independent quantitative reviewer to reproduce a representative strategy and verify vendor adjustment-factor semantics.
- Empirical calibration of spread, commissions, borrow, financing, FX and market impact by asset, venue, size and regime.
- Crisis-period liquidity and correlation validation on representative institutional datasets.
- Independent review of research methodology and acceptance criteria.

These are not simulated by fixtures or CI. The implementation is a reproducible engineering foundation, not evidence of an investment edge or production readiness.

## Phase 9 engineering status update

Phase 9's software foundation is assessed at **98% engineering completion** after PR #40 was merged and its CI, security, PostgreSQL and browser checks passed. The remaining 2% engineering acceptance is reserved for staging verification of the actual PostgreSQL kill-switch interlock and non-owner runtime grants. Production KMS/HSM provisioning, encrypted immutable backup service, witnessed restore drills and independent operational sign-off remain separately tracked external deployment blockers and are not represented as completed.


## Phase 10 engineering completion estimate

**Engineering implementation: 99% after PR #48 remediation.** A code audit found that multiple known revisions of one corporate action were being multiplied together. The adjustment path now selects only the latest revision known at the requested as-of timestamp, rejects duplicate revision identities, and excludes future-known revisions. Dedicated regressions cover corrected splits, corrected dividends, future revisions and duplicate revision identities. Exact-head CI and independent review remain required for final certification.

The remaining external acceptance work is not included in this engineering percentage: licensed point-in-time datasets, independent quant reviewer, vendor corporate-action factor verification, venue-specific cost calibration and crisis/liquidity validation.


## CI evidence — exact validation head `d6084e2d33dcd81dda859f82a90d1e900c91fea4`

All four required GitHub Actions workflows succeeded on this exact code/documentation head:

- [NEXORA CI #](https://github.com/blindmoon2020/NEXORA/actions/runs/47800443464): **478 passed, 20 skipped**; optional portfolio optimizer **6 passed**.
- [NEXORA Security Checks](https://github.com/blindmoon2020/NEXORA/actions/runs/47800443342): **478 passed, 20 skipped**; Bandit reported no issues, pip-audit found no known vulnerabilities, secret scan, license inventory and CycloneDX SBOM generation passed.
- [PostgreSQL Integration](https://github.com/blindmoon2020/NEXORA/actions/runs/47800443433): **16 integration tests passed** on PostgreSQL 16, including migration 0007, tenant isolation, forced RLS, append-only evidence and replication constraints.
- [Browser E2E](https://github.com/blindmoon2020/NEXORA/actions/runs/47800443379): **2 Chromium tests passed**.

**Phase 10 engineering foundation estimate: 98%.** The remaining engineering percentage is reserved for final independent review of the supported quantitative and persistence paths. External data rights, independent quantitative replication, vendor-specific adjustment verification, empirical cost calibration and crisis-period validation remain explicit blockers. PR #41 is merged. The exact reviewed PR head passed all four workflows; CI and Security also passed on the resulting `main` merge commit. PostgreSQL and Browser workflows were validated on the same code tree before merge, not rerun by the push event.


## Phase 10 audit remediation — PR #48

The post-merge audit identified a material point-in-time defect in corporate-action revision handling: a historical adjustment could multiply superseded and corrected factors for the same action. PR #48 changes the model to carry an explicit revision identity and applies exactly one latest knowable revision per instrument/action pair.

Functional regressions assert:
- the latest revision known by the as-of timestamp is applied once;
- a later vendor correction is excluded from an earlier as-of view;
- multiple revisions of one dividend do not compound;
- duplicate revision identities fail closed.

The implementation does not validate whether a vendor's factor convention is economically correct. Vendor methodology, licensed historical feeds and independent quant replication remain mandatory external gates.


## Final audit and CI evidence — PR #48

- PR #48 merged: `0422416b22ae1c9b1138049b44c279e6498f8342`.
- Exact remediation head: `09840457ad472f835f29f7008b5e6fe52c203041`.
- NEXORA CI push: success — **502 passed, 31 skipped**; optional portfolio optimizer passed.
- PostgreSQL Integration push: success on PostgreSQL 16.
- Security Checks push: success.
- Browser E2E push: success.
- OIDC/JWT Verification push: success.
- Four pull-request workflows also passed on that exact head (CI, PostgreSQL, Browser E2E, OIDC/JWT). The pull-request Security workflow remained pending, while the Security push workflow on the same exact commit completed successfully.
- The merged `main` commit is `0422416b22ae1c9b1138049b44c279e6498f8342`; its own push CI is being re-run after merge.

**Certification decision: 99% engineering implementation.** The code and automated acceptance suite are merged and passed on the exact remediation head. The remaining 1% is reserved for independent code/quant review and recorded closure of findings. Licensed PIT data, independent strategy replication, vendor-specific corporate-action factor verification, empirical execution-cost calibration and crisis-liquidity validation remain external research/operational gates and are not represented as completed.


## Source-isolated PIT revision audit — current remediation

A further file-level audit found that the snapshot selector grouped revisions only by instrument, field and event timestamp. That could collapse two independent vendors' observations into one row, or treat equal vendor-local revision labels as a duplicate. The selection key now includes source identity, so each vendor's revision stream is preserved and the latest knowable revision is selected independently per source.

New functional regressions verify:
- two vendors publishing the same instrument/field/event and the same revision label are both retained;
- the latest known revision is selected within each vendor stream;
- duplicate revision identities within one source fail closed;
- the resulting manifest hash verifies and lists both sources.

**Current target:** 99% engineering implementation, pending exact-head CI and merge verification. The final 1% remains reserved for independent quant/code review of vendor normalization and representative research results. Licensed data, empirical venue-cost calibration, independent strategy replication and crisis-period validation remain external acceptance gates. No production readiness or investment edge is implied.


## Strict analytics input-contract remediation

The source audit identified that indicator inputs were being coerced with `float(value)`, which allowed booleans and numeric strings to enter quantitative calculations. Period validation also occurred after calculations such as `period + 1`, creating inconsistent errors for malformed values.

The remediation now:
- accepts only finite real-number sequences (excluding booleans, strings, bytes, mappings, sets, nulls and non-finite values);
- rejects integers that cannot be represented as finite floats;
- validates EMA, RSI, ATR and MACD periods as positive integers before deriving sample lengths or calculating indicators;
- validates fundamental observations and safe-ratio inputs as real numeric values and rejects overflow/non-finite results;
- adds adversarial regression tests for malformed containers, Boolean-as-number, numeric strings, NaN/infinity, huge integers, invalid period types, and valid control cases.

CI on the exact PR head, including PostgreSQL, security and browser workflows, is required before merge. This is a software input-contract improvement; it does not validate vendor data or quantitative strategy performance.

## Strict analytics remediation acceptance — PR #68

- PR #68 merged as `e55a3539ca508c85fc5fe414406d825d21c6028e`.
- Exact PR head: `b3c97e9a484d91feccb47fbeb2d841130b531a4e`.
- NEXORA CI: 650 passed, 36 skipped.
- Security Checks, PostgreSQL Integration, Browser E2E and OIDC/JWT: all successful on the exact PR head.
- The new adversarial suite rejects booleans, numeric strings, invalid containers, NaN/infinity, huge integers and malformed indicator periods before quantitative calculations.

**Current Phase 10 engineering estimate: 99%.** Independent quantitative review, licensed PIT datasets, vendor factor verification, venue cost calibration and crisis/liquidity validation remain external gates.
