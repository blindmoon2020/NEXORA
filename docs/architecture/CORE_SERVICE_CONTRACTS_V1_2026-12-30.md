# NEXORA Core Service Contracts v1

**Date:** 2026-12-30  
**Status:** Normative design contract for synthetic/test adapters; implementation and independent approval pending  
**Base:** PR #414 head 4405cd3d4e5d65760c12bcfbd11194afa1a31a61  
**Scope:** P3 Suitability, Data Gateway, Portfolio

This document freezes service boundaries and invariants before implementation. It does not declare any service production-ready. P2 identity and tenant-isolation approval remains a prerequisite for production adapters.

## 1. Contract-wide rules

### Trust boundaries
- Services MUST receive authenticated execution context from a trusted application boundary. Tenant ID, user ID, reviewer ID, role, permission or approval in an ordinary request body is not proof of identity or authority.
- Synthetic adapters may use explicitly marked test principals only. Production constructors remain unavailable while P2 is open.
- Tenant scope is mandatory on every read, write, idempotency key, repository query, cache key and audit event.
- Cross-tenant references return a non-disclosing denial/not-found result.
- P3 and Portfolio cannot bypass the independent Risk Gate. A suitability result or portfolio proposal is never an order or execution approval.

### Common envelope
Commands and queries carry contract_version (initially 1.0.0), request_id, timezone-aware occurred_at, trusted principal_context, trusted tenant_context and optional trace_context. State-changing commands also require idempotency_key scoped to tenant + operation + contract version. Trusted contexts are created server-side, never deserialized from client-controlled fields.

Responses include request_id, contract_version, stable status, opaque resource references and server timestamp. External event time, publication time and processing time remain distinct.

### Stable error taxonomy
INVALID_REQUEST; UNAUTHENTICATED; FORBIDDEN; TENANT_SCOPE_MISMATCH; NOT_FOUND; STALE_VERSION; IDEMPOTENCY_CONFLICT; REPLAY_DETECTED; EVIDENCE_INVALID; POLICY_NOT_APPROVED; DEPENDENCY_UNAVAILABLE; INTERNAL_ERROR.

Errors are deterministic and contain no personal data, tokens, raw evidence or SQL details.

### State and audit invariants
- Aggregate state, idempotency record and append-only audit/outbox event commit in one transaction.
- Same idempotency key + same canonical request returns original outcome; same key + different digest returns IDEMPOTENCY_CONFLICT.
- Optimistic version checks are mandatory; concurrent conflicting writes yield one winner and STALE_VERSION for the loser.
- Audit is append-only, tenant-scoped, sequence-checked, tamper-evident and durable. In-memory hash chains are test primitives, not production storage.
- No success response before commit. Raw personal evidence and secrets are excluded from logs, traces and audit payloads.

## 2. P3 Suitability service

### Responsibility
P3 evaluates whether an assessment package satisfies an exact versioned policy, valid consent and evidence requirements, then blocks or opens human review. Automated P3 MUST NOT produce investment advice, allocation authority, order authority or execution authority.

### Commands and queries
- CreateAssessment: subject reference, purpose, exact policy ID/version, jurisdiction, consent reference, evidence/assertion references and policy-derived freshness bound.
- GetAssessment: tenant-scoped immutable snapshot and stable reason codes.
- OpenReviewCase: only from an eligible assessment; trusted authorization context required.
- DecideReview: authenticated reviewer permission, independent eligibility, expected case version, decision, rationale reference and idempotency key.
- SubmitAppeal: authorized subject/representative context, reason reference, expected version and idempotency key.
- OpenReReview: links prior case and appeal; excludes prior decision-makers as policy requires.
- GetPolicyVersion and GetConsentStatus: tenant/purpose-scoped read-only lookups.

### Immutable assessment snapshot
Bind assessment/tenant/subject opaque IDs; purpose and jurisdiction; exact policy ID/version; consent reference and status/version at evaluation; sorted unique evidence references and immutable digests; evidence type/source, observed/published/received/ingested times, verification state and validity; freshness policy version; assertion references and contradiction result; evaluation time, status, reason codes, contract version and audit sequence.

Store references and digests, not raw evidence payloads, unless a separately approved protected evidence-store contract requires it.

### State machine
Assessment outcomes: BLOCKED_POLICY_NOT_APPROVED, BLOCKED_NO_VALID_CONSENT, BLOCKED_EVIDENCE_INVALID, CONFLICT_REQUIRES_REVIEW, PENDING_HUMAN_REVIEW.

