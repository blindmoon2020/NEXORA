# ADR-0039: Controlled Recovery and Rewrap of Legacy Backup Envelope v1

- **Status:** Proposed — implementation and independent review required
- **Date:** 2026-12-29
- **Scope:** Legacy encrypted-backup inventory, isolated v1 recovery, and re-encryption to purpose/resource-bound v2
- **Production approval:** Not granted
- **Related decision:** ADR-0038 — Purpose- and Resource-Bound KMS Unwrap

## 1. Context and verified compatibility boundary

The current `main` implementation of `nexora.security.backup_encryption` uses the v1 envelope marker `NEXORA-ENCRYPTED-BACKUP\\x00\\x01`. Its authenticated header contains `version`, `tenant_id`, `backup_id`, `key_id`, `algorithm`, `nonce`, and `wrapped_data_key`. The v1 KMS contract generates a DEK with `tenant_id` and `purpose`, but unwraps it using only `tenant_id`, `key_id`, and `wrapped_key`.

PR #379 proposes v2: the envelope binds `purpose = backup:<backup_id>` and `resource_id = <backup_id>`; both generation and unwrap require tenant, purpose, and resource context. Its v2 reader rejects v1. ADR-0038 explicitly leaves legacy recovery to a separately reviewed process.

This ADR defines that process. It does not add a v1 fallback to the normal v2 decryptor and does not authorize production recovery.

## 2. Decision

Legacy recovery MUST be a separate, explicitly invoked migration utility with a separate legacy-reader interface. The normal application decryptor MUST remain v2-only after the v2 protocol is adopted.

The migration utility MUST:

1. Inventory candidate backups using metadata only before any unwrap attempt.
2. Require an explicit, auditable operator authorization for each backup or approved batch.
3. Read v1 only through a legacy adapter that implements the exact historical v1 unwrap contract. This adapter MUST NOT be registered in normal application dependency injection or exposed to runtime workers/API processes.
4. Decrypt the v1 envelope into a private, isolated temporary workspace; never publish or return plaintext as an output artifact.
5. Authenticate the v1 AES-GCM envelope and compare the recovered plaintext size and SHA-256 against independently trusted backup manifest/receipt evidence. A digest calculated only from the recovered plaintext is not independent verification.
6. Encrypt the verified plaintext directly into a v2 envelope using a fresh DEK and the exact v2 context derived from the same tenant and backup identity.
7. Verify the v2 result by decrypting it through the normal v2 reader into a second private temporary target and comparing byte count and SHA-256 with the trusted source evidence.
8. Publish the v2 artifact to a new, non-overwriting destination using an atomic same-filesystem operation where supported.
9. Write an append-only migration receipt containing non-secret identifiers and evidence. The receipt MUST NOT contain plaintext, plaintext fragments, DEKs, wrapped-key bytes, KMS credentials, or secret provider responses.
10. Remove temporary plaintext and partial output on success and failure. Cleanup failure MUST fail the migration and raise an operational/security alert.

The original v1 backup MUST remain unchanged and retained under its existing retention/legal-hold policy until independent verification and an explicitly authorized retention decision. Migration MUST NOT delete or overwrite the source.

## 3. Metadata-only inventory

The inventory stage MUST NOT unwrap keys or emit plaintext. Each candidate record should capture, when available:

- source object locator and immutable/version identifier;
- tenant ID and backup ID;
- envelope marker/version and bounded header parse result;
- KMS key ID (identifier only; never key material);
- encrypted object byte count and SHA-256;
- trusted manifest/receipt identifier, expected plaintext byte count and SHA-256;
- creation time, retention/hold state, and storage-provider metadata;
- inventory timestamp, tool version, and inventory result.

Missing or conflicting identity, tenant, manifest, retention, object-version, or checksum evidence MUST classify the backup as `QUARANTINED`; it MUST NOT be guessed or silently repaired. Inventory output must be access-controlled and must not expose credentials or wrapped key bytes.

## 4. Isolation and authorization

The migration job MUST run only in a dedicated, approved recovery environment with:

- no public inbound access;
- a dedicated operator identity and least-privilege storage permissions;
- a v1 unwrap permission restricted to the approved migration workload;
- a separate v2 generate/unwrap permission restricted to the same tenant and backup identity;
- encrypted ephemeral storage or an approved private tmpfs workspace;
- strict file permissions/ACLs and bounded disk usage;
- no shared folders, developer workstation paths, network shares, crash dumps, shell tracing, or verbose plaintext logging;
- an append-only audit destination independent from the migration process.

A developer workstation, including a domain-managed organizational device without written IT authorization, is not an approved recovery environment.

## 5. Failure and replay behavior

The migration MUST fail closed for unknown versions, malformed or oversized headers, invalid base64, unknown/revoked keys, provider errors, tenant mismatch, backup identity mismatch, GCM authentication failure, missing or invalid trusted manifest evidence, digest/size mismatch, insufficient disk space, interrupted execution, destination collision, and cleanup failure.

On failure:

- the source v1 object remains unchanged;
- no final v2 object is published;
- any partial destination is removed or quarantined;
- plaintext temporary material is removed, with cleanup status recorded;
- the receipt records a non-secret failure code and stage;
- retries are idempotent and MUST NOT overwrite an existing v2 artifact;
- a previously completed migration is recognized by its immutable source identity and receipt, not by filename alone.

No automatic fallback, downgrade, or normal-runtime v1 unwrap is permitted.

## 6. Required test matrix

Before a migration implementation can be accepted, independent tests MUST cover:

- valid v1 fixture round-trip through the legacy reader;
- exact v1 marker/header parsing and strict header-size limits;
- wrong tenant and wrong backup identity;
- unknown, unavailable, and revoked legacy key;
- tampered header, ciphertext, and authentication tag;
- truncated marker, length, header, ciphertext, and tag;
- missing, malformed, or conflicting trusted manifest/receipt;
- wrong expected plaintext digest and byte count;
- successful v1-to-v2 rewrap with a new key and exact v2 context;
- v2 verification through the normal v2 reader;
- destination collision and concurrent/replayed migration;
- interruption at each stage, disk-full and provider-outage fault injection;
- no plaintext publication, no key-material leakage, and temporary-file cleanup;
- source object immutability and audit-receipt integrity;
- tenant isolation and least-privilege provider authorization.

Tests using FakeKMS prove only deterministic software behavior. They do not prove provider-side encryption-context enforcement, real key custody, or production recovery readiness.

## 7. Acceptance gates

This ADR and any implementation remain unaccepted until all of the following are evidenced:

1. A real metadata inventory of legacy backups and key identifiers, performed in an authorized environment.
2. Confirmed historical KMS provider semantics and key availability.
3. An isolated recovery utility and a tested v1-to-v2 migration path.
4. The full negative/fault-injection test matrix on supported platforms.
5. Independent Security and Database review, plus Operations approval.
6. A successful restore of a migrated v2 backup into an isolated PostgreSQL 16 target, with trusted digest/size comparison.
7. An immutable migration receipt and retained source v1 evidence.
8. A separate off-host backup/restore test and measured RPO/RTO before any Staging/DR readiness claim.

Until these gates pass, legacy v1 recovery remains unsupported for operational use, PR #379 remains blocked on compatibility, and no production-readiness claim is permitted.

## 8. Out of scope

This ADR does not implement a production KMS/HSM adapter, choose a cloud provider, enable external storage, change retention policy, delete legacy backups, activate real investor data, authorize live trading, or approve Production.
