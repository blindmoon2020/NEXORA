# P3 Synthetic Engineering Acceptance — 2026-12-26

**Repository:** `blindmoon2020/NEXORA`  
**Decision:** ACCEPTED — limited to synthetic-data engineering scope  
**Main commit validated:** `b31bbd401ba20302b8393a845f3cb83d095fd20a`  
**P3 tracking issue:** [#351](https://github.com/blindmoon2020/NEXORA/issues/351)  
**P2 production gate:** [#337](https://github.com/blindmoon2020/NEXORA/issues/337) remains OPEN / NOT ACCEPTED.

## 1. Acceptance statement

NEXORA P3 is accepted only as a deterministic, isolated, synthetic-data engineering capability for suitability-governance workflow orchestration and its tested safety boundaries. This is not acceptance of investor suitability as a validated financial, behavioral, legal or production service.

The acceptance is based on merged implementation and successful exact-main post-merge CI on the main commit above. It does not replace independent Risk, Security, Legal/Compliance or operational approval.

## 2. Verified implementation scope

The merged synthetic P3 scope includes:
- Versioned policy metadata and exact-version selection.
- Purpose-, tenant-, subject- and policy-bound consent checks and revocation behavior.
- Evidence provenance, verification-state, scope and freshness validation.
- Contradiction routing and fail-closed assessment outcomes.
- Human-review and appeal/re-review state-machine contracts, including separation-of-duties checks.
- Tenant-scoped, in-memory SHA-256 hash-linked audit-chain behavior and integrity tests.
- Synthetic end-to-end integration, property/metamorphic, replay, malformed-input and authority-boundary tests.

Relevant merged implementation includes PRs #350, #352, #353, #354, #358, #361, #363, #365 and #366. In particular, PR #365 adds the synthetic end-to-end assess → human review → appeal → linked re-review path, reviewer exclusion, immutable original decision, tenant-scoped audit sequence/hash checks and hard-false authority flags.

## 3. Exact-main CI evidence

All seven post-merge workflows on `b31bbd401ba20302b8393a845f3cb83d095fd20a` completed successfully:
- NEXORA CI — success.
- NEXORA Security Checks — success.
- NEXORA PostgreSQL Integration — success.
- PostgreSQL 16 Integration — success.
- OIDC/JWT Verification — success.
- Local R2 Integration — success.
- Stage 7 Ephemeral Worker Staging Smoke — success.

Post-merge PostgreSQL 16 run: [51950356631](https://github.com/blindmoon2020/NEXORA/actions/runs/51950356631). All job steps, including recovery instrumentation validation and evidence upload, completed successfully.

### PostgreSQL 16 worker recovery evidence

Artifact: `postgres16-worker-recovery-metrics-51950356631`  
Artifact ID: `17913392842`  
Artifact ZIP SHA-256: `893208d67db36a563277b1caf068f5707e07c038889bffa20172f05f4c8d5819`  
Metrics JSON SHA-256 (embedded report): `493ae6448f94942b53dd3798d07eb06945f5b60e29a5c70d35fb4d6bcbad2121`

- PostgreSQL 16 tests: 78 passed / 0 failed.
- Instrumented test duration: 639.036263 seconds.
- Successful benchmark events: 1,256; throughput: 47.803444 events/second.
- Event claim-to-ACK P50/P95/P99: 70.973473 / 903.558203 / 1,209.272651 ms.
- Connection-pool wait P50/P95/P99: 0.007064 / 0.009150 / 0.021822 ms.
- Instrumented operations: 605,980; unexpected operational errors: 0; operational error rate: 0.0.
- Expected negative-path outcomes: 20; test failures: 0.
- Worker counts exercised: 8, 16 and 32.
- Lease takeovers: 27; replays: 7; retries: 4.
- Duplicate suppression: Outbox idempotency 1; Inbox consumer suppression 7.
- Pytest exit status: 0.

These figures are synthetic CI measurements, not production throughput, latency SLOs, availability, backup RPO/RTO or capacity commitments. The benchmark window is the measured capacity-matrix and concurrent producer/consumer test window, not a production-duration soak claim.

## 4. Mandatory limitations and non-claims

The acceptance explicitly excludes:
- Real investor data, live identity-provider onboarding and client data ingestion.
- PostgreSQL persistence of investor suitability evidence or decisions.
- Production API/UI exposure or customer-facing suitability determinations.
- Approved investor questionnaire, validated psychometrics or expert-approved policy thresholds.
- Legal/regulatory suitability approval or jurisdiction-specific compliance conclusions.
- Investment recommendation, portfolio allocation, order creation, paper/live execution authority.
- Production tenant operations, persistent audit storage or independent audit assurance.

All outcomes remain blocked or pending human review as defined by policy/evidence state. The following authority flags must remain false: `is_investment_recommendation`, `allocation_authorized`, `execution_authorized`.

The audit chain is in-memory and hash-linked. It is not a digital signature, trusted timestamp, externally anchored log, durable append-only store or proof against full-chain rewrite.

## 5. Production gates remain separate

P2 remains OPEN / NOT ACCEPTED FOR PRODUCTION under Issue #337. Real investor identity and suitability data remain prohibited until independent P2 acceptance is recorded.

Persistent Staging, production KMS/HSM custody, externally stored encrypted backups, separate-target witnessed restore, measured operational RPO/RTO, production monitoring/on-call, incident response and independent operational assurance remain open under Issues #155 and #320.

Independent Security review, qualified Legal/Compliance review and independent Risk review have not been established by green CI or this engineering acceptance.

## 6. Decision and next sequence

**P3 Synthetic Engineering Acceptance: ACCEPTED within the exact scope above.**

Continue only with synthetic P3 regression maintenance and the no-cost Staging/Backup/KMS/Monitoring engineering package. Prepare, but do not claim completion of, independent P2 review. Do not connect real investor data until P2 is independently accepted. After that gate, proceed to Data Gateway → Quant → Portfolio under the approved roadmap and data-entitlement controls.


---

## 2026-12-27 — P3 assessment-result invariant hardening (PR validation pending)

A focused source/test review found that the frozen `AssessmentResult` value object validated authority flags and review-case presence, but did not independently verify:
- that an attached `ReviewCase` matched the assessment's tenant, subject, purpose, exact policy version and evidence snapshot;
- that its supplied audit chain was non-empty, hash/link/sequence valid, and tenant-scoped to the assessment.

The synthetic-only patch on branch `test/p3-assessment-result-integrity-2026-12-27` adds these constructor invariants and regression tests for mismatched review scope, tampered/missing audit events and a valid chain belonging to another tenant.

**Validation status:** source and tests committed on the branch; exact-head CI has not yet been run to completion. No test-pass claim is made here. The patch does not add persistence, API/UI, real investor data, recommendation, allocation or execution capability.

P2 Issue #337 remains OPEN / NOT ACCEPTED for production. This engineering hardening does not constitute independent suitability, legal, risk or security approval.


---

## 2026-12-27 — P3 audit aggregate and status binding (validation pending)

A follow-up source review found that a hash-valid, same-tenant audit chain could still be attached to a different assessment because the result boundary did not bind each event's `aggregate_id` to `assessment_id`. It also did not ensure that the first assessment event represented the result's exact status.

The synthetic-only patch enforces:
- every audit event belongs to the exact assessment aggregate;
- the first event type equals `suitability.assessment.{status.value}`;
- subsequent events are review-domain events only (`suitability.review.*`);
- regression tests use valid hash chains with a foreign aggregate, mismatched initial status, and invalid follow-up event type.

Validation is pending on the exact-head PR. No live investor data, persistence, API/UI, recommendation, allocation or execution capability is introduced. P2 Issue #337 remains OPEN / NOT ACCEPTED.


---

## 2026-12-27 — P3 canonical Assessment payload binding (validation pending)

Source review confirmed that `AssessmentResult` verified the audit-chain link and event hash but did not compare the first event's `payload_sha256` with the canonical Assessment snapshot digest. A structurally valid chain could therefore carry a digest for unrelated content.

The synthetic-only follow-up reuses the existing canonical `_payload_digest` serialization (status, policy ID/version, sorted evidence IDs and reason codes) at the `AssessmentResult` boundary. The first assessment event is rejected unless its payload digest exactly matches that snapshot. Regression coverage proves that a valid hash-linked chain with an unrelated payload digest is rejected.

Validation is pending on the exact-head PR. This canonical digest is an integrity binding for the defined assessment payload fields, not a digital signature or durable audit store. P2 Issue #337 remains OPEN / NOT ACCEPTED; no real investor data, production API/UI, recommendation, allocation or execution capability is introduced.
