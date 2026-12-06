# Macro Data Vintages and Provider Resilience v0.5.2

## Adapted source strengths

This module adapts two source-repository ideas: macro release-lag awareness and bounded provider retry behavior. It is implemented under NEXORA-native immutable contracts.

## Behavior

- Each macro observation records series, observation period, event time, public publication time, vintage/revision time, source and revision identity.
- An as-of snapshot excludes any value whose publication or vintage is later than the requested decision time.
- Revisions are selected per observation period; missing values remain explicitly missing and are never silently converted to zero.
- ProviderRetryPolicy computes bounded exponential retry delays and honors Retry-After within the configured maximum. It does not perform network calls or retries itself.

## Production limits

- Provider entitlements, licensing, schema mappings, source authentication and actual network adapters remain separate.
- Revision identifiers must be unique within a snapshot input; source-specific vintage semantics must be mapped and reviewed.
- Distributed rate limiting, jitter, provider health metrics, circuit-breaker orchestration and queue-based replay remain future service-integration work.
- Point-in-time macro data is necessary but not sufficient for bias-free backtests; constituent history, corporate actions and publication calendars also matter.

## Tests

The tests/test_macro_data.py suite covers release-time exclusion, vintage selection, missing-value preservation, invalid timestamps and bounded retry behavior.
