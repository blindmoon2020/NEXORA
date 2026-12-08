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

## Paper workflow integration

When quote and account currencies are explicitly supplied to the paper submission workflow, cross-currency submissions now require a fresh FX result matching that exact pair. The rate must match the Risk Gate input; the conversion source, timestamps, spread and rate are bound into the signed human-approval digest. Missing, stale, mismatched or tampered FX evidence rejects the paper order before ledger creation. Same-currency sizing must use exactly 1.0 and does not accept an external conversion.

Legacy callers that omit currency context remain supported for backward compatibility; production callers must always supply both currencies. The FX adapter remains paper-only and does not create broker connectivity.

## Tests

Deterministic fake providers cover direct conversion, provenance, identity conversion, stale/wide-spread fallback, missing data, mismatched pair/provider, future timestamps, overflow and invalid inputs.

## Verification boundary

No live FX vendor, exchange feed, broker API, credentials or customer account was connected. The tests prove conversion policy and rejection behavior only. Before production, a licensed provider must be configured and independently validated for pair conventions, market hours, timestamp semantics, entitlement, rate limits, outage behavior and source retention. Inverse-pair support is intentionally not implemented in this phase.
