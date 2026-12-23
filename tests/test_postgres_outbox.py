from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import hashlib
from datetime import datetime, timedelta, timezone
import multiprocessing
import os
import json
import math
import subprocess
import time
from pathlib import Path
import uuid
from uuid import uuid4

import pytest

psycopg = pytest.importorskip("psycopg")
from nexora.execution.postgres_outbox import (
    LeaseLost, OutboxConflict, acknowledge, claim, consume_once, enqueue, renew, reject, set_tenant,
)

from nexora.handlers.paper import build_handlers
from nexora.runtime.paper_execution import PostgresOutboxWorker

NOW = datetime.now(timezone.utc)
DSN = os.getenv("NEXORA_TEST_POSTGRES_DSN")
WORKER_DSN = DSN
OPS_DSN = DSN
pytestmark = pytest.mark.skipif(not DSN, reason="NEXORA_TEST_POSTGRES_DSN is not configured")
MIGRATIONS = Path(__file__).parents[1] / "db" / "postgresql"


@pytest.fixture(scope="module", autouse=True)
def schema():
    with psycopg.connect(DSN, autocommit=True) as conn:
        for migration_file in sorted(MIGRATIONS.glob("*.sql")):
            conn.execute(migration_file.read_text(encoding="utf-8"))
        conn.execute(Path("ops/staging/free/worker-roles.sql").read_text(encoding="utf-8"))
        conn.execute("""
            DO $test_roles$
            BEGIN
                IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='nexora_worker_ci') THEN
                    CREATE ROLE nexora_worker_ci LOGIN PASSWORD 'nexora-worker-ci-only'
                        NOSUPERUSER NOBYPASSRLS NOINHERIT NOCREATEDB NOCREATEROLE NOREPLICATION;
                ELSE
                    ALTER ROLE nexora_worker_ci LOGIN PASSWORD 'nexora-worker-ci-only'
                        NOSUPERUSER NOBYPASSRLS NOINHERIT NOCREATEDB NOCREATEROLE NOREPLICATION;
                END IF;
                IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='nexora_operations_ci') THEN
                    CREATE ROLE nexora_operations_ci LOGIN PASSWORD 'nexora-operations-ci-only'
                        NOSUPERUSER NOBYPASSRLS NOINHERIT NOCREATEDB NOCREATEROLE NOREPLICATION;
                ELSE
                    ALTER ROLE nexora_operations_ci LOGIN PASSWORD 'nexora-operations-ci-only'
                        NOSUPERUSER NOBYPASSRLS NOINHERIT NOCREATEDB NOCREATEROLE NOREPLICATION;
                END IF;
            END
            $test_roles$
        """)
        conn.execute("GRANT nexora_runtime TO nexora_worker_ci")
        conn.execute("GRANT nexora_operations_runtime TO nexora_operations_ci")
        from psycopg.conninfo import make_conninfo
        global WORKER_DSN, OPS_DSN
        WORKER_DSN = make_conninfo(DSN, user="nexora_worker_ci", password="nexora-worker-ci-only")
        OPS_DSN = make_conninfo(DSN, user="nexora_operations_ci", password="nexora-operations-ci-only")
        context_env_keys = (
            "NEXORA_TENANT_CONTEXT_HMAC_KEY_HEX",
            "NEXORA_TENANT_CONTEXT_KEY_ID",
            "NEXORA_TENANT_CONTEXT_SUBJECT_ID",
        )
        previous_context_env = {key: os.environ.get(key) for key in context_env_keys}
        test_context_key = bytes.fromhex("33" * 32)
        conn.execute("""
            CREATE OR REPLACE FUNCTION public.nexora_outbox_test_provision_key()
            RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
            SET search_path=pg_catalog,nexora_private
            AS $test$
            BEGIN
              INSERT INTO nexora_private.tenant_context_keys
                  (key_id,tenant_id,secret,active,revoked_at)
              VALUES ('outbox-test-v1',NEW.tenant_id,public.digest(decode(repeat('33',32),'hex') || convert_to(NEW.tenant_id::text,'UTF8'),'sha256'),true,NULL)
              ON CONFLICT (key_id,tenant_id) DO UPDATE
                 SET secret=EXCLUDED.secret,active=true,revoked_at=NULL;
              RETURN NEW;
            END
            $test$;
            DROP TRIGGER IF EXISTS nexora_outbox_test_key ON nexora.tenants;
            CREATE TRIGGER nexora_outbox_test_key AFTER INSERT ON nexora.tenants
            FOR EACH ROW EXECUTE FUNCTION public.nexora_outbox_test_provision_key();
        """)
        os.environ["NEXORA_TENANT_CONTEXT_HMAC_KEY_HEX"] = test_context_key.hex()
        os.environ["NEXORA_TENANT_CONTEXT_KEY_ID"] = "outbox-test-v1"
        os.environ["NEXORA_TENANT_CONTEXT_SUBJECT_ID"] = "outbox-test-service"
        conn.execute("""
            CREATE TABLE IF NOT EXISTS nexora.outbox_consumer_probe (
                tenant_id uuid NOT NULL,
                event_id text NOT NULL,
                applied_count integer NOT NULL,
                PRIMARY KEY (tenant_id,event_id)
            )
        """)
        conn.execute("ALTER TABLE nexora.outbox_consumer_probe ENABLE ROW LEVEL SECURITY")
        conn.execute("ALTER TABLE nexora.outbox_consumer_probe FORCE ROW LEVEL SECURITY")
        conn.execute("DROP POLICY IF EXISTS tenant_isolation ON nexora.outbox_consumer_probe")
        conn.execute("""
            CREATE POLICY tenant_isolation ON nexora.outbox_consumer_probe
            USING (tenant_id = NULLIF(nexora_private.current_tenant_id(),'')::uuid)
            WITH CHECK (tenant_id = NULLIF(nexora_private.current_tenant_id(),'')::uuid)
        """)
        conn.execute("GRANT SELECT,INSERT,UPDATE ON nexora.outbox_consumer_probe TO nexora_runtime")
        conn.execute("TRUNCATE nexora.outbox_inbox,nexora.outbox_consumer_probe,nexora.outbox_audit,nexora.outbox_quarantine,nexora.transactional_outbox")
    yield
    with psycopg.connect(DSN, autocommit=True) as conn:
        conn.execute("TRUNCATE nexora.outbox_inbox,nexora.outbox_consumer_probe,nexora.outbox_audit,nexora.outbox_quarantine,nexora.transactional_outbox")
    for key, value in previous_context_env.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value


def db():
    conn = psycopg.connect(WORKER_DSN)
    conn.execute("SET ROLE nexora_runtime")
    # SET ROLE starts an implicit transaction in psycopg. Commit it so each
    # subsequent conn.transaction() is a real top-level transaction with a
    # fresh xid8-bound tenant context, not a nested savepoint.
    conn.commit()
    return conn


def db_ops():
    conn = psycopg.connect(OPS_DSN)
    conn.execute("SET ROLE nexora_operations_runtime")
    conn.commit()
    return conn


@pytest.mark.parametrize(
    ("connect", "login_role", "runtime_role"),
    [
        (db, "nexora_worker_ci", "nexora_runtime"),
        (db_ops, "nexora_operations_ci", "nexora_operations_runtime"),
    ],
)
def test_worker_and_operations_logins_cannot_assume_security_owner_identity(
    connect, login_role, runtime_role,
):
    with connect() as connection:
        with connection.transaction():
            assert connection.execute(
                "SELECT session_user,current_user"
            ).fetchone() == (login_role, runtime_role)
            for index, statement in enumerate((
                "SET LOCAL ROLE nexora_security_owner",
                "SET SESSION AUTHORIZATION nexora_security_owner",
            )):
                savepoint = f"identity_escalation_{index}"
                connection.execute(f"SAVEPOINT {savepoint}")
                with pytest.raises(psycopg.errors.InsufficientPrivilege):
                    connection.execute(statement)
                connection.execute(f"ROLLBACK TO SAVEPOINT {savepoint}")
                connection.execute(f"RELEASE SAVEPOINT {savepoint}")


def now():
    return datetime.now(timezone.utc)


def tenant():
    tenant_id = str(uuid.uuid4())
    with psycopg.connect(DSN, autocommit=True) as conn:
        conn.execute(
            """INSERT INTO nexora.tenants
               (tenant_id,tenant_key,display_name,territory_code)
               VALUES (%s,%s,%s,'DE')""",
            (tenant_id, f"outbox-{tenant_id}", "Outbox Integration Tenant"),
        )
        # Explicit test provisioning keeps this helper independent of trigger state.
        conn.execute(
            """INSERT INTO nexora_private.tenant_context_keys
               (key_id,tenant_id,secret,active,revoked_at)
               VALUES ('outbox-test-v1',%s,%s,true,NULL)
               ON CONFLICT (key_id,tenant_id) DO UPDATE
               SET secret=EXCLUDED.secret,active=true,revoked_at=NULL""",
            (tenant_id, hashlib.sha256(bytes.fromhex("33" * 32) + tenant_id.encode("utf-8")).digest()),
        )
    return tenant_id


def _crash_worker_after_lease(dsn, tenant_id, event_id, claimed_at, pipe):
    # Commit the lease, notify the parent, then terminate without closing the DB connection.
    conn = psycopg.connect(dsn)
    conn.execute("SET ROLE nexora_runtime")
    conn.commit()
    with conn.transaction():
        leases = claim(conn, tenant_id=tenant_id, worker_id="crashed-worker",
                       now=claimed_at, lease_seconds=5, limit=1)
    if not leases or leases[0].event_id != event_id:
        pipe.send(None)
        os._exit(24)
    pipe.send(leases[0])
    os._exit(23)


def test_enqueue_is_atomic_and_idempotent_with_conflict_detection():
    t, event = tenant(), "evt-" + uuid.uuid4().hex
    with db() as conn:
        with conn.transaction():
            conn.execute("CREATE TEMP TABLE domain_write_probe (tenant_id text NOT NULL, event_id text NOT NULL)")
            conn.execute("INSERT INTO domain_write_probe VALUES (%s,%s)", (t,event))
            assert enqueue(conn, tenant_id=t, event_id=event, topic="paper.fill", payload={"fill_id":"f-1"}, occurred_at=now())
        with conn.transaction():
            assert not enqueue(conn, tenant_id=t, event_id=event, topic="paper.fill", payload={"fill_id":"f-1"}, occurred_at=now())
        with conn.transaction():
            with pytest.raises(OutboxConflict):
                enqueue(conn, tenant_id=t, event_id=event, topic="paper.fill", payload={"fill_id":"different"}, occurred_at=now())


def test_independent_connections_claim_distinct_events():
    t=tenant()
    with db() as conn:
        with conn.transaction():
            for i in range(12):
                enqueue(conn,tenant_id=t,event_id=f"{t}-{i}",topic="paper.fill",payload={"i":i},occurred_at=now())
    from threading import Barrier
    barrier=Barrier(2)
    def worker(name):
        with db() as conn:
            barrier.wait(timeout=10)
            with conn.transaction():
                return claim(conn,tenant_id=t,worker_id=name,now=now(),limit=6)
    with ThreadPoolExecutor(max_workers=2) as pool:
        a,b=list(pool.map(worker,("worker-a","worker-b")))
    ids=[x.event_id for x in a+b]
    assert len(ids)==12
    assert len(set(ids))==12


def test_expired_worker_lease_is_reclaimed_after_restart_and_old_worker_cannot_ack():
    t=tenant(); event="evt-"+uuid.uuid4().hex; start=now()
    with db() as conn:
        with conn.transaction():
            enqueue(conn,tenant_id=t,event_id=event,topic="paper.fill",payload={"n":1},occurred_at=start)
    context=multiprocessing.get_context("spawn")
    parent_pipe,child_pipe=context.Pipe(duplex=False)
    process=context.Process(
        target=_crash_worker_after_lease,
        args=(WORKER_DSN,t,event,start+timedelta(seconds=1),child_pipe),
    )
    process.start()
    child_pipe.close()
    first=parent_pipe.recv()
    process.join(timeout=15)
    parent_pipe.close()
    assert process.exitcode==23
    assert first is not None
    # The worker process exited abruptly after its lease transaction committed.
    restarted=start+timedelta(seconds=7)
    with db() as conn:
        with conn.transaction():
            second=claim(conn,tenant_id=t,worker_id="recovery-worker",now=restarted,lease_seconds=10,limit=1)[0]
    assert second.event_id==first.event_id
    assert second.lease_token!=first.lease_token
    with db() as conn:
        with conn.transaction():
            with pytest.raises(LeaseLost):
                acknowledge(conn,first,now=restarted+timedelta(seconds=1))
    with db() as conn:
        with conn.transaction():
            acknowledge(conn,second,now=restarted+timedelta(seconds=1))


def test_lease_renewal_expiry_and_audit_immutability():
    t=tenant(); event="evt-"+uuid.uuid4().hex; start=now()
    with db() as conn:
        with conn.transaction():
            enqueue(conn,tenant_id=t,event_id=event,topic="paper.fill",payload={"n":2},occurred_at=start)
    with db() as conn:
        with conn.transaction():
            lease=claim(conn,tenant_id=t,worker_id="worker",now=start+timedelta(seconds=1),lease_seconds=5,limit=1)[0]
            renewed=renew(conn,lease,now=start+timedelta(seconds=3),lease_seconds=20)
            assert renewed>lease.lease_until
    with db() as conn:
        with conn.transaction():
            acknowledge(conn,lease,now=start+timedelta(seconds=4))
    with db() as conn:
        with conn.transaction():
            set_tenant(conn,t)
        with pytest.raises(psycopg.Error):
            with conn.transaction():
                conn.execute("UPDATE nexora.outbox_audit SET action='dead'")


def test_rls_hides_other_tenants_and_prevents_cross_tenant_write():
    tenant_a, tenant_b = tenant(), tenant()
    event_a, event_b = "evt-"+uuid.uuid4().hex, "evt-"+uuid.uuid4().hex
    with db() as conn:
        with conn.transaction():
            enqueue(conn,tenant_id=tenant_a,event_id=event_a,topic="risk.changed",payload={"tenant": "a"},occurred_at=now())
        with conn.transaction():
            enqueue(conn,tenant_id=tenant_b,event_id=event_b,topic="risk.changed",payload={"tenant": "b"},occurred_at=now())
        with conn.transaction():
            set_tenant(conn,tenant_a)
            visible=conn.execute("SELECT event_id FROM nexora.transactional_outbox").fetchall()
            assert [r[0] for r in visible]==[event_a]
            assert conn.execute("SELECT COUNT(*) FROM nexora.outbox_audit").fetchone()[0]==0
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute(
                    """INSERT INTO nexora.transactional_outbox
                       (tenant_id,event_id,topic,payload,payload_sha256,occurred_at,state)
                       VALUES (%s,%s,'risk.changed','{}'::jsonb,%s,%s,'pending')""",
                    (tenant_b,"cross-tenant-"+uuid.uuid4().hex,"0"*64,now()),
                )


def test_outbox_insert_rolls_back_with_domain_transaction():
    t=tenant(); event="evt-"+uuid.uuid4().hex
    with db() as conn:
        with pytest.raises(RuntimeError):
            with conn.transaction():
                conn.execute("CREATE TEMP TABLE IF NOT EXISTS domain_rollback_probe (event_id text)")
                conn.execute("INSERT INTO domain_rollback_probe VALUES (%s)",(event,))
                enqueue(conn,tenant_id=t,event_id=event,topic="paper.fill",payload={"id":event},occurred_at=now())
                raise RuntimeError("injected failure before transaction commit")
    with db() as conn:
        with conn.transaction():
            set_tenant(conn,t)
            assert conn.execute("SELECT COUNT(*) FROM nexora.transactional_outbox WHERE event_id=%s",(event,)).fetchone()[0]==0


def test_audit_hash_chain_links_actions_and_is_append_only():
    t=tenant(); event="evt-"+uuid.uuid4().hex; start=now()
    with db() as conn:
        with conn.transaction():
            enqueue(conn,tenant_id=t,event_id=event,topic="risk.changed",payload={"id":event},occurred_at=start)
    with db() as conn:
        with conn.transaction():
            lease=claim(conn,tenant_id=t,worker_id="chain-worker",now=start+timedelta(seconds=1),limit=1)[0]
            acknowledge(conn,lease,now=start+timedelta(seconds=2))
    with db() as conn:
        with conn.transaction():
            set_tenant(conn,t)
            rows=conn.execute(
                """SELECT tenant_id,event_id,action,worker_id,lease_token::text,
                          payload_sha256,previous_hash,entry_hash,recorded_at,
                          hash_version,actor_principal
                   FROM nexora.outbox_audit WHERE tenant_id=%s ORDER BY audit_id""",(t,)
            ).fetchall()
            assert [row[2] for row in rows] == ["claimed", "delivered"]
            assert [row[10] for row in rows] == ["nexora_worker_ci", "nexora_worker_ci"]
            assert rows[0][6].strip()=="0"*64
            from nexora.security.restore_verification import _audit_hash_v2
            previous = "0" * 64
            for row in rows:
                assert row[6].strip() == previous
                assert row[9] == 2
                calculated = _audit_hash_v2(
                    tenant_id=str(row[0]), event_id=row[1], action=row[2],
                    worker_id=row[3], lease_token=row[4], payload_sha256=row[5],
                    evidence_sha256=None, actor_principal=row[10],
                    recorded_at=row[8], previous_hash=row[6],
                )
                assert calculated == row[7].strip()
                previous = row[7].strip()
            with pytest.raises(psycopg.Error):
                with conn.transaction():
                    conn.execute("UPDATE nexora.outbox_audit SET action='dead' WHERE tenant_id=%s",(t,))


def test_retry_and_dead_letter_transitions_are_bounded():
    t=tenant(); event="evt-"+uuid.uuid4().hex; start=now()
    with db() as conn:
        with conn.transaction():
            enqueue(conn,tenant_id=t,event_id=event,topic="paper.fill",payload={"retry":True},occurred_at=start)
    with db() as conn:
        with conn.transaction():
            first=claim(conn,tenant_id=t,worker_id="retry-worker",now=start+timedelta(seconds=1),limit=1)[0]
            assert reject(conn,first,now=start+timedelta(seconds=1),retry_at=start+timedelta(seconds=5),max_attempts=2)=="pending"
    with db() as conn:
        with conn.transaction():
            second=claim(conn,tenant_id=t,worker_id="retry-worker",now=start+timedelta(seconds=6),limit=1)[0]
            assert second.attempts==2
            assert reject(conn,second,now=start+timedelta(seconds=7),retry_at=start+timedelta(seconds=8),max_attempts=2)=="dead"
    with db() as conn:
        with conn.transaction():
            assert claim(conn,tenant_id=t,worker_id="late-worker",now=start+timedelta(seconds=10),limit=1)==[]



