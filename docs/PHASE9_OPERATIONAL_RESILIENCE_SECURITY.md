# Phase 9 — Operational Resilience and Security Controls

**Branch:** `phase9/operational-resilience-security`  
**Status:** implementation candidate; awaiting CI and independent review.  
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
- Implement and validate production PostgreSQL adapters for key metadata, kill-switch state and reconciliation evidence.
- Apply migration 0006 in isolated staging and test RLS with a non-owner runtime role that does not have BYPASSRLS.
- Add a production encrypted backup provider, immutable/off-site retention, independent restore drills and measured RPO/RTO evidence.
- Wire kill-switch checks into every execution boundary and ensure broker adapters remain disabled. The current service is a control contract, not yet proof of end-to-end execution interlock.
- Review SQL function grants, role ownership, transaction isolation, approval expiry and idempotency behavior before deployment.

## Safety posture

No KMS credentials, private keys, provider secrets, broker connectivity or live trading are introduced. Paper execution remains the only supported mode. No live order path is authorized.

## Acceptance evidence required

- Unit tests for key lifecycle transitions, kill-switch concurrency and fail-closed behavior.
- PostgreSQL integration tests for migration, RLS tenant isolation, concurrent approval consumption, duplicate idempotency keys and atomic rollback.
- Security workflow including dependency audit, static analysis, secret scan and SBOM.
- Restore drill evidence with measured RPO/RTO and independent tenant-scope verification.
- Independent review of KMS IAM, database grants, recovery design and execution interlock.