Review transitions are explicit and versioned: pending → approved/rejected; approved/rejected → appealed. An appeal does not mutate the original decision; it creates a separate linked re-review case in PENDING state, with prior_case_id set and all prior decision-makers excluded. The original case and its decision remain immutable. Invalid transitions, stale versions, duplicate event IDs and replayed commands fail closed.

### Mandatory P3 tests
- missing, negative, wrong-type and expired freshness policy;
- exact policy missing, draft, expired, wrong jurisdiction/purpose;
- missing/revoked/subject/tenant/purpose/policy-mismatched consent;
- stale, future-dated, unverified, expired, duplicate and cross-tenant evidence;
- assertion/evidence snapshot mismatch and contradictory assertions;
- cross-tenant assessment/review/appeal references;
- replayed command/event IDs, out-of-order transitions and concurrent version updates;
- reviewer self-review, excluded reviewer re-entry, missing reviewer permission and forged caller-supplied role;
- altered audit payload, broken sequence, missing prior hash and duplicate audit event;
- every outcome keeps recommendation/allocation/execution authority hard-false.

### Logical repository interfaces
- PolicyRepository.get_exact(tenant, policy_id, version)
- ConsentRepository.get_current(tenant, subject_ref, purpose, policy_ref)
- EvidenceRepository.get_snapshot(tenant, evidence_refs)
- AssessmentRepository.create_idempotent(tenant, request_digest, snapshot)
- ReviewRepository.compare_and_swap(tenant, case_id, expected_version, next_state, audit_event, expected_audit_sequence)
- AuditRepository.append_once(tenant, aggregate_id, expected_sequence, event)

These are logical signatures; the synthetic implementation is deliberately limited to an in-memory adapter:
- SyntheticSuitabilityRepository.create_assessment_idempotent(...)
- SyntheticSuitabilityRepository.get_assessment(...)
- SyntheticSuitabilityRepository.create_review_case_idempotent(...)
- SyntheticSuitabilityRepository.compare_and_swap_review(..., audit_event, expected_audit_sequence)
- SyntheticSuitabilityRepository.append_audit_once(...)

The adapter uses a process-local lock and provides thread-level contract tests only. It is not durable, multi-process safe, authenticated or suitable for production. Review transition audit digests bind the canonical immutable case snapshot; audit actor and timestamp must match the decision/appeal event. The adapter is a test seam, not a substitute for PostgreSQL 16.

Every production repository method must derive tenant scope from trusted authenticated context. A future durable adapter requires PostgreSQL 16 transaction, concurrency, rollback, crash, replay and independent Security review evidence. Production adapter stays disabled until P2 is accepted.

## 3. Data Gateway service

### Responsibility and data types
Data Gateway is the only supported boundary for normalized external observations entering research and Portfolio. It validates source identity, timestamps, quality, entitlement, purpose and provenance; it never invents missing observations or silently repairs malformed series.

Core types:
- InstrumentRef: canonical instrument ID, asset class, venue/market ID and identifier scheme.
- SeriesRef: provider, dataset, series ID, instrument ref, field/measure, quote currency, unit and frequency.
- Observation: value/unit, event/published/revision/received/ingested times, source sequence/revision, content digest and quality flags.
- RightsDecision: exact provider/dataset/series, territory, purpose, effective interval, storage/display/redistribution/AI permissions, manifest version and evidence reference.
- DataSnapshot: immutable series identity, ordered observations, as-of time, source/rights references, validation report and snapshot digest.

### Commands and queries
IngestObservationBatch; GetSeriesSnapshot; GetRightsDecision; GetQualityReport; GetFxSnapshot. Batch ingestion is atomic by default. Partial acceptance requires an explicitly versioned policy and per-record outcomes.

### Fail-closed validation
Reject or quarantine unknown/unlicensed/out-of-scope sources; missing/expired/revoked rights; purpose/territory/storage/display/AI mismatch; naive timestamps or impossible chronology; stale/future/duplicate/out-of-order observations; invalid revisions; unit/currency/instrument/frequency mismatch; ambiguous FX direction, missing leg or excessive time skew; malformed/non-finite values.

Research, display and execution price purposes are distinct. Research FX is not an execution quote. Public accessibility and content hashes do not establish licensing or provider authenticity.

### Data Gateway acceptance tests
- DST/time-zone transitions, market calendars, holidays and early closes;
- event/published/revision/received/ingested chronology;
- stale/future/duplicate/out-of-order/missing bars and source revisions;
- rights expiry/revocation and purpose/territory/storage mismatches;
- base/quote FX orientation, multi-leg conversion and time alignment;
- provider outages, rate limits, partial responses and corrupted payloads;
- reproducible snapshot digest and provenance chain.

