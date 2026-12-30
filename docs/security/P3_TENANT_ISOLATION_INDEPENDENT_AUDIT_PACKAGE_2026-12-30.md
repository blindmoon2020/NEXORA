# P3 Tenant Isolation & Security — Independent Audit Package

**Date prepared:** 2026-12-30  
**Repository:** `blindmoon2020/NEXORA`  
**Review target before this evidence-work commit:** `ec067046e304f12669ea6bc4df852b8d84e8aa09`  
**Evidence-work commit:** see the GitHub commit history for this file and the dedicated P3 workflow.  
**Scope:** P3 suitability domain and synthetic repository adapter only.

## 1. Purpose and assurance boundary

This package is prepared to make an independent Security/Architecture review reproducible. It is **not** an independent approval, penetration-test certificate, production acceptance, legal/compliance opinion, or evidence that tenant isolation is production-secure.

The P3 adapter is explicitly synthetic-only and in-memory. It is not approved for real investor data, production API composition, persistent storage, multi-process workers, investment recommendations, portfolio allocation, or execution authority.

P2 production acceptance remains a separate prerequisite and remains open under Issue #337.

## 2. Source and test inventory

The reviewer should inspect the exact PR head and these implementation files:

- `src/nexora/suitability/repository.py`
- `src/nexora/suitability/assessment.py`
- `src/nexora/suitability/governance.py`
- `src/nexora/suitability/audit_chain.py`
- `src/nexora/suitability/review.py`
- `src/nexora/suitability/contradictions.py`

Focused regression suites:

- `tests/test_suitability_repository.py`
- `tests/test_suitability_assessment.py`
- `tests/test_suitability_governance.py`
- `tests/test_suitability_properties_and_audit.py`
- `tests/test_suitability_lifecycle_integration.py`

The dedicated GitHub Actions workflow is `.github/workflows/p3-suitability-evidence.yml`. It runs the five focused suites and uploads `nexora-p3-suitability-evidence`, containing JUnit XML and a SHA-256 manifest. The manifest binds test/source file digests, workflow run metadata, the tested commit, and test outcome counts. A successful upload is not itself a test pass; inspect the JUnit result and manifest.

## 3. Implemented controls observed in source

| Control | Implementation evidence | Assurance limit |
|---|---|---|
| Tenant-scoped resource keys | Assessment and review maps use `(tenant_id, resource_id)` keys. | Tenant identifier is not authenticated by this adapter. |
| Cross-tenant read isolation | Reads are scoped by tenant; missing and cross-tenant resources intentionally return the same result. | Must be reimplemented and tested behind trusted P2 authorization in a durable adapter. |
| Tenant mismatch rejection | Assessment/review writes validate the object's tenant against the supplied tenant scope; audit events are checked against tenant and aggregate. | Caller-supplied tenant scope is not a security principal. |
| Idempotency isolation | Idempotency keys include tenant, operation, contract version and caller key. | In-memory receipts disappear at process exit. |
| Versioned review transition | Compare-and-swap checks expected aggregate version and audit sequence. | Lock protects only threads sharing this object in one process. |
| Audit-chain validation | Hash-linked events, sequence, scope, event type and payload digest are validated. | Hash chain is not a digital signature, external immutable ledger, or privileged-admin-resistant storage. |
| Appeal integrity | Original decision is preserved; appeal is appended; re-review is a new linked case and excludes the prior reviewer. | Human reviewer identity/role must come from a trusted authorization boundary. |
| No automated authority | Assessment result explicitly rejects recommendation, allocation and execution authority. | Downstream services must independently enforce this boundary. |

## 4. Threat model and independent review checklist

The independent reviewer should record PASS / FAIL / NOT TESTED and attach reproducible evidence for each item.

### A. Tenant isolation

- [ ] Verify every repository read, write, idempotency lookup, transition receipt and audit lookup is tenant-scoped.
- [ ] Attempt cross-tenant read using a valid resource ID from another tenant; confirm no existence disclosure.
- [ ] Attempt cross-tenant create, update, transition, appeal and replay; confirm fail-closed behavior and no side effects.
- [ ] Reuse identical resource IDs, event IDs and idempotency keys across tenants; document the intended uniqueness domain and verify no cross-tenant data or receipt disclosure.
- [ ] Verify tenant context is derived from authenticated server-side identity, never trusted from request JSON, headers supplied by an untrusted client, or an AI agent.
- [ ] Verify tenant scope is preserved through API, service, repository, database RLS, background worker, outbox/inbox, cache and audit boundaries.
- [ ] Verify negative tests cover tenant-switching between initial request and retry/replay.

### B. Identity, authorization and human review

- [ ] Verify reviewer identity and role originate from the trusted authentication/authorization layer.
- [ ] Verify callers cannot self-assert reviewer role, override actor identity, or bypass reviewer independence constraints.
- [ ] Verify maker-checker separation, evidence-correction conflict checks, appeal authorization and re-review independence.
- [ ] Verify authorization is checked on every operation, not only at object creation.
- [ ] Verify revoked/expired membership and stale tokens fail closed; this depends on P2 acceptance and must not be inferred from this adapter.

### C. Concurrency, durability and replay

- [ ] Confirm the in-memory adapter is never wired into production service composition.
- [ ] Verify durable PostgreSQL implementation uses transactions, tenant RLS, unique constraints and compare-and-swap at the database boundary.
- [ ] Run concurrent cross-process writers and verify exactly one valid transition wins.
- [ ] Test crash between state write, audit append and idempotency receipt; verify atomic rollback/recovery.
- [ ] Test duplicate delivery, event replay, stale version, stale audit sequence and key reuse with a different payload.
- [ ] Verify backups/restores preserve audit ordering and idempotency semantics.