def test_consumer_inbox_makes_crash_before_ack_replay_idempotent():
    t = tenant()
    event = "consumer-" + uuid.uuid4().hex
    start = now()
    with db() as conn:
        with conn.transaction():
            enqueue(conn, tenant_id=t, event_id=event, topic="paper.fill.recorded",
                    payload={"fill_id": event, "quantity": "1"}, occurred_at=start)

    with db() as conn:
        with conn.transaction():            first_lease = claim(conn, tenant_id=t, worker_id="consumer-worker-1",
                                now=start + timedelta(seconds=1), lease_seconds=5, limit=1)[0]

    def handler(connection, payload):
        connection.execute(
            """INSERT INTO nexora.outbox_consumer_probe(tenant_id,event_id,applied_count)
               VALUES (%s,%s,1)
               ON CONFLICT (tenant_id,event_id)
               DO UPDATE SET applied_count=nexora.outbox_consumer_probe.applied_count+1""",
            (t, payload["fill_id"]),
        )
        return {"applied": True, "fill_id": payload["fill_id"]}

    with db() as conn:
        with conn.transaction():
            applied, result = consume_once(
                conn, first_lease, consumer_name="paper-accounting",
                now=start + timedelta(seconds=2), handler=handler,
            )
    assert applied is True
    assert result["applied"] is True

    # Simulate the worker dying after its database side effect/inbox commit but
    # before it acknowledges the outbox lease. A new worker reclaims the event.
    restarted = start + timedelta(seconds=7)
    with db() as conn:
        with conn.transaction():
            second_lease = claim(conn, tenant_id=t, worker_id="consumer-worker-2",
                                 now=restarted, lease_seconds=10, limit=1)[0]
    with db() as conn:
        with conn.transaction():
            applied_again, replay_result = consume_once(
                conn, second_lease, consumer_name="paper-accounting",
                now=restarted + timedelta(seconds=1), handler=handler,
            )
            acknowledge(conn, second_lease, now=restarted + timedelta(seconds=2))
    assert applied_again is False
    assert replay_result == result

    with db() as conn:
        with conn.transaction():
            set_tenant(conn, t)
            count = conn.execute(
                "SELECT applied_count FROM nexora.outbox_consumer_probe WHERE tenant_id=%s AND event_id=%s",
                (t, event),
            ).fetchone()[0]
            assert count == 1


def test_supervised_outbox_worker_applies_db_local_effect_once_and_acknowledges():
    from nexora.runtime.paper_execution import PostgresOutboxWorker

    t = tenant()
    event = "evt-" + uuid.uuid4().hex
    start = now()
    with db() as conn:
        with conn.transaction():
            enqueue(conn, tenant_id=t, event_id=event, topic="paper.fill.recorded",
                    payload={"tenant_id": t, "event_id": event}, occurred_at=start)

    def apply_fill_probe(connection, payload):
        connection.execute(
            """INSERT INTO nexora.outbox_consumer_probe
               (tenant_id,event_id,applied_count) VALUES (%s,%s,1)
               ON CONFLICT (tenant_id,event_id) DO UPDATE
               SET applied_count=nexora.outbox_consumer_probe.applied_count+1""",
            (payload["tenant_id"], payload["event_id"]),
        )
        return {"applied": True}

    worker = PostgresOutboxWorker(
        connect=db, worker_id="phase7-test-worker", consumer_name="paper-fill-probe",
        handlers={"paper.fill.recorded": apply_fill_probe},
        lease_seconds=30, max_attempts=3, retry_delay_seconds=1,
    )
    result = worker.run_once(tenant_id=t, now=start + timedelta(seconds=1), limit=5)
    assert result.failure_types == ()
    assert (result.claimed, result.delivered, result.retried, result.dead_lettered) == (1, 1, 0, 0)

    with db() as conn:
        with conn.transaction():
            set_tenant(conn, t)
            assert conn.execute(
                "SELECT applied_count FROM nexora.outbox_consumer_probe WHERE tenant_id=%s AND event_id=%s",
                (t, event),
            ).fetchone() == (1,)
            assert conn.execute(
                "SELECT state FROM nexora.transactional_outbox WHERE tenant_id=%s AND event_id=%s",
                (t, event),
            ).fetchone() == ("delivered",)

    # Re-polling cannot repeat the database-local side effect.
    again = worker.run_once(tenant_id=t, now=start + timedelta(seconds=2), limit=5)
    assert again.claimed == 0
    with db() as conn:
        with conn.transaction():
            set_tenant(conn, t)
            assert conn.execute(
                "SELECT applied_count FROM nexora.outbox_consumer_probe WHERE tenant_id=%s AND event_id=%s",
                (t, event),
            ).fetchone() == (1,)


def test_supervised_outbox_worker_rolls_back_handler_failure_and_releases_for_retry():
    from nexora.runtime.paper_execution import PostgresOutboxWorker

    t = tenant()
    event = "evt-" + uuid.uuid4().hex
    start = now()
    with db() as conn:
        with conn.transaction():
            enqueue(conn, tenant_id=t, event_id=event, topic="paper.fill.recorded",
                    payload={"tenant_id": t, "event_id": event}, occurred_at=start)

    def fail_after_write(connection, payload):
        connection.execute(
            """INSERT INTO nexora.outbox_consumer_probe
               (tenant_id,event_id,applied_count) VALUES (%s,%s,1)""",
            (payload["tenant_id"], payload["event_id"]),
        )
        raise RuntimeError("injected handler crash")

    worker = PostgresOutboxWorker(
        connect=db, worker_id="phase7-failing-worker", consumer_name="paper-fill-failure",
        handlers={"paper.fill.recorded": fail_after_write},
        lease_seconds=30, max_attempts=3, retry_delay_seconds=1,
    )
    result = worker.run_once(tenant_id=t, now=start + timedelta(seconds=1), limit=5)
    assert (result.claimed, result.delivered, result.retried, result.dead_lettered) == (1, 0, 1, 0)
    with db() as conn:
        with conn.transaction():
            set_tenant(conn, t)
            assert conn.execute(
                "SELECT count(*) FROM nexora.outbox_consumer_probe WHERE tenant_id=%s AND event_id=%s",
                (t, event),
            ).fetchone() == (0,)
            assert conn.execute(
                "SELECT state FROM nexora.transactional_outbox WHERE tenant_id=%s AND event_id=%s",
                (t, event),
            ).fetchone() == ("pending",)


def _crash_during_consumer_transaction(dsn, lease, tenant_id, event_id, pipe):
    """Write inside consume_once, signal parent, then block until SIGKILL."""
    import psycopg as child_psycopg

    conn = child_psycopg.connect(dsn)
    conn.execute("SET ROLE nexora_runtime")
    conn.commit()

    def handler(connection, payload):
        connection.execute(
            """INSERT INTO nexora.outbox_consumer_probe(tenant_id,event_id,applied_count)
               VALUES (%s,%s,1)""",
            (tenant_id, payload["event_id"]),
        )
        pipe.send("write_is_uncommitted")
        pipe.recv()
        return {"applied": True}

    with conn.transaction():
        consume_once(
            conn, lease, consumer_name="phase2-hard-crash",
            now=lease.lease_until - timedelta(seconds=4), handler=handler,
        )
    os._exit(32)


def _crash_after_consumer_commit_before_ack(dsn, lease, tenant_id, pipe):
    """Commit consumer effect+inbox, then die before outbox acknowledgement."""
    import psycopg as child_psycopg

    conn = child_psycopg.connect(dsn)
    conn.execute("SET ROLE nexora_runtime")
    conn.commit()

    def handler(connection, payload):
        connection.execute(
            """INSERT INTO nexora.outbox_consumer_probe(tenant_id,event_id,applied_count)
               VALUES (%s,%s,1)
               ON CONFLICT (tenant_id,event_id)
               DO UPDATE SET applied_count=nexora.outbox_consumer_probe.applied_count+1""",
            (tenant_id, payload["event_id"]),
        )
        return {"applied": True}

    with conn.transaction():
        consume_once(
            conn, lease, consumer_name="phase2-commit-before-ack",
            now=lease.lease_until - timedelta(seconds=4), handler=handler,
        )
    pipe.send("consumer_transaction_committed")
    os._exit(33)


def test_sigkill_during_postgres_consumer_transaction_rolls_back_and_worker_recovers():
    """A real process death must roll back uncommitted DB effects before lease recovery."""
    t = tenant()
    event = "hard-crash-" + uuid.uuid4().hex
    start = now()
    with db() as conn:
        with conn.transaction():
            enqueue(conn, tenant_id=t, event_id=event, topic="paper.fill.recorded",
                    payload={"event_id": event}, occurred_at=start)
    with db() as conn:
        with conn.transaction():
            lease = claim(conn, tenant_id=t, worker_id="pre-crash-worker",
                          now=start + timedelta(seconds=1), lease_seconds=5, limit=1)[0]

    context = multiprocessing.get_context("spawn")
    parent_pipe, child_pipe = context.Pipe(duplex=True)
    process = context.Process(
        target=_crash_during_consumer_transaction,
        args=(WORKER_DSN, lease, t, event, child_pipe),
    )
    process.start()
    child_pipe.close()
    assert parent_pipe.recv() == "write_is_uncommitted"
    process.kill()
    process.join(timeout=15)
    parent_pipe.close()
    assert process.exitcode == -9

    with db() as conn:
        with conn.transaction():
            set_tenant(conn, t)
            assert conn.execute(
                "SELECT count(*) FROM nexora.outbox_consumer_probe WHERE tenant_id=%s AND event_id=%s",
                (t, event),
            ).fetchone() == (0,)
            assert conn.execute(
                "SELECT count(*) FROM nexora.outbox_inbox WHERE tenant_id=%s AND consumer_name=%s AND event_id=%s",
                (t, "phase2-hard-crash", event),
            ).fetchone() == (0,)

    restarted = start + timedelta(seconds=7)
    with db() as conn:
        with conn.transaction():
            recovered = claim(conn, tenant_id=t, worker_id="restarted-worker",
                              now=restarted, lease_seconds=10, limit=1)[0]
    assert recovered.event_id == event
    assert recovered.lease_token != lease.lease_token

    def apply_after_restart(connection, payload):
        connection.execute(
            """INSERT INTO nexora.outbox_consumer_probe(tenant_id,event_id,applied_count)
               VALUES (%s,%s,1)""",
            (t, payload["event_id"]),
        )
        return {"applied": True}

    with db() as conn:
        with conn.transaction():
            applied, _ = consume_once(
                conn, recovered, consumer_name="phase2-hard-crash",
                now=restarted + timedelta(seconds=1), handler=apply_after_restart,
            )
            acknowledge(conn, recovered, now=restarted + timedelta(seconds=2))
    assert applied is True
    with db() as conn:
        with conn.transaction():
            set_tenant(conn, t)
            assert conn.execute(
                "SELECT applied_count FROM nexora.outbox_consumer_probe WHERE tenant_id=%s AND event_id=%s",
                (t, event),
            ).fetchone() == (1,)
            assert conn.execute(
                "SELECT state FROM nexora.transactional_outbox WHERE tenant_id=%s AND event_id=%s",
                (t, event),
            ).fetchone() == ("delivered",)


def test_sigkill_after_consumer_commit_before_ack_replays_without_duplicate_effect():
    """A real worker death after DB commit but before ack must use inbox idempotency."""
    t = tenant()
    event = "commit-before-ack-" + uuid.uuid4().hex
    start = now()
    with db() as conn:
        with conn.transaction():
            enqueue(conn, tenant_id=t, event_id=event, topic="paper.fill.recorded",
                    payload={"event_id": event}, occurred_at=start)
    with db() as conn:
        with conn.transaction():
            lease = claim(conn, tenant_id=t, worker_id="commit-worker",
                          now=start + timedelta(seconds=1), lease_seconds=5, limit=1)[0]

    context = multiprocessing.get_context("spawn")
    parent_pipe, child_pipe = context.Pipe(duplex=False)
    process = context.Process(
        target=_crash_after_consumer_commit_before_ack,
        args=(WORKER_DSN, lease, t, child_pipe),
    )
    process.start()
    child_pipe.close()
    assert parent_pipe.recv() == "consumer_transaction_committed"
    process.join(timeout=15)
    parent_pipe.close()
    assert process.exitcode == 33

    restarted = start + timedelta(seconds=7)
    with db() as conn:
        with conn.transaction():
            recovered = claim(conn, tenant_id=t, worker_id="post-commit-recovery",
                              now=restarted, lease_seconds=10, limit=1)[0]
    assert recovered.event_id == event
    assert recovered.lease_token != lease.lease_token

    def must_not_run_again(connection, payload):
        raise AssertionError("inbox replay must suppress the duplicate database side effect")

    with db() as conn:
        with conn.transaction():
            applied, result = consume_once(
                conn, recovered, consumer_name="phase2-commit-before-ack",
                now=restarted + timedelta(seconds=1), handler=must_not_run_again,
            )
            acknowledge(conn, recovered, now=restarted + timedelta(seconds=2))
    assert applied is False
    assert result == {"applied": True}

    with db() as conn:
        with conn.transaction():
            set_tenant(conn, t)
            assert conn.execute(
                "SELECT applied_count FROM nexora.outbox_consumer_probe WHERE tenant_id=%s AND event_id=%s",
                (t, event),
            ).fetchone() == (1,)
            assert conn.execute(
                "SELECT state FROM nexora.transactional_outbox WHERE tenant_id=%s AND event_id=%s",
                (t, event),
            ).fetchone() == ("delivered",)


def _crash_during_ack_transaction(dsn, lease, pipe):
    """Perform acknowledgement SQL, then block before PostgreSQL COMMIT."""
    import psycopg as child_psycopg

    conn = child_psycopg.connect(dsn)
    conn.execute("SET ROLE nexora_runtime")
    conn.commit()
    with conn.transaction():
        acknowledge(conn, lease, now=lease.lease_until - timedelta(seconds=1))
        pipe.send("ack_sql_executed_uncommitted")
        pipe.recv()
    os._exit(34)


def _crash_after_outbox_enqueue_before_commit(dsn, tenant_id, event_id, occurred_at, pipe):
    """Insert an outbox event in an open transaction and wait for forced process death."""
    import psycopg as child_psycopg

    conn = child_psycopg.connect(dsn)
    conn.execute("SET ROLE nexora_runtime")
    conn.commit()
    with conn.transaction():
        enqueue(
            conn, tenant_id=tenant_id, event_id=event_id, topic="phase2.crash.probe",
            payload={"event_id": event_id}, occurred_at=occurred_at,
        )
        pipe.send("outbox_insert_uncommitted")
        pipe.recv()
    os._exit(35)


def test_sigkill_after_ack_sql_before_commit_rolls_back_ack_and_audit_then_recovers():
    """A crash between ack SQL and commit must not create a false durable acknowledgement."""
    t = tenant()
    event = "ack-crash-" + uuid.uuid4().hex
    start = now()
    with db() as conn:
        with conn.transaction():
            enqueue(conn, tenant_id=t, event_id=event, topic="paper.fill.recorded",
                    payload={"event_id": event}, occurred_at=start)
    with db() as conn:
        with conn.transaction():
            lease = claim(conn, tenant_id=t, worker_id="ack-crash-worker",
                          now=start + timedelta(seconds=1), lease_seconds=5, limit=1)[0]

    context = multiprocessing.get_context("spawn")
    parent_pipe, child_pipe = context.Pipe(duplex=True)
    process = context.Process(target=_crash_during_ack_transaction, args=(WORKER_DSN, lease, child_pipe))
    process.start()
    child_pipe.close()
    assert parent_pipe.recv() == "ack_sql_executed_uncommitted"
    process.kill()
    process.join(timeout=15)
    parent_pipe.close()
    assert process.exitcode == -9

    with db() as conn:
        with conn.transaction():
            set_tenant(conn, t)
            row = conn.execute(
                "SELECT state, delivered_at FROM nexora.transactional_outbox WHERE tenant_id=%s AND event_id=%s",
                (t, event),
            ).fetchone()
            assert row == ("leased", None)
            assert conn.execute(
                "SELECT count(*) FROM nexora.outbox_audit WHERE tenant_id=%s AND event_id=%s AND action='delivered'",
                (t, event),            ).fetchone() == (0,)

    restarted = start + timedelta(seconds=7)
    with db() as conn:
        with conn.transaction():
            recovered = claim(conn, tenant_id=t, worker_id="ack-recovery-worker",
                              now=restarted, lease_seconds=10, limit=1)[0]
    assert recovered.event_id == event
    assert recovered.lease_token != lease.lease_token
    with db() as conn:
        with conn.transaction():
            acknowledge(conn, recovered, now=restarted + timedelta(seconds=1))
    with db() as conn:
        with conn.transaction():
            set_tenant(conn, t)
            assert conn.execute(
                "SELECT state FROM nexora.transactional_outbox WHERE tenant_id=%s AND event_id=%s",
                (t, event),
            ).fetchone() == ("delivered",)
            assert conn.execute(
                "SELECT count(*) FROM nexora.outbox_audit WHERE tenant_id=%s AND event_id=%s AND action='delivered'",
                (t, event),
            ).fetchone() == (1,)


def test_sigkill_after_outbox_insert_before_commit_leaves_no_visible_event():
    """An uncommitted outbox insert must vanish when its worker process is killed."""
    t = tenant()
    event = "enqueue-crash-" + uuid.uuid4().hex
    occurred_at = now()
    context = multiprocessing.get_context("spawn")
    parent_pipe, child_pipe = context.Pipe(duplex=True)
    process = context.Process(
        target=_crash_after_outbox_enqueue_before_commit,
        args=(WORKER_DSN, t, event, occurred_at, child_pipe),
    )
    process.start()
    child_pipe.close()
    assert parent_pipe.recv() == "outbox_insert_uncommitted"
    process.kill()
    process.join(timeout=15)
    parent_pipe.close()
    assert process.exitcode == -9

    with db() as conn:
        with conn.transaction():
            set_tenant(conn, t)
            assert conn.execute(
                "SELECT count(*) FROM nexora.transactional_outbox WHERE tenant_id=%s AND event_id=%s",
                (t, event),
            ).fetchone() == (0,)
            assert conn.execute(
                "SELECT count(*) FROM nexora.outbox_audit WHERE tenant_id=%s AND event_id=%s",
                (t, event),
            ).fetchone() == (0,)


def test_restore_verifier_accepts_matching_tenant_counts_and_audit_chain():
    from nexora.security.restore_verification import schema_fingerprint, verify_restored_database

    t = tenant()
    event = "restore-verify-" + uuid.uuid4().hex
    start = now()
    with db() as conn:
        with conn.transaction():
            enqueue(conn, tenant_id=t, event_id=event, topic="restore.verify",
                    payload={"tenant_id": t}, occurred_at=start)
        with conn.transaction():
            lease = claim(conn, tenant_id=t, worker_id="restore-verifier",
                          now=start + timedelta(seconds=1), lease_seconds=30, limit=1)[0]
            acknowledge(conn, lease, now=start + timedelta(seconds=2))
        with conn.transaction():
            expected_schema = schema_fingerprint(conn, schema="nexora")
            report = verify_restored_database(
                conn, tenant_id=t,
                expected_table_counts={"transactional_outbox": 1, "outbox_audit": 2},
                expected_schema_sha256=expected_schema,
            )
    assert report.verified is True
    assert report.table_row_counts == {"outbox_audit": 2, "transactional_outbox": 1}
    assert report.audit_entries == 2
    assert report.audit_head_sha256 != "0" * 64
    assert report.issues == ()


