# Stage 1 P0 Remediation — Implementation Status v0.8.0

## Scope and governance
This branch implements repository-level security hygiene and establishes the first fail-closed remediation baseline. It does not certify Stage 1 as production-ready. No production identity provider, KMS, database service, model vendor, API deployment, or broker is configured by this change.

## P0-A — Identity and tenant trust boundary
**Status: BLOCKED — deployment integration required.**
The current repository has no deployed API or trusted authentication boundary. A caller-constructible Principal cannot be made trustworthy by a local helper alone. Required next work: select an OIDC provider and deployment model; implement signature, issuer, audience, expiry, not-before, key-rotation and revocation validation at the API edge; derive tenant membership from verified claims/server-side membership; enforce RBAC/ABAC, MFA step-up, secure sessions, CSRF/CORS and distributed rate limiting. No caller-supplied tenant ID or Principal may authorize a request.

## P0-B — Data egress enforcement
**Status: BLOCKED pending integration at every outbound adapter.**
The current model adapters are interfaces/fakes and there is no production vendor connection. Existing data-egress helper is not evidence of enforcement. Before any adapter is connected, a single canonical classification model and server-owned authorization context must be enforced immediately before transport. Default deny; strictly validate all booleans and policy inputs; require provider-specific legal, retention, deletion and de-identification evidence; persist allow/deny audit records. Until then, external processing of non-public data is prohibited.

## P0-C — Authenticated human approval
**Status: BLOCKED pending trusted identity and approval service.**
A Boolean or caller-provided approver string is not an approval. The production workflow must require a server-issued, tenant-bound approval record linked to the decision hash, authenticated actor, role, recent MFA event, action scope, reason, issued/expiry timestamps and replay protection. Separation of duties must be enforced. No sensitive action may be authorized by the legacy Boolean interface.

## P0-D — Secrets, encryption and storage
**Status: PARTIAL — repository hygiene only.**
Added ignore rules and a safe environment-variable template. This does not encrypt SQLite, backups or transport and does not provide KMS. Select a managed secrets manager/KMS and tenant-capable operational database before any sensitive data is stored. Require envelope encryption, key rotation, access audit, encrypted immutable backups and tested restore/RPO/RTO. Local SQLite remains development/test only.

## P0-E — Secure delivery pipeline
**Status: PARTIAL — dependency automation and policy baseline.**
Dependabot and a security reporting policy are added. Remaining gates: verified immutable SHA pins for every third-party Action; secret scanning, CodeQL/SAST, dependency vulnerability and license scanning, SBOM generation, least-privilege permissions, timeouts/concurrency, required branch protection, CSP/security headers, and security regression suites. Repository settings and private vulnerability reporting must be verified in GitHub.

## Mandatory negative security tests before release
- Forged, expired, wrong-issuer, wrong-audience and revoked identity tokens
- Cross-tenant object and database access
- Missing/invalid MFA and approval replay/self-approval
- Egress bypass, classification confusion and canary leakage into provider payloads/logs
- Prompt injection and untrusted provider error content
- Secret exposure in source, logs, artifacts and test output
- Backup overwrite, unauthorized restore and encryption/key-rotation failures
- CSP, CORS, CSRF, SSRF and distributed rate-limit bypass

## Release decision
**Stage 1 remains NOT PRODUCTION READY.** A green unit-test workflow alone cannot close P0-A through P0-E. Production sign-off requires deployed integrations, independent security review and penetration testing, resolved findings, and an approved evidence package. Live trading remains disabled.
