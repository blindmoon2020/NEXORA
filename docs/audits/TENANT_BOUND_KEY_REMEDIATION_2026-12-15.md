# Tenant-Bound Context Key Remediation — 2026-12-15

## Scope and evidence

This report records the repository remediation merged by PR #281 and the follow-up provisioning alignment identified during the Stage 6 re-audit.

The original finding was not that migration 0028 was absent from main: main already contained migration 0028, which binds key rows to (key_id, tenant_id) and makes both write and read-only verification resolve the key by both identifiers. PR #281 added migration 0030 to prevent duplicate stored signing material and aligned every application signing path.

## Findings and remediation

### TENANT-KEY-001 — Critical: tenant binding

- Migration 0028 enforces tenant UUID binding, composite primary key (key_id, tenant_id), tenant foreign key and immutable tenant identity.
- Verification resolves key material by both key ID and tenant ID.
- Runtime roles cannot read or mutate private context-key rows.

### TENANT-KEY-002 — High: duplicate signing material

- Migration 0030 fails closed if identical stored key bytes exist for more than one tenant row.
- A unique index over SHA-256(secret) prevents future reuse of identical stored signing material.
- Existing duplicate material requires controlled rotation/re-provisioning; the migration never rewrites production secrets.

### Application signing paths

The following services derive the signing key as SHA-256(root-key bytes concatenated with the canonical tenant UUID):
- API rate-limit persistence.
- Authenticated PostgreSQL tenant transactions.
- Outbox worker tenant context.
- Restore verification.

The read-only runtime catalog audit verifies tenant_id existence, NOT NULL, UUID type, composite primary key, tenant FK, enabled immutable-binding trigger and valid unique signing-material index. It performs catalog inspection without requiring the audit LOGIN to have USAGE on the private schema.

Audit integrity remains protected by a SECURITY DEFINER transition function owned by the NOLOGIN security owner. Runtime roles retain SELECT-only access to the outbox audit ledger and no USAGE/UPDATE privileges on its sequence. No direct runtime Audit write grants were added.

## Exact-head CI evidence

PR: [#281](https://github.com/blindmoon2020/NEXORA/pull/281)  
Branch: security/tenant-bound-key-isolation-2026-12-14  
Validated code head: acdc04eb0e8123ab3424b2e92550970100086eb6  
Merge commit: 787e21216aee3a74344363414ba8f473cd96effa

All six exact-head workflows passed before merge:
- NEXORA CI
- NEXORA Security Checks
- NEXORA PostgreSQL Integration, including WAL/PITR recovery drill
- PostgreSQL 16 Integration
- NEXORA Browser E2E
- NEXORA OIDC/JWT Verification

The CI result proves repository-level integration tests only. It does not certify a production database, production key custody, deployed service identities, or external immutable audit anchoring.

## Follow-up finding — PROVISIONER-DERIVATION-001 (High)

The post-merge Stage 6 audit found that the administrative provisioner inserted the raw root secret while application services sign with the tenant-derived key. This mismatch would prevent a provisioned tenant from authenticating successfully.

PR #282 merged at `4a4713fd01dd242af8f14d3cf810810063a995d0` after all six exact-head workflows passed. It changes the provisioner to store the same tenant-derived key, refuses legacy revocation after migration 0028, adds deterministic derivation/UUID tests, and updates operator instructions. NEXORA CI reported 1021 passed and 149 skipped. This is repository-level acceptance only; it does not mean any production or Staging secret has been provisioned.

## Production and deployment gates

- KMS/HSM-backed root-secret custody, tenant-specific secret injection, versioned derivation and rotation/revocation drills.
- Independent cryptographic, Security and Database review.
- Actual Staging migration and connection-level verification with approved tenant identities.
- External immutable audit anchoring, witnessed restore, offsite immutable backups and measured RPO/RTO.
- Independent Quant sign-off and licensed/authorized market-data Staging remain separate blockers.

Paper execution remains the default. Live trading remains disabled.


## Follow-up verification — PR #282

- Exact code head: 4823bbfe54436f41eac035b9d97bd57f34a1faab
- Merge commit: 4a4713fd01dd242af8f14d3cf810810063a995d0
- Exact-head workflows: NEXORA CI, Security Checks, PostgreSQL Integration, PostgreSQL 16 Integration, Browser E2E and OIDC/JWT — all passed.
- Unit suite: 1021 passed, 149 skipped. Skipped tests remain excluded from the pass count.
- Repository provisioning mismatch PROVISIONER-DERIVATION-001 is resolved. Production KMS/HSM custody, secret delivery, actual Staging provisioning and independent operational approval remain open.
