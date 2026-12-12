"""Authenticated tenant-scoped PostgreSQL persistence for Phase 9 controls."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import re
from uuid import UUID, uuid4

from nexora.operations.resilience import (
    ControlState, ReconciliationBreak, RecoveryEvidence,
)
from nexora.security.signing import KeyStatus, SigningKeyMetadata
from nexora.storage.postgres import PostgresTenantDatabase


_HASH = re.compile(r"^[0-9a-f]{64}$")


class PostgresOperationsStore:
    """All operations use the existing authenticated transaction/RLS boundary."""

    def __init__(self, database: PostgresTenantDatabase):
        if not isinstance(database, PostgresTenantDatabase):
            raise TypeError("PostgresTenantDatabase is required")
        self._database = database

    def _transaction(self, *, bearer_token: str, tenant_id: str, now_ts: int):
        return self._database.tenant_transaction(
            bearer_token=bearer_token, requested_tenant_id=tenant_id, now_ts=now_ts
        )

    @staticmethod
    def _require_scope(principal, scope: str) -> None:
        if scope not in principal.scopes:
            raise PermissionError(f"{scope} scope is required")

    def is_halted(self, *, tenant_id: str, bearer_token: str, now_ts: int) -> bool:
        """ExecutionHaltCheck adapter; missing control state is fail-closed."""
        with self._transaction(bearer_token=bearer_token, tenant_id=tenant_id,
                               now_ts=now_ts) as (db, principal):
            self._require_scope(principal, "risk:control:read")
            row = db.execute(
                """SELECT halted FROM nexora.tenant_control_state
                   WHERE tenant_id=%s""",
                (principal.tenant_id,),
            ).fetchone()
            if row is None:
                raise RuntimeError("durable tenant kill-switch state is missing")
            return row[0] is not False

    def read(self, *, bearer_token: str, tenant_id: str, now_ts: int) -> ControlState:
        with self._transaction(bearer_token=bearer_token, tenant_id=tenant_id,
                               now_ts=now_ts) as (db, principal):
            self._require_scope(principal, "risk:control:read")
            row = db.execute(
                """SELECT halted, halt_reason, generation
                   FROM nexora.tenant_control_state WHERE tenant_id=%s""",
                (principal.tenant_id,),
            ).fetchone()
            if row is None:
                return ControlState(principal.tenant_id, False, None, 0)
            return ControlState(principal.tenant_id, row[0], row[1], row[2])

    def compare_and_set(self, *, bearer_token: str, tenant_id: str,
                        now_ts: int, expected_generation: int,
                                halted: bool, reason: str | None, actor: str,
                        clearance_evidence: str | None = None) -> ControlState:
        if type(halted) is not bool or not isinstance(actor, str) or not actor.strip():
            raise ValueError("strict halted flag and authenticated actor are required")
        if (isinstance(expected_generation, bool)
                or not isinstance(expected_generation, int)
                or expected_generation < 0):
            raise ValueError("expected_generation must be a non-negative integer")
        if halted != bool(reason and reason.strip()):
            raise ValueError("halted state requires a reason; resume must clear it")
        with self._transaction(bearer_token=bearer_token, tenant_id=tenant_id,
                               now_ts=now_ts) as (db, principal):
            self._require_scope(principal, "risk:control:write")
            if actor != principal.subject:
                raise PermissionError("control actor must match authenticated subject")
            if not halted and (not isinstance(clearance_evidence, str)
                               or not _HASH.fullmatch(clearance_evidence)):
                raise PermissionError("independent clearance must be a SHA-256 evidence digest")
            audit_actor = actor if halted else actor + "|clearance:" + clearance_evidence
            row = db.execute(
                """WITH requested AS (
                       SELECT %s::uuid AS tenant_id
                   )
                   INSERT INTO nexora.tenant_control_state
                   (tenant_id, halted, halt_reason, generation, changed_by)
                   SELECT requested.tenant_id, %s, %s, 1, %s
                   FROM requested
                   WHERE %s = 0 OR EXISTS (
                       SELECT 1 FROM nexora.tenant_control_state current
                       WHERE current.tenant_id = requested.tenant_id
                         AND current.generation = %s
                   )
                   ON CONFLICT (tenant_id) DO UPDATE SET
                     halted=EXCLUDED.halted, halt_reason=EXCLUDED.halt_reason,
                     generation=nexora.tenant_control_state.generation + 1,
                     changed_by=EXCLUDED.changed_by, changed_at=clock_timestamp()
                   WHERE nexora.tenant_control_state.generation=%s
                   RETURNING halted, halt_reason, generation""",
                (principal.tenant_id, halted, reason, audit_actor,
                 expected_generation, expected_generation, expected_generation),
            ).fetchone()
            if row is None:
                raise RuntimeError("kill-switch generation conflict; re-read state")
            return ControlState(principal.tenant_id, row[0], row[1], row[2])

    def record_reconciliation_break(self, *, bearer_token: str, tenant_id: str,
                                    now_ts: int, item: ReconciliationBreak) -> UUID:
        if not isinstance(item, ReconciliationBreak) or item.tenant_id != tenant_id:
            raise ValueError("validated reconciliation break for the authenticated tenant is required")
        with self._transaction(bearer_token=bearer_token, tenant_id=tenant_id,
                               now_ts=now_ts) as (db, principal):
            self._require_scope(principal, "reconciliation:write")
            row = db.execute(
                """INSERT INTO nexora.reconciliation_breaks
                   (tenant_id,source_system,entity_type,entity_key,expected_hash,
                    observed_hash,severity)
                   VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING break_id""",
                (principal.tenant_id, item.source_system, item.entity_type,
                 item.entity_key, item.expected_hash, item.observed_hash, item.severity),
            ).fetchone()
            return row[0]

    def resolve_reconciliation_break(self, *, bearer_token: str, tenant_id: str,
                                    now_ts: int, break_id: UUID,
                                    resolution_evidence_hash: str,
                                    accepted_risk: bool = False) -> None:
        if not isinstance(break_id, UUID) or not _HASH.fullmatch(resolution_evidence_hash):
            raise ValueError("break UUID and resolution evidence SHA-256 are required")
        if type(accepted_risk) is not bool:
            raise TypeError("accepted_risk must be a strict boolean")
        status = "accepted_risk" if accepted_risk else "resolved"
        with self._transaction(bearer_token=bearer_token, tenant_id=tenant_id,
                               now_ts=now_ts) as (db, principal):
            self._require_scope(principal, "reconciliation:resolve")
            row = db.execute(
                """UPDATE nexora.reconciliation_breaks
                   SET status=%s, resolved_at=clock_timestamp(),
                       resolution_evidence_hash=%s
                   WHERE tenant_id=%s AND break_id=%s
                     AND status IN ('open','investigating')
                   RETURNING break_id""",
                (status, resolution_evidence_hash, principal.tenant_id, break_id),
            ).fetchone()
            if row is None:
                raise LookupError("open reconciliation break not found")

    def record_recovery_evidence(self, *, bearer_token: str, tenant_id: str,
                                 now_ts: int, evidence: RecoveryEvidence) -> UUID:
        if not isinstance(evidence, RecoveryEvidence) or evidence.tenant_id != tenant_id:
            raise ValueError("verified recovery evidence for the authenticated tenant is required")
        with self._transaction(bearer_token=bearer_token, tenant_id=tenant_id,
                               now_ts=now_ts) as (db, principal):
            self._require_scope(principal, "backup:evidence:write")
            row = db.execute(
                """INSERT INTO nexora.backup_restore_evidence
                   (tenant_id,operation,provider,immutable_reference,manifest_sha256,
                    encryption_key_id,source_watermark,completed_at,duration_seconds,
                    integrity_verified,tenant_scope_verified,outcome)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,true,true,'success')
                   RETURNING evidence_id""",
                (principal.tenant_id, evidence.operation, evidence.provider,
                 evidence.immutable_reference, evidence.manifest_sha256,
                 evidence.encryption_key_id, evidence.source_watermark,
                 evidence.completed_at, evidence.duration_seconds),
            ).fetchone()
            return row[0]

    def get_active(self, *, bearer_token: str, tenant_id: str, now_ts: int,
                   purpose: str) -> SigningKeyMetadata | None:
        if not purpose.strip():
            raise ValueError("purpose is required")
        with self._transaction(bearer_token=bearer_token, tenant_id=tenant_id,
                               now_ts=now_ts) as (db, principal):
            self._require_scope(principal, "security:key:read")
            row = db.execute(
                """SELECT tenant_id::text,key_id,provider,algorithm,key_version,status
                   FROM nexora.managed_keys
                   WHERE tenant_id=%s AND purpose=%s AND status='active'""",
                (principal.tenant_id, purpose),
            ).fetchone()
            if row is None:
                return None
            return SigningKeyMetadata(row[0], row[1], row[2], row[3], row[4], KeyStatus(row[5]))

    def record_transition(self, *, bearer_token: str, tenant_id: str, now_ts: int,
                          previous: SigningKeyMetadata, current: SigningKeyMetadata,
                          reason: str) -> None:
        if previous.tenant_id != tenant_id or current.tenant_id != tenant_id or not reason.strip():
            raise ValueError("key transition tenant and reason are required")
        if current.status not in (KeyStatus.ACTIVE, KeyStatus.REVOKED):
            raise ValueError("KMS transition must produce an active rotated key or confirmed revocation")
        with self._transaction(bearer_token=bearer_token, tenant_id=tenant_id,
                               now_ts=now_ts) as (db, principal):
            self._require_scope(principal, "security:key:manage")
            if current.status is KeyStatus.REVOKED:
                changed = db.execute(
                    """UPDATE nexora.managed_keys
                       SET status='revoked', revoked_at=clock_timestamp(),
                           rotated_at=clock_timestamp(), transition_reason=%s
                       WHERE tenant_id=%s AND key_id=%s AND status='active'
                       RETURNING key_id""",
                    (reason, principal.tenant_id, previous.key_id),
                ).fetchone()
                if changed is None:
                    raise RuntimeError("previous key is no longer active")
                return
            changed = db.execute(
                """UPDATE nexora.managed_keys
                   SET status='retired', rotated_at=clock_timestamp(),
                       transition_reason=%s
                   WHERE tenant_id=%s AND key_id=%s AND status='active'
                   RETURNING key_id""",
                (reason, principal.tenant_id, previous.key_id),
            ).fetchone()
            if changed is None:
                raise RuntimeError("previous key is no longer active")
            db.execute(
                """INSERT INTO nexora.managed_keys
                   (tenant_id,key_id,purpose,provider,algorithm,key_version,status,transition_reason)
                   VALUES (%s,%s,'signing',%s,%s,%s,'active',%s)""",
                (principal.tenant_id, current.key_id, current.provider,
                 current.algorithm, current.version, reason),
            )


    def release_quarantined_outbox(
        self,
        *,
        bearer_token: str,
        tenant_id: str,
        now_ts: int,
        quarantine_id: int,
        release_evidence_sha256: str,
    ) -> str:
        """Release one dead-letter event after scoped authorization and evidence.

        The original quarantine record remains immutable except for its single
        release attestation. Attempts are reset only as part of this atomic
        release transaction; the append-only outbox audit records the actor.
        """
        if (isinstance(quarantine_id, bool) or not isinstance(quarantine_id, int)
                or quarantine_id < 1):
            raise ValueError("quarantine_id must be a positive integer")
        if not isinstance(release_evidence_sha256, str) or not _HASH.fullmatch(release_evidence_sha256):
            raise ValueError("release evidence must be a SHA-256 digest")

        with self._transaction(bearer_token=bearer_token, tenant_id=tenant_id,
                               now_ts=now_ts) as (db, principal):
            self._require_scope(principal, "outbox:quarantine:release")
            row = db.execute(
                """SELECT event_id,payload_sha256
                   FROM nexora.outbox_quarantine
                   WHERE tenant_id=%s AND quarantine_id=%s AND released_at IS NULL
                   FOR UPDATE""",
                (principal.tenant_id, quarantine_id),
            ).fetchone()
            if row is None:
                raise LookupError("unreleased tenant quarantine record not found")
            event_id, payload_sha256 = row
            changed = db.execute(
                """UPDATE nexora.transactional_outbox
                   SET state='pending',available_at=clock_timestamp(),attempts=0,
                       worker_id=NULL,lease_token=NULL,lease_until=NULL,
                       updated_at=clock_timestamp()
                   WHERE tenant_id=%s AND event_id=%s AND state='dead'
                   RETURNING event_id""",
                (principal.tenant_id, event_id),
            ).fetchone()
            if changed is None:
                raise RuntimeError("quarantined event is not in the dead state")

            db.execute(
                """UPDATE nexora.outbox_quarantine
                   SET released_at=clock_timestamp(),released_by=%s,
                       release_evidence_sha256=%s
                   WHERE tenant_id=%s AND quarantine_id=%s AND released_at IS NULL""",
                (principal.subject, release_evidence_sha256,
                 principal.tenant_id, quarantine_id),
            )

            db.execute("SELECT pg_advisory_xact_lock(hashtext(%s))",
                       (str(principal.tenant_id),))
            previous = db.execute(
                """SELECT entry_hash FROM nexora.outbox_audit
                   WHERE tenant_id=%s ORDER BY audit_id DESC LIMIT 1""",
                (principal.tenant_id,),
            ).fetchone()
            previous_hash = previous[0] if previous else "0" * 64
            recorded_at = db.execute("SELECT clock_timestamp()").fetchone()[0]
            lease_token = str(uuid4())
            material = json.dumps({
                "tenant_id": str(principal.tenant_id),
                "event_id": event_id,
                "action": "released",
                "worker_id": principal.subject,
                "lease_token": lease_token,
                "payload_sha256": payload_sha256,
                "evidence_sha256": release_evidence_sha256,
                "recorded_at": recorded_at.astimezone(timezone.utc).isoformat(),
                "previous_hash": previous_hash,
            }, sort_keys=True, separators=(",", ":"), allow_nan=False)
            entry_hash = hashlib.sha256(material.encode("utf-8")).hexdigest()
            db.execute(
                """INSERT INTO nexora.outbox_audit
                   (tenant_id,event_id,action,worker_id,lease_token,payload_sha256,
                    evidence_sha256,previous_hash,entry_hash,recorded_at)
                   VALUES (%s,%s,'released',%s,%s,%s,%s,%s,%s,%s)""",
                (principal.tenant_id, event_id, principal.subject, lease_token,
                 payload_sha256, release_evidence_sha256, previous_hash,
                 entry_hash, recorded_at),
            )
            return event_id
