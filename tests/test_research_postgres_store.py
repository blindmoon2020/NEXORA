from __future__ import annotations

from contextlib import contextmanager
from types import SimpleNamespace
from uuid import uuid4

import pytest

from nexora.research.experiment import ResearchRunManifest
from nexora.research.point_in_time import PITObservation, build_dataset_snapshot
from nexora.research.postgres_store import EvaluationSplit, PostgresResearchStore
from nexora.storage.postgres import PostgresTenantDatabase


class Cursor:
    def __init__(self, row):
        self.row = row

    def fetchone(self):
        return self.row


class FakeConnection:
    def __init__(self, snapshot_id, experiment_id, evaluation_id, snapshot_hash):
        self.snapshot_id = snapshot_id
        self.experiment_id = experiment_id
        self.evaluation_id = evaluation_id
        self.snapshot_hash = snapshot_hash
        self.calls = []

    def execute(self, query, params=()):
        self.calls.append((query, params))
        if "INSERT INTO nexora.dataset_snapshots" in query:
            return Cursor((self.snapshot_id,))
        if "SELECT manifest_sha256" in query:
            return Cursor((self.snapshot_hash,))
        if "INSERT INTO nexora.research_experiment_registrations" in query:
            return Cursor((self.experiment_id,))
        if "SELECT registered_by" in query:
            return Cursor(("author",))
        if "INSERT INTO nexora.research_experiment_evaluations" in query:
            return Cursor((self.evaluation_id,))
        raise AssertionError(f"unexpected SQL: {query}")


class FakeDatabase(PostgresTenantDatabase):
    def __init__(self, connection, scopes, subject="reviewer"):
        self.connection = connection
        self.principal = SimpleNamespace(tenant_id="tenant-a", subject=subject,
                                         scopes=frozenset(scopes))

    @contextmanager
    def tenant_transaction(self, *, bearer_token, requested_tenant_id, now_ts):
        assert bearer_token == "trusted-token"
        assert requested_tenant_id == "tenant-a"
        yield self.connection, self.principal


def make_snapshot():
    row = PITObservation("obs-1", "EURUSD", "close", 1, 2, 2, "r1", "vendor", 1.1)
    return build_dataset_snapshot("fx-1", (row,), as_of_ts=10)


def make_run(snapshot):
    return ResearchRunManifest.build(
        experiment_id="exp-1", registration_sha256="a" * 64,
        dataset_snapshot_sha256=snapshot.snapshot_sha256,
        code_commit_sha="b" * 40, configuration={"lookback": 20},
        cost_assumptions={"spread_bps": 1.0, "slippage_bps": 2.0},
    )


def test_postgres_research_store_persists_snapshot_registration_and_oos_evaluation():
    snapshot = make_snapshot()
    run = make_run(snapshot)
    snapshot_id, experiment_id, evaluation_id = uuid4(), uuid4(), uuid4()
    connection = FakeConnection(snapshot_id, experiment_id, evaluation_id, snapshot.snapshot_sha256)
    store = PostgresResearchStore(FakeDatabase(
        connection, {"research:snapshot:write", "research:register", "research:evaluate"}
    ))
    assert store.persist_snapshot(snapshot=snapshot, bearer_token="trusted-token",
                                  tenant_id="tenant-a", now_ts=100) == snapshot_id
    assert store.register_run(run=run, snapshot_id=snapshot_id, bearer_token="trusted-token",
                              tenant_id="tenant-a", now_ts=101) == experiment_id
    assert store.record_evaluation(
        experiment_id=experiment_id, kind="out_of_sample",
        split=EvaluationSplit(0, 1, 10, 12, 20, 2), metrics={"net_return": .01},
        result_sha256="c" * 64, bearer_token="trusted-token",
        tenant_id="tenant-a", now_ts=200,
    ) == evaluation_id
    assert len(connection.calls) == 5


def test_postgres_research_store_rejects_non_author_independent_replication():
    snapshot = make_snapshot()
    connection = FakeConnection(uuid4(), uuid4(), uuid4(), snapshot.snapshot_sha256)
    store = PostgresResearchStore(FakeDatabase(connection, {"research:replicate"}, subject="author"))
    with pytest.raises(PermissionError, match="cannot independently replicate"):
        store.record_evaluation(
            experiment_id=uuid4(), kind="replication",
            split=EvaluationSplit(0, 1, 10, 10, 20),
            metrics={"net_return": .01}, result_sha256="d" * 64,
            bearer_token="trusted-token", tenant_id="tenant-a", now_ts=200,
            reviewer_subject="reviewer", independently_reproduced=True,
        )


def test_postgres_research_store_requires_action_specific_scopes():
    snapshot = make_snapshot()
    connection = FakeConnection(uuid4(), uuid4(), uuid4(), snapshot.snapshot_sha256)
    store = PostgresResearchStore(FakeDatabase(connection, {"research:evaluate"}))
    with pytest.raises(PermissionError, match="research:snapshot:write"):
        store.persist_snapshot(snapshot=snapshot, bearer_token="trusted-token",
                               tenant_id="tenant-a", now_ts=100)
