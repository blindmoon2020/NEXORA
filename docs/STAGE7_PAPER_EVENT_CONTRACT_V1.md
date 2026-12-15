# Stage 7 Paper Event Contract — v1

**Status:** implementation contract derived from PostgreSQL producer triggers on 2026-12-15. Paper-only. Not an approval to activate a production worker.

## 1. Authoritative producers and topic allow-list

Only these four topics are currently emitted by database triggers:

| Topic | Producer | Stable event identity |
|---|---|---|
| `paper.fill.recorded` | `paper_fills` AFTER INSERT trigger | `fill_id` |
| `paper.order.accepted` | `paper_order_lifecycle_events` AFTER INSERT trigger | `lifecycle_event_id` |
| `paper.order.cancelled` | same lifecycle trigger | `lifecycle_event_id` |
| `paper.order.rejected` | same lifecycle trigger | `lifecycle_event_id` |

No other topic is approved by this contract. The forward-only migration adds an explicit `schema_version` to both database producers; the contract validators reject absent, boolean, or unsupported versions. Handlers must reject unknown keys, missing keys, mismatched `event_type`, malformed identifiers, invalid numbers and tenant mismatch.

## 2. Payload schemas (exact key sets)

Every event MUST include integer `schema_version: 1`. Boolean values and unknown versions are rejected. Producers persist this field via migration `0031_paper_event_schema_version.sql`.

All values are JSON values produced by PostgreSQL `jsonb_build_object`. UUIDs are serialized as canonical UUID strings and timestamps as timezone-aware ISO-8601 values.

### `paper.fill.recorded`

- `schema_version`: integer `1`\n- `event_type`: exact string `paper.fill.recorded`
- `tenant_id`: UUID string
- `fill_id`: UUID string; equals outbox `event_id`
- `order_id`: UUID string
- `execution_price`: finite positive decimal
- `executed_quantity`: finite positive decimal
- `fee_amount`: finite non-negative decimal
- `fee_currency`: three-letter uppercase currency code
- `executed_at`: timezone-aware timestamp

The authoritative source is `nexora.paper_fills`. The consumer re-reads the immutable row under the worker's signed tenant context and compares every business field. It does not create another fill, mutate cash/positions, or duplicate accounting; accounting is already committed atomically by the fill transaction.

### `paper.order.{accepted,cancelled,rejected}`

- `schema_version`: integer `1`\n- `event_type`: exact topic string
- `tenant_id`: UUID string
- `lifecycle_event_id`: UUID string; equals outbox `event_id`
- `order_id`: UUID string
- `actor_subject`: non-empty string
- `reason`: non-empty string (accepted events may use the approved acceptance reason recorded by the producer)
- `occurred_at`: timezone-aware timestamp

The authoritative source is `nexora.paper_order_lifecycle_events`. The consumer re-reads the immutable row under the worker's signed tenant context and compares every business field. It does not change order state; the lifecycle transaction has already committed the state transition and event together.

## 3. Handler transaction and idempotency

- The worker's `consume_once` transaction owns the same PostgreSQL connection for source validation, immutable inbox receipt and outbox acknowledgement.
- Handler effects are read-only source verification. The durable processing effect is the unique `outbox_inbox(tenant_id, consumer_name, event_id)` receipt and its canonical validation result.
- Duplicate delivery with the same payload hash returns the existing inbox result; a different hash for the same identity is a hard conflict.
- A missing source row, schema violation, mismatched tenant, topic, ID or business field is a permanent integrity failure and is quarantined immediately. Transient database/connection failures remain retryable.
- No network, broker, webhook, email, broker/custodian adapter, accounting mutation or other external side effect is permitted in a handler.

## 4. Security and acceptance tests

PostgreSQL 16 must prove: exact topic allow-list; exact payload key sets; source-row match; tenant A/B isolation; permanent invalid-event quarantine; transient failure retry; duplicate delivery/inbox idempotency; handler rollback; lease expiry/reclaim after process crash; retry cap/dead-letter; append-only audit; runtime role is non-superuser, NOBYPASSRLS, NOINHERIT, no memberships and no tenant-table ownership.

## 5. Activation blockers

This contract does not prove a deployed Linux worker, production DB grants, external immutable audit anchor, KMS/HSM key custody, Staging, operational monitoring or independent Product/Risk/Security/Database/Operations approval. The systemd handler-factory placeholder must remain disabled until those gates and exact-head CI pass. Live execution remains prohibited.


## Runtime database privileges

The worker runtime role receives SELECT-only access to `paper_fills` and `paper_order_lifecycle_events` through `ops/staging/free/worker-roles.sql`. Forced RLS and the signed tenant context restrict those reads; the worker receives no source-table DML privilege. The PostgreSQL 16 run exposed the missing SELECT grants, and the role manifest was corrected rather than weakening the handler or test.


### Verified tenant identity correction

The PostgreSQL integration audit detected that the first forward-only producer replacement referenced the legacy mutable `nexora.tenant_id` GUC. Migration 0031 now uses `nexora_private.current_tenant_id()` (the authenticated, signed tenant-context verifier) in both SECURITY DEFINER trigger functions. The audit must pass on the next exact-head run; this correction is not waived by the PG16 outbox test passing.


### Append-only ledger ownership finding

The PostgreSQL integration audit then exposed a separate Stage 6 runtime-role issue: `nexora_api_runtime` effectively retained write privileges on `outbox_audit`. The worker-role provisioning manifest now transfers table and identity-sequence ownership to the dedicated `nexora_paper_execution_owner` before revoking runtime grants. This preserves the ledger's append-only boundary and must be revalidated by the PostgreSQL integration and security audits; it is not considered closed until those workflows pass.
