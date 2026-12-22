# NEXORA P1 / P5 / P8 Focused File-Level Re-audit

**Date:** 2026-12-22  
**Base:** `main` at `b647256d6a340b6df51dd4e1312b5eb8e2c082dd`  
**Status:** Initial focused re-audit; NOT a complete repository-wide audit or independent acceptance.  
**Evidence rule:** Findings below are limited to source, migrations and prior audit records actually inspected. External controls are not inferred from code.

## 1. Scope and disposition

| Priority | File | Review focus | Initial disposition |
|---|---|---|---|
| P1 | `src/nexora/security/identity.py` | Verified claims, tenant membership and revocation boundary | Partial pass; runtime IdP, membership lifecycle and revocation-store wiring require deployment proof |
| P1 | `src/nexora/security/data_policy.py` | Data classification and authorization provenance | Open: prior audit identifies caller-asserted approval flags as a high-risk trust gap |
| P1 | `src/nexora/security/egress.py` | Egress gate and durable audit ordering | Open: prior audit requires trusted evidence resolution and a persistent append-before-send implementation |
| P1 | `src/nexora/api_security.py` | Request boundary, authentication and authorization | Prior focused review exists; revalidate current composition root and negative tests |
| P5 | `src/nexora/security/tenant_context.py` | Signed tenant context, transaction binding and key custody | Code-level foundation present; production key custody and runtime identity proof open |
| P5 | `db/postgresql/0021_authenticated_tenant_context.sql` | Authenticated database tenant context | Migration exists; actual deployment roles and pooler behavior require Staging evidence |
| P5 | `db/postgresql/0023_stage5_tenant_context_hardening.sql` | Context hardening and privilege boundary | Migration exists; verify current role grants and negative tests against deployed PostgreSQL 16 |
| P5 | `db/postgresql/0025_egress_audit_append_only.sql` | Append-only audit controls | Trigger and privilege controls exist; privileged DBA/off-host tamper resistance remains open |
| P8 | `src/nexora/storage/backup_provider.py` | Manifest, object receipt and provider-neutral contract | Open: receipt requires a non-empty provider `version_id`, preventing providers without versioning semantics from conforming honestly |
| P8 | `src/nexora/storage/s3_backup_provider.py` | S3 version and Object Lock adapter | S3-specific behavior; must not be reused unchanged for R2 |
| P8 | `src/nexora/security/backup_encryption.py` | Envelope encryption and atomic publication | Software foundation exists; real KMS/HSM, key custody, rotation and recovery evidence remain open |
| P8 | `src/nexora/security/restore_verification.py` | Restore integrity and promotion gate | Further line-by-line review and independent restore drill required |
| P8 | `docs/PRIORITY8_BACKUP_RECOVERY_SECURITY_ACCEPTANCE.md` | Acceptance gates and external evidence | Confirms independent witness, off-site immutable copy, production RPO/RTO and independent sign-offs are open |

## 2. Findings

### P1-F-2026-001 — Egress approvals must be evidence-backed, not caller assertions
**Severity:** HIGH  
The existing Stage 6 P1 audit records that `DataEgressContext` contains caller-provided approval booleans and that the orchestrator forwards this context. Boolean type validation does not establish who approved a purpose, whether the approval is tenant-bound, current, revoked or applicable to the selected provider and data classification.

**Required remediation:** resolve signed or otherwise trusted approval/entitlement references server-side; bind evidence to tenant, subject, provider, purpose, data class and expiry; fail closed on missing, stale, revoked, mismatched or unavailable evidence. Prove that no outbound adapter is called on rejection.

### P1-F-2026-002 — Durable egress audit must commit before external transmission
**Severity:** HIGH  
The prior focused audit describes the egress audit sink as a protocol and the unit tests as using an in-memory sink. A protocol does not prove a durable PostgreSQL append, tenant RLS, append-only enforcement or crash-safe ordering.

**Required remediation:** concrete PostgreSQL 16 adapter wired into the production composition root; commit audit before provider invocation; test rollback, connection loss, duplicate IDs, cross-tenant access, permission denial and crash boundaries. Avoid storing raw prompts or client payloads.

### P5-F-2026-001 — Tenant key custody and runtime identity are not deployment-proven
**Severity:** HIGH / external acceptance gate  
Tenant context and SQL hardening are present, but repository migrations cannot prove that production HMAC material is held in an approved KMS/HSM, runtime roles are correctly provisioned, poolers preserve transaction binding, or revocation and rotation are operationally effective.

**Required remediation:** role-by-role Staging grant audit; real PostgreSQL 16 negative tests under the exact runtime identities; key rotation/revocation evidence; independent secret-custody review.

### P5-F-2026-002 — Database append-only controls do not establish off-host audit immutability
**Severity:** HIGH / external acceptance gate  
Append-only triggers and runtime privilege revocations reduce ordinary mutation paths. They do not prevent a sufficiently privileged database operator from altering local records, migrations or backups.

**Required remediation:** separately administered off-host evidence anchoring, signed checkpoints, independent restore verification and witness review.

### P8-F-2026-001 — Required provider version ID couples the generic receipt to S3 semantics
**Severity:** HIGH (architecture blocker for R2 adapter)  
`BackupObjectReceipt.version_id` is mandatory and validated as a non-empty string. R2's documented S3 compatibility does not provide the same bucket versioning/Object Lock APIs. Filling this field with an ETag, object key, timestamp or fabricated value would misrepresent semantics and is prohibited.

