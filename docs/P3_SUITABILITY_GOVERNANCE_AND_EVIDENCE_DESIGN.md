# P3 — Suitability Governance and Evidence Design

**Status:** DESIGN + ISOLATED SYNTHETIC DOMAIN IMPLEMENTATION. Production integration, live investor data and client-facing use remain blocked pending independent P2 acceptance.
**Date:** 2026-12-26
**Scope:** Versioned suitability policy, consent lifecycle, evidence provenance, contradiction handling, human review and immutable decision audit.
**Non-goals:** No investment advice, automatic allocation, order creation, execution authorization, psychometric diagnosis, or invented financial thresholds.

## 1. Entry gate and relationship to P2

By product-owner direction recorded on 2026-12-26, P2 is paused at its current state while P3 engineering proceeds in a strictly isolated synthetic-data lane. This authorizes only pure domain logic, deterministic validation and synthetic tests. It does NOT authorize database persistence of personal data, API/UI exposure, live identity-provider integration, collection or processing of real investor data, client-facing suitability decisions, or downstream portfolio/execution integration.

Those restricted capabilities MUST remain disabled until Issue #337 records approved production IdP trust configuration, production signing-key custody and operator controls, witnessed key-rotation/compromise response and identity lifecycle drills, approved session retention policy and operational evidence, independent Security approval, and qualified Legal/Compliance approval. CI fixtures and synthetic tests are not substitutes for these approvals. P2 remains OPEN / NOT ACCEPTED FOR PRODUCTION.

## 2. Architectural boundaries

P3 is a decision-support evidence workflow, not an allocation engine.

1. **Policy Registry** — stores immutable, versioned policy documents and approval metadata.
2. **Consent Registry** — records purpose-specific, informed, version-bound consent and revocation.
3. **Evidence Registry** — stores minimized evidence references and provenance, not unnecessary raw personal data.
4. **Assessment Orchestrator** — evaluates only against an explicitly selected approved policy version.
5. **Contradiction Resolver** — detects incompatible, stale, incomplete or disputed evidence.
6. **Human Review Queue** — requires an authorized reviewer independent of the automated assessment.
7. **Decision Audit** — append-only record of evidence references, policy version, outcome, reviewer and state transitions. A synthetic in-memory SHA-256 hash-linked event-chain primitive is implemented in `src/nexora/suitability/audit_chain.py`; it stores opaque actor references and payload digests, not raw investor data.

The independent Risk Gate remains authoritative for risk rejection. A P3 outcome cannot override it.

## 3. Versioned Suitability Policy contract

Each policy version MUST include immutable policy ID, semantic version, jurisdiction and effective interval; policy owner and independent approver identities/timestamps; permitted purposes, required evidence classes and freshness rules; decision states and reason codes; human-review roles, escalation and appeal paths; change rationale, superseded version and a content digest verified against the policy document bytes.

Policy versions are immutable after approval. Changes create a new version. No default, provisional or unapproved numeric thresholds may be applied. A policy without required independent approvals is DRAFT and cannot be selected for assessment.

## 4. Consent lifecycle

Consent is explicit, purpose-specific, informed, attributable and bound to subject and tenant; purpose and a non-empty, versioned set of data categories; notice/consent text version and locale; policy version where applicable; grant timestamp, source/channel and evidence reference; revocation timestamp and actor, if revoked.

Consent is not inferred from account creation, silence, preselected controls or unrelated service use. Revocation blocks future processing for the revoked purpose, subject to legally approved retention obligations. Retention exceptions must be documented and approved; this design does not invent a retention period.

Missing, expired, ambiguous or revoked consent produces BLOCKED_NO_VALID_CONSENT. No assessment may proceed.

## 5. Evidence provenance and freshness

Every evidence item must carry opaque evidence ID and subject/tenant binding; evidence type and declared purpose; source identity/type and acquisition method; collected_at, observed_at, optional valid_from / expires_at; jurisdiction and locale where relevant; integrity digest and immutable audit reference; verification state and verifier identity, when applicable.

Raw documents and sensitive attributes must be minimized and access-controlled. Untrusted client payloads are never treated as verified merely because they are present.

Missing, unverified, expired, future-dated, mismatched-subject, mismatched-tenant or integrity-failed evidence is non-compensable and fails closed as UNASSESSED or BLOCKED, with a reason code.

## 6. Contradictions and uncertainty

The orchestrator MUST NOT silently choose the most favorable value, average conflicting facts, or infer missing facts.

Contradictions produce CONFLICT_REQUIRES_REVIEW, preserve all provenance references, and prevent any positive eligibility state until an authorized reviewer resolves the conflict with recorded rationale. The isolated resolver uses exact equality over caller-supplied canonical values; it does not invent fuzzy tolerances or select a favorable value. Uncertainty, low confidence, stale evidence and unsupported jurisdiction similarly remain unassessed.

## 7. Human review and appeals

Human review is mandatory before any suitability-related determination is treated as approved for downstream use. Reviewers must have explicit tenant-scoped permissions and cannot approve their own evidence corrections or privileged policy changes where separation of duties applies.