def test_restore_verifier_fails_closed_on_count_and_schema_mismatch():
    from nexora.security.restore_verification import verify_restored_database

    t = tenant()
    with db() as conn:
        with conn.transaction():
            report = verify_restored_database(
                conn, tenant_id=t,
                expected_table_counts={"transactional_outbox": 7},
                expected_schema_sha256="0" * 64,
            )
    assert report.verified is False
    assert any("schema fingerprint mismatch" in issue for issue in report.issues)
    assert any("expected 7 rows" in issue for issue in report.issues)


def test_restore_verifier_detects_broken_audit_chain():
    from nexora.security.restore_verification import verify_restored_database

    t = tenant()
    event = "restore-audit-corrupt-" + uuid.uuid4().hex
    start = now()
    with db() as conn:
        with conn.transaction():
            enqueue(conn, tenant_id=t, event_id=event, topic="restore.verify",
                    payload={"tenant_id": t}, occurred_at=start)
    # Simulate a privileged DBA/storage-layer tamper; runtime roles cannot INSERT audit rows.
    with psycopg.connect(DSN) as administrator:
        administrator.execute(
            """INSERT INTO nexora.outbox_audit
               (tenant_id,event_id,action,worker_id,lease_token,payload_sha256,
                previous_hash,entry_hash,recorded_at)
               VALUES (%s,%s,'delivered','forged-worker',%s,%s,%s,%s,%s)""",
            (t, event, str(uuid.uuid4()), "0" * 64, "0" * 64, "0" * 64, start),
        )
    with db() as conn:
        with conn.transaction():
            report = verify_restored_database(
                conn, tenant_id=t, expected_table_counts={"transactional_outbox": 1}
            )
    assert report.verified is False
    assert any("audit entry 1" in issue for issue in report.issues)


def test_restore_verifier_rejects_unsafe_identifiers_and_invalid_expectations():
    from nexora.security.restore_verification import verify_restored_database

    t = tenant()
    with db() as conn:
        with pytest.raises(ValueError, match="safe lowercase PostgreSQL identifier"):
            verify_restored_database(
                conn, tenant_id=t, expected_table_counts={"outbox_audit; DROP TABLE": 0}
            )
        with pytest.raises(ValueError, match="non-negative integer"):
            verify_restored_database(
                conn, tenant_id=t, expected_table_counts={"outbox_audit": True}
            )
        with pytest.raises(ValueError, match="SHA-256"):
            verify_restored_database(
                conn, tenant_id=t, expected_table_counts={},
                expected_audit_head_sha256="not-a-digest",
            )


def test_schema_fingerprint_is_deterministic_and_tracks_schema_ddl():
    from nexora.security.restore_verification import schema_fingerprint

    with psycopg.connect(DSN) as admin:
        before = schema_fingerprint(admin, schema="nexora")
        assert schema_fingerprint(admin, schema="nexora") == before
        admin.execute(
            """CREATE TABLE nexora.restore_fingerprint_probe (
                tenant_id uuid NOT NULL,
                probe_id integer PRIMARY KEY
            )"""
        )
        after_create = schema_fingerprint(admin, schema="nexora")
        assert after_create != before
        admin.execute("DROP TABLE nexora.restore_fingerprint_probe")
        after_drop = schema_fingerprint(admin, schema="nexora")
        assert after_drop == before


def test_schema_fingerprint_is_independent_of_table_select_grants():
    from nexora.security.restore_verification import schema_fingerprint

    with psycopg.connect(DSN) as admin:
        admin_fingerprint = schema_fingerprint(admin, schema="nexora")
    with db() as runtime:
        with runtime.transaction():
            runtime_fingerprint = schema_fingerprint(runtime, schema="nexora")
    assert runtime_fingerprint == admin_fingerprint


def test_tenant_table_digest_detects_content_change_without_count_change():
    from nexora.security.restore_verification import (
        TableDigestExpectation,
        tenant_table_digest,
        verify_restored_database,
    )

    t = tenant()
    event = "row-digest-" + uuid.uuid4().hex
    with db() as conn:
        with conn.transaction():
            set_tenant(conn, t)
            conn.execute(
                """INSERT INTO nexora.outbox_consumer_probe(tenant_id,event_id,applied_count)
                   VALUES (%s,%s,1)""",
                (t, event),
            )
        with conn.transaction():
            set_tenant(conn, t)
            original = tenant_table_digest(
                conn, tenant_id=t, table="outbox_consumer_probe", batch_size=1
            )
            report = verify_restored_database(
                conn, tenant_id=t,
                expected_table_counts={"outbox_consumer_probe": original.row_count},
                expected_table_digests={
                    "outbox_consumer_probe": TableDigestExpectation(
                        row_count=original.row_count, sha256=original.sha256
                    )
                },
            )
        assert report.verified is True
        assert report.table_row_counts["outbox_consumer_probe"] == 1
        assert report.table_sha256["outbox_consumer_probe"] == original.sha256

        with conn.transaction():
            set_tenant(conn, t)
            conn.execute(
                """UPDATE nexora.outbox_consumer_probe SET applied_count=2
                   WHERE tenant_id=%s AND event_id=%s""",
                (t, event),
            )
        with conn.transaction():
            set_tenant(conn, t)
            changed = tenant_table_digest(
                conn, tenant_id=t, table="outbox_consumer_probe", batch_size=1
            )
            mismatch = verify_restored_database(
                conn, tenant_id=t,
                expected_table_counts={"outbox_consumer_probe": original.row_count},
                expected_table_digests={
                    "outbox_consumer_probe": TableDigestExpectation(
                        row_count=original.row_count, sha256=original.sha256
                    )
                },
            )
    assert changed.row_count == original.row_count
    assert changed.sha256 != original.sha256
    assert mismatch.verified is False
    assert any("tenant row digest mismatch" in issue for issue in mismatch.issues)


def test_tenant_table_digest_rejects_tables_without_primary_key():
    from nexora.security.restore_verification import RestoreVerificationError, tenant_table_digest

    t = tenant()
    with db() as conn:
        with conn.transaction():
            conn.execute(
                """CREATE TEMP TABLE restore_digest_no_pk (
                    tenant_id uuid NOT NULL, payload text NOT NULL
                )"""
            )
            conn.execute(
                "INSERT INTO restore_digest_no_pk VALUES (%s, 'value')", (t,)
            )
            temp_schema = conn.execute(
                "SELECT nspname FROM pg_catalog.pg_namespace WHERE oid=pg_catalog.pg_my_temp_schema()"
            ).fetchone()[0]
            with pytest.raises(RestoreVerificationError, match="primary key is required"):
                tenant_table_digest(
                    conn, tenant_id=t, table="restore_digest_no_pk", schema=temp_schema
                )


def test_sequence_state_capture_and_restore_verification_detects_setval_mismatch():
    from nexora.security.restore_verification import (
        capture_sequence_states,
        verify_sequence_states,
    )

    sequence_name = "restore_seq_probe_" + uuid.uuid4().hex
    with psycopg.connect(DSN) as admin:
        admin.execute(
            f'CREATE SEQUENCE nexora."{sequence_name}" START WITH 7 INCREMENT BY 2'
        )
        admin.execute(
            f'GRANT SELECT ON SEQUENCE nexora."{sequence_name}" TO nexora_runtime'
        )
        try:
            admin.execute(
                f'SELECT nextval(\'nexora."{sequence_name}"\'::regclass)'
            )
            expected = capture_sequence_states(admin, schema="nexora")
            admin.commit()  # Make the new sequence visible to the separate runtime connection.
            with db() as runtime:
                with runtime.transaction():
                    matched = verify_sequence_states(
                        runtime, expected_states=expected, schema="nexora"
                    )
            assert matched.verified is True

            admin.execute(
                f"SELECT setval('nexora.\"{sequence_name}\"'::regclass, 19, true)"
            )
            admin.commit()  # Runtime verifier must observe the committed sequence state.
            with db() as runtime:
                with runtime.transaction():
                    mismatch = verify_sequence_states(
                        runtime, expected_states=expected, schema="nexora"
                    )
            assert mismatch.verified is False
            assert any(sequence_name in issue and "mismatch" in issue for issue in mismatch.issues)
        finally:
            admin.execute(f'DROP SEQUENCE IF EXISTS nexora."{sequence_name}"')


def test_restore_verifier_includes_sequence_mismatch_in_fail_closed_report():
    from nexora.security.restore_verification import (
        SequenceState,
        verify_restored_database,
    )

    t = tenant()
    with psycopg.connect(DSN) as admin:
        actual = admin.execute(
            """SELECT c.relname, s.seqstart, s.seqincrement, s.seqmax, s.seqmin,
                      s.seqcache, s.seqcycle
               FROM pg_catalog.pg_sequence s
               JOIN pg_catalog.pg_class c ON c.oid=s.seqrelid
               JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
               WHERE n.nspname='nexora' ORDER BY c.relname LIMIT 1"""
        ).fetchone()
        assert actual is not None
        name, start_value, increment_by, max_value, min_value, cache_size, cycle = actual
        live = admin.execute(
            f'SELECT last_value, is_called FROM nexora."{name}"'
        ).fetchone()
        expected = SequenceState(
            schema="nexora", sequence_name=name,
            last_value=int(live[0]) + 100, is_called=bool(live[1]),
            start_value=int(start_value), increment_by=int(increment_by),
            max_value=int(max_value), min_value=int(min_value),
            cache_size=int(cache_size), cycle=bool(cycle),
        )
    with db() as conn:
        with conn.transaction():
            report = verify_restored_database(
                conn, tenant_id=t, expected_table_counts={},
                expected_sequence_states=(expected,),
            )
    assert report.verified is False
    assert any("sequence state or configuration mismatch" in issue for issue in report.issues)


def test_runtime_role_security_verifier_checks_least_privilege_and_forced_rls():
    from nexora.security.restore_verification import verify_runtime_role_security

    with psycopg.connect(DSN) as admin:
        report = verify_runtime_role_security(
            admin,
            role_name="nexora_runtime",
            schema="nexora",
            tenant_tables=(
                "transactional_outbox", "outbox_inbox",
                "outbox_audit", "outbox_consumer_probe",
            ),
        )
    assert report.verified is True
    assert report.protected_tables == (
        "transactional_outbox", "outbox_inbox",
        "outbox_audit", "outbox_consumer_probe",
    )
    assert dict(report.role_flags) == {
        "superuser": False, "bypassrls": False, "can_login": False,
        "inherit": False, "create_role": False, "create_db": False,
        "replication": False,
    }
    assert report.issues == ()


def test_restored_runtime_role_cannot_read_or_write_another_tenant():
    from psycopg.errors import InsufficientPrivilege

    tenant_a = tenant()
    tenant_b = tenant()
    event_a = "rls-restore-a-" + uuid.uuid4().hex
    event_b = "rls-restore-b-" + uuid.uuid4().hex
    with db() as conn:
        with conn.transaction():
            set_tenant(conn, tenant_a)
            conn.execute(
                """INSERT INTO nexora.outbox_consumer_probe(tenant_id,event_id,applied_count)
                   VALUES (%s,%s,1)""", (tenant_a, event_a)
            )
        with conn.transaction():
            set_tenant(conn, tenant_b)
            conn.execute(
                """INSERT INTO nexora.outbox_consumer_probe(tenant_id,event_id,applied_count)
                   VALUES (%s,%s,1)""", (tenant_b, event_b)
            )
    with db() as conn:
        with conn.transaction():
            set_tenant(conn, tenant_a)
            visible = conn.execute(
                "SELECT tenant_id,event_id FROM nexora.outbox_consumer_probe"
            ).fetchall()
            assert visible == [(uuid.UUID(tenant_a), event_a)]
            assert conn.execute(
                "SELECT count(*) FROM nexora.outbox_consumer_probe WHERE tenant_id=%s",
                (tenant_b,),            ).fetchone()[0] == 0
            with pytest.raises(InsufficientPrivilege):
                with conn.transaction():
                    conn.execute(
                        """INSERT INTO nexora.outbox_consumer_probe
                           (tenant_id,event_id,applied_count) VALUES (%s,%s,99)""",
                        (tenant_b, "cross-tenant-write-" + uuid.uuid4().hex),
                    )
            update = conn.execute(
                """UPDATE nexora.outbox_consumer_probe SET applied_count=99
                   WHERE tenant_id=%s AND event_id=%s""",
                (tenant_b, event_b),
            )
            assert update.rowcount == 0
    with db() as conn:
        with conn.transaction():
            set_tenant(conn, tenant_b)
            assert conn.execute(
                """SELECT applied_count FROM nexora.outbox_consumer_probe
                   WHERE tenant_id=%s AND event_id=%s""",
                (tenant_b, event_b),
            ).fetchone()[0] == 1


def test_restore_verifier_can_require_runtime_role_and_tenant_rls_tables():
    from nexora.security.restore_verification import verify_restored_database

    t = tenant()
    with db() as conn:
        with conn.transaction():
            report = verify_restored_database(
                conn, tenant_id=t, expected_table_counts={},
                expected_tenant_tables=("transactional_outbox", "outbox_inbox",
                                        "outbox_audit", "outbox_consumer_probe"),
            )
    assert report.verified is True
    assert report.runtime_role_verified is True


def test_signed_restore_evidence_reconciles_real_postgres_state():
    import hashlib
    import hmac
    from nexora.security.restore_evidence import (
        SnapshotTableDigest, create_restore_snapshot_evidence,
        verify_restore_from_evidence,
    )
    from nexora.security.restore_verification import (
        capture_sequence_states, schema_fingerprint, tenant_table_digest,
    )

    class TestOnlyHmacProvider:
        def __init__(self):
            self.key = b"ephemeral-postgres-test-key"

        def sign(self, *, key_id, algorithm, payload):
            return hmac.new(self.key, payload, hashlib.sha256).digest()

        def verify(self, *, key_id, algorithm, payload, signature):
            return hmac.compare_digest(
                hmac.new(self.key, payload, hashlib.sha256).digest(), signature
            )

    provider = TestOnlyHmacProvider()
    t = tenant()
    backup_id = "backup-" + uuid.uuid4().hex
    artifact = b"synthetic-encrypted-backup-for-postgres-test"
    with db() as conn:
        with conn.transaction():
            set_tenant(conn, t)
            conn.execute(
                """INSERT INTO nexora.outbox_consumer_probe(tenant_id,event_id,applied_count)
                   VALUES (%s,%s,1)""", (t, "signed-restore-" + uuid.uuid4().hex)
            )
        with conn.transaction():
            set_tenant(conn, t)
            table_digest = tenant_table_digest(
                conn, tenant_id=t, table="outbox_consumer_probe"
            )
            schema_hash = schema_fingerprint(conn, schema="nexora")
            sequence_states = capture_sequence_states(conn, schema="nexora")
        evidence = create_restore_snapshot_evidence(
            tenant_id=t, backup_id=backup_id, captured_at=now(),
            schema="nexora", schema_sha256=schema_hash,
            encrypted_sha256=hashlib.sha256(artifact).hexdigest(),
            encrypted_bytes=len(artifact),
            writes_quiesced=True,
            sequence_quiesced=True,
            table_digests=(SnapshotTableDigest(
                "outbox_consumer_probe", table_digest.row_count, table_digest.sha256
            ),),
            audit_head_sha256="0" * 64, sequence_states=sequence_states,
            signature_algorithm="HMAC-SHA256-TEST", signer_key_id="test-key",
            signature_provider=provider,
        )
        verified = verify_restore_from_evidence(
            conn, evidence, signature_provider=provider,
            expected_tenant_id=t, expected_backup_id=backup_id,
            expected_encrypted_sha256=hashlib.sha256(artifact).hexdigest(),
            expected_encrypted_bytes=len(artifact), now=now(),
            expected_tenant_tables=("outbox_consumer_probe",),
        )
    assert verified.evidence_verified is True
    assert verified.verified is True
    assert verified.restore_report.table_row_counts["outbox_consumer_probe"] == 1


def test_signed_restore_evidence_produces_persistable_fail_closed_gate(tmp_path):
    import hashlib
    import hmac
    from nexora.security.restore_evidence import (
        SnapshotTableDigest, create_restore_snapshot_evidence,
        verify_restore_from_evidence,
    )
    from nexora.security.restore_report import (
        RestorePromotionBlocked, create_restore_verification_artifact,
        require_restore_promotion_allowed, write_restore_verification_artifact,
    )
    from nexora.security.restore_verification import (
        capture_sequence_states, schema_fingerprint, tenant_table_digest,
    )

    class EphemeralHmacProvider:
        def __init__(self):
            self.key = b"ephemeral-postgres-test-key"

        def sign(self, *, key_id, algorithm, payload):
            return hmac.new(self.key, payload, hashlib.sha256).digest()

        def verify(self, *, key_id, algorithm, payload, signature):
            return hmac.compare_digest(
                hmac.new(self.key, payload, hashlib.sha256).digest(), signature
            )

    provider = EphemeralHmacProvider()
    t = tenant()
    backup_id = "backup-" + uuid.uuid4().hex
    artifact_bytes = b"synthetic-encrypted-restore-artifact"
    with db() as conn:
        with conn.transaction():
            set_tenant(conn, t)
            conn.execute(
                """INSERT INTO nexora.outbox_consumer_probe(tenant_id,event_id,applied_count)
                   VALUES (%s,%s,1)""", (t, "promotion-gate-" + uuid.uuid4().hex)
            )
        with conn.transaction():
            set_tenant(conn, t)
            table_digest = tenant_table_digest(
                conn, tenant_id=t, table="outbox_consumer_probe"
            )
            schema_hash = schema_fingerprint(conn, schema="nexora")
            sequence_states = capture_sequence_states(conn, schema="nexora")
        evidence = create_restore_snapshot_evidence(
            tenant_id=t, backup_id=backup_id, captured_at=now(),
            schema="nexora", schema_sha256=schema_hash,
            encrypted_sha256=hashlib.sha256(artifact_bytes).hexdigest(),
            encrypted_bytes=len(artifact_bytes),
            writes_quiesced=True,
            sequence_quiesced=True,
            table_digests=(SnapshotTableDigest(
                "outbox_consumer_probe", table_digest.row_count, table_digest.sha256
            ),),
            audit_head_sha256="0" * 64, sequence_states=sequence_states,
            signature_algorithm="HMAC-SHA256-TEST", signer_key_id="test-key",
            signature_provider=provider,
        )
        result = verify_restore_from_evidence(
            conn, evidence, signature_provider=provider,
            expected_tenant_id=t, expected_backup_id=backup_id,
            expected_encrypted_sha256=hashlib.sha256(artifact_bytes).hexdigest(),
            expected_encrypted_bytes=len(artifact_bytes), now=now(),
            expected_tenant_tables=("outbox_consumer_probe",),
        )
        report_artifact = create_restore_verification_artifact(
            result, decided_at=now(), signature_provider=provider,
            signature_algorithm="HMAC-SHA256-TEST", signer_key_id="test-key",
        )
        decision = require_restore_promotion_allowed(
            report_artifact, signature_provider=provider,
            trusted_signer_key_ids=frozenset({"test-key"}),
            trusted_signature_algorithms=frozenset({"HMAC-SHA256-TEST"}),
        )
        output = write_restore_verification_artifact(
            tmp_path / "restore-verification.json", report_artifact,
            signature_provider=provider,
            trusted_signer_key_ids=frozenset({"test-key"}),
            trusted_signature_algorithms=frozenset({"HMAC-SHA256-TEST"}),
        )
    assert decision.allowed is True
    assert output.exists()
    assert output.read_bytes() == report_artifact.content


