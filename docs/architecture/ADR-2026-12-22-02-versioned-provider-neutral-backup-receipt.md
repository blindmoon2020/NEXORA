# ADR-2026-12-22-02: Versioned Provider-Neutral Backup Receipt

**Status:** Implemented as an additive v2 contract on a feature branch; review and CI pending.  
**Supersedes:** No v1 behavior. The existing `BackupObjectReceipt` and `S3BackupProvider` APIs remain available and unchanged.

## Context

The v1 receipt requires a provider `version_id`, an ETag, and untyped `immutable` / `legal_hold` booleans. That accurately reflects the current S3 adapter but cannot honestly represent providers that use stable object keys and atomic conditional creation without provider version IDs. Treating an ETag, object key, timestamp, or digest as a provider version would fabricate semantics.

## Decision

Introduce `BackupObjectReceiptV2` in `nexora.storage.backup_receipt_v2` with:

- `contract_version=2` and a canonical NEXORA UUID `object_id`.
- Tenant-scoped `backup_id` and opaque `object_locator`.
- Explicit `provider_id`.
- Optional `provider_version_id` populated only by the provider when it has a real version API.
- Optional opaque `generation_token`; it is not a content digest or provider version ID.
- NEXORA-verified ciphertext `content_sha256` and `size_bytes`.
- Typed `BackupRetentionEvidence` with evidence kind, scope, observation time, optional policy digest, effective retention, enforcement mode, legal-hold state and source reference.

The v2 upload validator accepts only `OBJECT_ENFORCED` evidence scoped to the exact object. `PREFIX_POLICY_OBSERVED`, `CLIENT_DECLARED`, `UNSUPPORTED` and `UNKNOWN` cannot satisfy object-level immutable-backup acceptance. Legal hold must be explicitly `ENABLED` when required.

## S3 compatibility

The v1 S3 adapter is not modified. `S3BackupReceiptCompatibilityAdapter` is an additive facade:

- Preserves the genuine S3 `VersionId` in `provider_version_id`.
- Preserves the opaque generation token separately.
- Maps the legacy object reference to an opaque object locator.
- Derives a deterministic UUIDv5 NEXORA object identity from the tenant, backup, locator and real S3 version, so upload and subsequent download resolve to the same v2 identity.
- Does not synthesize a version ID for providers that lack one.

The existing v1 S3 unit and live-compatible integration suites remain regression gates. This PR does not change S3 upload semantics, bucket configuration, Object Lock settings, or credentials.

## Required tests

- v2 receipt accepts null provider version and generation token.
- Invalid optional identifiers, UUID, digest, byte count and contract version fail closed.
- Exact object retention succeeds; prefix-only or client-declared evidence is rejected.
- Unsupported/unknown retention and unsupported legal hold cannot be represented as proof.
- Tenant, backup, digest, size, object ID and actual downloaded bytes are verified.
- S3 v1 upload/download remains compatible through the v2 facade and preserves the real provider version ID.
- Existing S3 provider and local SeaweedFS integration tests remain unchanged.

## Boundaries

This contract does not implement an R2 data-plane adapter, call Cloudflare, create a bucket/token/account, activate billing, or prove remote provider immutability. R2 remains blocked pending a separate adapter and contract suite. No production recovery, RPO/RTO, or off-site immutability claim follows from these tests.
