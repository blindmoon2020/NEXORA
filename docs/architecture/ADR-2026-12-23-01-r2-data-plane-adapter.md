# ADR-2026-12-23-01: Cloudflare R2 Data Plane Adapter

**Status:** Implemented on a feature branch; CI and review pending.

## Decision

Add an optional R2BackupProvider over the S3-compatible R2 Data Plane. It consumes the v2 provider-neutral receipt and the existing read-only R2 Bucket Lock Control Plane verifier. The adapter uses tenant-scoped object keys, a hashed upload snapshot, SHA-256/size metadata verification, create-only If-None-Match: *, and verified downloads. It does not create buckets, alter policies, call Cloudflare account APIs directly, or activate billing.

## Evidence boundary

The Control Plane returns bucket-prefix policy observations. This adapter records PREFIX_POLICY_OBSERVED / PREFIX evidence only. It never fabricates a provider version ID from an ETag, and never promotes a prefix policy into OBJECT_ENFORCED evidence. Consequently the v2 immutable-backup acceptance validator rejects this receipt. R2 remains unavailable as an accepted immutable backup destination until an independently validated object-level enforcement evidence path is established.

## Test strategy

- Unit and contract tests use injected S3 and Control Plane fakes; no credentials or remote requests.
- Local R2 is intended to exercise S3 Data Plane compatibility against Wrangler's local R2 endpoint, using disposable synthetic data and dummy credentials only.
- Wrangler's local emulator does not establish production Bucket Lock behavior. Control Plane contract tests remain mocked and read-only.
- No live account, bucket, token, API call, paid service, or customer data is authorized by this change.

## Security

HTTPS is mandatory except explicitly enabled loopback HTTP for local tests. Endpoint userinfo, query strings and fragments are rejected. Object keys are normalized and tenant-scoped. Uploads are conditional and non-overwriting. Download bytes are hashed before exposure to the destination path. Secrets are read only from environment variables when a real client is explicitly constructed.
