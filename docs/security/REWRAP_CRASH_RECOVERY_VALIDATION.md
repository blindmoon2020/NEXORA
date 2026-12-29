# Rewrap Crash-Recovery Validation — Final Rerun

**Implementation PR:** #409 (stacked on #408 → #401 → #391)  
**Implementation head:** `1ce07fe0aea50d930ef83e24d478aeef7243563b`  
**Validation branch:** `phase8/rewrap-crash-recovery-validation-final-2026-12-29`

This run includes the latest isolated-database corrections:
- API rate-limit integration tests use a unique disposable PostgreSQL database and pass its DSN to tenant setup helpers.
- Phase-11 runtime security audit connects to the exact disposable database created by its fixture, not the shared workflow database.

It also validates PR #409's deterministic immutable-object recovery, streaming v2 GCM verification without plaintext files, exact object-version reuse, and invalid-object quarantine.

This file records scope only; no test result is claimed here.