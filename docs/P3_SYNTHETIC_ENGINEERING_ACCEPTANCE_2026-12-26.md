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

## 2026-12-27 — P3 AssessmentResult integrity hardening (PR #372 merged)

PR #372 merged to `main` at `94787f49d43fec26a4d60da67ecb20ea4a3a0e68`. `AssessmentResult` now verifies the attached `ReviewCase` against the exact assessment tenant, subject, purpose, policy version and evidence snapshot; requires a non-empty immutable audit-event sequence; validates the audit chain; and binds the chain to the assessment tenant. Synthetic regressions cover mismatched review scope, tampered/missing events and foreign-tenant chains.

PR #372 exact-head validation: full Python suite 1,263 passed, 186 skipped, 2 warnings; PostgreSQL 16 78 passed with the 600-second soak/recovery workflow successful. Exact-head PR checks passed 9/9. This is synthetic engineering evidence only; P2 Issue #337 remains OPEN / NOT ACCEPTED for production.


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

## 2026-12-27 — P3 canonical Assessment payload binding (PR #374 merged)

PR #374 merged at `f6ec51efeb7a6d52d32147f25e40f7eb717bfbf6`. The first assessment audit event's `payload_sha256` is now checked against the existing canonical `_payload_digest` of status, policy ID/version, evidence IDs and reason codes. A structurally valid hash-linked chain with an unrelated payload digest is rejected. PR #374 exact-head CI passed 9/9. This digest is an integrity binding, not a digital signature or durable external audit anchor.

## 2026-12-27 — Post-merge `main` verification for PR #374

Exact `main` commit: `f6ec51efeb7a6d52d32147f25e40f7eb717bfbf6`. All seven push workflows passed: NEXORA CI, Security, PostgreSQL Integration, PostgreSQL 16 Integration, OIDC/JWT, Local R2 and Ephemeral Worker Staging Smoke.

Post-merge PostgreSQL 16 run [52093181349](https://github.com/blindmoon2020/NEXORA/actions/runs/52093181349): **78 passed, 0 failed, 2 warnings** in 638.942422 seconds; `NEXORA_SOAK_SECONDS=600`. The 600-second tenant-context/pool reuse soak and the separate 12-second concurrent producer/consumer soak passed. This test evidence is from ephemeral synthetic PostgreSQL 16 CI, not production capacity or an SLA.

Artifact: [postgres16-worker-recovery-metrics-52093181349](https://github.com/blindmoon2020/NEXORA/actions/runs/52093181349/artifacts/17969943402), ID `17969943402`, 2,483 bytes. ZIP SHA-256: `e5db09d86161d9025014b2f5f7ff5c4a8f66e2ef3d63b4bd6f2c666676a4320f`. Metrics JSON SHA-256: `8e7bca92abda972d129f708ac9f56f4ec8cdef99cc3ee50570be7eee60d7906a`. Both hashes were independently recomputed from the downloaded ZIP and matched the GitHub artifact digest / embedded metrics sidecar.

Metrics: 583,970 instrumented operations; 1,248 successful benchmark events; 48.537195 events/sec; claim-to-ACK P50/P95/P99 71.906093/879.290961/1212.770959 ms; pool wait P50/P95/P99 0.007465/0.009633/0.023112 ms; 27 lease takeovers, 7 replays, 4 retries, 8 duplicate suppressions; zero unexpected operational errors; zero test failures. Expected negative-path outcomes: 20. Benchmark window: 25.71224 seconds, defined as the sum of capacity-matrix and concurrent producer/consumer soak test durations including setup/assertions; this is distinct from the configured 600-second tenant-context soak.

The PostgreSQL Integration recovery artifact is also retained: [run 52093181305](https://github.com/blindmoon2020/NEXORA/actions/runs/52093181305/artifacts/17969029241), ID `17969029241`. ZIP SHA-256 `657c7ccec34650bd68c72bb7c7fe0e462299eb4ce775c26f9d121cab8131e016`; JSON SHA-256 `22118cf0ca79a6a3b68f83ffa95b29e0604a753c1a9a035904431d83f8469048`. The logical restore validated; the WAL/PITR synthetic drill restored markers A/B and correctly excluded marker C. This is not production RPO/RTO.

### Runtime security audit diagnostic

The PostgreSQL Integration log emitted `NEXORA runtime security audit FAILED` for `nexora_api_runtime` and `outbox_audit`. Source review of `tests/test_phase11_runtime_role.py::test_read_only_runtime_security_audit_script_passes_and_detects_acl_drift` confirms this is the deliberately injected negative-path check: the test first runs the read-only audit with the intended least-privilege ACL, then temporarily grants `UPDATE` on `nexora.outbox_audit` to `nexora_api_runtime`, expects the audit to fail with the exact violation, and revokes the grant in a `finally` block. The test passes, and a later independent test asserts the API role has no INSERT/UPDATE/DELETE/TRUNCATE privilege and cannot advance the audit sequence. Therefore the log line is expected test evidence, not evidence of a residual runtime grant in the final test state. No production ACL state is certified by this ephemeral CI test.

P2 Issue #337 remains OPEN / NOT ACCEPTED. No real investor data, production API/UI, recommendation, allocation or execution authority is enabled by these synthetic-only changes.
