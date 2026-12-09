from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import uuid

import pytest

psycopg = pytest.importorskip("psycopg")
from nexora.execution.postgres_outbox import (
    LeaseLost, OutboxConflict, acknowledge, claim, enqueue, renew, reject, set_tenant,
)

DSN = os.getenv("NEXORA_TEST_POSTGRES_DSN")
pytestmark = pytest.mark.skipif(not DSN, reason="NEXORA_TEST_POSTGRES_DSN is not configured")
MIGRATION = Path(__file__).parents[1] / "migrations" / "phase5_transactional_outbox.sql"


@pytest.fixture(scope="module", autouse=True)
def schema():
    with psycopg.connect(DSN, autocommit=True) as conn:
        conn.execute(MIGRATION.read_text(encoding="utf-8"))
        conn.execute("TRUNCATE nexora.outbox_audit,nexora.transactional_outbox")
    yield
    with psycopg.connect(DSN, autocommit=True) as conn:
        conn.execute("TRUNCATE nexora.outbox_audit,nexora.transactional_outbox")


def db():
    return psycopg.connect(DSN)


def now():
    return datetime.now(timezone.utc)


def tenant():
    return "tenant-" + uuid.uuid4().hex


def test_enqueue_is_atomic_and_idempotent_with_conflict_detection():
    t, event = tenant(), "evt-" + uuid.uuid4().hex
    with db() as conn:
        with conn.transaction():
            set_tenant(conn, t)
            conn.execute("INSERT INTO nexora.risk_state_heads(tenant_id,account_key,current_version,as_of_ts,state_hash,audit_head_hash) VALUES (%s,%s,0,NULL,%s,%s) ON CONFLICT DO NOTHING",
                         (t, "atomic-test", "0"*64, "0"*64))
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
    def worker(name):
        with db() as conn:
            with conn.transaction():
                return claim(conn,tenant_id=t,worker_id=name,now=now(),limit=12)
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
    with db() as conn:
        with conn.transaction():
            first=claim(conn,tenant_id=t,worker_id="crashed-worker",now=start,lease_seconds=5,limit=1)[0]
    # Simulate process death: connection closes without acknowledgement.
    restarted=start+timedelta(seconds=6)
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
            lease=claim(conn,tenant_id=t,worker_id="worker",now=start,lease_seconds=5,limit=1)[0]
            renewed=renew(conn,lease,now=start+timedelta(seconds=2),lease_seconds=20)
            assert renewed>lease.lease_until
    with db() as conn:
        with conn.transaction():
            with pytest.raises(LeaseLost):
                acknowledge(conn,lease,now=start+timedelta(seconds=3))
    with db() as conn:
        with conn.transaction():
            set_tenant(conn,t)
            with pytest.raises(psycopg.Error):
                conn.execute("UPDATE nexora.outbox_audit SET action='dead'")
        conn.rollback()