def test_worker_exponential_backoff_and_dead_letter_on_real_postgres():
    from nexora.runtime.paper_execution import PostgresOutboxWorker

    t = tenant()
    event = "evt-" + uuid.uuid4().hex
    start = now()
    with db() as conn:
        with conn.transaction():
            enqueue(conn, tenant_id=t, event_id=event, topic="paper.fill.retry",
                    payload={"event_id": event}, occurred_at=start)

    def fail_handler(connection, payload):
        connection.execute(
            "INSERT INTO nexora.outbox_consumer_probe (tenant_id,event_id,applied_count) VALUES (%s,%s,1)",
            (t, payload["event_id"]),
        )
        raise RuntimeError("deterministic retry fault")

    worker = PostgresOutboxWorker(
        connect=db, worker_id="phase4-backoff-worker", consumer_name="phase4-backoff",
        handlers={"paper.fill.retry": fail_handler}, lease_seconds=30,
        max_attempts=3, retry_delay_seconds=1, max_retry_delay_seconds=2,
    )

    first = worker.run_once(tenant_id=t, now=start + timedelta(seconds=1), limit=1)
    assert (first.claimed, first.retried, first.dead_lettered) == (1, 1, 0)
    with db() as conn:
        with conn.transaction():
            set_tenant(conn, t)
            available_1 = conn.execute(
                "SELECT available_at FROM nexora.transactional_outbox WHERE tenant_id=%s AND event_id=%s",
                (t, event),
            ).fetchone()[0]
            assert available_1 == start + timedelta(seconds=2)
            assert conn.execute(
                "SELECT count(*) FROM nexora.outbox_consumer_probe WHERE tenant_id=%s AND event_id=%s",
                (t, event),
            ).fetchone() == (0,)

    second = worker.run_once(tenant_id=t, now=start + timedelta(seconds=2), limit=1)
    assert (second.claimed, second.retried, second.dead_lettered) == (1, 1, 0)
    with db() as conn:
        with conn.transaction():
            set_tenant(conn, t)
            available_2 = conn.execute(
                "SELECT available_at FROM nexora.transactional_outbox WHERE tenant_id=%s AND event_id=%s",
                (t, event),
            ).fetchone()[0]
            assert available_2 == start + timedelta(seconds=4)

    third = worker.run_once(tenant_id=t, now=start + timedelta(seconds=4), limit=1)
    assert (third.claimed, third.retried, third.dead_lettered) == (1, 0, 1)
    with db() as conn:
        with conn.transaction():
            set_tenant(conn, t)
            assert conn.execute(
                "SELECT state,attempts FROM nexora.transactional_outbox WHERE tenant_id=%s AND event_id=%s",
                (t, event),
            ).fetchone() == ("dead", 3)
            assert conn.execute(
                "SELECT action FROM nexora.outbox_audit WHERE tenant_id=%s AND event_id=%s ORDER BY audit_id",
                (t, event),
            ).fetchall() == [
                ("claimed",), ("pending",), ("claimed",),
                ("pending",), ("claimed",), ("dead",),
            ]


def test_quarantine_is_tenant_scoped_immutable_and_requires_evidenced_release():
    from contextlib import contextmanager
    from types import SimpleNamespace
    from nexora.operations.postgres import PostgresOperationsStore
    from nexora.storage.postgres import PostgresTenantDatabase

    tenant_a = tenant()
    event = "evt-" + uuid.uuid4().hex
    start = now()
    with db() as conn:
        with conn.transaction():
            enqueue(conn, tenant_id=tenant_a, event_id=event, topic="paper.fill",
                    payload={"event_id": event}, occurred_at=start)
    with db() as conn:
        with conn.transaction():
            lease = claim(conn, tenant_id=tenant_a, worker_id="quarantine-worker",
                          now=start + timedelta(seconds=1), limit=1)[0]
            assert reject(conn, lease, now=start + timedelta(seconds=2),
                          retry_at=start + timedelta(seconds=2), max_attempts=1,
                          reason_code="handler_failure") == "dead"

    with db() as conn:
        with conn.transaction():
            set_tenant(conn, tenant_a)
            quarantine = conn.execute(
                """SELECT quarantine_id,reason_code,attempts,payload_sha256,released_at
                   FROM nexora.outbox_quarantine WHERE tenant_id=%s AND event_id=%s""",
                (tenant_a, event),
            ).fetchone()
            assert quarantine is not None
            quarantine_id = quarantine[0]
            assert quarantine[1:] == ("handler_failure", 1, lease.payload_sha256, None)
    with db_ops() as conn:
        with conn.transaction():
            set_tenant(conn, tenant_a)
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                with conn.transaction():
                    conn.execute(
                        "UPDATE nexora.outbox_quarantine SET reason_code='forged' WHERE quarantine_id=%s",
                        (quarantine_id,),
                    )
            with pytest.raises(psycopg.Error):
                with conn.transaction():
                    conn.execute(
                        "DELETE FROM nexora.outbox_quarantine WHERE quarantine_id=%s",
                        (quarantine_id,),
                    )

    with db_ops() as conn:
        with conn.transaction():
            set_tenant(conn, tenant_a, subject_id="risk-operator")
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute(
                    """UPDATE nexora.outbox_quarantine
                       SET released_at=clock_timestamp(),released_by=%s,
                           release_evidence_sha256=%s
                       WHERE tenant_id=%s AND quarantine_id=%s""",
                    ("risk-operator","a" * 64,tenant_a,quarantine_id),
                )

    # RLS must hide the record from another tenant even when the row identifier is known.
    tenant_b = tenant()
    with db() as conn:
        with conn.transaction():
            set_tenant(conn, tenant_b)
            assert conn.execute(
                "SELECT quarantine_id FROM nexora.outbox_quarantine WHERE quarantine_id=%s",
                (quarantine_id,),
            ).fetchall() == []

    def make_store(scopes, *, approval_verifier=None):
        database = object.__new__(PostgresTenantDatabase)
        principal = SimpleNamespace(
            tenant_id=tenant_a, subject="risk-operator",
            scopes=frozenset(scopes),
        )

        @contextmanager
        def tenant_transaction(*, bearer_token, requested_tenant_id, now_ts):
            assert requested_tenant_id == tenant_a
            connection = db_ops()
            try:
                with connection.transaction():
                    set_tenant(
                        connection, tenant_a, subject_id="risk-operator",
                        scopes=tuple(sorted(scopes)),
                    )
                    yield connection, principal
                connection.commit()
            finally:
                connection.close()

        database.tenant_transaction = tenant_transaction
        return PostgresOperationsStore(
            database, operational_approval_verifier=approval_verifier
        )

    unauthorized = make_store({"outbox:quarantine:read"})
    with pytest.raises(PermissionError, match="outbox:quarantine:release"):
        unauthorized.release_quarantined_outbox(
            bearer_token="opaque-test-token", tenant_id=tenant_a, now_ts=int(start.timestamp()),
            quarantine_id=quarantine_id, release_evidence_sha256="a" * 64,
        )

    class TestApprovalVerifier:
        def verify(self, *, tenant_id, actor, action, evidence_sha256, now_ts):
            return (
                tenant_id == tenant_a and actor == "risk-operator"
                and action == "outbox:quarantine:release"
                and evidence_sha256 in {"b" * 64, "c" * 64}
            )

    store = make_store(
        {"outbox:quarantine:release"},
        approval_verifier=TestApprovalVerifier(),
    )
    released_event = store.release_quarantined_outbox(
        bearer_token="opaque-test-token", tenant_id=tenant_a, now_ts=int(start.timestamp()),
        quarantine_id=quarantine_id, release_evidence_sha256="b" * 64,
    )
    assert released_event == event

    with db() as conn:
        with conn.transaction():
            set_tenant(conn, tenant_a)
            assert conn.execute(
                "SELECT state,attempts FROM nexora.transactional_outbox WHERE tenant_id=%s AND event_id=%s",
                (tenant_a, event),
            ).fetchone() == ("pending", 0)
            released = conn.execute(
                """SELECT released_by,release_evidence_sha256,released_at
                   FROM nexora.outbox_quarantine WHERE tenant_id=%s AND quarantine_id=%s""",
                (tenant_a, quarantine_id),
            ).fetchone()
            assert released[0:2] == ("risk-operator", "b" * 64)
            assert released[2] is not None
            audit_rows = conn.execute(
                """SELECT action,worker_id,lease_token::text,payload_sha256,
                          evidence_sha256,previous_hash,entry_hash,recorded_at
                   FROM nexora.outbox_audit WHERE tenant_id=%s AND event_id=%s                   ORDER BY audit_id""",
                (tenant_a, event),
            ).fetchall()
            assert [row[0] for row in audit_rows] == ["claimed", "dead", "released"]
            actors = conn.execute(
                """SELECT action,actor_principal FROM nexora.outbox_audit
                   WHERE tenant_id=%s AND event_id=%s ORDER BY audit_id""",
                (tenant_a,event),
            ).fetchall()
            assert actors == [
                ("claimed","nexora_worker_ci"),
                ("dead","nexora_worker_ci"),
                ("released","nexora_operations_ci"),
            ]
            release_row = audit_rows[-1]
            assert release_row[1] == "risk-operator"
            assert release_row[4] == "b" * 64
            assert release_row[5] == audit_rows[-2][6]
            from nexora.security.restore_verification import _audit_hash_v2
            calculated_hash = _audit_hash_v2(
                tenant_id=tenant_a,
                event_id=event,
                action="released",
                worker_id=release_row[1],
                lease_token=release_row[2],
                payload_sha256=release_row[3],
                evidence_sha256=release_row[4],
                actor_principal="nexora_operations_ci",
                recorded_at=release_row[7],
                previous_hash=release_row[5],
            )
            assert calculated_hash == release_row[6].strip()

    with pytest.raises(LookupError, match="unreleased"):
        store.release_quarantined_outbox(
            bearer_token="opaque-test-token", tenant_id=tenant_a, now_ts=int(start.timestamp()),
            quarantine_id=quarantine_id, release_evidence_sha256="c" * 64,
        )


def test_stale_worker_is_fenced_from_renew_ack_reject_and_consume():
    t = tenant()
    event = "evt-" + uuid.uuid4().hex
    start = now()
    with db() as conn:
        with conn.transaction():
            enqueue(conn, tenant_id=t, event_id=event, topic="paper.fill.fenced",
                    payload={"event_id": event}, occurred_at=start)
    with db() as conn:
        with conn.transaction():
            stale = claim(conn, tenant_id=t, worker_id="old-worker",
                          now=start + timedelta(seconds=1), lease_seconds=5, limit=1)[0]
    with db() as conn:
        with conn.transaction():
            current = claim(conn, tenant_id=t, worker_id="new-worker",
                            now=start + timedelta(seconds=7), lease_seconds=20, limit=1)[0]
    assert current.lease_token != stale.lease_token

    def forbidden_effect(connection, payload):
        connection.execute(
            "INSERT INTO nexora.outbox_consumer_probe (tenant_id,event_id,applied_count) VALUES (%s,%s,1)",
            (t, payload["event_id"]),
        )
        return {"applied": True}

    with db() as conn:
        with conn.transaction():
            with pytest.raises(LeaseLost):
                renew(conn, stale, now=start + timedelta(seconds=8), lease_seconds=30)
    with db() as conn:
        with conn.transaction():
            with pytest.raises(LeaseLost):
                acknowledge(conn, stale, now=start + timedelta(seconds=8))
    with db() as conn:
        with conn.transaction():
            with pytest.raises(LeaseLost):
                reject(conn, stale, now=start + timedelta(seconds=8),
                       retry_at=start + timedelta(seconds=9), max_attempts=1)
    with db() as conn:
        with conn.transaction():
            with pytest.raises(LeaseLost):
                consume_once(conn, stale, consumer_name="fenced-consumer",
                             now=start + timedelta(seconds=8), handler=forbidden_effect)

    with db() as conn:
        with conn.transaction():
            applied, _ = consume_once(
                conn, current, consumer_name="fenced-consumer",
                now=start + timedelta(seconds=9), handler=forbidden_effect,
            )
            acknowledge(conn, current, now=start + timedelta(seconds=10))
            assert applied is True
    with db() as conn:
        with conn.transaction():
            set_tenant(conn, t)
            assert conn.execute(
                "SELECT applied_count FROM nexora.outbox_consumer_probe WHERE tenant_id=%s AND event_id=%s",
                (t, event),
            ).fetchone() == (1,)


def test_postgres_connection_termination_leaves_lease_recoverable():
    t = tenant()
    event = "evt-" + uuid.uuid4().hex
    start = now()
    with db() as conn:
        with conn.transaction():
            enqueue(conn, tenant_id=t, event_id=event, topic="paper.fill.connection",
                    payload={"event_id": event}, occurred_at=start)

    stale_connection = db()
    with stale_connection.transaction():
        first = claim(
            stale_connection, tenant_id=t, worker_id="connection-lost-worker",
            now=start + timedelta(seconds=1), lease_seconds=5, limit=1,
        )[0]
    stale_connection.commit()  # Commit the lease outside the SET ROLE bootstrap transaction.
    backend_pid = stale_connection.execute("SELECT pg_backend_pid()").fetchone()[0]
    stale_connection.commit()
    with psycopg.connect(DSN, autocommit=True) as admin:
        assert admin.execute("SELECT pg_terminate_backend(%s)", (backend_pid,)).fetchone() == (True,)
    with pytest.raises(psycopg.OperationalError):
        stale_connection.execute("SELECT 1")
    stale_connection.close()

    with db() as recovered_connection:
        with recovered_connection.transaction():
            recovered = claim(
                recovered_connection, tenant_id=t, worker_id="connection-recovery-worker",
                now=start + timedelta(seconds=7), lease_seconds=15, limit=1,
            )[0]
            assert recovered.event_id == event
            assert recovered.lease_token != first.lease_token
            applied, _ = consume_once(
                recovered_connection, recovered, consumer_name="connection-recovery",
                now=start + timedelta(seconds=8),
                handler=lambda connection, payload: {"recovered": True},
            )
            acknowledge(recovered_connection, recovered, now=start + timedelta(seconds=9))
            assert applied is True
    with db() as conn:
        with conn.transaction():
            set_tenant(conn, t)
            assert conn.execute(
                "SELECT state FROM nexora.transactional_outbox WHERE tenant_id=%s AND event_id=%s",
                (t, event),
            ).fetchone() == ("delivered",)


def test_z_postgres16_server_restart_recovers_committed_worker_lease():
    container_id = os.getenv("NEXORA_PG16_CONTAINER_ID")
    if not container_id:
        pytest.skip("NEXORA_PG16_CONTAINER_ID is required for the service restart drill")

    t = tenant()
    event = "evt-" + uuid.uuid4().hex
    start = now()
    with db() as conn:
        with conn.transaction():
            enqueue(conn, tenant_id=t, event_id=event, topic="paper.fill.server_restart",
                    payload={"event_id": event}, occurred_at=start)

    stale_connection = db()
    with stale_connection.transaction():
        first = claim(
            stale_connection, tenant_id=t, worker_id="pre-restart-worker",
            now=start + timedelta(seconds=1), lease_seconds=5, limit=1,
        )[0]
    stale_connection.commit()  # Ensure the lease is durable before restarting PostgreSQL.
    stale_connection.execute("SELECT pg_backend_pid()").fetchone()
    stale_connection.commit()

    subprocess.run(
        ["docker", "restart", container_id],
        check=True, capture_output=True, text=True, timeout=45,
    )
    deadline = time.monotonic() + 45
    while True:
        try:
            with psycopg.connect(DSN, connect_timeout=2) as ready:
                assert ready.execute("SELECT 1").fetchone() == (1,)
            break
        except psycopg.OperationalError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(1)

    with pytest.raises(psycopg.OperationalError):
        stale_connection.execute("SELECT 1")
    stale_connection.close()

    recovered_at = max(start + timedelta(seconds=7), datetime.now(timezone.utc))
    with db() as conn:
        with conn.transaction():
            recovered = claim(
                conn, tenant_id=t, worker_id="post-restart-worker",
                now=recovered_at, lease_seconds=15, limit=1,
            )[0]
            assert recovered.event_id == event
            assert recovered.lease_token != first.lease_token
            applied, _ = consume_once(
                conn, recovered, consumer_name="post-restart-consumer",
                now=recovered_at + timedelta(seconds=1),
                handler=lambda connection, payload: {"recovered": True},
            )
            acknowledge(conn, recovered, now=recovered_at + timedelta(seconds=2))
            assert applied is True

    with db() as conn:
        with conn.transaction():
            set_tenant(conn, t)
            assert conn.execute(
                "SELECT state FROM nexora.transactional_outbox WHERE tenant_id=%s AND event_id=%s",
                (t, event),
            ).fetchone() == ("delivered",)


def test_worker_cannot_forge_outbox_delivery_or_quarantine_a_pending_event():
    tenant_id = tenant()
    event_id = "forged-transition-" + uuid4().hex
    payload = {"value": "pending"}
    with db() as connection:
        with connection.transaction():
            enqueue(connection, tenant_id=tenant_id, event_id=event_id, topic="paper.fill.recorded", payload=payload, occurred_at=NOW)
        with connection.transaction():
            set_tenant(connection, tenant_id, scopes=("outbox:worker",))
            with pytest.raises(psycopg.errors.CheckViolation):
                with connection.transaction():
                    connection.execute(
                        """UPDATE nexora.transactional_outbox
                           SET state='delivered',delivered_at=%s,updated_at=%s
                           WHERE tenant_id=%s AND event_id=%s""",
                        (NOW,NOW,tenant_id,event_id),
                    )
        with connection.transaction():
            set_tenant(connection, tenant_id, scopes=("outbox:worker",))
            with pytest.raises(psycopg.errors.CheckViolation):
                with connection.transaction():
                    connection.execute(
                        """INSERT INTO nexora.outbox_quarantine
                           (tenant_id,event_id,reason_code,attempts,payload_sha256)
                           SELECT tenant_id,event_id,'forged',attempts,payload_sha256
                             FROM nexora.transactional_outbox
                            WHERE tenant_id=%s AND event_id=%s""",
                        (tenant_id,event_id),
                    )
        with connection.transaction():
            set_tenant(connection, tenant_id)
            row = connection.execute(
                """SELECT state FROM nexora.transactional_outbox
                   WHERE tenant_id=%s AND event_id=%s""",
                (tenant_id,event_id),
            ).fetchone()
            assert row == ("pending",)


def test_operations_login_cannot_update_outbox_state_directly():
    tenant_id = tenant()
    event_id = "operations-direct-update-" + uuid4().hex
    with db() as connection:
        with connection.transaction():
            enqueue(connection, tenant_id=tenant_id, event_id=event_id, topic="paper.fill.recorded", payload={"v": 1}, occurred_at=NOW)
    with db_ops() as connection:
        with connection.transaction():
            set_tenant(connection, tenant_id, subject_id="operations-operator")
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                with connection.transaction():
                    connection.execute(
                        """UPDATE nexora.transactional_outbox SET state='dead'
                           WHERE tenant_id=%s AND event_id=%s""",
                        (tenant_id,event_id),
                    )


