# Suitability Consent Ledger — Implementation Record

**Status:** Implemented on a dedicated branch; awaiting CI and independent review.  
**Scope:** Explicit consent capture and withdrawal for suitability assessment and behavioral profiling.  
**Not an approval:** Consent does not imply suitability, risk acceptance, investment advice, or execution authorization.

## Controls
- Append-only PostgreSQL event ledger; current state is derived from the latest event for tenant, subject and purpose.
- Consent binds an exact policy version and SHA-256 digest. A policy change invalidates prior consent for the new version until the subject consents again.
- Consent is recorded only by the authenticated subject within the authenticated tenant; no operator may silently consent on a client's behalf.
- Grant and withdrawal evidence are hashed; raw consent text and personal documents are not stored.
- Consent event and immutable audit event are written in one tenant transaction.
- Row-Level Security is enabled and forced; updates/deletes are rejected by a database trigger.
- Withdrawal requires a prior grant and is represented by a new event, never mutation of history.
- Missing, expired, withdrawn, wrong-version or wrong-digest consent fails closed.

## Validation boundaries
- Unit tests cover subject/tenant binding, required scopes, evidence and policy hashes, expiry, withdrawal, and fail-closed policy-version checks.
- PostgreSQL 16 integration must verify RLS isolation, append-only enforcement, transaction atomicity and concurrent grant/withdraw ordering before acceptance.
- This module does not define psychological scoring, risk thresholds, jurisdictional legal bases, or client suitability approval. Those require separately approved governance and qualified review.
