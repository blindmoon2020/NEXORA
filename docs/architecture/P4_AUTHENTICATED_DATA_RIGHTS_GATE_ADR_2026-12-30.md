# P4 Architecture Decision — Authenticated Data Rights Gate

**Date:** 2026-12-30  
**Status:** REFERENCE IMPLEMENTATION PRESENT — PRODUCTION GATE NOT ACCEPTED — NO RIGHTS APPROVAL  
**Scope:** Exact-series public statistical data rights for ECB, Eurostat and World Bank adapters.  
**Related:** PR #422; `docs/audits/DATA_RIGHTS_INDEPENDENT_REVIEW_PACKET_2026-12-30.md`.

## 1. Decision required

NEXORA must distinguish an engineering manifest from an independently authenticated rights approval. The existing `PublicSeriesRightsManifest` and `authorize_public_series_use` are useful fail-closed policy primitives, but the manifest's `decision` enum and `third_party_rights_verified` boolean are caller-supplied values. They are not proof that an authorized, independent reviewer or rights holder made the decision.

**Finding:** a caller able to construct an `APPROVED` manifest and set `third_party_rights_verified=True` can satisfy the current in-memory gate. The existing gate therefore must not be represented as an authenticated independent approval or as sufficient production authorization.

This ADR specifies a second, mandatory verification boundary. A reference implementation is now present in the P4 branch. Until a durable, separately administered production trust registry is deployed and independently reviewed, all real-provider rights remain unapproved. Synthetic fixtures test cryptographic behavior only; they are not real approvals.

## 2. Default-deny rule

A request is denied unless every condition below is true:

1. An approval attestation exists and has a valid signature from a key in a separately administered trust registry.
2. The signing key is active, within its validity period, not revoked, and authorized for the review function and territory.
3. The attestation is bound to the exact provider, legal source owner, dataset, series key, territory, terms URL/version/hash and metadata hash.
4. The attestation explicitly approves the requested purpose; approval for research does not imply portfolio analysis, customer display, redistribution, external-AI processing, backup or execution.
5. Storage and backup permissions are separate. Each has an explicit retention limit, deletion/expiry condition and permitted storage territory.
6. The request time is inside the approval validity window and before the mandatory revalidation deadline.
7. The source-specific restrictions are at least as strict as the general purpose policy. A more permissive tenant entitlement cannot widen source rights.
8. The approval is not revoked, superseded or invalidated by a changed terms/metadata digest.

Missing, malformed, expired, conditional, rejected, revoked, unsigned, unknown-key, mismatched or unverifiable evidence returns DENY. There is no permissive fallback.

## 3. Approval record contract

The signed canonical record must include:

- Stable approval ID and schema version.
- Provider ID, legal source owner, exact dataset ID and exact series key.
- Official source endpoint, terms URL, licence identifier/version, terms SHA-256 and series metadata SHA-256.
- Allowed territories and explicit purpose decisions.
- Separate booleans for internal research, portfolio analysis, internal display, customer display, redistribution/API/export, external-AI transfer, persistent storage and backup.
- Storage retention-until and backup retention-until timestamps; deletion and revocation conditions.
- Attribution text and required placement; permitted transformations and prohibited uses.
- Reviewer identity, organization, role/competence, delegated approval authority, conflict-of-interest declaration and review reference.
- Decision timestamp, effective-from, expiry, mandatory revalidation time and evidence capture timestamp.
- Key ID, signature algorithm and detached signature.

The canonical payload must use a deterministic serialization (UTF-8 JSON with sorted keys, fixed separators, no NaN/Infinity, normalized identifiers and timestamps). Signature verification must cover every decision-bearing field. Hashes alone are not signatures or evidence of permission.

## 4. Cryptographic and operational design

