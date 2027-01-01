# P5 — SECURITY DEFINER and Trigger Source Review
Date: 2026-12-31  
Branch: `audit/p5-tenant-isolation-integrity-2026-12-31`  
PR: #427 (Draft; not merged)

## 1. Evidence and scope

The dedicated P5 PostgreSQL 16.16 workflow ran the tenant adversarial suite and captured the live catalog, SECURITY DEFINER source definitions, trigger-function definitions, trigger DDL, owners, ACLs and function settings.

- Workflow: [P5 Tenant Isolation Catalog Audit — run 52958818623](https://github.com/blindmoon2020/NEXORA/actions/runs/52958818623)
- Result: **29 passed, 0 failed** in 0.98 seconds.
- Artifact: 18326024407
- Artifact ZIP SHA-256: `8370633b947d34929d724920ec38e12df508c62b5546b8646128c3e1b0627840`
- Catalog JSON SHA-256: `d0d6eac17485eaaeb1ae7ebebeb812bb2d39077622124a3d9e5a4830761d688c`
- Artifact ZIP was downloaded and independently re-hashed; the embedded JSON sidecar was independently compared with SHA-256 of the extracted JSON bytes.
- The collector writes a `.json.sha256` sidecar; the workflow independently reads and verifies it before upload.
- Database: PostgreSQL 16.16, database `nexora_test`.

The snapshot contains:
- 4 runtime roles; 0 runtime-role memberships.
- 37 tenant-owned relations, all with RLS enabled and FORCE RLS; 37 RLS policies.
- 10 private tenant metadata tables; no runtime ownership or direct runtime table grants.
- 30 active SECURITY DEFINER functions.
- 50 enabled triggers across `nexora` and `nexora_private`.
- 28 distinct trigger functions, 6 of them SECURITY DEFINER.
- 28/28 trigger-function source definitions captured, with attached-trigger references retained in the catalog artifact.
- 0 automated invariant findings.

### Test-fixture correction

The earlier 51-trigger count included a temporary test-only trigger, `nexora_test_tenant_context_key`, and its helper function in `public`. The PostgreSQL fixture now drops both hooks in its module teardown. The catalog is no longer captured from inside the test process: the workflow waits for pytest to exit (thereby running fixture teardown), then starts a separate collector process against the same PostgreSQL service. The collector does not filter or subtract fixture rows. The verified post-teardown artifact records **50 application triggers**, not 51, and contains neither test hook. The workflow fails if either test hook remains. The collector also deduplicates all trigger functions and records every attached trigger reference, full source definition, owner, schema, SECURITY DEFINER flag and function settings.

## 2. SECURITY DEFINER review — all 30 active functions

Every function below was read from the live PostgreSQL catalog using `pg_get_functiondef`, not inferred only from migration text.

Across the 30 functions:
- All have a pinned `search_path` beginning with `pg_catalog`.
- None grants EXECUTE to PUBLIC.
- No function is owned by one of the four runtime roles.
- No dynamic-SQL candidate (`EXECUTE`/dynamic `format()`) was detected in any of the 30 SECURITY DEFINER or 28 trigger-function definitions; the collector fails closed when one is found.
- No active definition reads the mutable legacy `nexora.tenant_id` GUC.
- All tenant-sensitive entry points use the signed tenant-context helpers or are trigger-only helpers whose parent guard and RLS path enforce the tenant.

| # | Function | Owner | Review summary |
|---:|---|---|---|
| 1 | nexora.append_outbox_audit_transition | nexora_security_owner | Serializes tenant audit-chain appends, checks transition mapping and payload/lease evidence, chains previous and current hashes. Actor field currently records the DB session principal; see residual attribution note below. |
| 2 | nexora.enqueue_paper_fill_outbox | nexora_paper_execution_owner | Tenant-bound fill event, canonical payload digest and idempotent outbox insert/conflict verification. |
| 3 | nexora.enqueue_paper_order_lifecycle_outbox | nexora_paper_execution_owner | Tenant-bound lifecycle event and idempotent outbox insert; now also requires event actor to equal signed tenant subject. |
| 4 | nexora.ingest_market_observation | nexora_market_data_owner | Requires signed tenant context and market-ingestion scope; locks and validates active entitlement, territory, provider, retention, timestamps and observation values before idempotent storage. |
| 5 | nexora.initialize_paper_account | nexora_paper_execution_owner | Tenant-bound, idempotent account initialization; now checks `paper_account:initialize` and binds supplied audit actor to signed subject. |
| 6 | nexora.record_paper_fill_and_accounting | nexora_paper_execution_owner | Requires `paper_order:fill`; locks order/account/position, validates numeric and time bounds, rejects conflicting replay, and atomically writes fill, accounting, audit hash and position/cash effects. |
| 7 | nexora.release_quarantined_outbox_after_attestation | nexora_security_owner | Trigger-only requeue on attested quarantine release; complementary BEFORE triggers validate the release state, actor, scope and evidence. |
| 8 | nexora.verify_paper_accounting_audit | nexora_paper_execution_owner | Tenant-scoped read-only verification of the accounting hash chain, fill correspondence and head/count consistency. Application service additionally enforces audit-read scope; keep EXECUTE restricted to the dedicated owner. |
| 9 | nexora_private.accept_membership_invitation | nexora_security_owner | Verifies invitation token digest, target subject, expiry, approval state and active policy; locks and consumes invitation once, then creates membership and audit evidence. |
| 10 | nexora_private.approve_membership_governance_request | nexora_security_owner | Requires independent active admin/MFA, locks request and target, verifies canonical stored request digest and version/policy state before role change; one-time approval. |
| 11 | nexora_private.approve_membership_invitation | nexora_security_owner | Requires active admin/MFA independent from inviter; validates pending invitation, expiry and policy, then records approval. |
| 12 | nexora_private.cancel_membership_invitation | nexora_security_owner | Tenant-scoped cancellation by inviter or authorized admin with MFA, reason and correlation evidence; prevents replay. |
| 13 | nexora_private.change_membership_state | nexora_security_owner | Locks membership, checks expected version and admin scope, prevents unsafe last-admin removal, updates state and revokes relevant sessions with audit evidence. |
| 14 | nexora_private.create_membership_invitation | nexora_security_owner | Requires authorized admin/MFA, validates target/role/policy/expiry and idempotency; rejects existing memberships and unauthorized role grants. |
| 15 | nexora_private.current_has_scope | nexora_security_owner | Returns scope only from the verified signed transaction context; fail-closed on absent context. |
| 16 | nexora_private.current_subject_id | nexora_security_owner | Returns subject only from verified signed tenant context. |
| 17 | nexora_private.current_tenant_id | nexora_security_owner | Returns tenant only from verified signed tenant context. |
| 18 | nexora_private.establish_tenant_context | nexora_security_owner | Enforces one context per backend/transaction using transaction-scoped advisory lock and delegates validated assertion binding. |
| 19 | nexora_private.establish_tenant_context_legacy | nexora_security_owner | Internal compatibility implementation; validates HMAC, tenant-bound key, freshness, backend PID, transaction ID, nonce and one-context invariant; owner-only EXECUTE. |
| 20 | nexora_private.guard_tenant_context_key_tenant | nexora_security_owner | Trigger guard prevents tenant/key identity mutation after key creation. |
| 21 | nexora_private.is_token_revoked | nexora_security_owner | Internal global token-revocation lookup; owner-only EXECUTE and no caller-controlled tenant bypass. |
| 22 | nexora_private.purge_expired_verified_token_sessions | nexora_security_owner | Requires tenant context, cleanup scope and approved retention policy; bounded `SKIP LOCKED` cleanup with immutable cleanup audit evidence. |
| 23 | nexora_private.register_verified_token_session | nexora_security_owner | Binds session to verified tenant/subject, locks active membership, validates token metadata, registers idempotently and checks revocation state. |
| 24 | nexora_private.reject_tenant_context_key_retirement_mutation | nexora_security_owner | Trigger-only fail-closed rejection of direct key-retirement mutation. |
| 25 | nexora_private.request_membership_role_change | nexora_security_owner | Requires active admin/MFA, blocks self-change, locks target and policy, validates expected version and stores canonical request digest. |
| 26 | nexora_private.review_membership_recovery_case | nexora_security_owner | Requires independent active reviewer/MFA, validates pending case and expiry, records one-time decision and audit evidence. |
| 27 | nexora_private.revoke_token | nexora_security_owner | Tenant-scoped admin/MFA revocation; locks target session, checks membership/session binding and records immutable revocation evidence. |
| 28 | nexora_private.submit_membership_recovery_case | nexora_security_owner | Requires eligible member and recovery scope; validates evidence digest, reason and expiry, and prevents duplicate active cases. |
| 29 | nexora_private.verified_tenant_context | nexora_security_owner | Verifies signed assertion, backend PID, transaction ID, tenant-bound key, HMAC and canonical scopes; no mutable legacy GUC trust. |
| 30 | nexora_private.write_membership_lifecycle_audit | nexora_security_owner | Now rejects a tenant or actor argument that differs from the verified signed context before writing audit evidence. |

### Function-level changes made during this review

1. **Paper account initialization:** added database-side `paper_account:initialize` scope enforcement and required `p_actor_subject = current_subject_id()`.
2. **Paper fill accounting:** added database-side `paper_order:fill` scope enforcement.
3. **Membership audit helper:** added checks binding both `p_tenant` and `p_actor` to the signed context.
4. **Paper lifecycle outbox trigger function:** added a check binding `NEW.actor_subject` to the signed tenant subject in both the original migration and the final schema-version migration.
5. **Paper fill scope:** added a negative PostgreSQL test proving the fill routine rejects a signed context without `paper_order:fill`.
5. **Read-only key resolution:** a regression test creates two tenants sharing a key ID but using distinct key material and verifies both read-only contexts resolve correctly. Migration 0028 already binds lookup to both key ID and tenant ID; the new test confirms this behavior.

The dedicated PostgreSQL 16 suite now includes positive/negative cases for these controls. The clean post-teardown latest-head run 52957710133 passed 29/29 tests and verified the SHA-256 sidecar.

## 3. Trigger review — all 50 application triggers

All 50 triggers are enabled in PostgreSQL state `O` (origin). Their trigger functions are in trusted application schemas `nexora` or `nexora_private`; all six SECURITY DEFINER trigger functions have pinned search paths, non-runtime owners and no PUBLIC EXECUTE. The collector now validates these properties rather than merely counting trigger rows.

| # | Relation | Trigger | Event / control |
|---:|---|---|---|
| 1 | nexora.audit_events | trg_audit_events_immutable | BEFORE UPDATE/DELETE — immutable audit event. |
| 2 | nexora.backup_restore_evidence | backup_restore_evidence_immutable | BEFORE UPDATE/DELETE — immutable recovery evidence. |
| 3 | nexora.corporate_action_revisions | corporate_action_revisions_immutable | BEFORE UPDATE/DELETE — immutable corporate-action revision. |
| 4 | nexora.dataset_snapshots | dataset_snapshots_immutable | BEFORE UPDATE/DELETE — immutable dataset snapshot. |
| 5 | nexora.egress_audit_events | egress_audit_no_truncate | BEFORE TRUNCATE — blocks audit truncation. |
| 6 | nexora.egress_audit_events | egress_audit_no_update_delete | BEFORE UPDATE/DELETE — blocks audit mutation. |
| 7 | nexora.human_approvals | trg_approval_consumption_only | BEFORE UPDATE — one-time consume/revoke transition. |
| 8 | nexora.managed_keys | managed_key_transition_guard | BEFORE UPDATE/DELETE — constrained managed-key lifecycle. |
| 9 | nexora.model_decisions | trg_model_decisions_immutable | BEFORE UPDATE/DELETE — immutable model decision. |
| 10 | nexora.outbox_audit | outbox_audit_no_update_delete | BEFORE UPDATE/DELETE — immutable outbox audit chain. |
| 11 | nexora.outbox_inbox | outbox_inbox_immutable | BEFORE UPDATE/DELETE — immutable inbox result. |
| 12 | nexora.outbox_inbox | outbox_inbox_worker_scope | BEFORE INSERT — requires worker scope and tenant context. |
| 13 | nexora.outbox_quarantine | outbox_quarantine_immutable | BEFORE UPDATE/DELETE — immutable quarantine metadata; constrained release fields. |
| 14 | nexora.outbox_quarantine | outbox_quarantine_release_outbox | AFTER UPDATE OF released_at — requeues only attested dead event. |
| 15 | nexora.outbox_quarantine | outbox_quarantine_validate_insert | BEFORE INSERT — verifies dead event, attempts and payload evidence. |
| 16 | nexora.outbox_quarantine | outbox_quarantine_worker_scope | BEFORE INSERT — requires worker/quarantine-release scope. |
| 17 | nexora.paper_accounting_accounts | paper_account_currency_guard | BEFORE INSERT/UPDATE — account currency must match tenant portfolio. |
| 18 | nexora.paper_accounting_audit | paper_accounting_audit_immutable | BEFORE UPDATE/DELETE — immutable accounting audit. |
| 19 | nexora.paper_accounting_fills | paper_accounting_fills_immutable | BEFORE UPDATE/DELETE — immutable accounting fill. |
| 20 | nexora.paper_fills | paper_fills_enqueue_outbox | AFTER INSERT — emits idempotent paper-fill outbox event. |
| 21 | nexora.paper_fills | trg_paper_fills_immutable | BEFORE UPDATE/DELETE — immutable fill. |
| 22 | nexora.paper_order_lifecycle_events | paper_order_lifecycle_enqueue_outbox | AFTER INSERT — emits idempotent lifecycle outbox event; actor must match signed subject. |
| 23 | nexora.paper_order_lifecycle_events | paper_order_lifecycle_immutable | BEFORE UPDATE/DELETE — immutable lifecycle event. |
| 24 | nexora.paper_orders | trg_paper_order_transition | BEFORE UPDATE — constrains legal order-state transitions. |
| 25 | nexora.paper_reconciliation_runs | paper_reconciliation_immutable | BEFORE UPDATE/DELETE — immutable reconciliation evidence. |
| 26 | nexora.point_in_time_universe | point_in_time_universe_immutable | BEFORE UPDATE/DELETE — immutable point-in-time universe. |
| 27 | nexora.reconciliation_breaks | reconciliation_break_transition_guard | BEFORE UPDATE/DELETE — constrained break lifecycle. |
| 28 | nexora.research_experiment_evaluations | experiment_evaluations_immutable | BEFORE UPDATE/DELETE — immutable evaluation evidence. |
| 29 | nexora.research_experiment_registrations | experiment_registrations_immutable | BEFORE UPDATE/DELETE — immutable experiment registration. |
| 30 | nexora.risk_snapshots | risk_state_snapshot_immutable | BEFORE UPDATE/DELETE — immutable risk snapshot. |
| 31 | nexora.risk_state_audit | risk_state_audit_immutable | BEFORE UPDATE/DELETE — immutable risk audit. |
| 32 | nexora.risk_state_audit | risk_state_audit_insert_guard | BEFORE INSERT — validates audit/head version and snapshot linkage. |
| 33 | nexora.risk_state_heads | risk_state_head_transition_guard | BEFORE INSERT/UPDATE/DELETE — monotonic head and audit linkage. |
| 34 | nexora.tenant_control_state | tenant_control_state_transition_guard | BEFORE UPDATE/DELETE — constrained tenant control-state transition. |
| 35 | nexora.transactional_outbox | transactional_outbox_append_audit | AFTER UPDATE — appends hash-chained transition evidence. |
| 36 | nexora.transactional_outbox | transactional_outbox_guard_transition | BEFORE UPDATE — validates legal lease/state transition. |
| 37 | nexora.transactional_outbox | transactional_outbox_worker_scope | BEFORE UPDATE — requires worker or approved release scope. |
| 38 | nexora_private.identity_session_cleanup_audit | identity_session_cleanup_audit_no_truncate | BEFORE TRUNCATE — blocks cleanup-audit truncation. |
| 39 | nexora_private.identity_session_cleanup_audit | identity_session_cleanup_audit_no_update_delete | BEFORE UPDATE/DELETE — immutable cleanup audit. |
| 40 | nexora_private.identity_session_retention_policies | identity_session_retention_policy_no_truncate | BEFORE TRUNCATE — blocks retention-policy truncation. |
| 41 | nexora_private.identity_session_retention_policies | identity_session_retention_policy_no_update_delete | BEFORE UPDATE/DELETE — immutable retention policy history. |
| 42 | nexora_private.identity_session_retention_policies | identity_session_retention_policy_version_guard | BEFORE INSERT — serializes monotonic policy versions. |
| 43 | nexora_private.membership_lifecycle_audit | membership_lifecycle_audit_no_truncate | BEFORE TRUNCATE — blocks membership-audit truncation. |
| 44 | nexora_private.membership_lifecycle_audit | membership_lifecycle_audit_no_update_delete | BEFORE UPDATE/DELETE — immutable membership audit. |
| 45 | nexora_private.revoked_tokens | revoked_tokens_no_truncate | BEFORE TRUNCATE — blocks token-revocation truncation. |
| 46 | nexora_private.revoked_tokens | revoked_tokens_no_update_delete | BEFORE UPDATE/DELETE — immutable global token revocations. |
| 47 | nexora_private.tenant_context_key_retirements | tenant_context_key_retirement_immutable | BEFORE UPDATE/DELETE — immutable key-retirement evidence. |
| 48 | nexora_private.tenant_context_keys | tenant_context_key_tenant_immutable | BEFORE UPDATE OF tenant_id/key_id — prevents key identity rebinding. |
| 49 | nexora_private.tenant_revoked_tokens | tenant_revoked_tokens_no_truncate | BEFORE TRUNCATE — blocks tenant-revocation truncation. |
| 50 | nexora_private.tenant_revoked_tokens | tenant_revoked_tokens_no_update_delete | BEFORE UPDATE/DELETE — immutable tenant token revocations. |

## 4. Trigger-function source inventory — all 28 unique functions

The collector builds a canonical, deduplicated `trigger_functions` array keyed by schema, function name and identity arguments. Each entry includes the full `pg_get_functiondef` result, owner, function settings, SECURITY DEFINER flag and every trigger that invokes it. Repeated use of a shared guard is therefore not mistaken for multiple distinct functions.

| # | Qualified trigger function | SECURITY DEFINER | Main responsibility |
|---:|---|:---:|---|
| 1 | `nexora.append_outbox_audit_transition` | Yes | Hash-chained outbox transition audit |
| 2 | `nexora.enqueue_paper_fill_outbox` | Yes | Idempotent paper-fill event enqueue |
| 3 | `nexora.enqueue_paper_order_lifecycle_outbox` | Yes | Idempotent lifecycle event enqueue and signed-actor binding |
| 4 | `nexora.guard_approval_consumption` | No | One-time approval consumption/revocation guard |
| 5 | `nexora.guard_managed_key_transition` | No | Managed-key lifecycle guard |
| 6 | `nexora.guard_outbox_quarantine_insert` | No | Quarantine insert evidence validation |
| 7 | `nexora.guard_outbox_quarantine_mutation` | No | Quarantine immutability/release-field guard |
| 8 | `nexora.guard_paper_account_currency` | No | Portfolio/account currency consistency |
| 9 | `nexora.guard_paper_order_transition` | No | Allowed paper-order state transitions |
| 10 | `nexora.guard_reconciliation_break_transition` | No | Reconciliation-break state transitions |
| 11 | `nexora.guard_risk_state_audit_insert` | No | Risk audit/head/snapshot linkage |
| 12 | `nexora.guard_risk_state_head_transition` | No | Monotonic risk-state head |
| 13 | `nexora.guard_risk_state_snapshot_immutable` | No | Risk snapshot immutability |
| 14 | `nexora.guard_tenant_control_state_transition` | No | Tenant control-state transitions |
| 15 | `nexora.guard_transactional_outbox_transition` | No | Outbox lease/state transition validation |
| 16 | `nexora.reject_egress_audit_mutation` | No | Egress audit update/delete/truncate guard |
| 17 | `nexora.reject_immutable_event_mutation` | No | Shared immutable-event guard |
| 18 | `nexora.reject_immutable_mutation` | No | Shared immutable-record guard |
| 19 | `nexora.reject_outbox_audit_mutation` | No | Outbox audit immutability |
| 20 | `nexora.release_quarantined_outbox_after_attestation` | Yes | Attested quarantine release/requeue |
| 21 | `nexora_private.guard_identity_session_retention_policy_version` | No | Monotonic retention-policy version |
| 22 | `nexora_private.guard_tenant_context_key_tenant` | Yes | Tenant/key identity immutability |
| 23 | `nexora_private.reject_identity_session_retention_mutation` | No | Retention-policy and cleanup-audit immutability |
| 24 | `nexora_private.reject_membership_lifecycle_audit_mutation` | No | Membership lifecycle audit immutability |
| 25 | `nexora_private.reject_revoked_token_mutation` | No | Global token revocation immutability |
| 26 | `nexora_private.reject_tenant_context_key_retirement_mutation` | Yes | Key-retirement evidence guard |
| 27 | `nexora_private.reject_tenant_revocation_mutation` | No | Tenant token revocation immutability |
| 28 | `nexora_private.require_outbox_worker_scope` | No | Signed worker-scope enforcement |

The automated trigger-function invariants now fail closed when a trigger points outside the trusted `nexora`/`nexora_private` schemas, when a trigger function is owned by a runtime role, when a SECURITY DEFINER trigger function lacks a pinned `pg_catalog`-first search path, or when its source definition is absent from the inventory. The unit suite also verifies deduplication when one function is attached to multiple triggers.

### 4.1 Manual semantic review of all 28 trigger functions and 50 trigger attachments

The live catalog definitions were read and grouped by actual trigger attachment. The review covers every function, including functions shared by multiple triggers; the 28 unique function definitions cover all 50 trigger rows.

| Function group | Functions / trigger attachments | Semantic review result |
|---|---:|---|
| Outbox state and audit | 4 functions / 6 triggers | Reviewed pending→leased, lease renewal/reclaim, delivered, retry/dead, quarantine release, worker-scope checks and append-only hash-chain writes. Transition guard rejects unsupported state changes and expired ACK/reject/reclaim. |
| Outbox quarantine | 2 functions / 3 triggers | Insert requires a matching dead event, attempt count and payload digest. Release is one-time, requires signed actor and release scope, and causes a dead→pending transition with an audit append. |
| Paper execution and accounting | 4 functions / 7 triggers | Currency guard binds account to portfolio; order status guard constrains state changes; fill/lifecycle events are immutable; AFTER INSERT enqueue functions verify tenant context and idempotent payload hash, with lifecycle actor bound to signed subject. |
| Risk-state integrity | 3 functions / 4 triggers | Audit insert must extend locked head by one version and match immutable snapshot; head must advance exactly one version and point to matching snapshot/audit event; snapshot and audit rows reject mutation. |
| Tenant control and reconciliation | 2 functions / 2 triggers | Kill-switch generation is monotonic, resume requires a clearance digest; reconciliation break identity is immutable and terminal resolution requires a 64-hex evidence digest. |
| Approval and managed-key lifecycle | 2 functions / 2 triggers | Approval evidence permits only one-time consumption or revocation; managed-key identity is immutable and active keys may only move to retired/revoked with transition evidence. |
| Identity retention and revocation | 5 functions / 11 triggers | Retention policy versions are serialized and monotonic; policy/cleanup audit, membership audit, global and tenant revocation evidence reject UPDATE/DELETE/TRUNCATE; tenant/key identity rebinding and key-retirement evidence mutation are blocked. |
| Shared immutable guards | 3 functions / 15 triggers | Shared guards reject mutation of immutable event, research and audit evidence rows. |

**Per-function disposition:** all 28 definitions were present; all 50 trigger attachments resolve to one of those definitions; all six SECURITY DEFINER trigger functions have a pg_catalog-first pinned path and non-runtime owner. The automated source screen found no EXECUTE/dynamic format() candidates. This is static semantic review of the live definitions, not a claim that every runtime branch has exhaustive fault-injection coverage.

### 4.2 Findings requiring remediation or explicit acceptance

1. **Outbox actor attribution (medium, audit semantics):** append_outbox_audit_transition hashes and stores session_user. That is the database login/service principal, not the verified signed tenant subject. Keep the existing field explicitly named/treated as database principal, and add a separate signed actor/worker identity with provenance if audit consumers need human or logical worker attribution. Do not overwrite the current field with a client-supplied string.
2. **Outbox worker/lease binding (review gap):** the trigger enforces signed outbox:worker scope and transition shape, but the trigger definition alone does not prove that worker_id is cryptographically bound to the signed subject or that a supplied lease token is checked by the worker-facing service before ACK. Add/verify an explicit worker identity-to-subject mapping and stale-token negative tests at the service/database boundary.
3. **Reconciliation evidence authenticity (review gap):** guard_reconciliation_break_transition enforces immutable identity and a 64-hex resolution_evidence_hash, but the trigger does not verify the referenced evidence object, signer, or digest provenance. Require a separately verified evidence receipt/signature before accepting resolution.
4. **Tenant control actor binding (review gap):** guard_tenant_control_state_transition checks generation, reason and a clearance digest suffix, but the trigger itself does not compare changed_by to current_subject_id(). Confirm that only a narrowly scoped SECURITY DEFINER API can write this table and bind its actor argument to signed context.
5. **TRUNCATE/privileged path:** runtime grants in this snapshot do not include TRUNCATE on the audited tables. Nevertheless, several append-only relations rely on row-level UPDATE/DELETE triggers and do not have a TRUNCATE trigger. Table owners/superusers can also disable triggers. Add statement-level TRUNCATE guards where appropriate and external immutable audit-head anchoring; test privileged-operation controls separately.
6. **Tenant context key material:** the trigger freezes tenant/key identity, not every mutable key-state column. Confirm key secret rotation/revocation can only occur through the approved append/versioned key lifecycle, and add tests that reject in-place secret replacement or unapproved reactivation.
7. **Outbox audit chain anchoring:** the per-tenant hash chain serializes appends in PostgreSQL, but an in-database chain alone cannot prove resistance to a privileged database administrator. External signed/off-host head anchoring remains required.

These are not all confirmed exploitable vulnerabilities. Items 2–6 are explicit verification or hardening gaps from source-level review and must remain open until ACL/API evidence and negative tests settle them.

## 5. Residual findings and acceptance boundary

The code/catalog review is materially stronger, but it is not independent production acceptance.

1. **Outbox actor attribution:** `append_outbox_audit_transition` currently records `session_user` as the actor principal. This is a database session identity, not necessarily the signed tenant subject. It is not a tenant-isolation bypass, but the audit schema should explicitly distinguish database/service principal from the authenticated tenant actor if human attribution is required.
2. **Truncation and privileged administration:** row-level immutable triggers do not stop a table owner or sufficiently privileged administrator from disabling triggers or truncating tables without a statement-level guard. The private retention/revocation ledgers and egress audit have explicit TRUNCATE guards; other audit tables still rely on least-privilege ACLs, external immutable anchoring and privileged-operation controls.
3. **Deployment evidence:** this snapshot is from ephemeral PostgreSQL 16.16 CI. A deployed Staging catalog/ACL snapshot and operational witness are still required.
4. **Independent review:** Security, Database and Operations sign-off has not been obtained. No reviewer is being represented as having approved this work.
5. **Recovery evidence:** the separate PostgreSQL 16 outbox crash/recovery workflow is still running at [52958818645](https://github.com/blindmoon2020/NEXORA/actions/runs/52958818645). Its result must be recorded separately from the focused 29-test P5 suite. A different broad PostgreSQL integration run [52958818599](https://github.com/blindmoon2020/NEXORA/actions/runs/52958818599) failed because a test attempted SET ROLE nexora before that role existed; its metrics validator also expected two drills but only the logical backup drill was recorded. This is a test setup/coverage failure, not a passing recovery result.

**Status: P5 OPEN / NOT ACCEPTED.** This document records a detailed code/catalog review and regression evidence, not production readiness. Do not merge PR #427 until the remaining evidence and approvals are available.


## 8. PostgreSQL 16 negative-test additions — pending execution

Commit: `61c64dba614e4632644e2f7715d9ec9b52306f05`

Three tests were added to `tests/test_postgres_outbox.py`:

1. `test_worker_claim_rejects_identity_mismatch_with_existing_signed_context` — verifies that a transaction with an established signed tenant subject cannot claim a lease under a different worker subject, and that the event remains pending.
2. `test_outbox_audit_preserves_worker_subject_separately_from_database_principal` — verifies the audit record keeps the worker subject in `worker_id` and the PostgreSQL login in `actor_principal`, without conflating the two identities.
3. `test_worker_and_operations_roles_cannot_truncate_audit_or_disable_triggers` — negative checks for TRUNCATE on the transactional outbox/audit/inbox/quarantine tables and for disabling audit triggers, under both worker and operations runtime roles.

**Execution status:** these three additions have not yet been run on PostgreSQL 16. No passing result is claimed. The existing Crash/Recovery run 52958818645 was started against the earlier source commit and cannot validate these new tests.

**Important residual boundary:** test 1 proves that an already-established signed subject cannot be switched within a transaction. It does not yet prove that the initial `worker_id` supplied to `claim()` is independently authenticated when no tenant context exists. The current call path supplies `worker_id` as the subject when establishing a new context; a deployment-level worker identity registry or trusted connection-bound identity is still required to close that initial self-assertion gap. The actor-provenance test likewise preserves the distinction between worker subject and DB login but does not itself provide an external signature for the worker identity.

The privileged-role tests cover the two application runtime roles only. They do not make PostgreSQL owner/superuser actions impossible; privileged-path controls and off-host audit anchoring remain separate requirements.


## 9. PostgreSQL 16 Crash/Recovery artifact verification — 2026-12-31

Workflow run: [52958818645](https://github.com/blindmoon2020/NEXORA/actions/runs/52958818645)  
Tested source commit: `639bc26f352abad66445fad3ab8a9fa39c5d9cd2` (this predates the three new negative tests committed later).  
Job conclusion: success. PostgreSQL 16 outbox tests, recovery metrics validation and artifact upload all completed successfully.

Artifact:
- Artifact ID: `18327083954`
- Name: `postgres16-worker-recovery-metrics-52958818645`
- ZIP SHA-256 independently computed: `9d6de8c91455a8da017f44cbc1bddaaf21bd649d72e027100c1b672277800fa4`
- GitHub artifact digest: `sha256:9d6de8c91455a8da017f44cbc1bddaaf21bd649d72e027100c1b672277800fa4` (exact match)
- JSON SHA-256 independently computed: `26fef577e76fba25ce5783e2b7b4457ff7f8ea798ba8deffebb44bd7c3d4a32c`
- Embedded JSON `.sha256` sidecar: exact match; `sha256sum -c` returned OK.

Observed metrics:
- 78 tests passed, 0 failed; pytest exit status 0.
- 1,264 successful benchmark events; 58.409577 events/sec.
- Event claim-to-ACK P50/P95/P99: 59.100944 / 535.912055 / 725.853778 ms.
- 599,007 instrumented operations; unexpected operational errors 0; operational error rate 0.0.
- Pool wait P50/P95/P99: 0.005308 / 0.00688 / 0.015606 ms; pool wait timeouts 2.
- Lease takeovers 27; replay 7; retries 4.
- Duplicate suppression: Inbox 7; Outbox enqueue idempotency 1.
- Expected negative-path outcomes 20; test failure rate 0.0.
- Worker counts observed: 8, 16 and 32.

**Scope limitation:** this successful run is from commit `639bc26...`, before the three added tests for signed-subject mismatch, audit actor attribution, and privileged-role TRUNCATE/trigger-disable. The artifact's `by_test` inventory does not include those three test names. It must not be cited as evidence that the new tests passed.

Exact-head PostgreSQL 16 run [52959914951](https://github.com/blindmoon2020/NEXORA/actions/runs/52959914951), on source commit `7682d3cc44332c6c4213584720231e8f522f1f3e`, is still executing the outbox test step. It is the run that can validate the three new tests. As of this documentation update, it has no Artifact; do not infer a result.


## 10. Exact-head PostgreSQL 16 negative tests and recovery evidence — 2027-01-01

The earlier pending statements in sections 8–9 are superseded by this exact-head run result.

Workflow: [PostgreSQL 16 Integration run 52964289937](https://github.com/blindmoon2020/NEXORA/actions/runs/52964289937)  
Tested source commit: `95b2f1144626159acb276378f7ebc957e134e5f3`.  
Job conclusion: success. All nine workflow steps completed successfully, including PostgreSQL 16 outbox/recovery tests, metrics validation and artifact upload.

Artifact:
- Artifact ID: `18329074284`
- Name: `postgres16-worker-recovery-metrics-52964289937`
- ZIP SHA-256 independently computed: `b4c6a37fd27784cd22a76a68dbbecb862bf23c6c91989cf3b402c91a2d19cf69`
- GitHub artifact digest: `sha256:b4c6a37fd27784cd22a76a68dbbecb862bf23c6c91989cf3b402c91a2d19cf69` (exact match)
- JSON SHA-256 independently computed: `1db6cf874b55399a7ef9207504fe6af7c909904fe2f3427bb9a320b985a04b9d`
- JSON `.sha256` sidecar: exact match.
- Metrics schema: version 3.

Test inventory:
- 83 passed, 0 failed.
- The JSON `test_summary.test_names` array contains all three required tests:
  1. `test_worker_claim_rejects_identity_mismatch_with_existing_signed_context`
  2. `test_outbox_audit_preserves_worker_subject_separately_from_database_principal`
  3. `test_worker_and_operations_roles_cannot_truncate_audit_or_disable_triggers` (both runtime-role parameterizations are present).
- Validator now fails if any required test name is missing from the JSON inventory.
- The expected PermissionError from the signed-subject mismatch test is explicitly classified as an expected negative path, not an operational error.

Observed metrics:
- 1,136 successful benchmark events; 39.372391 events/sec.
- Claim-to-ACK P50/P95/P99: 130.953955 / 799.076965 / 1,103.91828 ms.
- 295,386 instrumented operations.
- Unexpected operational errors: 0; operational error rate: 0.0.
- Expected negative-path outcomes: 21.
- Pool wait P50/P95/P99: 0.006971 / 0.010486 / 0.021475 ms; pool wait timeouts: 2.

Scope and residuals:
- This is successful synthetic PostgreSQL 16 CI evidence for the current tested commit, not production performance or availability evidence.
- The initial worker identity self-assertion gap remains open: the mismatch test only rejects switching after a signed tenant subject is already established. It does not independently authenticate the initial worker identity when no tenant context exists.
- Worker subject vs database principal are kept distinct in audit records, but this test does not establish an external signature for the worker subject.
- Runtime-role TRUNCATE/trigger-disable denials do not prevent owner/superuser actions. Privileged-path controls and off-host signed audit anchoring remain required.
- Deployed Staging evidence and independent Security/Database/Operations review remain outstanding.

**Status: P5 OPEN / NOT ACCEPTED.** Do not merge PR #427.


## 11. Follow-up diagnosis of the broad PostgreSQL integration run — 2027-01-01

Run [52964289783](https://github.com/blindmoon2020/NEXORA/actions/runs/52964289783) failed in the broad integration suite before the WAL/PITR drill could execute.

Root cause confirmed from source and CI log:
- `tests/test_postgres_integration.py` creates and provisions the test role `nexora_runtime_test`.
- `test_paper_order_lifecycle_trigger_binds_actor_to_signed_subject` incorrectly attempted `SET LOCAL ROLE nexora`, a role that is not created by this fixture. PostgreSQL raised `role "nexora" does not exist`.
- Commit `5053d1270ee0798062c07f317dfadbed2d2d84c1` corrects this single test-role reference to the fixture's actual `nexora_runtime_test`. No application SQL, migration, runtime ACL, or production role was changed for this correction.
- Because the first pytest step failed, the dependent WAL/PITR step did not run. The later always-run metrics validator therefore saw only `logical_custom_archive_restore` and failed its two-drill assertion. This is a downstream consequence, not evidence that the WAL/PITR drill itself failed.
- The `NEXORA runtime security audit FAILED` log entry came from the test's intentional ACL-drift injection: after a successful baseline audit, the test temporarily grants UPDATE on `nexora.outbox_audit`, expects the read-only auditor to detect that mutation right, and revokes it in a `finally` block. It is not the recorded pytest failure in this run.

Verification status:
- The exact source correction is committed and the PR head is `5053d1270ee0798062c07f317dfadbed2d2d84c1`.
- A fresh PostgreSQL 16 Integration run and a fresh broad NEXORA PostgreSQL Integration run have been queued against this head. Their results are pending; no passing result is claimed yet.
- The earlier exact-head P5 worker/recovery result (83/83) remains valid for commit `95b2f114...`; this follow-up test-only correction is outside that focused test selection.

P5 remains OPEN / NOT ACCEPTED. The initial worker identity authentication boundary, privileged owner/superuser paths, external audit anchoring, deployed Staging evidence and independent reviews remain open.