No observation reaches Portfolio unless rights, quality, temporal provenance and intended purpose are valid.

## 4. Portfolio service

### Responsibility
Portfolio transforms an authorized immutable input snapshot plus explicit constraints into a reproducible allocation proposal. It does not place orders, approve suitability or override Risk Gate.

### Required input snapshot
Portfolio/tenant opaque refs; valuation timestamp and base currency; complete holdings, cash, units, instrument IDs and valuation method; price and FX snapshot refs/times; FX base/quote orientation; corporate-action and instrument metadata refs; approved constraints and exact versions only when P2/P3 gates permit; risk policy and market/factor data refs; optimizer configuration/version and deterministic seed where applicable.

Missing or stale mandatory inputs block proposal generation. No silent price/FX substitution.

### Proposal output
Immutable proposal ID/version and input digest; target weights/quantities with units/currency; current/proposed weights and constraint slack; model estimates labelled as estimates, not promises; concentration/factor/liquidity/currency/turnover diagnostics; convergence and conditioning diagnostics; explicit infeasibility and constraint relaxation records; data/policy/model/code refs; status REQUIRES_INDEPENDENT_RISK_GATE.

### Portfolio acceptance tests
- holdings/cash reconciliation and valuation completeness;
- deterministic repeatability from identical input/configuration;
- constraint satisfaction and explicit infeasibility;
- singular, near-singular, ill-conditioned and non-PSD covariance;
- scaling, unit/currency consistency and FX quote/base inversion;
- concentration, look-through, factor and liquidity constraints;
- sensitivity to missing/stale/outlier observations;
- independent reference calculations for covariance, volatility, tracking error and stress;
- adversarial proof optimizer output cannot create an order or bypass Risk Gate.

An optimizer candidate is not an approved allocation. Risk Gate rejection is authoritative and preserved in audit.

## 5. Cross-service dependencies

1. P3 consumes verified identity context and consent/evidence references; P3 does not create identity trust.
2. Data Gateway publishes immutable purpose-bound snapshots with provenance and rights decisions.
3. Portfolio consumes only validated snapshots and versioned constraints.
4. Risk Gate independently evaluates the proposal and may reject it.
5. Execution consumes only separately approved paper order intents after Risk Gate; Accounting consumes immutable execution/reconciliation events.
6. Dashboard reads tenant-authorized DTOs; it does not calculate authoritative balances, suitability decisions or risk approvals in the browser.

No direct database sharing between services. Communication uses versioned contracts and opaque references. Outbox/Inbox delivery is at-least-once; consumers are idempotent.

## 6. Versioning and release gates

Semantic versioning applies. Additive optional fields may be minor; removal or semantic change requires major. Unknown enum values fail closed or map to a documented UNKNOWN state, never approval. Migrations use expand/contract and are tested on PostgreSQL 16. Events carry schema version, event ID, aggregate ID/version, tenant scope, occurred-at and canonical digest. Compatibility tests cover current and previous supported schema versions.

| Gate | Required evidence | Status |
|---|---|---|
| P3 synthetic contract | Focused tests, complete CI, replay/tenant/authority tests | In progress; PR #414 CI succeeded, additional contract tests pending |
| P3 durable adapter | PG16 transaction/concurrency/crash/replay and authenticated principal | Blocked by P2 and implementation |
| Data Gateway | Per-series rights, provider contracts, temporal/FX tests, independent Data/Quant review | Open |
| Portfolio | Independent numerical references, complete provenance, constraints and reproducibility | Open |
| Risk Gate | Independent Risk approval, bypass tests, PG16 durable audit | Open |
| Execution/Accounting | Paper-only crash/replay/reconciliation and balanced-ledger evidence | Open |
| Dashboard | Authenticated tenant-scoped API E2E and safe-state evidence | Open |

## 7. Immediate implementation order

1. Finish P3 edge-case tests and test exact-head CI.
2. Implement the P3 synthetic repository adapter against these interfaces; add idempotency and version-conflict tests.
3. Add Data Gateway contract tests before changing provider implementations; fix demonstrated defects only.
4. Add Portfolio independent numerical reference tests and provenance-bound proposal DTOs.
5. Continue Risk Gate, Paper Execution, Accounting and Dashboard only after upstream contracts and gates are satisfied.

**Definition of done:** source diff reviewed, exact-head CI passed, relevant artifacts inspected and integrity-checked, independent domain review recorded, and roadmap linked to evidence. Green CI alone is not production acceptance.