- Use detached Ed25519 signatures over the canonical approval payload.
- Verify with public keys from a separately administered, versioned trust registry. Private signing keys must never be in the repository, CI variables used for ordinary tests, application logs, or the data gateway.
- The verifier must reject unknown/revoked key IDs, invalid key/signature lengths, algorithm downgrade, invalid reviewer authority, conflicting or missing reviewer declarations, and out-of-window approvals.
- Trust-registry updates and key revocation require an authenticated administrative process and immutable audit events. A manifest cannot introduce its own trusted key.
- Production trust keys must be provisioned outside GitHub source control (for example, controlled KMS/HSM or deployment secret/configuration management). No paid provider is assumed; local tests use ephemeral keys only.
- No signed approval is generated by NEXORA automatically. The software verifies a decision made through an authorized human/legal governance process; it does not make a legal determination.
- The independent reviewer must not be the same person who authored the adapter or supplied the manifest. The trust registry must encode reviewer role and permitted approval scope.

## 5. Enforcement points

The verified gate must run before:
- Any provider network fetch that could collect the series.
- Any write to PostgreSQL, local cache, object storage, backup or disaster-recovery copy.
- Any internal or customer display, report, export, API response or redistribution.
- Any transfer to an external AI/model provider.
- Any use as a portfolio valuation, risk or execution input.

Each boundary must re-check the relevant purpose, territory, retention and revocation state. A previously authorized fetch does not grant a permanent downstream right. The existing tenant entitlement remains an additional independent restriction; source rights and tenant rights are intersected, never unioned.

## 6. Provider-specific hard restrictions

- **ECB `EXR/D.USD.EUR.SP00.A`:** remain research/reference-only. It must never be an executable bid/ask, transaction price, broker quote or live trading price. Any normalization or transformation must be reviewed against the ECB's unmodified-statistics condition.
- **Eurostat `prc_hicp_minr`, `DE/RCH_A/TOTAL`:** preserve dataset identity, dimensions, flags, metadata and attribution; exact dataset/third-party notices remain subject to review.
- **World Bank WDI `NY.GDP.MKTP.CD`, `DEU`:** the visible CC BY 4.0 label is not sufficient by itself; the exact series and upstream inputs must be approved.
- **FRED:** excluded. No API key is requested, stored or added to CI until exact series rights and terms are approved.

## 7. Required test matrix

Tests must use synthetic ephemeral signing keys and synthetic reviewer records only. No test fixture may be described as a real approval.

| Case | Expected result |
|---|---|
| No attestation or no verifier | DENY |
| Unknown, revoked or expired signing key | DENY |
| Invalid signature or changed signed field | DENY |
| Wrong provider/dataset/series/territory | DENY |
| Terms or metadata hash drift | DENY pending re-review |
| Conditional/rejected decision | DENY |
| Missing reviewer identity, authority or conflict declaration | DENY |
| Reviewer key not authorized for Legal/Data/Security scope | DENY |
| Expired approval or revalidation deadline reached | DENY |
| Research-only approval requested for display/redistribution/AI | DENY |
| Storage allowed but retention missing/expired | DENY |
| Backup requested without explicit backup permission/retention | DENY |
| Tenant entitlement broader than source approval | Effective rights remain source-limited |
| Revocation after earlier approval | Subsequent access denied |
| ECB series requested for execution pricing | DENY |
| Valid synthetic signature, exact scope and active key | ALLOW only for the exact synthetic test scope |

Also test concurrent revocation, key rotation, replay of superseded approvals, canonicalization ambiguity, Unicode/normalization edge cases, timestamp boundary conditions and audit-event integrity.

## 8. Implementation sequence and acceptance

1. Implement the immutable attestation schema and canonical serializer.
2. Implement Ed25519 verification and a read-only trust-registry interface with key status, scope and revocation.
3. Make the verifier mandatory in public-series gateway and storage constructors; absence must deny.
4. Bind every requested use and retention decision to the attestation; keep tenant entitlements as a second gate.
5. Add synthetic positive/negative, property and concurrency tests.
6. Add audit events for approval ID, key ID, digest, decision and denial reason; never log private keys or raw provider payloads.
7. Run focused rights tests, full CI and PostgreSQL 16 boundary tests on the exact commit.
8. Obtain independent Security/Data and qualified Legal/Compliance review before any real series approval or production use.

