"""Authenticated tenant-scoped persistence for reproducible quantitative evidence."""
from __future__ import annotations

from dataclasses import dataclass
import json
from typing import Mapping
from uuid import UUID

from nexora.research.experiment import ResearchRunManifest
from nexora.research.point_in_time import DatasetSnapshot
from nexora.storage.postgres import PostgresTenantDatabase


@dataclass(frozen=True, slots=True)
class EvaluationSplit:
    split_number: int
    train_start_ts: int
    train_end_ts: int
    test_start_ts: int
    test_end_ts: int
    embargo_seconds: int = 0

    def __post_init__(self) -> None:
        values = (self.split_number, self.train_start_ts, self.train_end_ts,
                  self.test_start_ts, self.test_end_ts, self.embargo_seconds)
        if any(isinstance(v, bool) or not isinstance(v, int) for v in values):
            raise ValueError("evaluation split fields must be integers")
        if (self.split_number < 0 or self.train_start_ts < 0
                or self.train_end_ts <= self.train_start_ts
                or self.embargo_seconds < 0
                or self.test_start_ts < self.train_end_ts + self.embargo_seconds
                or self.test_end_ts <= self.test_start_ts):
            raise ValueError("invalid or overlapping evaluation split")


class PostgresResearchStore:
    """Persist hashes and evaluation metadata under authenticated tenant RLS.

    Raw vendor observations are not copied into the metadata manifest. Their
    retention and immutable storage must follow the relevant data licence.
    """

    def __init__(self, database: PostgresTenantDatabase):
        if not isinstance(database, PostgresTenantDatabase):
            raise TypeError("PostgresTenantDatabase is required")
        self._database = database

    @staticmethod
    def _scope(principal, scope: str) -> None:
        if scope not in principal.scopes:
            raise PermissionError(f"{scope} scope is required")

    def persist_snapshot(self, *, snapshot: DatasetSnapshot, bearer_token: str,
                         tenant_id: str, now_ts: int) -> UUID:
        if not isinstance(snapshot, DatasetSnapshot) or not snapshot.verify():
            raise ValueError("verified DatasetSnapshot is required")
        manifest = {
            "source_ids": list(snapshot.source_ids),
            "instruments": list(snapshot.instruments),
            "observation_count": len(snapshot.observations),
            "observation_ids": [item.observation_id for item in snapshot.observations],
            "snapshot_sha256": snapshot.snapshot_sha256,
        }
        encoded = json.dumps(manifest, sort_keys=True, separators=(",", ":"), allow_nan=False)
        with self._database.tenant_transaction(
            bearer_token=bearer_token, requested_tenant_id=tenant_id, now_ts=now_ts
        ) as (connection, principal):
            self._scope(principal, "research:snapshot:write")
            row = connection.execute(
                """INSERT INTO nexora.dataset_snapshots
                   (tenant_id,dataset_id,as_of_ts,manifest_sha256,manifest)
                   VALUES (%s,%s,%s,%s,%s::jsonb)
                   ON CONFLICT (tenant_id,dataset_id,as_of_ts,manifest_sha256) DO NOTHING
                   RETURNING snapshot_id""",
                (principal.tenant_id, snapshot.dataset_id, snapshot.as_of_ts,
                 snapshot.snapshot_sha256, encoded),
            ).fetchone()
            if row is not None:
                return row[0]
            existing = connection.execute(
                """SELECT snapshot_id, manifest FROM nexora.dataset_snapshots
                   WHERE tenant_id=%s AND dataset_id=%s AND as_of_ts=%s
                     AND manifest_sha256=%s""",
                (principal.tenant_id, snapshot.dataset_id, snapshot.as_of_ts,
                 snapshot.snapshot_sha256),
            ).fetchone()
            if existing is None or existing[1] != manifest:
                raise RuntimeError("snapshot idempotency conflict or manifest mismatch")
            return existing[0]

    def register_run(self, *, run: ResearchRunManifest, snapshot_id: UUID,
                     bearer_token: str, tenant_id: str, now_ts: int) -> UUID:
        if not isinstance(run, ResearchRunManifest) or not run.verify():
            raise ValueError("verified ResearchRunManifest is required")
        if not isinstance(snapshot_id, UUID):
            raise TypeError("snapshot_id must be UUID")
        costs = json.dumps(dict(run.cost_assumptions), sort_keys=True, separators=(",", ":"))
        with self._database.tenant_transaction(
            bearer_token=bearer_token, requested_tenant_id=tenant_id, now_ts=now_ts
        ) as (connection, principal):
            self._scope(principal, "research:register")
            snapshot = connection.execute(
                """SELECT manifest_sha256 FROM nexora.dataset_snapshots
                   WHERE tenant_id=%s AND snapshot_id=%s""",
                (principal.tenant_id, snapshot_id),
            ).fetchone()
            if snapshot is None or snapshot[0].strip() != run.dataset_snapshot_sha256:
                raise ValueError("dataset snapshot does not match the preregistered run")
            row = connection.execute(
                """INSERT INTO nexora.research_experiment_registrations
                   (tenant_id,registration_hash,snapshot_id,code_commit_sha,
                    configuration_sha256,cost_assumptions,registered_by)
                   VALUES (%s,%s,%s,%s,%s,%s::jsonb,%s)
                   ON CONFLICT (tenant_id,registration_hash) DO NOTHING
                   RETURNING experiment_id""",
                (principal.tenant_id, run.registration_sha256, snapshot_id,
                 run.code_commit_sha, run.configuration_sha256, costs, principal.subject),
            ).fetchone()
            if row is not None:
                return row[0]
            existing = connection.execute(
                """SELECT experiment_id,snapshot_id,code_commit_sha,configuration_sha256,
                          cost_assumptions,registered_by
                   FROM nexora.research_experiment_registrations
                   WHERE tenant_id=%s AND registration_hash=%s""",
                (principal.tenant_id, run.registration_sha256),
            ).fetchone()
            expected = (snapshot_id, run.code_commit_sha, run.configuration_sha256,
                        dict(run.cost_assumptions), principal.subject)
            if existing is None or tuple(existing[1:]) != expected:
                raise RuntimeError("research registration hash conflicts with existing evidence")
            return existing[0]

    def record_evaluation(self, *, experiment_id: UUID, kind: str, split: EvaluationSplit,
                          metrics: Mapping[str, object], result_sha256: str,
                          bearer_token: str, tenant_id: str, now_ts: int,
                          reviewer_subject: str | None = None,
                          independently_reproduced: bool = False) -> UUID:
        if not isinstance(experiment_id, UUID) or not isinstance(split, EvaluationSplit):
            raise TypeError("experiment_id and validated EvaluationSplit are required")
        if kind not in {"walk_forward", "out_of_sample", "stress", "replication"}:
            raise ValueError("unsupported evaluation kind")
        if (not isinstance(result_sha256, str) or len(result_sha256) != 64
                or any(c not in "0123456789abcdef" for c in result_sha256)):
            raise ValueError("result_sha256 must be a lowercase SHA-256 digest")
        if not isinstance(metrics, Mapping) or not metrics:
            raise TypeError("metrics must be a non-empty JSON mapping")
        try:
            encoded = json.dumps(metrics, sort_keys=True, separators=(",", ":"), allow_nan=False)
        except (TypeError, ValueError) as exc:
            raise ValueError("metrics must contain canonical JSON values") from exc
        if type(independently_reproduced) is not bool:
            raise TypeError("independently_reproduced must be a strict boolean")
        with self._database.tenant_transaction(
            bearer_token=bearer_token, requested_tenant_id=tenant_id, now_ts=now_ts
        ) as (connection, principal):
            if kind == "replication":
                self._scope(principal, "research:replicate")
                if reviewer_subject != principal.subject or not independently_reproduced:
                    raise PermissionError("independent replication requires the authenticated reviewer attestation")
            else:
                self._scope(principal, "research:evaluate")
                if reviewer_subject is not None or independently_reproduced:
                    raise ValueError("reviewer attestation is only valid for replication evaluations")
            registration = connection.execute(
                """SELECT registered_by FROM nexora.research_experiment_registrations
                   WHERE tenant_id=%s AND experiment_id=%s""",
                (principal.tenant_id, experiment_id),
            ).fetchone()
            if registration is None:
                raise ValueError("research experiment not found for tenant")
            if kind == "replication" and registration[0] == principal.subject:
                raise PermissionError("experiment author cannot independently replicate their own work")
            row = connection.execute(
                """INSERT INTO nexora.research_experiment_evaluations
                   (tenant_id,experiment_id,evaluation_kind,split_number,train_start_ts,
                    train_end_ts,test_start_ts,test_end_ts,embargo_seconds,metrics,
                    result_sha256,reviewer_subject,independently_reproduced)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s,%s,%s)
                   RETURNING evaluation_id""",
                (principal.tenant_id, experiment_id, kind, split.split_number,
                 split.train_start_ts, split.train_end_ts, split.test_start_ts,
                 split.test_end_ts, split.embargo_seconds, encoded, result_sha256,
                 reviewer_subject, independently_reproduced),
            ).fetchone()
            return row[0]