def test_concurrent_claims_append_one_serialized_hash_chain_per_tenant():
    from nexora.security.restore_verification import _audit_hash_v2

    tenant_id = tenant()
    event_ids = ["audit-concurrent-" + uuid4().hex for _ in range(8)]
    claim_time = datetime.now(timezone.utc) + timedelta(seconds=5)
    occurred_at = claim_time - timedelta(seconds=10)
    with db() as connection:
        with connection.transaction():
            for event_id in event_ids:
                enqueue(
                    connection, tenant_id=tenant_id, event_id=event_id,
                    topic="paper.fill.recorded", payload={"event": event_id}, occurred_at=occurred_at,
                )

    def claim_one(index):
        with db() as connection:
            with connection.transaction():
                return claim(
                    connection, tenant_id=tenant_id,
                    worker_id=f"parallel-worker-{index}",
                    now=claim_time, limit=1,
                )

    with ThreadPoolExecutor(max_workers=8) as executor:
        leases = [lease for batch in executor.map(claim_one, range(8)) for lease in batch]
    assert len(leases) == 8

    with db() as connection:
        with connection.transaction():
            set_tenant(connection, tenant_id)
            authenticated_tenant = connection.execute(
                "SELECT nexora_private.current_tenant_id()"
            ).fetchone()[0]
            context_state = connection.execute(
                """SELECT current_setting('transaction_read_only'),
                          current_setting('nexora.tenant_assertion',true) IS NOT NULL,
                          length(current_setting('nexora.tenant_signature',true)),
                          pg_backend_pid(),pg_current_xact_id()::text"""
            ).fetchone()
            visible_audit_count = connection.execute(
                "SELECT count(*) FROM nexora.outbox_audit WHERE tenant_id=%s",
                (tenant_id,),
            ).fetchone()[0]
            rows = connection.execute(
                """SELECT tenant_id,event_id,action,worker_id,lease_token::text,
                          payload_sha256,evidence_sha256,previous_hash,entry_hash,
                          recorded_at,hash_version,actor_principal
                   FROM nexora.outbox_audit
                   WHERE tenant_id=%s ORDER BY audit_id""",
                (tenant_id,),
            ).fetchall()

    with psycopg.connect(DSN) as admin_connection:
        admin_audit_count = admin_connection.execute(
            "SELECT count(*) FROM nexora.outbox_audit WHERE tenant_id=%s",
            (tenant_id,),
        ).fetchone()[0]
    assert admin_audit_count == 8, "database transition trigger must append one audit row per claim"
    assert authenticated_tenant == tenant_id, f"tenant={authenticated_tenant!r} state={context_state!r}"
    assert visible_audit_count == 8
    assert len(rows) == 8
    previous = "0" * 64
    for row in rows:
        assert row[2] == "claimed"
        assert row[7].strip() == previous
        assert row[10] == 2
        assert row[11] == "nexora_worker_ci"
        calculated = _audit_hash_v2(
            tenant_id=str(row[0]), event_id=row[1], action=row[2],
            worker_id=row[3], lease_token=row[4], payload_sha256=row[5],
            evidence_sha256=None if row[6] is None else str(row[6]),
            actor_principal=row[11], recorded_at=row[9], previous_hash=row[7],
        )
        assert calculated == row[8].strip()
        previous = row[8].strip()



def test_outbox_worker_state_changes_require_worker_scope_and_subject_binding():
    tenant_id = tenant()
    event_id = "worker-scope-" + uuid4().hex
    with db() as connection:
        with connection.transaction():
            enqueue(
                connection, tenant_id=tenant_id, event_id=event_id,
                topic="paper.fill.recorded", payload={"v": 1}, occurred_at=NOW,
            )

    with db() as connection:
        with connection.transaction():
            set_tenant(
                connection, tenant_id, subject_id="ordinary-user",
                scopes=("portfolio:read",),
            )
            with pytest.raises(PermissionError, match="required scope"):
                claim(
                    connection, tenant_id=tenant_id,
                    worker_id="ordinary-user", now=NOW, limit=1,
                )

    with db() as connection:
        with connection.transaction():
            set_tenant(
                connection, tenant_id, subject_id="ordinary-user",
                scopes=("portfolio:read",),
            )
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                with connection.transaction():
                    connection.execute(
                        """UPDATE nexora.transactional_outbox
                           SET state='leased',worker_id='ordinary-user',
                               lease_token=gen_random_uuid(),
                               lease_until=%s,attempts=attempts+1,updated_at=%s
                           WHERE tenant_id=%s AND event_id=%s""",
                        (NOW + timedelta(seconds=30), NOW, tenant_id, event_id),
                    )
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                with connection.transaction():
                    connection.execute(
                        """INSERT INTO nexora.outbox_inbox
                           (tenant_id,consumer_name,event_id,payload_sha256,result)
                           SELECT tenant_id,'unauthorized-consumer',event_id,payload_sha256,'{}'::jsonb
                             FROM nexora.transactional_outbox
                            WHERE tenant_id=%s AND event_id=%s""",
                        (tenant_id, event_id),                    )


def test_paper_fill_handler_missing_source_is_quarantined_immediately_in_postgres():
    t = tenant()
    fill_id, order_id = str(uuid.uuid4()), str(uuid.uuid4())
    start = now()
    payload = {
        "schema_version": 1,
        "event_type": "paper.fill.recorded",
        "tenant_id": t,
        "fill_id": fill_id,
        "order_id": order_id,
        "execution_price": "10.25",
        "executed_quantity": "2",
        "fee_amount": "0.5",
        "fee_currency": "EUR",
        "executed_at": start.isoformat(),
    }
    with db() as conn:
        with conn.transaction():
            enqueue(conn, tenant_id=t, event_id=fill_id,
                    topic="paper.fill.recorded", payload=payload, occurred_at=start)

    worker = PostgresOutboxWorker(
        connect=db,
        worker_id="paper-contract-worker",
        consumer_name="paper-event-contract-v1",
        handlers=build_handlers(),
        max_attempts=8,
    )
    result = worker.run_once(tenant_id=t, now=start + timedelta(seconds=1), limit=1)
    assert result.claimed == 1
    assert result.dead_lettered == 1
    assert result.retried == 0
    assert result.failure_types == ("PermanentEventError",)

    with db() as conn:
        with conn.transaction():
            set_tenant(conn, t)
            state = conn.execute(
                "SELECT state FROM nexora.transactional_outbox WHERE tenant_id=%s AND event_id=%s",
                (t, fill_id),
            ).fetchone()
            quarantine = conn.execute(
                """SELECT reason_code,attempts,payload_sha256
                   FROM nexora.outbox_quarantine WHERE tenant_id=%s AND event_id=%s""",
                (t, fill_id),
            ).fetchone()
            inbox_count = conn.execute(
                """SELECT count(*) FROM nexora.outbox_inbox
                   WHERE tenant_id=%s AND consumer_name=%s AND event_id=%s""",
                (t, "paper-event-contract-v1", fill_id),
            ).fetchone()[0]
    assert state == ("dead",)
    assert quarantine is not None
    assert quarantine[0] == "invalid_event"
    assert quarantine[1] == 1
    assert inbox_count == 0


def test_all_four_paper_event_handlers_verify_real_postgres_source_rows_and_deliver():
    """Exercise all four producer topics through real PG16 source rows and worker."""
    from decimal import Decimal

    t = tenant()
    now_at = now()
    portfolio_id, instrument_id = uuid4(), uuid4()
    approval_ids = [uuid4() for _ in range(4)]
    order_ids = [uuid4() for _ in range(4)]
    lifecycle_ids = [uuid4() for _ in range(3)]
    fill_id = uuid4()

    # Seed the authoritative domain rows as the disposable CI database owner.
    with psycopg.connect(DSN, autocommit=True) as admin:
        admin.execute(
            """INSERT INTO nexora.portfolios(tenant_id,portfolio_id,name,base_currency)
               VALUES (%s,%s,'Paper event handler integration','EUR')""",
            (t, portfolio_id),
        )
        admin.execute(
            """INSERT INTO nexora.instruments(instrument_id,canonical_symbol,asset_class,quote_currency)
               VALUES (%s,%s,'fx','EUR')""",
            (instrument_id, f"PEH_{uuid4().hex[:10].upper()}"),
        )
        for index, (approval_id, order_id, status) in enumerate(zip(
            approval_ids, order_ids, ("accepted", "accepted", "cancelled", "rejected")
        )):
            admin.execute(
                """INSERT INTO nexora.human_approvals
                   (tenant_id,approval_id,nonce_hash,initiator_subject,approver_subject,
                    decision_hash,action_scope,authentication_strength,mfa_verified_at,expires_at,
                    portfolio_id,instrument_id)
                   VALUES (%s,%s,%s,'paper-event-test','risk-reviewer',%s,
                           'paper_order:create','mfa',%s,%s,%s,%s)""",
                (t, approval_id, uuid4().hex + "0" * 32, "a" * 64,
                 now_at - timedelta(seconds=5), now_at + timedelta(minutes=5),
                 portfolio_id, instrument_id),
            )
            admin.execute(
                """INSERT INTO nexora.paper_orders
                   (tenant_id,order_id,portfolio_id,instrument_id,approval_id,
                    idempotency_key,decision_hash,side,quantity,order_status)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,'buy',1,%s)""",
                (t, order_id, portfolio_id, instrument_id, approval_id,
                 f"paper-event-handler-{index}-{uuid4().hex[:8]}", "a" * 64, status),
            )
        admin.execute(
            """INSERT INTO nexora.tenant_control_state
               (tenant_id,halted,halt_reason,generation,changed_by)
               VALUES (%s,false,NULL,0,NULL) ON CONFLICT (tenant_id) DO NOTHING""",
            (t,),
        )
        admin.execute(
            """INSERT INTO nexora.paper_accounting_accounts
               (tenant_id,portfolio_id,base_currency,cash_base)
               VALUES (%s,%s,'EUR',10000)""",
            (t, portfolio_id),
        )
        with admin.transaction():
            set_tenant(admin, t)
            for index, (event_type, order_id, lifecycle_id) in enumerate(zip(
                ("accepted", "cancelled", "rejected"), order_ids[1:], lifecycle_ids
            )):
                event_time = now_at + timedelta(milliseconds=index)
                admin.execute(
                    """INSERT INTO nexora.paper_order_lifecycle_events
                       (tenant_id,lifecycle_event_id,order_id,event_type,idempotency_key,
                        actor_subject,reason,payload_sha256,occurred_at)
                       VALUES (%s,%s,%s,%s,%s,'paper-event-test',%s,%s,%s)""",
                    (t, lifecycle_id, order_id, event_type,
                     f"paper-event-handler-lifecycle-{index}",
                     f"source-backed {event_type} event",
                     hashlib.sha256(f"{event_type}:{lifecycle_id}".encode()).hexdigest(),
                     event_time),
                )
            admin.execute(
                """SELECT nexora.record_paper_fill_and_accounting(
                     %s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                (fill_id, order_ids[0], Decimal("10.25"), Decimal("1"),
                 Decimal("0.10"), "EUR", now_at + timedelta(seconds=1),
                 Decimal("1"), Decimal("1"), Decimal("1")),
            )

    worker = PostgresOutboxWorker(
        connect=db,
        worker_id="paper-event-success-worker",
        consumer_name="paper-event-contract-v1",
        handlers=build_handlers(),
        max_attempts=5,
    )
    result = worker.run_once(tenant_id=t, now=now_at + timedelta(seconds=5), limit=10)
    assert (result.claimed, result.delivered, result.retried, result.dead_lettered) == (4, 4, 0, 0)
    assert result.failure_types == ()

    expected = {
        (str(fill_id), "paper.fill.recorded"),
        (str(lifecycle_ids[0]), "paper.order.accepted"),
        (str(lifecycle_ids[1]), "paper.order.cancelled"),
        (str(lifecycle_ids[2]), "paper.order.rejected"),
    }
    with db() as conn:
        with conn.transaction():
            set_tenant(conn, t)
            actual = set(conn.execute(
                """SELECT event_id,topic FROM nexora.transactional_outbox
                   WHERE tenant_id=%s AND state='delivered'""", (t,)
            ).fetchall())
            inbox = conn.execute(
                """SELECT count(*) FROM nexora.outbox_inbox
                   WHERE tenant_id=%s AND consumer_name=%s""",
                (t, "paper-event-contract-v1"),
            ).fetchone()[0]
            assert actual == expected
            assert inbox == 4

def _seed_four_paper_event_sources(tenant_id):
    """Create authoritative synthetic source rows and return their generated event IDs."""
    from decimal import Decimal

    now_at = now()
    portfolio_id, instrument_id = uuid4(), uuid4()
    approval_ids = [uuid4() for _ in range(4)]
    order_ids = [uuid4() for _ in range(4)]
    lifecycle_ids = [uuid4() for _ in range(3)]
    fill_id = uuid4()
    with psycopg.connect(DSN, autocommit=True) as admin:
        admin.execute(
            """INSERT INTO nexora.portfolios(tenant_id,portfolio_id,name,base_currency)
               VALUES (%s,%s,'Paper security integration','EUR')""",
            (tenant_id, portfolio_id),
        )
        admin.execute(
            """INSERT INTO nexora.instruments(instrument_id,canonical_symbol,asset_class,quote_currency)
               VALUES (%s,%s,'fx','EUR')""",
            (instrument_id, f"PSEC_{uuid4().hex[:10].upper()}"),
        )
        for index, (approval_id, order_id, status) in enumerate(zip(
            approval_ids, order_ids, ("accepted", "accepted", "cancelled", "rejected")
        )):
            admin.execute(
                """INSERT INTO nexora.human_approvals
                   (tenant_id,approval_id,nonce_hash,initiator_subject,approver_subject,
                    decision_hash,action_scope,authentication_strength,mfa_verified_at,expires_at,
                    portfolio_id,instrument_id)
                   VALUES (%s,%s,%s,'paper-security-test','risk-reviewer',%s,
                           'paper_order:create','mfa',%s,%s,%s,%s)""",
                (tenant_id, approval_id, uuid4().hex + "0" * 32, "b" * 64,
                 now_at - timedelta(seconds=5), now_at + timedelta(minutes=5),
                 portfolio_id, instrument_id),
            )
            admin.execute(
                """INSERT INTO nexora.paper_orders
                   (tenant_id,order_id,portfolio_id,instrument_id,approval_id,
                    idempotency_key,decision_hash,side,quantity,order_status)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,'buy',1,%s)""",
                (tenant_id, order_id, portfolio_id, instrument_id, approval_id,
                 f"paper-security-{index}-{uuid4().hex[:8]}", "b" * 64, status),
            )
        admin.execute(
            """INSERT INTO nexora.tenant_control_state
               (tenant_id,halted,halt_reason,generation,changed_by)
               VALUES (%s,false,NULL,0,NULL) ON CONFLICT (tenant_id) DO NOTHING""",
            (tenant_id,),
        )
        admin.execute(
            """INSERT INTO nexora.paper_accounting_accounts
               (tenant_id,portfolio_id,base_currency,cash_base)
               VALUES (%s,%s,'EUR',10000)""",
            (tenant_id, portfolio_id),
        )
        with admin.transaction():
            set_tenant(admin, tenant_id)
            for index, (event_type, order_id, lifecycle_id) in enumerate(zip(
                ("accepted", "cancelled", "rejected"), order_ids[1:], lifecycle_ids
            )):
                event_time = now_at + timedelta(milliseconds=index)
                admin.execute(
                    """INSERT INTO nexora.paper_order_lifecycle_events
                       (tenant_id,lifecycle_event_id,order_id,event_type,idempotency_key,
                        actor_subject,reason,payload_sha256,occurred_at)
                       VALUES (%s,%s,%s,%s,%s,'paper-security-test',%s,%s,%s)""",
                    (tenant_id, lifecycle_id, order_id, event_type,
                     f"paper-security-lifecycle-{index}-{uuid4().hex}",
                     f"source-backed {event_type} event",
                     hashlib.sha256(f"{event_type}:{lifecycle_id}".encode()).hexdigest(),
                     event_time),
                )
            admin.execute(
                """SELECT nexora.record_paper_fill_and_accounting(
                     %s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                (fill_id, order_ids[0], Decimal("10.25"), Decimal("1"),
                 Decimal("0.10"), "EUR", now_at + timedelta(seconds=1),
                 Decimal("1"), Decimal("1"), Decimal("1")),
            )
    return {
        "fill_id": str(fill_id),
        "fill_order_id": str(order_ids[0]),
        "fill_executed_at": now_at + timedelta(seconds=1),
        "lifecycle": [
            {
                "lifecycle_event_id": str(lifecycle_ids[index]),
                "order_id": str(order_ids[index + 1]),
                "event_type": event_type,
                "actor_subject": "paper-security-test",
                "reason": f"source-backed {event_type} event",
                "occurred_at": now_at + timedelta(milliseconds=index),
            }
            for index, event_type in enumerate(("accepted", "cancelled", "rejected"))
        ],
    }


def test_all_four_paper_topics_reject_forged_cross_tenant_source_references():
    """Tenant A cannot validate paper events whose authoritative rows belong to tenant B."""
    tenant_a, tenant_b = tenant(), tenant()
    source_b = _seed_four_paper_event_sources(tenant_b)
    forged_at = now()
    forged_events = [
        (
            "paper.fill.recorded",
            "forged-fill-" + uuid4().hex,
            {
                "schema_version": 1, "event_type": "paper.fill.recorded",
                "tenant_id": tenant_a, "fill_id": source_b["fill_id"],
                "order_id": source_b["fill_order_id"], "execution_price": "10.25",
                "executed_quantity": "1", "fee_amount": "0.10",
                "fee_currency": "EUR", "executed_at": source_b["fill_executed_at"].isoformat(),
            },
        ),
    ]
    for lifecycle in source_b["lifecycle"]:
        topic = "paper.order." + lifecycle["event_type"]
        forged_events.append((
            topic,
            "forged-lifecycle-" + uuid4().hex,
            {
                "schema_version": 1, "event_type": topic, "tenant_id": tenant_a,
                "lifecycle_event_id": lifecycle["lifecycle_event_id"],
                "order_id": lifecycle["order_id"],
                "actor_subject": lifecycle["actor_subject"], "reason": lifecycle["reason"],
                "occurred_at": lifecycle["occurred_at"].isoformat(),
            },
        ))

    with db() as conn:
        with conn.transaction():
            for topic, event_id, payload in forged_events:
                enqueue(conn, tenant_id=tenant_a, event_id=event_id,
                        topic=topic, payload=payload, occurred_at=forged_at)

    worker = PostgresOutboxWorker(
        connect=db, worker_id="paper-cross-tenant-forgery",
        consumer_name="paper-event-contract-v1", handlers=build_handlers(),
        max_attempts=5,
    )
    result = worker.run_once(tenant_id=tenant_a, now=forged_at + timedelta(seconds=1), limit=10)
    assert (result.claimed, result.delivered, result.retried, result.dead_lettered) == (4, 0, 0, 4)
    assert result.failure_types == ("PermanentEventError",) * 4

    with db() as conn:
        with conn.transaction():
            set_tenant(conn, tenant_a)
            rows = conn.execute(
                """SELECT topic,state FROM nexora.transactional_outbox
                   WHERE tenant_id=%s ORDER BY topic""", (tenant_a,)
            ).fetchall()
            quarantined = conn.execute(
                """SELECT reason_code,attempts FROM nexora.outbox_quarantine
                   WHERE tenant_id=%s ORDER BY quarantine_id""", (tenant_a,)
            ).fetchall()
            assert rows == [
                ("paper.fill.recorded", "dead"),
                ("paper.order.accepted", "dead"),
                ("paper.order.cancelled", "dead"),
                ("paper.order.rejected", "dead"),
            ]
            assert quarantined == [("invalid_event", 1)] * 4
            # Forced RLS makes the Tenant B source rows invisible to Tenant A.
            assert conn.execute(
                "SELECT count(*) FROM nexora.paper_fills WHERE tenant_id=%s",
                (tenant_b,),
            ).fetchone()[0] == 0
            assert conn.execute(
                "SELECT count(*) FROM nexora.paper_order_lifecycle_events WHERE tenant_id=%s",
                (tenant_b,),
            ).fetchone()[0] == 0
            assert conn.execute(
                """SELECT count(*) FROM nexora.outbox_inbox
                   WHERE tenant_id=%s AND consumer_name=%s""",
                (tenant_a, "paper-event-contract-v1"),
            ).fetchone()[0] == 0


