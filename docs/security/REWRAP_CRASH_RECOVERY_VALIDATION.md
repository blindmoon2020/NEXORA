# Rewrap Crash-Recovery Validation — Rerun

**Implementation PR:** #409 (stacked on #408 → #401 → #391)  
**Implementation head:** `2e9694301cf23eb2bc756797f88c156506e7d64c`  
**Validation branch:** `phase8/rewrap-crash-recovery-validation-r2-2026-12-29`

This validation rerun includes the isolated disposable-database fixes for both:
- `tests/test_phase11_runtime_role.py`, including its read-only security audit connection; and
- `tests/test_postgres_api_rate_limit.py`, including its API runtime connection pool.

It also validates the PR #409 crash-recovery implementation: deterministic object lookup, streaming v2 GCM verification without plaintext files, exact object-version reuse, and quarantine on invalid existing objects.

This file records scope only. No test result is claimed here; only exact-head CI and hash-verified artifacts count as evidence.