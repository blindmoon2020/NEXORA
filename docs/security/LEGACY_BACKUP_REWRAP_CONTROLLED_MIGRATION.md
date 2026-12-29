# Legacy Backup v1 → v2 Rewrap — Controlled Migration Design

**Status:** Isolated software implementation; production migration is NOT authorized.  
**Related:** PR #395 (metadata-only inventory), PR #379 (v2 KMS purpose/resource binding), ADR-0038.

## Implemented boundary

`src/nexora/security/legacy_backup_rewrap.py` is a standalone migration utility. It is not imported by or registered in the normal backup decryptor.

The utility requires all of the following before key access:
1. An independently supplied `TrustedLegacyManifest` containing tenant, backup, expected plaintext byte count and SHA-256, and manifest ID.
2. An `ELIGIBLE_FOR_REVIEW` v1 inventory record from PR #395.
3. Exact equality between the source ciphertext byte count/SHA-256 and the approved inventory record.
4. Exact tenant and backup identity agreement between inventory and trusted manifest.

It then uses a narrow legacy-only adapter matching the historical v1 unwrap contract (tenant ID, key ID, wrapped DEK). The v1 DEK is used only in memory. Ciphertext is streamed through AES-256-GCM decryption directly into a new v2 AES-256-GCM encryptor. Plaintext is never written to a file. The v1 authentication tag must validate and the final plaintext byte count/SHA-256 must match the independent manifest before the v2 ciphertext temp file is atomically published without replacement.

The v2 KMS call requires exact `tenant_id`, `purpose="backup:<backup_id>"`, and `resource_id=<backup_id>`. The resulting v2 envelope authenticates those values as AES-GCM AAD.

## Failure behavior

- Missing or ineligible inventory, source hash/size mismatch, manifest mismatch, unsupported envelope, malformed header, invalid key material, KMS denial/outage, source mutation, GCM authentication failure, plaintext digest/size mismatch, and existing destination all fail closed.
- On failure, the destination is not published and temporary encrypted output is removed.
- The source object is not modified or deleted.
- No object-store upload, retention change, source deletion, key revocation, batch migration, automatic retry or fallback is performed.

## Test coverage

The focused tests use synthetic ciphertext and deterministic test-only KMS adapters. They cover successful v1→v2 round-trip, exact v2 context, trusted inventory binding, plaintext digest mismatch, invalid v1 GCM tag, tenant mismatch, existing destination protection, source preservation, and symlink rejection.

These tests do not establish production KMS/HSM semantics, key custody, object-store retention, independent authorization, or restore acceptance.

## Production gates — remain closed

Before any real backup is migrated:
- A separately administered recovery host and access boundary must be provisioned and approved.
- A real historical KMS adapter must be independently verified against key inventory, policy history, audit records and recovery drills. The old v1 unwrap contract did not enforce purpose/resource context; its blast radius must be explicitly accepted and bounded.
- The v2 KMS/HSM adapter must enforce native encryption-context equality and key custody controls.
- Security, Database, Operations and Risk reviewers must approve the exact source inventory, manifest provenance, destination object identity, retention evidence and rollback plan.
- A representative encrypted backup must be rewrapped and independently restored; source and destination digests, receipt chain, audit evidence and tenant isolation must be witnessed.
- No legacy source may be deleted or key revoked until a separate, signed retention/retirement approval exists.

The Python process necessarily holds DEK bytes in process memory while performing cryptographic operations; Python does not provide a reliable guarantee that immutable key byte strings are zeroized. This is another reason the utility must run only in an isolated, approved recovery environment.

## Current decision

The implementation is a testable software primitive only. It must remain outside normal runtime and must not be used against production or investor data. No production recovery, rewrap, restore, or deletion has been performed or approved.