**No approval is granted by this ADR.** PR #422 must remain Draft/open/unmerged while this control and the external reviews are outstanding. P4 remains OPEN / NOT ACCEPTED; no production ingestion, customer display, redistribution, external-AI processing, backup retention or execution-price use is enabled.


## 9. Implementation report — 2026-12-30

**Validated branch head:** `b381c1e3cf599b945cd9c859cc8123208c9e228f`  
**PR:** [#422](https://github.com/blindmoon2020/NEXORA/pull/422), Draft / open / unmerged.

### Implemented in the reference code

- `src/nexora/data/rights_attestation.py`: immutable `RightsApprovalAttestation`, deterministic canonical JSON payload, SHA-256 digest of every rights-bearing manifest field, Ed25519 verification, reviewer/key identity and role checks, key validity, approval revision, replay/supersession detection and revocation.
- `RightsTrustRegistry`: thread-safe in-memory reference registry supporting trusted public keys, active approval revisions, key revocation and approval revocation. This is **not durable production trust storage**.
- `AuthenticatedRightsGate`: exact provider/dataset/series/territory lookup and default-deny authorization.
- `PublicSeriesDataGateway` and `PublicSeriesCandleStore`: require signed approval before provider fetch and persistence.
- `OfficialMacroDataClient`: ECB, Eurostat and World Bank GET methods require the concrete `AuthenticatedRightsGate` type and reject arbitrary permissive callbacks or missing gates before network I/O.
- `PublicSeriesRightsManifest`: explicit storage retention and separate backup permission/retention. Expired or missing permissions deny.
- The automatic live-provider smoke workflow is now manual/opt-in and is not run while no approved rights context exists. This prevents a connectivity test from silently continuing to collect provider series without an approved collection purpose.

### Exact-head verification

GitHub Actions run [52754765147](https://github.com/blindmoon2020/NEXORA/actions/runs/52754765147), exact tested head `b381c1e3cf599b945cd9c859cc8123208c9e228f`:

- Full test suite: **1,375 passed, 188 skipped, 2 warnings**.
- Focused P4 temporal/FX/Quant regression: **70 passed**.
- Provider contract suite: **44 passed**.
- PostgreSQL 16: `server_version_num=160016`; **2 integration tests passed**, including a real PostgreSQL temporary-table write boundary proving invalid signatures and revoked keys do not reach the storage delegate.
- Full-suite evidence artifact ID `18242826030`, SHA-256 `400d7f2a871371d0b44ff2057a7f955e20a9ef202e655c13ebba7c8ab2e3ce1a`.
- PostgreSQL 16 evidence artifact ID `18242747831`, SHA-256 `00bf7335ac8dd9bddd7eb523e69e97194746b9dd0357a485868bba16549e0175`.

### Outstanding production controls

1. Replace the in-memory reference registry with a durable, separately administered PostgreSQL/control-plane registry; add least-privilege administration, immutable audit records, backup/restore and key-rotation evidence.
2. Make key/approval/revocation state checks atomic with the protected fetch or database write; the current reference implementation checks state immediately before the boundary but does not hold a transactional revocation lease across the operation.
3. Add deployment provisioning and operational controls for trust roots, reviewer onboarding, key custody and emergency revocation. No private key or production trust root is present in GitHub.
4. Obtain independent Data/Security and qualified Legal/Compliance review. No reviewer has been assigned and no actual rights approval exists.
5. Add explicit approval-boundary tests for customer display, redistribution, external-AI transfer, backup creation, tenant scope and ECB's no-transaction-pricing restriction at every relevant service endpoint.

**Disposition:** implementation steps 1–5 have a tested reference-code implementation; PostgreSQL 16 validates the storage boundary using synthetic fixtures. A durable production Trust Registry and atomic revocation/write control remain outstanding. This does not constitute legal approval, independent certification, production acceptance or permission to ingest real provider data. PR #422 remains Draft/open/unmerged and P4 remains OPEN / NOT ACCEPTED.
