# Phase 1 — FX Conversion Service acceptance

## Implemented controls

- Explicit allowlist of FX provider adapters and deterministic provider priority.
- Direct-pair currency conversion only; no implicit inverse pair, default rate or synthetic fallback.
- Provider identity and pair verification.
- Event/receive timestamp validation and configurable freshness limit.
- Configurable bid/ask spread ceiling.
- Conservative risk conversion uses the direct-pair ask to avoid understating account-currency risk.
- Overflow, invalid input, stale, future-dated, mismatched and missing quotes fail closed.
- A failed primary provider may fall through to the next explicitly configured provider; all attempts are preserved without leaking exception text.
- Same-currency conversion is an identity operation and requires no external quote.

## Tests

Deterministic fake providers cover direct conversion, provenance, identity conversion, stale/wide-spread fallback, missing data, mismatched pair/provider, future timestamps, overflow and invalid inputs.

## Verification boundary

No live FX vendor, exchange feed, broker API, credentials or customer account was connected. The tests prove conversion policy and rejection behavior only. Before production, a licensed provider must be configured and independently validated for pair conventions, market hours, timestamp semantics, entitlement, rate limits, outage behavior and source retention. Inverse-pair support is intentionally not implemented in this phase.