### D. Audit integrity and data protection

- [ ] Verify canonicalization is deterministic across supported runtimes and schema versions.
- [ ] Verify audit event identity, actor, timestamp, tenant, aggregate, payload digest and sequence are independently validated.
- [ ] Verify privileged modification, deletion, truncation, reordering and cross-aggregate splicing are detected.
- [ ] Determine whether signatures, external anchoring, immutable retention and key rotation are required; hash chaining alone is not WORM.
- [ ] Verify logs and artifacts contain no investor PII, credentials, tokens, raw consent documents or sensitive evidence payloads.
- [ ] Verify retention, deletion, data minimization, encryption and key custody requirements with qualified Legal/Compliance and Security reviewers.

### E. Suitability governance

- [ ] Verify only the exact approved policy version and jurisdiction can be selected; no fallback to another policy.
- [ ] Verify consent is bound to tenant, subject, purpose and exact policy and that revocation blocks subsequent processing.
- [ ] Verify evidence provenance, verifier, digest, scope and freshness are mandatory and fail closed.
- [ ] Verify contradictory or invalid evidence cannot be silently resolved in favor of a desired outcome.
- [ ] Verify automated assessment only routes to human review and cannot create recommendation, allocation or execution authority.
- [ ] Verify no financial, liquidity, risk, legal or psychometric thresholds are invented without approved domain evidence.

## 5. Known limitations and open risks

1. **No trusted identity boundary:** this adapter accepts explicit tenant and actor values as synthetic domain inputs. It does not authenticate a principal or establish authorization.
2. **No durable isolation:** state is held in process memory; restart loses state and separate processes do not share it.
3. **Thread-only synchronization:** `RLock` is not a distributed lock and cannot guarantee multi-worker correctness.
4. **No production PostgreSQL RLS proof for this adapter:** successful general PostgreSQL CI does not establish that this in-memory adapter has a production database implementation.
5. **Audit is not independently immutable:** a hash chain detects many accidental/tamper mutations when verified, but does not prevent a privileged actor from rewriting the entire chain without an external trust anchor.
6. **No independent review submitted yet:** CI maintainers and code authors are not substitutes for independent Security, Architecture, Database and Legal/Compliance review.
7. **No customer data:** all suitability test data must remain synthetic until P2, privacy/legal and operational gates are approved.

## 6. Required evidence and acceptance record

The P3 CI evidence workflow must complete on the exact PR head. Reviewers must download the artifact and verify:

- `tested_head_sha` matches the PR head under review;
- JUnit reports zero failures and zero errors;
- test counts and skipped tests are explained;
- manifest hashes match the included JUnit, source and test files;
- the workflow run is successful and artifact has not expired.

Independent review record (to be completed by reviewers, not the implementation author):

| Review domain | Reviewer / affiliation | Result | Evidence / date |
|---|---|---|---|
| Tenant isolation | Pending independent reviewer | NOT REVIEWED | Pending |
| Application security / threat model | Pending independent reviewer | NOT REVIEWED | Pending |
| Architecture / durable boundary | Pending independent reviewer | NOT REVIEWED | Pending |
| PostgreSQL / RLS / concurrency | Pending independent reviewer | NOT REVIEWED | Pending |
| Privacy / Legal / Compliance | Qualified reviewer required | NOT REVIEWED | Pending |

## 7. Release gate

P3 synthetic engineering may proceed only within its stated synthetic boundary after focused CI and review findings are addressed. Do not merge this work solely because CI is green. Do not connect real investor data, enable production suitability, allocate assets, or enable live execution on the basis of this package.

P2 Issue #337 remains open. Production acceptance requires separate recorded approvals and evidence. Data Gateway real-source integration must separately establish source rights/entitlements, provenance, freshness, temporal correctness and independent Data/Quant review. Portfolio integration follows Data Gateway acceptance and independent numerical/risk validation.

**Current disposition:** synthetic P3 focused CI and exact-head CI were green on `dd5a13bba7cac57128219ccafcf306016f0ab2fb`; independent human sign-off is unavailable/pending; production use is prohibited.


## 8. Implementation review finding — assessment audit snapshot binding

During source review, the initial assessment audit payload digest was found not to include `subject_id` and `purpose`. For blocked outcomes without a linked human-review case, a newly constructed result could therefore change those fields while retaining an otherwise valid audit chain.

A corrective change has been committed in the P3 branch:
- The canonical assessment digest now includes assessment ID, tenant ID, subject ID, purpose, status, exact policy ID/version, evidence IDs and reason codes.
- Regression tests mutate subject and purpose on a blocked assessment and require construction to fail with `assessment_audit_chain_payload_digest_mismatch`.

This finding is **code-corrected and CI-verified** on the exact head recorded in the PR evidence. The test suite includes blocked-assessment subject/purpose mutation regressions. Independent human verification and compatibility review remain outstanding. Existing persisted records (if any) are not migrated by this synthetic-only change; the adapter has no durable state.


## 9. Assistant adversarial source review — aggregate-scoped audit chains

A subsequent adversarial source review identified that the generic audit-chain primitive enforced tenant consistency but did not enforce aggregate consistency when extending or verifying a chain. Although AssessmentResult and repository paths had additional aggregate checks, the primitive's own contract was incomplete.

The P3 branch now rejects append attempts when any existing event belongs to a different aggregate and the verifier reports `audit_chain_aggregate_mismatch` for mixed-aggregate chains. A focused negative regression test covers cross-aggregate append rejection. This is an implementation-author/assistant review, **not an independent human security approval**. Exact-head CI must be rerun after these changes.
