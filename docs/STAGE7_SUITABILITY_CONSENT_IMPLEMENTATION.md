# Suitability Consent Ledger — Implementation Record

**Status:** Implemented on a dedicated branch; awaiting CI and independent review.  
**Scope:** Explicit consent capture and withdrawal for suitability assessment and behavioral profiling.  
**Not an approval:** Consent does not imply suitability, risk acceptance, investment advice, or execution authorization.

## Controls
- Append-only PostgreSQL event ledger; current state is derived from the latest event for tenant, subject and purpose.
- Consent binds an exact policy version and SHA-256 digest. A mandatory trusted `SuitabilityPolicyRegistry` must resolve the exact version and digest and report governance approval before consent can be recorded or checked. A policy change invalidates prior consent for the new version until the subject consents again.
- Consent is recorded only by the authenticated subject within the authenticated tenant; no operator may silently consent on a client's behalf.
- The server derives an evidence SHA-256 from the immutable consent event fields and database-recorded timestamp; callers cannot supply or substitute the digest. Raw consent text and personal documents are not stored.
- Consent event and immutable audit event are written in one tenant transaction.
- Row-Level Security is enabled and forced, binding both tenant and subject to the signed transaction context; updates/deletes/truncation are rejected by database triggers. The API runtime receives SELECT/INSERT and identity-sequence USAGE only; no UPDATE/DELETE grants.
- Withdrawal requires a prior grant, binds to that exact granted policy version/digest, and remains available even if the policy is later retired or unapproved; it is represented by a new event, never mutation of history.
- Missing, expired, withdrawn, wrong-version or wrong-digest consent fails closed; expiry is evaluated against the PostgreSQL clock, not a caller-provided timestamp.

## Governance boundary

No production suitability policy is currently marked approved. The registry is deliberately an injected trusted dependency; test fakes do not constitute governance approval. Until a separately reviewed policy registry and approved policy are deployed, the consent store cannot accept or validate a client consent for suitability decisions.

## Validation boundaries
- Unit tests cover subject/tenant binding, required scopes, evidence and policy hashes, expiry, withdrawal, and fail-closed policy-version checks.
- Real PostgreSQL 16 tests cover the service-level grant/check/withdraw flow, same-transaction audit evidence, RLS cross-tenant and cross-subject denial, append-only enforcement, migration checksum/clean-install and runtime ACL boundaries.
- PostgreSQL 16 integration must verify RLS isolation, append-only enforcement, transaction atomicity and concurrent grant/withdraw ordering before acceptance.
- This module does not define psychological scoring, risk thresholds, jurisdictional legal bases, or client suitability approval. Those require separately approved governance and qualified review.
