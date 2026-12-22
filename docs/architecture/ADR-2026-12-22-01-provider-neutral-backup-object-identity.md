# ADR-2026-12-22-01: Provider-Neutral Immutable Backup Object Identity

**Status:** Proposed design baseline; implementation and security acceptance pending.  
**Context:** NEXORA's generic backup receipt currently requires a provider `version_id`. Cloudflare R2's documented S3 API does not expose the same bucket versioning and S3 Object Lock semantics as the existing S3 adapter. Reusing the S3 adapter or fabricating a version ID would create false evidence.

## Decision

Separate logical NEXORA identity, provider locator, provider version identity, content integrity and retention evidence.

- NEXORA creates a stable immutable `object_id` for every backup object.
- `provider_version_id` is optional and populated only with an actual provider-issued version identifier.
- `object_locator` is opaque and provider-specific; authorization remains tenant-scoped and server-derived.
- Ciphertext SHA-256 and byte count are verified by NEXORA independently of ETag/generation tokens.
- Immutable writes require atomic create-only semantics. A preflight existence check followed by unconditional upload is rejected as TOCTOU-unsafe.
- Retention evidence is typed and scoped. Prefix policy read-back is not equivalent to exact object-level WORM enforcement.
- Capabilities (conditional create, versioning, exact-version read, object/prefix retention, legal hold, delete protection) are explicit. Missing required capabilities cause fail-closed rejection.

## Consequences

- S3 continues to expose its genuine provider version ID.
- Providers without version IDs can conform without inventing one, but only if they satisfy the required create-only, integrity, retention and restore capabilities.
- R2 remains optional and disabled. A separate R2 adapter is a later implementation, not part of this ADR's approval.
- The generic receipt schema requires a versioned migration and compatibility tests before implementation.

## Required validation

1. Shared contract tests and S3 regression tests.
2. Concurrent create-only race and ambiguous-timeout reconciliation.
3. Cross-tenant object reference rejection.
4. Retention scope/policy digest drift tests.
5. Digest/size mismatch blocks decrypt/restore.
6. Independent restore evidence before production immutability claims.

## Non-goals

This ADR does not activate Cloudflare R2, create buckets/tokens, change retention policies, authorize paid services, or claim production RPO/RTO.