**Required remediation:** introduce a stable NEXORA object identity independent of provider versioning; make provider version ID explicitly optional; distinguish object locator, immutable generation/conditional-create evidence, retention evidence and legal-hold capability. Keep S3's real version ID as provider-specific evidence.

### P8-F-2026-002 — Retention and immutability evidence needs typed provenance
**Severity:** HIGH  
The generic receipt currently represents immutability and legal hold as booleans with a retention timestamp. A boolean alone does not identify whether the provider enforced WORM, a policy read-back merely observed configuration, or the evidence was scoped to the exact object/prefix.

**Required remediation:** typed evidence with provider, mechanism, scope, policy digest, observation time, requested and effective retention, enforcement mode, and explicit capability/unsupported states. Policy verification must not be conflated with object-level retention enforcement.

### P8-F-2026-003 — Independent recovery is still not accepted
**Severity:** HIGH / release blocker  
The current evidence is local S3-compatible testing and synthetic disposable PostgreSQL CI. It does not establish an independent remote copy, separately controlled KMS and restore identity, an independent witness, or production RPO/RTO.

**Required remediation:** separate trust domains and repeated witnessed restore drills with owner-approved objectives. Until then report production RPO/RTO as NOT MEASURED and keep Stage 6/P8 OPEN.

## 3. Provider-neutral backup object contract — design proposal

The generic contract should describe capabilities and evidence without pretending all providers implement the same primitive.

### 3.1 Identity model

- `backup_id`: NEXORA logical backup identifier, unique within tenant.
- `object_id`: stable NEXORA-generated immutable object identity, globally unique and never reused.
- `object_locator`: opaque provider-specific locator used only by the selected adapter; not an authorization boundary.
- `provider_version_id`: optional provider-issued version identifier. Null when the provider has no versioning API. Never synthesize one.
- `generation_token`: optional opaque provider generation/ETag token; explicitly not interchangeable with a cryptographic digest or version ID.
- `content_sha256` and `size_bytes`: NEXORA-verified ciphertext digest and byte count.

Tenant authorization must be checked independently of object locator parsing. The adapter must bind the returned receipt to the authenticated tenant and logical backup identity.

### 3.2 Create-only write contract

- Generate a unique object identity and collision-resistant key before upload.
- Require atomic create-only semantics (for example conditional write / If-None-Match: *) or a provider-enforced equivalent.
- A preflight HEAD followed by unconditional PUT is not acceptable because it is subject to TOCTOU races.
- On ambiguous timeout, reconcile by reading the exact object identity and verifying digest/size; never overwrite to “retry”.
- Download must address the exact stable object identity and re-verify ciphertext digest and size before decryption.
- A provider lacking conditional create must declare that capability unavailable and fail closed for immutable backup writes.

### 3.3 Typed retention evidence

Retention evidence must distinguish:
1. `OBJECT_ENFORCED`: provider confirms retention enforcement for the exact object/generation.
2. `PREFIX_POLICY_OBSERVED`: control-plane policy read-back covers the configured prefix, but object-level enforcement has not independently been proven.
3. `CLIENT_DECLARED`: caller requested retention only; this is not immutable evidence and cannot satisfy acceptance.
4. `UNSUPPORTED` / `UNKNOWN`: capability absent or unverified; fail closed where immutability is required.

Evidence fields should include provider ID, evidence kind, exact object/prefix scope, policy digest, observed-at UTC, effective retention-until UTC, enforcement mode, legal-hold state as supported/unsupported/unknown, and source reference. A prefix-policy observation alone must never be reported as proof of per-object WORM enforcement.

### 3.4 Capability negotiation

The adapter exposes explicit capabilities such as conditional create, version listing, exact-version read, object retention, prefix retention, legal hold, retention read-back and delete protection. The caller chooses a policy profile. If required capabilities are absent, reject the operation rather than silently downgrade.

### 3.5 Compatibility and migration

- Preserve the current S3 adapter behavior and its real provider version IDs.
- Introduce a versioned generic receipt contract and compatibility adapter for existing S3 consumers.
- Do not silently reinterpret old `version_id` values.
- Add contract tests shared by S3 and future R2 adapters, plus provider-specific tests for each capability.
- R2 adapter remains disabled until cost-free activation is proven and explicitly approved. No R2 account, token, bucket, billing or remote call is authorized by this design.

## 4. Required tests before implementation acceptance

- Optional provider version ID round-trip (null and actual provider value).
- Stable object identity uniqueness and tenant binding.
- Conditional create race with concurrent writers; exactly one succeeds.
- Timeout after provider commit; safe reconciliation without overwrite.
- Digest/size mismatch blocks decrypt and restore.
- Cross-tenant locator substitution is rejected.
- Retention evidence scope mismatch, stale policy digest and shortened retention fail closed.
- Prefix policy observation cannot satisfy object-enforced retention requirement.
- Unsupported legal hold is represented as unsupported, never false proof.
- S3 contract regression tests preserve exact version semantics.
- R2-compatible tests prove conditional create and digest verification without fabricating a version ID.

## 5. Audit limitations and next work

This is a focused review of the listed files and prior dated audit evidence. It is not a claim that every repository file has been reviewed. The next audit pass must expand the inventory to all relevant P1/P5/P8 source, tests, SQL migrations, workflows and runtime composition roots; map each finding to exact lines, test IDs, owner, severity and remediation PR. Independent Security, Risk, Database and Operations sign-offs remain separate acceptance requirements.
