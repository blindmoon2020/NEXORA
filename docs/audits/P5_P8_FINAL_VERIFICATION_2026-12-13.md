# P5–P8 Final Verification — 2026-12-13

**Repository:** blindmoon2020/NEXORA  
**Decision:** engineering foundations are present; operational acceptance is still open. This report does not certify production deployment.

## P5 — Tenant isolation and runtime permissions

### Verified repository foundations
- Signed tenant context binds tenant, subject, scopes, backend PID, transaction ID, issue time, nonce and key identifier.
- Context signatures require a minimum 32-byte key.
- PostgreSQL RLS policies use the protected tenant-context functions rather than caller-mutable tenant GUCs.
- Migrations 0021 and 0023 harden authenticated context and remove legacy mutable-setting trust.
- Rate-limit/quota updates use database transactions and database time.
- PostgreSQL DSN construction validates revocation enforcement and tenant-context key material before allocating the pool; unexpected constructor failures close the pool (PR #232).
- **Closed P5-F-004 (High):** PostgreSQL RiskState reads now recompute the canonical SHA-256 digest and reject malformed or corrupted snapshots before returning them. Account-key validation is consistent across read methods; PostgreSQL 16 corruption-injection coverage proves fail-closed behaviour (PR #235).
- **Closed P5-F-005 (High):** PostgreSQL RiskState writes and reads now reject future-dated snapshots relative to the authenticated request timestamp; audit-chain verification also rejects malformed or future timestamps (PR #237).

### Open findings
- **High:** production signing-key custody in KMS/HSM, rotation, revocation and break-glass procedures are not evidenced.
- **High:** actual deployed runtime login membership, pooler behaviour, role grants and NOBYPASSRLS/NOINHERIT properties have not been independently probed in a real Staging environment.
- **High:** ops/staging/free/worker-roles.sql is intentionally a least-privilege starting template, not a complete service grant manifest. It grants the reviewed outbox/quarantine, audit-sequence and tenant-rate-limit permissions; additional handler/table grants must be explicitly reviewed and provisioned before a full Staging API/worker can operate.
- **High:** off-database immutable audit anchoring and independent evidence retention are not established.

## P6 — Paper execution and accounting

### Verified repository foundations
- PostgreSQL paper-order creation consumes a one-time approval and creates the order within a tenant-scoped transaction.
- Approval subject binding includes tenant, portfolio, instrument, risk decision digest and action scope.
- PostgreSQL outbox/inbox processing has lease, retry, acknowledgement and transaction-local idempotency controls.
- Claim, renew, acknowledge, reject and consume operations now require a signed outbox:worker scope and the matching worker subject; PostgreSQL triggers enforce the scope for outbox state updates, inbox inserts and quarantine inserts. Attested quarantine release uses its separate scope (PR #233).
- **Closed P6-F-004 (High):** tenant-only context previously allowed attempts at worker-only outbox state changes. PR #233 now binds the active context to the worker subject and enforces the signed worker scope in both Python and PostgreSQL 16 triggers; the separate attested quarantine-release scope remains narrowly allowed.
- PostgreSQL paper reconciliation and accounting tests cover lifecycle and selected race/replay cases.
- src/nexora/runtime/paper_execution.py is an explicit PostgreSQL composition root; src/nexora/runtime/worker_cli.py launches the PostgreSQL outbox worker. The worker module does not construct a broker adapter.

### Open findings
- **High:** legacy SQLite PaperExecutionWorkflow and SQLite ledger modules remain in the repository. The production deployment inventory must prove that API/worker entry points cannot instantiate them.
- **High:** deployed API and worker composition has not been independently observed in Staging with real runtime roles and pooler configuration; repository scope enforcement does not substitute for production credential and role verification.
- **Medium/High:** immutable correction/reversal records, linked accounting adjustments and end-to-end break-resolution evidence remain incomplete. Corrections must never mutate immutable fills.

## P7 — Independent Risk Gate and human approval

### Verified repository foundations
- PortfolioRiskGate is a separate evaluation boundary and does not construct or execute portfolios.
- PostgreSQL approval issuance/revocation is tenant-scoped; approval evidence is bound to the exact risk decision and paper-order subject.
- PostgreSQL order admission atomically consumes approval and creates the paper order.
- The system remains paper-only; no live broker route is enabled.

### Open findings
- **High:** independent Risk, Security and Database sign-off has not been recorded.
- **High:** signed/versioned Risk Policy governance, effective dates, maker-checker approval, emergency changes and rollback evidence are not operationally proven.
- **Critical guardrail:** live trading remains disabled and must remain disabled until all independent technical, quantitative, security and operational gates pass.

## P8 — Backup, encryption and recovery

### Verified repository foundations
- Backup encryption uses authenticated AES-256-GCM streaming and binds tenant/backup metadata.
- Data-key wrapping is delegated through a key-wrapper contract rather than a hard-coded production KMS implementation.
- Local archive publication uses fsync and atomic no-clobber semantics.
- Restore verification checks tenant scope, schema, table digests, sequences, audit chain and runtime-role properties.
- PostgreSQL 16 CI includes backup/restore and WAL/PITR drills.

### Open findings
- **Critical:** no production KMS/HSM key provider, custody evidence or rotation ceremony is connected.
- **High:** no offsite immutable remote backup provider and retention lock are evidenced.
- **High:** production RPO/RTO has not been measured; CI timing is not a production service-level result.
- **High:** no independent restore witness has signed an end-to-end recovery report.
- **High:** production restore promotion must remain fail-closed and must be proven unable to bypass verification.

## Final acceptance decision

- P5–P8 code and CI foundations are not equivalent to deployed operational controls.
- No production KMS/HSM, real IdP, approved commercial market-data provider, independent external Quant sign-off, offsite backup custody, measured production RPO/RTO, or independent penetration test has been evidenced.
- Stage 6 remains NOT COMPLETE; Stage 7 remains NOT STARTED.
- Do not report 99% engineering completion until the remaining evidence is independently reproduced and accepted.
- Paper Trading only. No live trading, broker dispatch or client-asset handling.