Review records include reviewer identity, role, decision, rationale, evidence references, policy version, timestamp and appeal status. The isolated synthetic state machine enforces reviewer separation from the case creator and evidence-correction actors, preserves the first decision, and excludes the prior reviewer from linked re-review. Role and identity values remain metadata only; no real authentication or authorization is claimed. Appeals are separate events; the original decision is never overwritten. Re-review creates a new case and decision linked to the prior case.

## 8. Decision state model

Allowed initial states:
- UNASSESSED
- BLOCKED_NO_VALID_CONSENT
- BLOCKED_POLICY_NOT_APPROVED
- BLOCKED_EVIDENCE_INVALID
- CONFLICT_REQUIRES_REVIEW
- PENDING_HUMAN_REVIEW
- REVIEW_REJECTED
- REVIEW_APPROVED_FOR_STATED_PURPOSE

REVIEW_APPROVED_FOR_STATED_PURPOSE is limited to the exact purpose, policy version and evidence snapshot reviewed. It is not investment advice, a recommendation, allocation authorization or execution permission.

Every API/UI payload must preserve is_investment_recommendation=false, allocation_authorized=false, and execution_authorized=false.

## 9. Audit and data protection

Audit events are append-only and tamper-evident. They record actor, tenant, subject reference, action, policy version, consent version, evidence references/digests, prior/new state, timestamp and correlation ID. Raw JWTs, secrets and unnecessary raw personal data must never be written to logs or audit payloads.

Tenant isolation is enforced in application and PostgreSQL RLS boundaries. Direct table writes are denied to application roles; controlled functions enforce state transitions and append-only semantics. Access, export, correction and deletion requests follow approved legal/retention policy and are auditable.

## 10. Isolated synthetic implementation and test plan (before P2); production integration after P2

- Synthetic-only domain contracts for policy immutability, independent approval metadata, exact-version selection and effective-date boundaries; do not claim cryptographic or real-world approval.
- Synthetic consent grant/revoke lifecycle, purpose/tenant/subject/policy binding and revoked-consent replay.
- Synthetic evidence provenance, digest shape, expiry/future timestamp, tenant/subject mismatch and stale evidence.
- Contradictory facts, duplicate evidence, source disagreement and reviewer resolution.
- Human reviewer authorization, separation of duties, appeal/re-review and immutable prior decisions.
- Keep PostgreSQL persistence, RLS, direct ACL, concurrency, idempotency, crash/replay and audit-chain implementation behind the P2 gate; use synthetic unit/property tests for domain rules only.
- API/UI contract tests proving no recommendation, allocation or execution authority can be inferred or granted.
- Property tests for fail-closed behavior and metamorphic tests ensuring missing/stale/contradictory evidence never improves a result.
- Independent Security, Risk, Suitability and qualified Legal/Compliance review remains mandatory before production integration or client-facing enablement.

All automated test data must be synthetic and clearly labeled. Test success does not establish legal compliance, psychometric validity or production suitability.

## 11. Existing implementation disposition

The existing src/nexora/portfolio/profiles.py remains a mandate-constraint comparator only. Preserve its fail-closed behavior and human-review metadata. Do not label its descriptive profiles as a validated behavioral instrument or suitability approval. The prior P3 audit finding concerning absent validated psychometrics and policy approval remains open; numeric liquidity thresholds must not be invented.

## 12. Exit criteria

Isolated, deterministic domain implementation with synthetic fixtures may proceed before independent P2 acceptance under the 2026-12-26 product-owner direction. Database persistence of investor data, production API/UI exposure, live identity integration and client-facing suitability use remain blocked until independent P2 acceptance is recorded. P3 may be accepted for a limited purpose only after policy approval, consent controls, evidence provenance, contradiction handling, human review, audit integrity, tenant isolation, independent Risk review and qualified Legal/Compliance approval.

**Current disposition (2026-12-26): P3 synthetic milestones through policy/consent/evidence, contradiction handling, human review/appeals, property/metamorphic tests and an in-memory hash-linked audit chain are merged on `main` (PR #358, commit `c940121c8f40911b03c12686603b41eaa81cafe3`). Production integration and client-facing use remain BLOCKED by P2 acceptance and operational infrastructure gaps.**


## 12. Synthetic audit-chain implementation and limits

The isolated implementation in `src/nexora/suitability/audit_chain.py` creates immutable event snapshots with a monotonically increasing sequence, tenant scope, timezone-aware event time, opaque actor reference, payload SHA-256 digest, previous-event hash and current-event hash. Verification checks sequence continuity, duplicate IDs, tenant consistency, timestamp ordering, previous-hash linkage and recomputed event digests. Appending is refused if the existing chain fails verification.

This is a deterministic in-memory integrity primitive only. It is not durable or append-only storage enforcement, a digital signature, trusted timestamping, external anchoring, non-repudiation, or protection against an attacker who can rewrite the entire chain. Production audit integrity still requires independent key custody, durable database controls, append-only permissions, external evidence anchoring and independent Security review after the P2 gate.

Property/metamorphic coverage exercises exact policy-version selection, consent scope and revocation monotonicity, evidence freshness and non-compensable invalidity, contradiction permutation invariance, no authority escalation through approve/reject/appeal/re-review, and audit-chain tamper/order/tenant checks. Tests use synthetic fixtures only.
