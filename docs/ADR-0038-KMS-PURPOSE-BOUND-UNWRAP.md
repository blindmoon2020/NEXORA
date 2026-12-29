# ADR-0038: Purpose- and Resource-Bound KMS Unwrap

- **Status:** Proposed for independent security review
- **Date:** 2026-12-28
- **Scope:** Backup envelope encryption and provider-neutral KMS contract
- **Decision owner approval:** Implementation authorized by product owner on 2026-12-28
- **Production approval:** Not granted

## Context

The previous KMS generation contract accepted tenant and purpose, while unwrap accepted only tenant, key ID and wrapped DEK. This meant a provider could not enforce the same purpose/resource authorization at unwrap. AES-GCM authenticated the envelope header after key unwrap, but did not make the KMS authorize the unwrap for the intended backup identity.

## Decision

Both generation and unwrap require all three authorization dimensions:

- `tenant_id`
- `purpose`
- `resource_id`

For a backup with identity `backup_id`, the exact context is:

- `purpose = "backup:<backup_id>"`
- `resource_id = <backup_id>`

The provider must bind the full context cryptographically or through an equivalent provider-enforced encryption context at wrap time and require an exact match before returning plaintext DEK at unwrap time. Missing context, mismatch, unknown/revoked key, tenant mismatch and provider errors must fail closed.

The encrypted backup envelope is version 2 and authenticates `tenant_id`, `backup_id`, `purpose`, `resource_id`, `key_id`, algorithm and nonce as AES-GCM associated data. The decryptor derives expected purpose/resource from the caller's requested tenant and backup ID, validates the header, then passes that expected context to KMS.

## Legacy compatibility

Version 1 envelopes do not carry the KMS authorization context and are rejected by the v2 reader. There is no automatic downgrade, unbound unwrap fallback or reinterpretation of legacy ciphertext. Any legacy backup recovery must use a separately reviewed, controlled migration/rewrap procedure and an explicitly authorized legacy recovery environment; until that procedure is approved, legacy restore is unsupported.

## Security tests

The test KMS contract covers:
- matching tenant/purpose/resource round-trip;
- wrong purpose, wrong resource and wrong tenant rejection;
- missing/empty context rejection;
- tampered authenticated header rejection;
- legacy v1 envelope rejection;
- provider outage and revoked-key fail-closed behavior;
- rotation overlap and revocation behavior;
- no plaintext publication after unwrap/authentication failure.

These are deterministic test-provider checks, not proof of a production KMS/HSM implementation or key custody.

## Consequences and limitations

All KMS adapters must implement the new mandatory arguments. No adapter may silently discard context. Production adapters must use their native encryption-context/AAD facility and enforce exact equality on decrypt. Key inventory, workload/admin separation, rotation/compromise drills, provider audit export and independent Security review remain required.

This ADR does not approve production KMS use, external backup, Staging, P2 acceptance or live execution.
