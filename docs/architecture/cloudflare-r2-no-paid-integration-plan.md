# Cloudflare R2 No-Paid-Activation Integration Plan

**Date:** 2026-12-22  
**Status:** design only; no account resources or provider API calls created.

## Safety and cost guardrails

1. No paid plan, billing upgrade, overage authorization, or chargeable operation may be activated by automation.
2. Do not create a bucket or API token until the account owner has confirmed that the exact action remains inside the available free allowance and does not require paid activation/payment authorization.
3. Before each upload, calculate expected stored bytes and request count; stop if quota headroom cannot be established.
4. Use synthetic encrypted test artifacts only. Never upload customer data or production backups during acceptance.
5. No credentials in source, issue comments, logs, or chat. Use GitHub Actions environment secrets only after the account owner provisions them.
6. If any provider UI/API requires payment method verification, billing enablement, overage authorization, or a paid commitment, stop without proceeding.

## Provider-specific design

R2 retention is not treated as generic S3 Object Lock. The planned adapter is split into two trust boundaries:

- **S3 data plane:** upload/download exact object versions, TLS, tenant prefix, conditional creation where supported, metadata, ETag/version evidence, content length and SHA-256 verification.
- **Cloudflare control plane:** configure and read back Bucket Lock retention rules through narrowly scoped API credentials. Bind the policy identifier, rule, retrieval timestamp and canonical policy digest into the backup receipt/audit record.

A successful S3 PUT or a self-authored metadata field is not proof of immutable retention. The adapter must independently query the control plane and reject a receipt when the expected bucket policy cannot be read back or does not cover the object.

## Proposed secrets (only after owner-side provisioning)

- `NEXORA_R2_ACCOUNT_ID`
- `NEXORA_R2_BUCKET`
- `NEXORA_R2_ACCESS_KEY_ID`
- `NEXORA_R2_SECRET_ACCESS_KEY`
- `NEXORA_R2_ENDPOINT`
- `NEXORA_CLOUDFLARE_API_TOKEN`
- `NEXORA_CLOUDFLARE_ACCOUNT_ID`

Use separate writer, restore-reader and retention-administrator identities where supported. The writer must not have delete or retention-shortening permissions. The API token should have only the minimum account/bucket permissions required to configure and read back the approved lock policy.

## Gated implementation sequence

1. Read-only account eligibility and free-quota check; no writes.
2. Owner confirmation that no payment/overage activation is required.
3. Create a dedicated test bucket with synthetic data only.
4. Configure Bucket Lock using the control plane and read back the exact rule.
5. Upload a small encrypted test object; record object version, size, ETag and SHA-256.
6. Verify policy coverage; attempt overwrite/delete using the writer identity and require denial.
7. Download with a separate restore identity; verify ciphertext digest, decrypt/authenticate AES-256-GCM and compare plaintext digest.
8. Repeat with interrupted transfer and corrupted ciphertext; both must fail closed.
9. Tear down only non-retained disposable test resources according to provider rules; do not attempt to bypass retention.

## Current blockers

- No R2 bucket, API token or GitHub Actions secrets are configured.
- No evidence yet that this account can use the required feature without payment or overage activation.
- No independent restore target or independent human witness is available in the repository evidence.
- Therefore this plan authorizes no remote API call and does not claim R2 readiness.