def _crash_after_paper_handler_commit_before_ack(dsn, lease, pipe):
    """Run the real topic validator, commit inbox/result, then die before outbox ack."""
    import psycopg as child_psycopg
    from nexora.handlers.paper import build_handlers
    from nexora.execution.postgres_outbox import consume_once

    conn = child_psycopg.connect(dsn)
    conn.execute("SET ROLE nexora_runtime")
    conn.commit()
    handler = build_handlers()[lease.topic]
    with conn.transaction():
        applied, result = consume_once(
            conn, lease, consumer_name="paper-event-crash-replay-v1",
            now=lease.lease_until - timedelta(seconds=2), handler=handler,
        )
        if not applied or result.get("validated") is not True:
            pipe.send(("unexpected_handler_result", applied, result))
            os._exit(37)
    pipe.send(("committed", lease.topic, result.get("source_id")))
    os._exit(38)


def test_all_four_paper_topics_replay_after_real_worker_process_crash_without_duplicate_effect():
    """Crash after actual handler validation+inbox commit, before ack, for every Paper topic."""
    t = tenant()
    source = _seed_four_paper_event_sources(t)
    start = now()
    with db() as conn:
        with conn.transaction():
            leases = claim(
                conn, tenant_id=t, worker_id="paper-pre-crash",
                now=start + timedelta(seconds=1), lease_seconds=5, limit=4,
            )
    assert {lease.topic for lease in leases} == {
        "paper.fill.recorded", "paper.order.accepted",
        "paper.order.cancelled", "paper.order.rejected",
    }

    context = multiprocessing.get_context("spawn")
    for lease in leases:
        parent_pipe, child_pipe = context.Pipe(duplex=False)
        process = context.Process(
            target=_crash_after_paper_handler_commit_before_ack,
            args=(WORKER_DSN, lease, child_pipe),
        )
        process.start()
        child_pipe.close()
        message = parent_pipe.recv()
        process.join(timeout=15)
        parent_pipe.close()
        assert process.exitcode == 38
        assert message[0] == "committed"
        assert message[1] == lease.topic
        assert message[2] is not None

    recovered_at = start + timedelta(seconds=8)
    with db() as conn:
        with conn.transaction():
            recovered = claim(
                conn, tenant_id=t, worker_id="paper-after-crash",
                now=recovered_at, lease_seconds=20, limit=4,
            )
    assert len(recovered) == 4
    assert {lease.topic for lease in recovered} == {
        "paper.fill.recorded", "paper.order.accepted",
        "paper.order.cancelled", "paper.order.rejected",
    }

    from nexora.handlers.paper import build_handlers
    handlers = build_handlers()
    with db() as conn:
        with conn.transaction():
            for lease in recovered:
                applied, replay_result = consume_once(
                    conn, lease, consumer_name="paper-event-crash-replay-v1",
                    now=recovered_at + timedelta(seconds=1), handler=handlers[lease.topic],
                )
                assert applied is False
                assert replay_result["validated"] is True
                acknowledge(conn, lease, now=recovered_at + timedelta(seconds=2))

    with db() as conn:
        with conn.transaction():
            set_tenant(conn, t)
            delivered = conn.execute(
                """SELECT topic,state FROM nexora.transactional_outbox
                   WHERE tenant_id=%s ORDER BY topic""", (t,)
            ).fetchall()
            receipts = conn.execute(
                """SELECT event_id,result FROM nexora.outbox_inbox
                   WHERE tenant_id=%s AND consumer_name=%s ORDER BY event_id""",
                (t, "paper-event-crash-replay-v1"),
            ).fetchall()
            assert len(delivered) == 4
            assert {row[0] for row in delivered} == {
                "paper.fill.recorded", "paper.order.accepted",
                "paper.order.cancelled", "paper.order.rejected",
            }
            assert {row[1] for row in delivered} == {"delivered"}
            assert len(receipts) == 4
            assert all(row[1]["validated"] is True for row in receipts)

def test_reused_postgres_backend_clears_authenticated_tenant_context_after_commit_and_rollback():
    """A pooled backend must never carry Tenant A's signed context into Tenant B's checkout."""
    from nexora.security.tenant_context import current_tenant_id

    tenant_a, tenant_b = tenant(), tenant()
    event_a = "pool-a-" + uuid.uuid4().hex
    event_b = "pool-b-" + uuid.uuid4().hex
    rolled_back_event = "pool-rollback-" + uuid.uuid4().hex
    connection = db()
    try:
        # First checkout: establish Tenant A and commit a durable event.
        with connection.transaction():
            assert current_tenant_id(connection) is None
            set_tenant(connection, tenant_a)
            assert current_tenant_id(connection) == tenant_a
            enqueue(
                connection, tenant_id=tenant_a, event_id=event_a,
                topic="paper.pool_probe", payload={"tenant": tenant_a},
                occurred_at=now(),
            )

        # The same physical backend simulates a pool checkout for Tenant B.
        # Transaction-bound context must have expired at COMMIT.
        with connection.transaction():
            assert current_tenant_id(connection) is None
            set_tenant(connection, tenant_b)
            assert current_tenant_id(connection) == tenant_b
            with pytest.raises(PermissionError, match="cannot switch tenant"):
                set_tenant(connection, tenant_a)
            enqueue(
                connection, tenant_id=tenant_b, event_id=event_b,
                topic="paper.pool_probe", payload={"tenant": tenant_b},
                occurred_at=now(),
            )
            assert connection.execute(
                "SELECT event_id FROM nexora.transactional_outbox ORDER BY event_id"
            ).fetchall() == [(event_b,)]

        # Tenant A can see only its own event after another tenant used the backend.
        with connection.transaction():
            assert current_tenant_id(connection) is None
            set_tenant(connection, tenant_a)
            visible = connection.execute(
                "SELECT event_id FROM nexora.transactional_outbox ORDER BY event_id"
            ).fetchall()
            assert visible == [(event_a,)]

        # Inject a failure after Tenant B context establishment and an outbox write.
        with pytest.raises(RuntimeError, match="injected pooled-transaction failure"):
            with connection.transaction():
                set_tenant(connection, tenant_b)
                enqueue(
                    connection, tenant_id=tenant_b, event_id=rolled_back_event,
                    topic="paper.pool_probe", payload={"rollback": True},
                    occurred_at=now(),
                )
                raise RuntimeError("injected pooled-transaction failure")

        # ROLLBACK must clear the signed context and discard the partial write.
        with connection.transaction():
            assert current_tenant_id(connection) is None
            set_tenant(connection, tenant_a)
            assert connection.execute(
                "SELECT event_id FROM nexora.transactional_outbox ORDER BY event_id"
            ).fetchall() == [(event_a,)]
    finally:
        connection.close()



def test_psycopg_pool_concurrent_tenant_context_isolation_and_backend_reuse():
    """Concurrent real pool checkouts never leak one tenant's signed context to another."""
    from threading import Barrier, Lock
    from psycopg_pool import ConnectionPool
    from nexora.security.tenant_context import current_tenant_id

    tenant_a, tenant_b = tenant(), tenant()
    event_a = "pool-concurrent-a-" + uuid.uuid4().hex
    event_b = "pool-concurrent-b-" + uuid.uuid4().hex
    for tenant_id, event_id in ((tenant_a, event_a), (tenant_b, event_b)):
        with db() as connection:
            with connection.transaction():
                enqueue(
                    connection, tenant_id=tenant_id, event_id=event_id,
                    topic="paper.pool.concurrent", payload={"tenant_id": tenant_id},
                    occurred_at=now(),
                )

    def configure(connection):
        connection.execute("SET ROLE nexora_runtime")
        connection.commit()

    pool = ConnectionPool(
        conninfo=WORKER_DSN, min_size=1, max_size=4, timeout=15,
        configure=configure, open=False,
    )
    barrier = Barrier(4)
    observed_pids = set()
    observed_lock = Lock()
    assignments = (
        (tenant_a, event_a), (tenant_b, event_b),
        (tenant_a, event_a), (tenant_b, event_b),
    )

    def exercise_pool(index, tenant_id, event_id):
        for iteration in range(8):
            with pool.connection(timeout=15) as connection:
                if iteration == 0:
                    barrier.wait(timeout=15)
                backend_pid = connection.execute("SELECT pg_backend_pid()").fetchone()[0]
                # This assertion is the key pool-reset check: the previous checkout
                # may have belonged to the other tenant on this same backend.
                assert current_tenant_id(connection) is None
                set_tenant(connection, tenant_id)
                assert current_tenant_id(connection) == tenant_id
                visible = connection.execute(
                    "SELECT event_id FROM nexora.transactional_outbox ORDER BY event_id"
                ).fetchall()
                assert visible == [(event_id,)]
                with observed_lock:
                    observed_pids.add(backend_pid)
        return index

    try:
        pool.open(wait=True, timeout=20)
        with ThreadPoolExecutor(max_workers=4) as executor:
            completed = list(executor.map(
                lambda item: exercise_pool(item[0], item[1], item[2]),
                [(i, *assignment) for i, assignment in enumerate(assignments)],
            ))
        assert completed == [0, 1, 2, 3]
        assert len(observed_pids) >= 2, "the test did not exercise multiple pool backends"
    finally:
        pool.close()


def test_concurrent_worker_pool_recovers_outbox_inbox_and_audit_after_postgres_restart():
    """Concurrent leases survive PostgreSQL restart and are consumed exactly once."""
    from psycopg_pool import ConnectionPool
    from nexora.security.restore_verification import _audit_hash_v2

    container_id = os.getenv("NEXORA_PG16_CONTAINER_ID")
    if not container_id:
        pytest.skip("NEXORA_PG16_CONTAINER_ID is required for the PostgreSQL restart drill")

    tenant_ids = (tenant(), tenant())
    start = now()
    events_by_tenant = {}
    for tenant_id in tenant_ids:
        event_ids = [f"restart-pool-{uuid.uuid4().hex}" for _ in range(4)]
        events_by_tenant[tenant_id] = event_ids
        with db() as connection:
            with connection.transaction():
                for event_id in event_ids:
                    enqueue(
                        connection, tenant_id=tenant_id, event_id=event_id,
                        topic="paper.pool.restart",
                        payload={"tenant_id": tenant_id, "event_id": event_id},
                        occurred_at=start,
                    )

    def configure(connection):
        connection.execute("SET ROLE nexora_runtime")
        connection.commit()

    pre_restart_pool = ConnectionPool(
        conninfo=WORKER_DSN, min_size=1, max_size=4, timeout=15,
        configure=configure, open=False,
    )
    try:
        pre_restart_pool.open(wait=True, timeout=20)

        def claim_batch(index):
            tenant_id = tenant_ids[index % 2]
            worker_id = f"pre-restart-worker-{index}"
            with pre_restart_pool.connection(timeout=15) as connection:
                with connection.transaction():
                    leases = claim(
                        connection, tenant_id=tenant_id, worker_id=worker_id,
                        now=start + timedelta(seconds=1), lease_seconds=5, limit=2,
                    )
                return leases

        with ThreadPoolExecutor(max_workers=4) as executor:
            first_leases = [
                lease
                for batch in executor.map(claim_batch, range(4))
                for lease in batch
            ]
        expected_events = {
            event_id for values in events_by_tenant.values() for event_id in values
        }
        assert {lease.event_id for lease in first_leases} == expected_events
        assert len(first_leases) == len(expected_events)

        # All leases and their first audit records are committed. Restart the
        # disposable PostgreSQL 16 service while the real pool still owns idle
        # physical connections; those server sessions are forcibly disconnected.
        subprocess.run(
            ["docker", "restart", container_id],
            check=True, capture_output=True, text=True, timeout=45,
        )
        deadline = time.monotonic() + 45
        while True:
            try:
                with psycopg.connect(DSN, connect_timeout=2) as ready:
                    assert ready.execute("SELECT 1").fetchone() == (1,)
                break
            except psycopg.OperationalError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(1)
    finally:
        pre_restart_pool.close()

    recovered_at = max(start + timedelta(seconds=7), now())
    recovery_pool = ConnectionPool(
        conninfo=WORKER_DSN, min_size=1, max_size=4, timeout=15,
        configure=configure, open=False,
    )

    def apply_probe(connection, payload):
        connection.execute(
            """INSERT INTO nexora.outbox_consumer_probe
               (tenant_id,event_id,applied_count) VALUES (%s,%s,1)
               ON CONFLICT (tenant_id,event_id) DO UPDATE
               SET applied_count=nexora.outbox_consumer_probe.applied_count+1""",
            (payload["tenant_id"], payload["event_id"]),
        )
        return {"applied": True, "event_id": payload["event_id"]}

    def recover_batch(index):
        tenant_id = tenant_ids[index % 2]
        worker_id = f"post-restart-worker-{index}"
        with recovery_pool.connection(timeout=15) as connection:
            with connection.transaction():
                leases = claim(
                    connection, tenant_id=tenant_id, worker_id=worker_id,
                    now=recovered_at, lease_seconds=30, limit=2,
                )
                assert len(leases) == 2
                for lease in leases:
                    applied, result = consume_once(
                        connection, lease, consumer_name="restart-pool-consumer",
                        now=recovered_at + timedelta(seconds=1), handler=apply_probe,
                    )
                    assert applied is True
                    assert result["applied"] is True
                    acknowledge(
                        connection, lease, now=recovered_at + timedelta(seconds=2),
                    )
                return [lease.event_id for lease in leases]

    try:
        recovery_pool.open(wait=True, timeout=20)
        with ThreadPoolExecutor(max_workers=4) as executor:
            recovered_events = [
                event_id
                for batch in executor.map(recover_batch, range(4))
                for event_id in batch
            ]
        assert set(recovered_events) == expected_events
        assert len(recovered_events) == len(expected_events)
    finally:
        recovery_pool.close()

    # Verify durable Outbox, Inbox, domain effect, and per-tenant audit hash chain.
    for tenant_id, expected_ids in events_by_tenant.items():
        with db() as connection:
            with connection.transaction():
                set_tenant(connection, tenant_id)
                outbox_rows = connection.execute(
                    """SELECT event_id,state FROM nexora.transactional_outbox
                       WHERE tenant_id=%s ORDER BY event_id""",
                    (tenant_id,),
                ).fetchall()
                assert outbox_rows == [(event_id, "delivered") for event_id in sorted(expected_ids)]

                inbox_rows = connection.execute(
                    """SELECT event_id FROM nexora.outbox_inbox
                       WHERE tenant_id=%s AND consumer_name='restart-pool-consumer'
                       ORDER BY event_id""",
                    (tenant_id,),
                ).fetchall()
                assert inbox_rows == [(event_id,) for event_id in sorted(expected_ids)]

                effects = connection.execute(
                    """SELECT event_id,applied_count FROM nexora.outbox_consumer_probe
                       WHERE tenant_id=%s ORDER BY event_id""",
                    (tenant_id,),
                ).fetchall()
                assert effects == [(event_id, 1) for event_id in sorted(expected_ids)]

                audit_rows = connection.execute(
                    """SELECT tenant_id,event_id,action,worker_id,lease_token::text,
                              payload_sha256,previous_hash,entry_hash,recorded_at,
                              hash_version,actor_principal
                       FROM nexora.outbox_audit
                       WHERE tenant_id=%s ORDER BY audit_id""",
                    (tenant_id,),
                ).fetchall()
                assert len(audit_rows) == 12
                previous_hash = "0" * 64
                for row in audit_rows:
                    assert row[6].strip() == previous_hash
                    assert row[9] == 2
                    calculated = _audit_hash_v2(
                        tenant_id=str(row[0]), event_id=row[1], action=row[2],
                        worker_id=row[3], lease_token=row[4], payload_sha256=row[5],
                        evidence_sha256=None, actor_principal=row[10],
                        recorded_at=row[8], previous_hash=row[6].strip(),
                    )
                    assert calculated == row[7].strip()
                    previous_hash = row[7].strip()
                action_counts = connection.execute(
                    """SELECT action,count(*) FROM nexora.outbox_audit
                       WHERE tenant_id=%s GROUP BY action""",
                    (tenant_id,),
                ).fetchall()
                assert dict(action_counts) == {"claimed": 8, "delivered": 4}



def test_multiworker_pool_stress_claims_each_paper_event_once_across_tenants():
    """Sixteen concurrent workers must claim a synthetic workload without duplicate leases."""
    from threading import Barrier, Lock
    from psycopg_pool import ConnectionPool

    tenant_ids = [tenant() for _ in range(4)]
    expected = set()
    with db() as conn:
        for tenant_id in tenant_ids:
            with conn.transaction():
                for index in range(32):
                    event_id = f"pool-stress-{tenant_id}-{index}"
                    expected.add((tenant_id, event_id))
                    enqueue(
                        conn, tenant_id=tenant_id, event_id=event_id,
                        topic="paper.fill.recorded",
                        payload={"tenant_id": tenant_id, "event_id": event_id},
                        occurred_at=now(),
                    )

    def configure(connection):
        connection.execute("SET ROLE nexora_runtime")
        connection.commit()

    pool = ConnectionPool(
        conninfo=WORKER_DSN, min_size=4, max_size=16,
        timeout=20, configure=configure, open=True,
    )
    barrier = Barrier(16)
    result_lock = Lock()
    claimed = []
    backend_pids = set()

    def worker(worker_index):
        local = []
        local_pids = set()
        barrier.wait(timeout=20)
        with pool.connection() as connection:
            local_pids.add(connection.execute("SELECT pg_backend_pid()").fetchone()[0])
            # End the implicit transaction opened by pg_backend_pid() before
            # establishing a transaction-scoped Tenant Context.
            connection.commit()
            for _ in range(2):
                for tenant_id in tenant_ids:
                    with connection.transaction():
                        # claim() binds the authenticated worker identity and scope.
                        # A prior default-subject set_tenant() would be an identity switch.
                        leases = claim(
                            connection, tenant_id=tenant_id,
                            worker_id=f"pool-stress-worker-{worker_index}",
                            now=now(), lease_seconds=120, limit=2,
                        )
                        local.extend((tenant_id, lease.event_id) for lease in leases)
        with result_lock:
            claimed.extend(local)
            backend_pids.update(local_pids)

    try:
        pool.wait(timeout=20)
        with ThreadPoolExecutor(max_workers=16) as executor:
            list(executor.map(worker, range(16)))
    finally:
        pool.close()

    assert len(claimed) == len(expected)
    assert set(claimed) == expected
    assert len(set(claimed)) == len(claimed)
    assert len(backend_pids) >= 8


