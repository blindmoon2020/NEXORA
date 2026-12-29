# Phase 8 rewrap crash-recovery validation — rerun 3

Implementation base: 1ce07fe0aea50d930ef83e24d478aeef7243563b

This branch contains no implementation changes. It exists only to run the broad PostgreSQL 16 integration workflow against the latest PR #409 crash-recovery and isolated-fixture changes.

Acceptance:
- The API rate-limit test module uses its unique disposable database for every test.
- The phase-11 runtime-role fixture uses its own disposable database and drops it in the fixture finalizer.
- The broad PostgreSQL integration suite, backup/restore and WAL/PITR evidence validators complete without failure.
- Any fixture cleanup or recovery failure is treated as a blocker; no synthetic RPO/RTO is inferred from logical backup timing.
