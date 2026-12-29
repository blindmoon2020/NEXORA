# Legacy Backup Recovery — Inventory Implementation

**Branch:** `security/legacy-v1-recovery-inventory-2026-12-29`  
**Status:** Initial implementation — metadata-only; recovery/rewrap is not implemented.

## Scope

This change adds a metadata-only inventory reader for the historical v1 envelope. It:
- parses the bounded v1 header and rejects duplicate JSON keys;
- hashes encrypted bytes only;
- compares tenant and backup identity with independently supplied trusted manifest metadata;
- quarantines unknown, malformed, missing-manifest, and conflicting candidates;
- emits only non-secret identifiers and evidence fields.

It does **not** unwrap keys, decrypt payloads, create plaintext, migrate objects, or publish v2 artifacts. An eligible inventory record means only that metadata is consistent enough for a separately authorized recovery review.

## Security boundary

The normal backup decryptor is unchanged. No v1 fallback is registered in application runtime. The inventory module has no KMS dependency and does not return nonce or wrapped-key bytes. Production use requires an authorized recovery host, verified historical KMS semantics, and independent Security/Database/Operations approval.

## Tests

The accompanying tests cover valid metadata, trusted-manifest absence and mismatch, malformed/truncated envelopes, duplicate JSON keys, invalid manifest digest, and required source identity. These tests are software-level checks; they do not prove provider custody or successful recovery.