def test_pool_recovery_after_sigkill_between_consumer_commit_and_ack_is_idempotent():
    """A killed consumer is replayed through a fresh pool without repeating its DB effect."""
    from psycopg_pool import ConnectionPool

    t = tenant()
    event = "pool-crash-replay-" + uuid.uuid4().hex
    start = now()
    with db() as conn:
        with conn.transaction():
            enqueue(
                conn, tenant_id=t, event_id=event, topic="paper.fill.recorded",
                payload={"event_id": event}, occurred_at=start,
            )
    with db() as conn:
        with conn.transaction():
            lease = claim(
                conn, tenant_id=t, worker_id="pool-crash-before-ack",
                now=start + timedelta(seconds=1), lease_seconds=5, limit=1,
            )[0]

    context = multiprocessing.get_context("spawn")
    parent_pipe, child_pipe = context.Pipe(duplex=False)
    process = context.Process(
        target=_crash_after_consumer_commit_before_ack,
        args=(WORKER_DSN, lease, t, child_pipe),
    )
    process.start()
    child_pipe.close()
    assert parent_pipe.recv() == "consumer_transaction_committed"
    process.join(timeout=15)
    parent_pipe.close()
    assert process.exitcode == 33

    def configure(connection):
        connection.execute("SET ROLE nexora_runtime")
        connection.commit()

    pool = ConnectionPool(
        conninfo=WORKER_DSN, min_size=2, max_size=8,
        timeout=20, configure=configure, open=True,
    )
    try:
        pool.wait(timeout=20)
        with pool.connection() as connection:
            with connection.transaction():
                # claim() establishes the authenticated Worker subject itself;
                # do not pre-establish the default test subject in this transaction.
                recovered = claim(
                    connection, tenant_id=t, worker_id="pool-crash-recovery",
                    now=start + timedelta(seconds=7), lease_seconds=30, limit=1,
                )[0]
            assert recovered.event_id == event
            assert recovered.lease_token != lease.lease_token

            def must_not_apply_again(connection, payload):
                raise AssertionError("Inbox idempotency must suppress a second Paper effect")

            with connection.transaction():
                applied, result = consume_once(
                    connection, recovered, consumer_name="phase2-commit-before-ack",
                    now=start + timedelta(seconds=8), handler=must_not_apply_again,
                )
                acknowledge(connection, recovered, now=start + timedelta(seconds=9))
            assert applied is False
            assert result == {"applied": True}

            with connection.transaction():
                set_tenant(connection, t)
                assert connection.execute(
                    "SELECT applied_count FROM nexora.outbox_consumer_probe "
                    "WHERE tenant_id=%s AND event_id=%s", (t, event),
                ).fetchone() == (1,)
                assert connection.execute(
                    "SELECT count(*) FROM nexora.outbox_inbox "
                    "WHERE tenant_id=%s AND consumer_name=%s AND event_id=%s",
                    (t, "phase2-commit-before-ack", event),
                ).fetchone() == (1,)
                assert connection.execute(
                    "SELECT state FROM nexora.transactional_outbox "
                    "WHERE tenant_id=%s AND event_id=%s", (t, event),
                ).fetchone() == ("delivered",)
                assert connection.execute(
                    "SELECT count(*) FROM nexora.outbox_audit "
                    "WHERE tenant_id=%s AND event_id=%s AND action='delivered'",
                    (t, event),
                ).fetchone() == (1,)
    finally:
        pool.close()


