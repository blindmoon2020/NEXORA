# ADR-0040: Provider-Neutral Operational Infrastructure

**Date:** 2026-12-26  
**Status:** Engineering baseline; operational acceptance remains open  
**Scope:** Synthetic-data engineering and future controlled production deployment  
**Related:** Issues #155, #320, #337; `docs/architecture/local-first-portable-backup-testing.md`

## Context

NEXORA already has provider-neutral contracts for backup storage and key management:
- `BackupObjectStorageProvider` and `BackupObjectReceipt` in `src/nexora/storage/backup_provider.py`.
- `KeyManagementProvider` and `DataKey` in `src/nexora/security/storage_contracts.py`.
- AES-256-GCM envelope encryption in `src/nexora/security/backup_encryption.py`.
- An S3-compatible adapter in `src/nexora/storage/s3_backup_provider.py`.
- A local SeaweedFS integration profile in `ops/local-s3/`.

These are reusable engineering foundations, not proof of persistent Staging, managed key custody, off-site immutability, independent restore, production monitoring, or operational readiness. Local SeaweedFS and ephemeral GitHub Actions services remain test-only.

## Decision

Keep application code independent of any cloud, storage, KMS, observability, or hosting vendor. Provider-specific behavior belongs behind adapters and deployment configuration. Production enablement is fail-closed and requires independent evidence.

### 1. Environment and Staging boundary

Maintain separate profiles with no implicit promotion:

| Profile | Purpose | Data | Acceptance evidence |
|---|---|---|---|
| Unit | Fast deterministic tests | Synthetic fixtures | Unit and property tests |
| Local integration | Developer verification | Synthetic fixtures | Local SeaweedFS / local PostgreSQL reports |
| CI integration | Reproducible pull-request gates | Ephemeral synthetic fixtures | Exact-head workflow runs and artifacts |
| Persistent Staging | Operational rehearsal | Synthetic data until separately authorized | Deployed configuration, identity/RLS checks, monitoring, backup and witnessed restore |
| Production | Controlled service | Only data approved by governance | Independent security, risk, database, privacy and operations approvals |

Staging must use a dedicated PostgreSQL 16 instance, separate application and worker identities, TLS, restricted network paths, approved secret injection, migration evidence, and tenant-isolation tests using separate tenant identities. No production customer data is permitted in engineering Staging by default.

No public database listener, committed credentials, shared local-test secrets, or implicit use of CI services as persistent Staging is allowed.

### 2. Backup and restore boundary

The application depends only on `BackupObjectStorageProvider`. An adapter must return provider-confirmed object identity, exact version, digest, byte size and retention evidence. A successful upload is not a successful backup until the receipt is validated and the object can be retrieved and verified.

Required sequence:
1. Produce a consistent PostgreSQL backup and record schema / recovery-point metadata.
2. Generate a tenant- and purpose-scoped DEK through `KeyManagementProvider`.
3. Encrypt using authenticated AES-256-GCM envelope encryption; never add a local production-key fallback.
4. Upload a create-only object snapshot; reject overwrite, missing version IDs, digest/size mismatch, tenant-prefix escape and unverified retention.
5. Download the exact object version to a separately controlled restore target.
6. Verify ciphertext digest and byte size before authenticated decryption.
7. Restore into an isolated PostgreSQL 16 target; validate database identity, schema, row/digest evidence, tenant isolation and audit continuity.
8. Preserve a tamper-evident evidence bundle and independent witness result.

Provider retention semantics must be verified by a provider-specific control-plane adapter. Generic S3 Object Lock responses must not be interpreted as Cloudflare R2 Bucket Lock evidence. No provider account, bucket, billing activation or remote credential is authorized by this ADR.

### 3. Key management boundary

Production key operations remain behind `KeyManagementProvider`: generate/wrap, unwrap, rotate and revoke. A production adapter must use an independently administered KMS/HSM with:
- tenant and purpose authorization on every operation;
- distinct workload and key-administration identities;
- least-privilege policy and separation of duties;
- auditable key creation, use, rotation, disablement and revocation;
- tested rotation/overlap, recovery, compromise response and revoked-key denial;
- no plaintext key persistence in application databases, logs, artifacts or configuration.

The application must fail closed if KMS is unavailable, tenant/purpose binding is invalid, the wrapped key cannot be authenticated, or a key is revoked. Local fakes may be used only in unit tests and must be visibly labelled.

### 4. Monitoring and operations boundary

Define vendor-neutral instrumentation at service boundaries. Prefer standard metrics, structured logs and trace context, with exporters selected only at deployment time. Application code must not depend on a vendor-specific monitoring SDK.

