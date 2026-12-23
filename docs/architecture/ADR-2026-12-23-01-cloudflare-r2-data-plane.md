# ADR-2026-12-23-01 — Cloudflare R2 Data Plane Adapter

- Status: Proposed in PR branch; not approved for production use.
- Date: 2026-12-23
- Scope: S3-compatible data-plane adapter and read-only Bucket Lock policy observation.

## Context

NEXORA has a provider-neutral backup receipt v2 contract. R2 exposes an S3-compatible API, but the supported semantics must not be inferred from the AWS S3 implementation. In particular, R2 bucket-lock rules are prefix-scoped and the local S3 endpoint is experimental.

## Decision

1. Implement a separate `CloudflareR2BackupProvider`; do not subclass or silently reuse the S3 Object Lock provider.
2. Require the account-specific HTTPS endpoint for non-local use. Local HTTP is allowed only when explicitly enabled and only for the loopback Local R2 S3 endpoint.
3. Use path-style S3 addressing, SigV4, and region `auto`.
4. Upload a private snapshot whose SHA-256 and size are calculated from the exact bytes sent.
5. Use `If-None-Match: *` for create-only writes. A duplicate key is an error; no overwrite fallback or delete compensation is attempted.
6. Verify tenant, backup, object identity, SHA-256, size and the provider generation token on read. The ETag is used only as an S3 conditional validator. Because an ETag can repeat for identical content, the receipt generation token binds the exact ETag to a unique NEXORA object UUID. Neither value is represented as a provider version ID or content digest.
7. Do not invent `provider_version_id`. Keep it null for R2 unless a real provider version identifier is independently returned.
8. Treat observed Bucket Lock rules as `PREFIX_POLICY_OBSERVED` with `PREFIX` scope. Never convert prefix-policy observation into `OBJECT_ENFORCED`, Legal Hold, or proof that a particular object cannot be overwritten/deleted.
9. When policy evidence is absent, invalid, stale or insufficient, return explicit `UNKNOWN` evidence. The v2 immutable-backup validator must reject it.
10. The adapter does not create buckets, modify lock rules, create API tokens, activate billing, or make remote calls during CI.

## Local integration

The CI workflow starts an isolated Miniflare Local R2 endpoint using Wrangler 4.115.0 and fixed dummy credentials stored only in the test configuration. The endpoint is experimental and is used only for S3 Data Plane compatibility tests. It does not emulate or prove production Bucket Lock behavior.

The tests cover create-only upload, duplicate rejection, metadata identity, download generation matching, and byte-level SHA-256/size verification.

## Control Plane

The existing R2 Control Plane client remains HTTPS-only, host-pinned and GET-only. The verifier's account and bucket identity must match the Data Plane configuration before policy evidence can be attached. Contract tests use a fake transport; no real Cloudflare account, token or API request is used. Policy mutation methods are intentionally absent.

R2 Age retention is measured from the object's actual creation time. The resulting retention-until timestamp must still cover the full requested horizon from the policy observation time. If the creation timestamp is unavailable or the remaining period is too short, the verifier fails closed.

## Consequences and limitations

- R2 is an optional data-plane adapter, not an approved immutable backup destination.
- Prefix policy evidence is informative but insufficient for `validate_upload_receipt_v2`, which requires exact object-level enforcement.
- Legal Hold remains unsupported/unknown.
- Local S3 compatibility tests do not establish remote service availability, production IAM, independent restore, KMS separation, off-site durability, RPO or RTO.
- No paid service activation or production credentials are required for these tests.

## References

- Cloudflare R2 Local Development: https://developers.cloudflare.com/r2/local-development/
- Cloudflare R2 S3 API: https://developers.cloudflare.com/r2/get-started/s3/
- Cloudflare R2 Bucket Locks: https://developers.cloudflare.com/r2/buckets/bucket-locks/
- Cloudflare R2 Conditional Operations: https://developers.cloudflare.com/r2/api/s3/conditional-operations/