@pytest.mark.parametrize("worker_capacity", [8, 16, 32])
def test_worker_pool_capacity_competition_claims_every_event_once(worker_capacity):
    """Real PostgreSQL pool competition at 8/16/32 workers has no duplicate claims."""
    from threading import Barrier, Lock
    from psycopg_pool import ConnectionPool

    tenant_ids = [tenant() for _ in range(4)]
    expected = set()
    for tenant_id in tenant_ids:
        with db() as connection:
            with connection.transaction():
                for index in range(32):
                    event_id = f"capacity-{worker_capacity}-{tenant_id}-{index}"
                    expected.add((tenant_id, event_id))
                    enqueue(
                        connection, tenant_id=tenant_id, event_id=event_id,
                        topic="paper.capacity.stress",
                        payload={"tenant_id": tenant_id, "event_id": event_id},
                        occurred_at=now(),
                    )

    def configure(connection):
        connection.execute("SET ROLE nexora_runtime")
        connection.commit()

    pool = ConnectionPool(
        conninfo=WORKER_DSN, min_size=worker_capacity,
        max_size=worker_capacity, timeout=30, configure=configure, open=False,
    )
    barrier = Barrier(worker_capacity)
    result_lock = Lock()
    claimed = []
    backend_pids = set()

    def worker(worker_index):
        local_claims = []
        local_pids = set()
        with pool.connection(timeout=30) as connection:
            connection.commit()
            local_pids.add(connection.execute("SELECT pg_backend_pid()").fetchone()[0])
            connection.commit()
            barrier.wait(timeout=30)
            # Multiple passes avoid treating another worker's in-flight lease as
            # an empty queue. Each event remains protected by SKIP LOCKED + lease.
            for _ in range(8):
                for tenant_id in tenant_ids:
                    with connection.transaction():
                        leases = claim(
                            connection, tenant_id=tenant_id,
                            worker_id=f"capacity-{worker_capacity}-worker-{worker_index}",
                            now=now(), lease_seconds=180, limit=8,
                        )
                        local_claims.extend((tenant_id, lease.event_id) for lease in leases)
        with result_lock:
            claimed.extend(local_claims)
            backend_pids.update(local_pids)

    try:
        pool.open(wait=True, timeout=30)
        with ThreadPoolExecutor(max_workers=worker_capacity) as executor:
            list(executor.map(worker, range(worker_capacity)))
    finally:
        pool.close()

    assert len(claimed) == len(expected)
    assert set(claimed) == expected
    assert len(claimed) == len(set(claimed))
    assert len(backend_pids) >= max(4, worker_capacity // 2)


def test_connection_pool_exhaustion_times_out_and_recovers_cleanly():
    """Pool exhaustion is bounded; a returned connection is reusable afterwards."""
    from psycopg_pool import ConnectionPool, PoolTimeout

    def configure(connection):
        connection.execute("SET ROLE nexora_runtime")
        connection.commit()

    pool = ConnectionPool(
        conninfo=WORKER_DSN, min_size=1, max_size=2,
        timeout=2, configure=configure, open=True,
    )
    try:
        pool.wait(timeout=15)
        with pool.connection(timeout=5) as first:
            with pool.connection(timeout=5) as second:
                assert first.execute("SELECT 1").fetchone() == (1,)
                assert second.execute("SELECT 1").fetchone() == (1,)
                with pytest.raises(PoolTimeout):
                    with pool.connection(timeout=0.2):
                        raise AssertionError("an exhausted pool must not issue a third connection")
        # Both checkouts have been returned; the pool must become usable again.
        with pool.connection(timeout=5) as recovered:
            assert recovered.execute("SELECT 1").fetchone() == (1,)
    finally:
        pool.close()




def _append_worker_recovery_metrics(record):
    """Append one machine-readable benchmark record atomically for CI artifacts."""
    artifact_path = Path(os.getenv(
        "NEXORA_WORKER_METRICS_PATH", "artifacts/worker-recovery-metrics.json"
    ))
    artifact_path.parent.mkdir(parents=True, exist_ok=True)
    artifact = {"schema_version": 1, "runs": []}
    if artifact_path.exists():
        artifact = json.loads(artifact_path.read_text(encoding="utf-8"))
    record.setdefault("commit_sha", os.getenv("GITHUB_SHA"))
    record.setdefault("workflow_run_id", os.getenv("GITHUB_RUN_ID"))
    record.setdefault("recorded_at_utc", datetime.now(timezone.utc).isoformat())
    artifact["runs"].append(record)
    temporary_path = artifact_path.with_suffix(artifact_path.suffix + ".tmp")
    temporary_path.write_text(
        json.dumps(artifact, sort_keys=True, indent=2) + "\n", encoding="utf-8"
    )
    temporary_path.replace(artifact_path)


def test_worker_pool_tenant_context_soak_under_repeated_checkout():
    """Ten-minute PostgreSQL worker-pool soak with checkout and context latency metrics."""
    from threading import Barrier, Lock
    from psycopg_pool import ConnectionPool
    from nexora.security.tenant_context import current_tenant_id

    tenant_ids = (tenant(), tenant())
    duration_seconds = max(60, min(600, int(os.getenv("NEXORA_SOAK_SECONDS", "300"))))

    def configure(connection):
        connection.execute("SET ROLE nexora_runtime")
        connection.commit()

    pool = ConnectionPool(
        conninfo=WORKER_DSN, min_size=8, max_size=16,
        timeout=20, configure=configure, open=False,
    )
    barrier = Barrier(16)
    lock = Lock()
    iterations = 0
    attempts = 0
    observed_pids = set()
    failures = []
    checkout_wait_ns = []
    context_transaction_ns = []

    def soak_worker(index):
        nonlocal iterations, attempts
        tenant_id = tenant_ids[index % 2]
        local_iterations = 0
        local_pids = set()
        try:
            barrier.wait(timeout=20)
            deadline = time.monotonic() + duration_seconds
            while time.monotonic() < deadline:
                with lock:
                    attempts += 1
                checkout_started = time.perf_counter_ns()
                with pool.connection(timeout=10) as connection:
                    with lock:
                        checkout_wait_ns.append(time.perf_counter_ns() - checkout_started)
                    operation_started = time.perf_counter_ns()
                    with connection.transaction():
                        assert current_tenant_id(connection) is None
                        set_tenant(connection, tenant_id)
                        assert current_tenant_id(connection) == tenant_id
                        assert connection.execute("SELECT 1").fetchone() == (1,)
                        local_pids.add(connection.execute("SELECT pg_backend_pid()").fetchone()[0])
                    with lock:
                        context_transaction_ns.append(time.perf_counter_ns() - operation_started)
                local_iterations += 1
        except Exception as exc:
            with lock:
                failures.append(f"worker-{index}: {type(exc).__name__}: {exc}")
        finally:
            with lock:
                iterations += local_iterations
                observed_pids.update(local_pids)

    stats = {}
    soak_started_ns = time.perf_counter_ns()
    try:
        pool.open(wait=True, timeout=25)
        with ThreadPoolExecutor(max_workers=16) as executor:
            list(executor.map(soak_worker, range(16)))
        stats = pool.get_stats()
    finally:
        soak_finished_ns = time.perf_counter_ns()
        pool.close()

    elapsed_seconds = max(
        (soak_finished_ns - soak_started_ns) / 1_000_000_000, 1e-9
    )

    def percentile_ms(values, percentile):
        if not values:
            return None
        ordered = sorted(values)
        index = min(len(ordered) - 1, max(0, math.ceil(percentile * len(ordered)) - 1))
        return round(ordered[index] / 1_000_000, 3)

    def distribution(values):
        return {
            "sample_count": len(values),
            "p50_ms": percentile_ms(values, 0.50),
            "p95_ms": percentile_ms(values, 0.95),
            "p99_ms": percentile_ms(values, 0.99),
        }

    numeric_pool_stats = {
        key: value for key, value in stats.items()
        if isinstance(value, (int, float)) and not isinstance(value, bool)
    }
    with db() as version_connection:
        postgres_version = version_connection.execute("SHOW server_version").fetchone()[0]
    _append_worker_recovery_metrics({
        "test_name": "worker_pool_tenant_context_soak",
        "postgres_version": postgres_version,
        "worker_count": 16,
        "pool_max_size": 16,
        "tenant_count": len(tenant_ids),
        "configured_soak_seconds": duration_seconds,
        "elapsed_seconds": round(elapsed_seconds, 6),
        "completed_context_operations": iterations,
        "attempted_context_operations": attempts,
        "throughput_context_operations_per_second": round(iterations / elapsed_seconds, 3),
        "worker_task_errors": len(failures),
        "error_rate": round(len(failures) / max(attempts, 1), 8),
        "error_rate_basis": "failed worker threads divided by attempted context operations",
        "latency_ms": {
            "pool_checkout_wait": distribution(checkout_wait_ns),
            "tenant_context_transaction": distribution(context_transaction_ns),
        },
        "pool_stats": numeric_pool_stats,
        "observed_backend_count": len(observed_pids),
        "worker_errors": failures[:10],
    })

    assert not failures, f"worker soak failures: {failures[:5]}"
    assert iterations >= 16
    assert len(observed_pids) >= 4
    assert numeric_pool_stats.get("pool_size", 0) <= 16
    assert numeric_pool_stats.get("connections_errors", 0) == 0


@pytest.mark.parametrize("pool_size", [8, 16, 32])
def test_worker_pool_capacity_matrix_claims_and_applies_each_event_once(pool_size):
    """Exercise 8/16/32 real PostgreSQL workers and emit latency/throughput evidence."""
    from threading import Lock
    from psycopg_pool import ConnectionPool

    tenant_ids = [tenant() for _ in range(4)]
    event_ids = {tenant_id: [
        f"capacity-{pool_size}-{uuid4().hex}" for _ in range(pool_size * 2)
    ] for tenant_id in tenant_ids}
    started = now()
    enqueued_at_ns = {}
    with db() as connection:
        for tenant_id, identifiers in event_ids.items():
            with connection.transaction():
                for event_id in identifiers:
                    enqueued_at_ns[(tenant_id, event_id)] = time.perf_counter_ns()
                    enqueue(
                        connection, tenant_id=tenant_id, event_id=event_id,
                        topic="paper.capacity.probe",
                        payload={"tenant_id": tenant_id, "event_id": event_id},
                        occurred_at=started,
                    )

    def configure(connection):
        connection.execute("SET ROLE nexora_runtime")
        connection.commit()

    pool = ConnectionPool(
        conninfo=WORKER_DSN, min_size=1, max_size=pool_size,
        timeout=30, configure=configure, open=False,
    )
    metric_lock = Lock()
    samples = {
        "pool_wait_ns": [],
        "claim_ns": [],
        "consume_ack_ns": [],
        "event_latency_ns": [],
    }
    attempts = {"pool_checkout": 0, "claim": 0, "consume": 0, "ack": 0}
    worker_errors = []

    def increment(name):
        with metric_lock:
            attempts[name] += 1

    def record(name, value):
        with metric_lock:
            samples[name].append(value)

    def run_worker(index):
        handled = []
        checkout_started = time.perf_counter_ns()
        increment("pool_checkout")
        with pool.connection(timeout=30) as connection:
            record("pool_wait_ns", time.perf_counter_ns() - checkout_started)
            connection.execute("SELECT pg_backend_pid()").fetchone()
            connection.commit()
            for _ in range(pool_size * 2 + 4):
                found = False
                for tenant_id in tenant_ids:
                    claim_started = time.perf_counter_ns()
                    increment("claim")
                    try:
                        with connection.transaction():
                            leases = claim(
                                connection, tenant_id=tenant_id,
                                worker_id=f"capacity-{pool_size}-worker-{index}",
                                now=now(), lease_seconds=90, limit=1,
                            )
                    finally:
                        record("claim_ns", time.perf_counter_ns() - claim_started)
                    if not leases:
                        continue
                    found = True
                    lease = leases[0]

                    def apply_probe(conn, payload):
                        conn.execute(
                            """INSERT INTO nexora.outbox_consumer_probe
                               (tenant_id,event_id,applied_count)
                               VALUES (%s,%s,1)""",
                            (tenant_id, payload["event_id"]),
                        )
                        return {"applied": True}

                    consume_started = time.perf_counter_ns()
                    try:
                        with connection.transaction():
                            increment("consume")
                            applied, result = consume_once(
                                connection, lease,
                                consumer_name=f"capacity-{pool_size}-consumer",
                                now=now(), handler=apply_probe,
                            )
                            assert applied is True
                            assert result == {"applied": True}
                            increment("ack")
                            acknowledge(connection, lease, now=now())
                    finally:
                        record("consume_ack_ns", time.perf_counter_ns() - consume_started)
                    event_started = enqueued_at_ns[(tenant_id, lease.event_id)]
                    record("event_latency_ns", time.perf_counter_ns() - event_started)
                    handled.append((tenant_id, lease.event_id))
                if not found:
                    break
        return handled

    batches = []
    pool_stats = {}
    processing_started_ns = time.perf_counter_ns()
    try:
        pool.open(wait=True, timeout=30)
        with ThreadPoolExecutor(max_workers=pool_size) as executor:
            futures = [executor.submit(run_worker, index) for index in range(pool_size)]
            batches = []
            for future in futures:
                try:
                    batches.append(future.result())
                except Exception as exc:
                    worker_errors.append(f"{type(exc).__name__}: {exc}")
                    batches.append([])
    finally:
        processing_finished_ns = time.perf_counter_ns()
        pool_stats = pool.get_stats()
        pool.close()

    completed = [item for batch in batches for item in batch]
    expected = {
        (tenant_id, event_id)
        for tenant_id, identifiers in event_ids.items()
        for event_id in identifiers
    }
    duplicate_effects = 0
    observed_counts = {}
    for tenant_id, identifiers in event_ids.items():
        with db() as connection:
            with connection.transaction():
                set_tenant(connection, tenant_id)
                outbox_count = connection.execute(
                    """SELECT count(*) FROM nexora.transactional_outbox
                       WHERE tenant_id=%s AND state='delivered'""",
                    (tenant_id,),
                ).fetchone()[0]
                probe_count, tenant_duplicates = connection.execute(
                    """SELECT count(*),
                              COALESCE(sum(GREATEST(applied_count - 1, 0)), 0)
                       FROM nexora.outbox_consumer_probe WHERE tenant_id=%s""",
                    (tenant_id,),
                ).fetchone()
                claimed_count = connection.execute(
                    """SELECT count(*) FROM nexora.outbox_audit
                       WHERE tenant_id=%s AND action='claimed'""",
                    (tenant_id,),
                ).fetchone()[0]
                delivered_count = connection.execute(
                    """SELECT count(*) FROM nexora.outbox_audit
                       WHERE tenant_id=%s AND action='delivered'""",
                    (tenant_id,),
                ).fetchone()[0]
                observed_counts[str(tenant_id)] = {
                    "outbox_delivered": outbox_count,
                    "consumer_probe_rows": probe_count,
                    "claimed_audit_rows": claimed_count,
                    "delivered_audit_rows": delivered_count,
                }
                duplicate_effects += tenant_duplicates

    elapsed_seconds = max(
        (processing_finished_ns - processing_started_ns) / 1_000_000_000, 1e-9
    )
    operation_attempts = sum(attempts.values())

    def percentile_ms(values, percentile):
        if not values:
            return None
        ordered = sorted(values)
        index = min(len(ordered) - 1, max(0, math.ceil(percentile * len(ordered)) - 1))
        return round(ordered[index] / 1_000_000, 3)

    def distribution(values):
        return {
            "sample_count": len(values),
            "p50_ms": percentile_ms(values, 0.50),
            "p95_ms": percentile_ms(values, 0.95),
            "p99_ms": percentile_ms(values, 0.99),
        }

    with db() as connection:
        postgres_version = connection.execute("SHOW server_version").fetchone()[0]

    numeric_pool_stats = {
        key: value for key, value in pool_stats.items()
        if isinstance(value, (int, float)) and not isinstance(value, bool)
    }
    record = {
        "schema_version": 1,
        "recorded_at_utc": datetime.now(timezone.utc).isoformat(),
        "commit_sha": os.getenv("GITHUB_SHA"),
        "workflow_run_id": os.getenv("GITHUB_RUN_ID"),
        "postgres_version": postgres_version,
        "worker_count": pool_size,
        "pool_max_size": pool_size,
        "tenant_count": len(tenant_ids),
        "elapsed_seconds": round(elapsed_seconds, 6),
        "events_expected": len(expected),
        "events_completed": len(completed),
        "throughput_events_per_second": round(len(completed) / elapsed_seconds, 3),
        "operation_attempts": operation_attempts,
        "worker_task_errors": len(worker_errors),
        "error_rate": round(len(worker_errors) / max(operation_attempts, 1), 8),
        "error_rate_basis": "failed worker tasks divided by checkout, claim, consume and ACK attempts",
        "duplicate_financial_effects": duplicate_effects,
        "latency_ms": {
            "end_to_end_event": distribution(samples["event_latency_ns"]),
            "pool_checkout_wait": distribution(samples["pool_wait_ns"]),
            "claim": distribution(samples["claim_ns"]),
            "consume_plus_ack": distribution(samples["consume_ack_ns"]),
        },
        "operation_attempt_counts": attempts,
        "pool_stats": numeric_pool_stats,
        "tenant_invariants": observed_counts,
        "worker_errors": worker_errors[:10],
    }

    record["test_name"] = "worker_pool_capacity_matrix"
    _append_worker_recovery_metrics(record)

    assert not worker_errors, f"worker errors: {worker_errors[:5]}"
    assert len(completed) == len(expected)
    assert len(set(completed)) == len(expected)
    assert set(completed) == expected
    assert duplicate_effects == 0
    assert len(samples["event_latency_ns"]) == len(expected)
    assert record["throughput_events_per_second"] > 0
    assert record["error_rate"] == 0
    assert numeric_pool_stats.get("connections_errors", 0) == 0
    for tenant_id, identifiers in event_ids.items():
        counts = observed_counts[str(tenant_id)]
        assert counts["outbox_delivered"] == len(identifiers)
        assert counts["consumer_probe_rows"] == len(identifiers)
        assert counts["claimed_audit_rows"] == len(identifiers)
        assert counts["delivered_audit_rows"] == len(identifiers)

def test_connection_pool_exhaustion_times_out_and_recovers_without_leaking_checkout():
    """A full real pool fails bounded acquisition, then recovers after a checkout returns."""
    from psycopg_pool import ConnectionPool, PoolTimeout

    def configure(connection):
        connection.execute("SET ROLE nexora_runtime")
        connection.commit()

    pool = ConnectionPool(
        conninfo=WORKER_DSN, min_size=8, max_size=8,
        timeout=2, configure=configure, open=False,
    )
    held = []
    try:
        pool.open(wait=True, timeout=20)
        for _ in range(8):
            held.append(pool.getconn(timeout=10))
        with pytest.raises(PoolTimeout):
            pool.getconn(timeout=0.25)
        for connection in held:
            pool.putconn(connection)
        held.clear()
        with pool.connection(timeout=5) as recovered:
            assert recovered.execute("SELECT 1").fetchone() == (1,)
    finally:
        for connection in held:
            pool.putconn(connection)
        pool.close()


def test_worker_pool_sustained_soak_with_concurrent_producer_and_four_tenants():
    """Run a bounded 12-second real PostgreSQL producer/consumer soak with recovery checks."""
    from threading import Event, Lock
    from psycopg_pool import ConnectionPool

    tenant_ids = [tenant() for _ in range(4)]
    stop = Event()
    produced_lock = Lock()
    produced = []
    started = now()

    def configure(connection):
        connection.execute("SET ROLE nexora_runtime")
        connection.commit()

    pool = ConnectionPool(
        conninfo=WORKER_DSN, min_size=2, max_size=8,
        timeout=20, configure=configure, open=False,
    )

    def producer():
        sequence = 0
        with pool.connection(timeout=20) as connection:
            while not stop.is_set():
                batch = []
                for offset in range(8):
                    tenant_id = tenant_ids[(sequence + offset) % len(tenant_ids)]
                    event_id = f"soak-{uuid4().hex}"
                    batch.append((tenant_id, event_id))
                for tenant_id in tenant_ids:
                    with connection.transaction():
                        for batch_tenant, event_id in batch:
                            if batch_tenant == tenant_id:
                                enqueue(
                                    connection, tenant_id=tenant_id, event_id=event_id,
                                    topic="paper.soak.probe",
                                    payload={"tenant_id": tenant_id, "event_id": event_id},
                                    occurred_at=now(),
                                )
                with produced_lock:
                    produced.extend(batch)
                sequence += len(batch)
                time.sleep(0.1)

    def consumer(index):
        handled = []
        idle_rounds = 0
        with pool.connection(timeout=20) as connection:
            while not stop.is_set() or idle_rounds < 5:
                found = False
                for tenant_id in tenant_ids:
                    with connection.transaction():
                        leases = claim(
                            connection, tenant_id=tenant_id,
                            worker_id=f"soak-worker-{index}",
                            now=now(), lease_seconds=60, limit=4,
                        )
                    for lease in leases:
                        found = True
                        def apply_probe(conn, payload):
                            conn.execute(
                                """INSERT INTO nexora.outbox_consumer_probe
                                   (tenant_id,event_id,applied_count)
                                   VALUES (%s,%s,1)""",
                                (tenant_id, payload["event_id"]),
                            )
                            return {"applied": True}
                        with connection.transaction():
                            applied, _ = consume_once(
                                connection, lease,
                                consumer_name="worker-soak-consumer",
                                now=now(), handler=apply_probe,
                            )
                            assert applied is True
                            acknowledge(connection, lease, now=now())
                        handled.append((tenant_id, lease.event_id))
                idle_rounds = 0 if found else idle_rounds + 1
                if not found:
                    time.sleep(0.02)
        return handled

    try:
        pool.open(wait=True, timeout=20)
        with ThreadPoolExecutor(max_workers=8) as executor:
            producer_future = executor.submit(producer)
            consumer_futures = [
                executor.submit(consumer, index) for index in range(7)
            ]
            time.sleep(12)
            stop.set()
            producer_future.result(timeout=30)
            batches = [future.result(timeout=60) for future in consumer_futures]
    finally:
        stop.set()
        pool.close()

    completed = [item for batch in batches for item in batch]
    expected = list(produced)
    assert len(expected) >= 80, "soak producer did not sustain the minimum event volume"
    assert len(completed) == len(expected)
    assert len(set(completed)) == len(expected)
    assert set(completed) == set(expected)

    for tenant_id in tenant_ids:
        expected_count = sum(1 for item_tenant, _ in expected if item_tenant == tenant_id)
        with db() as connection:
            with connection.transaction():
                set_tenant(connection, tenant_id)
                assert connection.execute(
                    """SELECT count(*) FROM nexora.transactional_outbox
                       WHERE tenant_id=%s AND state='delivered'""",
                    (tenant_id,),
                ).fetchone()[0] == expected_count
                assert connection.execute(
                    """SELECT count(*) FROM nexora.outbox_consumer_probe
                       WHERE tenant_id=%s AND applied_count=1""",
                    (tenant_id,),
                ).fetchone()[0] == expected_count
                assert connection.execute(
                    """SELECT count(*) FROM nexora.outbox_inbox
                       WHERE tenant_id=%s AND consumer_name='worker-soak-consumer'""",
                    (tenant_id,),
                ).fetchone()[0] == expected_count


def test_supervised_worker_reconnects_after_real_postgres_backend_termination():
    """A terminated PostgreSQL session is discarded; supervision reconnects and delivers once."""
    from threading import Event
    from nexora.runtime.paper_execution import PostgresOutboxWorker

    tenant_id = tenant()
    event_id = "worker-reconnect-" + uuid.uuid4().hex
    started_at = now()
    topic = "paper.reconnect.probe"

    with db() as connection:
        with connection.transaction():
            enqueue(
                connection, tenant_id=tenant_id, event_id=event_id,
                topic=topic, payload={"event_id": event_id},
                occurred_at=started_at,
            )

    factory_calls = 0

    def reconnecting_factory():
        nonlocal factory_calls
        factory_calls += 1
        connection = db()
        if factory_calls == 1:
            backend_pid = connection.execute("SELECT pg_backend_pid()").fetchone()[0]
            connection.commit()
            with psycopg.connect(DSN, autocommit=True) as admin:
                terminated = admin.execute(
                    "SELECT pg_terminate_backend(%s)", (backend_pid,)
                ).fetchone()[0]
            assert terminated is True
        return connection

    def apply_once(connection, payload):
        connection.execute(
            """INSERT INTO nexora.outbox_consumer_probe
               (tenant_id,event_id,applied_count) VALUES (%s,%s,1)
               ON CONFLICT (tenant_id,event_id) DO UPDATE
               SET applied_count=nexora.outbox_consumer_probe.applied_count+1""",
            (tenant_id, payload["event_id"]),
        )
        return {"applied": True, "event_id": payload["event_id"]}

    worker = PostgresOutboxWorker(
        connect=reconnecting_factory,
        worker_id="real-reconnect-worker",
        consumer_name="real-reconnect-consumer",
        handlers={topic: apply_once},
        lease_seconds=30,
        max_attempts=3,
        retry_delay_seconds=1,
    )
    stop_event = Event()
    retry_events = []
    recovered_events = []
    batch_results = []

    def on_batch(result):
        batch_results.append(result)
        if result.delivered == 1:
            stop_event.set()

    worker.serve_supervised(
        tenant_id=tenant_id,
        stop_event=stop_event,
        poll_interval_seconds=0.01,
        base_backoff_seconds=0.01,
        max_backoff_seconds=0.02,
        max_consecutive_failures=3,
        clock=lambda: started_at + timedelta(seconds=2),
        on_retry=lambda count, delay, error: retry_events.append((count, error)),
        on_recovered=recovered_events.append,
        on_batch_result=on_batch,
    )

    assert factory_calls >= 2
    assert len(retry_events) == 1
    assert retry_events[0][0] == 1
    assert recovered_events == [1]
    assert len(batch_results) == 1
    assert (batch_results[0].claimed, batch_results[0].delivered,
            batch_results[0].retried, batch_results[0].dead_lettered) == (1, 1, 0, 0)

    with db() as connection:
        with connection.transaction():
            set_tenant(connection, tenant_id)
            assert connection.execute(
                """SELECT state FROM nexora.transactional_outbox
                   WHERE tenant_id=%s AND event_id=%s""",
                (tenant_id, event_id),
            ).fetchone() == ("delivered",)
            assert connection.execute(
                """SELECT count(*) FROM nexora.outbox_inbox
                   WHERE tenant_id=%s AND consumer_name=%s AND event_id=%s""",
                (tenant_id, "real-reconnect-consumer", event_id),
            ).fetchone() == (1,)
            assert connection.execute(
                """SELECT applied_count FROM nexora.outbox_consumer_probe
                   WHERE tenant_id=%s AND event_id=%s""",
                (tenant_id, event_id),
            ).fetchone() == (1,)


def _crash_during_claim_before_commit(dsn, tenant_id, event_id, claimed_at, pipe):
    """Claim the event, notify the parent, and block before PostgreSQL COMMIT."""
    connection = psycopg.connect(dsn)
    connection.execute("SET ROLE nexora_runtime")
    connection.commit()
    with connection.transaction():
        leases = claim(
            connection, tenant_id=tenant_id, worker_id="claim-crash-worker",
            now=claimed_at, lease_seconds=30, limit=1,
        )
        if len(leases) != 1 or leases[0].event_id != event_id:
            pipe.send("unexpected_claim_result")
            os._exit(41)
        pipe.send(("claim_update_uncommitted", leases[0].lease_token))
        pipe.recv()
    os._exit(42)


def test_sigkill_during_claim_transaction_rolls_back_lease_and_claim_audit():
    """A crash after claim UPDATE but before COMMIT leaves no lease or audit trace."""
    tenant_id = tenant()
    event_id = "claim-crash-" + uuid.uuid4().hex
    started_at = now()
    with db() as connection:
        with connection.transaction():
            enqueue(
                connection, tenant_id=tenant_id, event_id=event_id,
                topic="paper.claim.crash", payload={"event_id": event_id},
                occurred_at=started_at,
            )

    context = multiprocessing.get_context("spawn")
    parent_pipe, child_pipe = context.Pipe(duplex=True)
    process = context.Process(
        target=_crash_during_claim_before_commit,
        args=(WORKER_DSN, tenant_id, event_id, started_at + timedelta(seconds=1), child_pipe),
    )
    process.start()
    child_pipe.close()
    message = parent_pipe.recv()
    assert message[0] == "claim_update_uncommitted"
    process.kill()
    process.join(timeout=15)
    parent_pipe.close()
    assert process.exitcode == -9

    with db() as connection:
        with connection.transaction():
            set_tenant(connection, tenant_id)
            row = connection.execute(
                """SELECT state,worker_id,lease_token,attempts
                   FROM nexora.transactional_outbox
                   WHERE tenant_id=%s AND event_id=%s""",
                (tenant_id, event_id),
            ).fetchone()
            assert row == ("pending", None, None, 0)
            assert connection.execute(
                """SELECT count(*) FROM nexora.outbox_audit
                   WHERE tenant_id=%s AND event_id=%s AND action='claimed'""",
                (tenant_id, event_id),
            ).fetchone() == (0,)

    with db() as connection:
        with connection.transaction():
            recovered = claim(
                connection, tenant_id=tenant_id, worker_id="claim-recovery-worker",
                now=started_at + timedelta(seconds=2), lease_seconds=30, limit=1,
            )
    assert len(recovered) == 1
    assert recovered[0].event_id == event_id
    assert recovered[0].attempts == 1

    with db() as connection:
        with connection.transaction():
            set_tenant(connection, tenant_id)
            assert connection.execute(
                """SELECT state,attempts FROM nexora.transactional_outbox
                   WHERE tenant_id=%s AND event_id=%s""",
                (tenant_id, event_id),
            ).fetchone() == ("leased", 1)
            assert connection.execute(
                """SELECT count(*) FROM nexora.outbox_audit
                   WHERE tenant_id=%s AND event_id=%s AND action='claimed'""",
                (tenant_id, event_id),
            ).fetchone() == (1,)


@pytest.mark.parametrize("competitor_count", [8, 16, 32])
def test_expired_lease_takeover_is_fenced_under_simultaneous_worker_competition(competitor_count):
    """Only one concurrent contender takes an expired lease; prior owner stays fenced."""
    from threading import Barrier

    tenant_id = tenant()
    event_id = "lease-race-" + str(competitor_count) + "-" + uuid.uuid4().hex
    started_at = now()
    with db() as connection:
        with connection.transaction():
            enqueue(
                connection, tenant_id=tenant_id, event_id=event_id,
                topic="paper.lease.race", payload={"event_id": event_id},
                occurred_at=started_at,
            )

    with db() as connection:
        with connection.transaction():
            stale = claim(
                connection, tenant_id=tenant_id, worker_id="expired-lease-owner",
                now=started_at + timedelta(seconds=1), lease_seconds=5, limit=1,
            )[0]

    takeover_time = started_at + timedelta(seconds=7)
    barrier = Barrier(competitor_count)

    def contender(index):
        barrier.wait(timeout=30)
        with db() as connection:
            with connection.transaction():
                leases = claim(
                    connection, tenant_id=tenant_id,
                    worker_id=f"lease-race-{competitor_count}-{index}",
                    now=takeover_time, lease_seconds=30, limit=1,
                )
                return leases

    with ThreadPoolExecutor(max_workers=competitor_count) as executor:
        results = list(executor.map(contender, range(competitor_count)))

    winners = [lease for leases in results for lease in leases]
    assert len(winners) == 1
    current = winners[0]
    assert current.event_id == event_id
    assert current.lease_token != stale.lease_token

    def forbidden_stale_effect(connection, payload):
        connection.execute(
            """INSERT INTO nexora.outbox_consumer_probe
               (tenant_id,event_id,applied_count) VALUES (%s,%s,1)""",
            (tenant_id, payload["event_id"]),
        )
        return {"stale_effect": True}

    with db() as connection:
        with connection.transaction():
            with pytest.raises(LeaseLost):
                consume_once(
                    connection, stale, consumer_name="lease-race-fencing",
                    now=takeover_time + timedelta(seconds=1),
                    handler=forbidden_stale_effect,
                )
    with db() as connection:
        with connection.transaction():
            applied, _ = consume_once(
                connection, current, consumer_name="lease-race-fencing",
                now=takeover_time + timedelta(seconds=2),
                handler=lambda connection, payload: {"current_worker": True},
            )
            acknowledge(connection, current, now=takeover_time + timedelta(seconds=3))
            assert applied is True

    with db() as connection:
        with connection.transaction():
            set_tenant(connection, tenant_id)
            assert connection.execute(
                """SELECT state FROM nexora.transactional_outbox
                   WHERE tenant_id=%s AND event_id=%s""",
                (tenant_id, event_id),
            ).fetchone() == ("delivered",)
            assert connection.execute(
                """SELECT count(*) FROM nexora.outbox_inbox
                   WHERE tenant_id=%s AND consumer_name=%s AND event_id=%s""",
                (tenant_id, "lease-race-fencing", event_id),
            ).fetchone() == (1,)
            assert connection.execute(
                """SELECT count(*) FROM nexora.outbox_consumer_probe
                   WHERE tenant_id=%s AND event_id=%s""",
                (tenant_id, event_id),
            ).fetchone() == (0,)


def test_worker_recovery_metrics_artifact_contains_all_capacity_runs():
    artifact_value = os.getenv("NEXORA_WORKER_METRICS_PATH")
    if not artifact_value:
        pytest.skip("NEXORA_WORKER_METRICS_PATH is not configured")
    artifact_path = Path(artifact_value)
    assert artifact_path.is_file()
    artifact = json.loads(artifact_path.read_text(encoding="utf-8"))
    assert artifact.get("schema_version") == 1
    runs = artifact.get("runs", [])
    soak_runs = [item for item in runs if item.get("test_name") == "worker_pool_tenant_context_soak"]
    capacity_runs = [item for item in runs if item.get("test_name") == "worker_pool_capacity_matrix"]
    assert len(soak_runs) == 1
    assert {item.get("worker_count") for item in capacity_runs} == {8, 16, 32}
    for item in [*soak_runs, *capacity_runs]:
        assert item["elapsed_seconds"] > 0
        assert item["error_rate"] == 0
        assert item["worker_task_errors"] == 0
        assert item["latency_ms"]
    for item in capacity_runs:
        assert item["events_completed"] == item["events_expected"]
        assert item["duplicate_financial_effects"] == 0
        assert item["throughput_events_per_second"] > 0
        assert item["latency_ms"]["end_to_end_event"]["p95_ms"] is not None
        assert item["latency_ms"]["end_to_end_event"]["p99_ms"] is not None