At minimum, expose and test:
- service health/readiness and dependency availability;
- request/worker throughput, latency distributions and error rates;
- PostgreSQL pool usage/wait, transaction failures and connection saturation;
- outbox/inbox lag, lease expiry/takeover, retries, replay, duplicate suppression and dead-letter/quarantine counts;
- backup age, last successful backup, upload/verification failures, restore-drill age and integrity failures;
- KMS operation latency/failures, denied unwraps and key-rotation state;
- authentication failures, authorization denials and cross-tenant access attempts.

Logs must be structured, access-controlled and scrubbed of secrets, raw tokens, plaintext investor data and sensitive payloads. Metrics and traces must not contain tenant identifiers or personal data unless a reviewed privacy-safe aggregation explicitly requires them. Alert thresholds and retention periods must be approved by Operations, Security and Privacy owners; this ADR does not invent them.

A dashboard or green CI badge is not operational monitoring. Persistent Staging acceptance requires a named on-call owner, alert delivery test, incident runbook, escalation path and witnessed incident/recovery exercise.

### 5. Portability and configuration

Provider selection is configuration, not business logic. Adapters must advertise capabilities rather than silently emulate unsupported guarantees. Missing capabilities (versioning, immutable retention, legal hold, independent identity, key wrapping, audit export) must produce an explicit unsupported result or a fail-closed error.

Do not infer that two providers have equivalent immutability, deletion, retention, key-custody or durability semantics from API compatibility alone. Maintain provider-specific contract tests while keeping domain-level acceptance tests shared.

## Implementation and evidence plan

| Work package | Deliverable | Required evidence | Status |
|---|---|---|---|
| A. Contracts | Preserve provider-neutral backup/KMS contracts and capability checks | Unit and contract tests | Foundations exist; review gaps |
| B. Local/CI backup | Repeatable encrypted backup round-trip and corruption/tenant tests | Local + exact-head CI artifacts | Existing local S3 tests; remote semantics unproven |
| C. Persistent Staging | Isolated PostgreSQL 16 and least-privilege runtime deployment | Deployed config, RLS, TLS, migration and worker recovery evidence | Not provisioned/verified |
| D. Managed KMS/HSM | Production adapter, custody and rotation/revocation drills | Independent key-policy and incident evidence | Interface exists; no approved provider/custody |
| E. External backup | Provider adapter/control-plane retention verification and separate-target restore | At least three restore repetitions, hashes, witness, measured RPO/RTO | Not run; Issue #320 open |
| F. Monitoring | Vendor-neutral metrics/logs/traces, alert routing and runbooks | Alert delivery and incident exercise evidence | CI metrics exist; persistent operations unverified |
| G. Independent acceptance | Security, Risk, Database/Operations and Privacy review | Reviewer identity, scope, evidence hashes, findings and approvals | Open; Issue #155 |

## Acceptance gates

- Passing unit/CI tests proves code behavior only.
- Local SeaweedFS proves local S3-compatible integration only.
- Ephemeral Worker Staging Smoke proves a disposable CI deployment only.
- Persistent Staging requires deployed and independently inspectable evidence.
- External backup acceptance requires a real approved provider target and restore into a separately administered destination.
- Production KMS/HSM acceptance requires independent custody and lifecycle evidence.
- Monitoring acceptance requires persistent alert delivery and operational response evidence.
- No production suitability data or P3 production integration is allowed until P2 Issue #337 is independently accepted.
- No live trading or broker dispatch is enabled by this ADR.

## Immediate execution order

1. Complete exact-head PostgreSQL 16 checks for open P3/roadmap PRs and merge only after all required checks pass.
2. Close remaining synthetic P3 integration and regression gaps without adding real investor data, persistence, API/UI or recommendation authority.
3. Add provider capability/contract tests for backup and KMS boundaries, keeping local fixtures synthetic.
4. Prepare persistent Staging deployment artifacts and monitoring/runbooks without provisioning paid infrastructure or exposing secrets.
5. Execute external KMS/backup/Staging drills only after an eligible zero-cost environment, owner-controlled credentials and independent reviewers are actually available.
6. Re-open P2 operational acceptance only with independent Security and qualified Legal/Privacy review; then plan real P3 integration.
7. Proceed to Data Gateway, Quant and Portfolio with verified data entitlements, point-in-time provenance, independent quantitative validation and the Independent Risk Gate.

## Current blockers and non-claims

No persistent Staging host, managed production KMS/HSM custody, externally controlled backup target, separately administered restore target, production alert routing or independent sign-off is evidenced by repository CI. No RPO/RTO target, retention period, provider eligibility, cost-free account status or production SLO is asserted here. Issues #155, #320 and #337 remain open until their evidence and approvals are attached.
