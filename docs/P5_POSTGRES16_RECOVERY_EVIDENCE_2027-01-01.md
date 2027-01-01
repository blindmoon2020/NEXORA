# P5 PostgreSQL 16 Recovery Evidence — 2027-01-01

**Scope:** synthetic PostgreSQL 16 CI evidence on exact P5 branch head `c633e373924bd552f5bfc0eb2dda78cd5bd66f02`.
**Decision:** evidence verified; P5 remains OPEN / NOT ACCEPTED.

## 1. Worker / Outbox recovery run

- Workflow: [PostgreSQL 16 Integration run 53101392639](https://github.com/blindmoon2020/NEXORA/actions/runs/53101392639)
- All workflow steps succeeded.
- Artifact ID: `18386009085`; GitHub ZIP digest and independently recomputed SHA-256:
  `804506fca0b1f9141ace4b1661feb6c6e72ff1837ca75de04d6422f03adf4189`.
- Embedded JSON SHA-256 independently verified against its sidecar:
  `7822a266fa293fa6dd0972fb59fd66ffc11a9f517d4489d368a8a2192388da4e`.
- Schema version 3; **84 passed / 0 failed**; pytest exit status 0.
- All three required P5 negative-test names are present in the recorded test inventory, including both parameterizations of the worker/operations role denial test.
- 1,168 successful benchmark events; 34.35236 events/sec over the recorded benchmark window.
- Claim-to-ACK latency: P50 119.260563 ms, P95 1,287.874152 ms, P99 1,821.469536 ms (1,168 samples).
- Instrumented operations: 326,178; unexpected operational errors: 0; expected negative-path outcomes: 21; operational error rate: 0.0.
- Worker counts observed: 8, 16 and 32. Lease takeovers: 27; replays: 7; retries: 4; Inbox duplicate suppressions: 7; Outbox enqueue idempotency suppressions: 1.
- Pool wait P50/P95/P99: 0.010069 / 0.013535 / 0.033542 ms; 2 expected pool wait timeouts.

## 2. PostgreSQL backup and WAL/PITR run

- Workflow: [NEXORA PostgreSQL Integration run 53101392699](https://github.com/blindmoon2020/NEXORA/actions/runs/53101392699)
- All workflow steps succeeded, including migration/RLS, logical backup/restore, physical base backup and WAL/PITR drill.
- Artifact ID: `18386531092`; GitHub ZIP digest and independently recomputed SHA-256:
  `38f1955aaaeef523e352eec76e0ad0d5ea6db18f346ab2c00d768016abafedde`.
- PostgreSQL server: 16.16.
- Logical custom-archive restore passed; restored row count: 1.
- Physical recovery: archive_mode=on; 4 WAL segments archived; 40,401,472-byte base backup; backup manifest verified; recovery promoted successfully.
- PITR restored markers A and B and excluded marker C, as expected for the selected target.
- Synthetic PITR data-loss window: 0.763887 seconds.
- Recovery-start-to-queryable time: 1.029589 seconds.

## 3. Evidence boundaries

These are ephemeral GitHub-hosted CI measurements using synthetic data. The reported PITR data-loss window and recovery time are not production RPO/RTO or SLA commitments. The recovery timing excludes remote backup retrieval, external KMS/key custody and production network dependencies.

The tests do not close the previously documented gaps:
1. Initial worker identity authentication/binding at first context establishment still needs proof; the mismatch regression checks switching identity after a signed context already exists.
2. Runtime-role denial does not eliminate database owner/superuser or privileged operational paths.
3. External signed/off-host immutable audit anchoring remains outstanding.
4. Deployed persistent Staging, operational restore witness and independent Security/Database/Operations review remain outstanding.

## 4. Current disposition

The exact-head CI and artifact integrity checks passed for this P5 branch head. This advances the evidence record but does not constitute independent acceptance or production readiness. Keep PR #427 Draft/open/unmerged and keep P5 OPEN / NOT ACCEPTED until the residual controls and reviews are completed.
