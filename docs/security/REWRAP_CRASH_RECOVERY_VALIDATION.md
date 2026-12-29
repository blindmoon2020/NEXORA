# Rewrap Crash-Recovery Validation

**Validation branch:** `phase8/rewrap-crash-recovery-validation-2026-12-29`  
**Implementation PR:** #409 (stacked on #408 → #401 → #391)  
**Implementation head:** `0696b7ba96fd628a6fc2b1fd738d51da1cb0a61c`

## Scope

Validate the isolated PostgreSQL 16 recovery path and deterministic immutable-object recovery added in PR #409:

1. Verify existing v2 envelope header fields, tenant/backup/purpose/resource binding, GCM authentication and trusted plaintext digest/size.
2. Stream plaintext into a digest sink only; no plaintext file is written.
3. Look up an existing immutable destination before generating a new DEK/nonce.
4. Reuse the exact provider object version after a simulated publish-before-receipt crash.
5. Quarantine an existing object that fails envelope or manifest verification.
6. Verify PostgreSQL tenant-scoped receipt/idempotency/replay behavior and the phase-11 runtime-role test isolation fix.

## Evidence policy

This file is a test-scope record, not a test result. Only exact-head GitHub Actions results and downloaded, hash-verified artifacts may be recorded as acceptance evidence. No production backup, KMS/HSM or object-store account is used.