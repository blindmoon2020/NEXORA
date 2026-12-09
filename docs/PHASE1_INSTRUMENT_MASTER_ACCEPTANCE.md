# Phase 1 — Instrument Master hardening

## Scope completed in this change

The existing explicit InstrumentRegistry was extended rather than duplicated. An instrument can now carry:

- lot-size increment and minimum order size;
- trading-calendar identifier;
- source identifier and source reference;
- source observation timestamp;
- metadata effective-from and expiry timestamps.

The investment-readiness gate now requires a caller-supplied clock and rejects inactive/unverified instruments, missing provenance or order-size/calendar fields, stale/future source timestamps, not-yet-effective or expired metadata, and minimum sizes that are not an integer multiple of the lot increment.

## Verification boundary

The new tests use deterministic fixture provenance (test-fixture), not a live vendor catalogue. They validate schema and fail-closed logic only. They do not establish that any actual exchange, broker, vendor, tick value, contract multiplier, margin rule, settlement cycle, holiday calendar or trading session is correct.

## Still required before production use

1. Obtain contract specifications from licensed/authoritative sources for each supported venue and instrument.
2. Validate tick value and multiplier against the venue's contract definition and account currency.
3. Implement and independently validate venue-specific margin, expiry/roll, corporate-action, settlement and session rules.
4. Build source adapters with entitlement checks, provenance retention, versioning and change alerts.
5. Establish operational ownership and dual approval for changes to critical contract metadata.
6. Add integration tests against permitted vendor sandbox feeds and reconciliation samples.

No real instrument rows are marked production-verified by this change. Paper-only execution remains the boundary.
