"""PostgreSQL row-lock race regressions for human approval revocation/consumption.

These tests use two independent PostgreSQL connections. They verify the database
serialization contract relied on by PostgresApprovalStore.revoke() and
PostgresPaperOrderStore.create_approved_order(); they do not replace authenticated
service-boundary tests or deployed Staging acceptance.
"""
from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from uuid import uuid4

import pytest


@pytest.fixture
def postgres_dsn():
    value = os.getenv("NEXORA_TEST_POSTGRES_DSN")
    if not value:
        pytest.skip("NEXORA_TEST_POSTGRES_DSN is not configured")
    pytest.importorskip("psycopg")
    return value


def _seed_approval(connection):
    from datetime import datetime, timedelta, timezone

    tenant_id, portfolio_id, instrument_id, approval_id = (uuid4() for _ in range(4))
    now = datetime.now(timezone.utc)
    connection.execute(
        "INSERT INTO nexora.tenants(tenant_id,tenant_key,display_name,territory_code) VALUES (%s,%s,%s,'DE')",
        (tenant_id, f"race-{tenant_id}", "Approval Race Tenant"),
    )
    connection.execute(
        """INSERT INTO nexora.portfolios(tenant_id,portfolio_id,name,base_currency)
           VALUES (%s,%s,'Race portfolio','EUR')""",
        (tenant_id, portfolio_id),
    )
    connection.execute(
        """INSERT INTO nexora.instruments(instrument_id,canonical_symbol,asset_class,quote_currency)
           VALUES (%s,%s,'fx','EUR')""",
        (instrument_id, f"RACE_{instrument_id.hex[:10].upper()}"),
    )
    connection.execute(
        """INSERT INTO nexora.human_approvals
           (tenant_id,approval_id,nonce_hash,initiator_subject,approver_subject,
            decision_hash,action_scope,authentication_strength,mfa_verified_at,expires_at,
            portfolio_id,instrument_id)
           VALUES (%s,%s,%s,'initiator','risk-admin',%s,'paper_order:create',
                   'mfa',%s,%s,%s,%s)""",
        (tenant_id, approval_id, uuid4().hex + "0" * 32, "d" * 64,
         now - timedelta(seconds=5), now + timedelta(minutes=5),
         portfolio_id, instrument_id),
    )
    return tenant_id, approval_id


def test_revoke_wins_race_and_consumer_cannot_create_order(postgres_dsn):
    """Revocation locks first; a second connection must observe revoked state."""
    psycopg = pytest.importorskip("psycopg")
    with psycopg.connect(postgres_dsn, autocommit=True) as setup:
        tenant_id, approval_id = _seed_approval(setup)

    revoke_locked = Event()
    consumer_started = Event()

    def revoke():
        with psycopg.connect(postgres_dsn) as conn:
            with conn.transaction():
                row = conn.execute(
                    """SELECT consumed_at,revoked_at FROM nexora.human_approvals
                       WHERE tenant_id=%s AND approval_id=%s FOR UPDATE""",
                    (tenant_id, approval_id),
                ).fetchone()
                assert row == (None, None)
                revoke_locked.set()
                assert consumer_started.wait(timeout=5)
                conn.execute(
                    """UPDATE nexora.human_approvals
                       SET revoked_at=clock_timestamp(),revoked_by='risk-admin',
                           revocation_reason='race test'
                       WHERE tenant_id=%s AND approval_id=%s
                         AND consumed_at IS NULL AND revoked_at IS NULL""",
                    (tenant_id, approval_id),
                )

    def consume():
        assert revoke_locked.wait(timeout=5)
        consumer_started.set()
        with psycopg.connect(postgres_dsn) as conn:
            with conn.transaction():
                row = conn.execute(
                    """SELECT consumed_at,revoked_at FROM nexora.human_approvals
                       WHERE tenant_id=%s AND approval_id=%s FOR UPDATE""",
                    (tenant_id, approval_id),
                ).fetchone()
                assert row is not None
                if row[0] is not None or row[1] is not None:
                    return False
                updated = conn.execute(
                    """UPDATE nexora.human_approvals SET consumed_at=clock_timestamp()
                       WHERE tenant_id=%s AND approval_id=%s
                         AND consumed_at IS NULL AND revoked_at IS NULL
                       RETURNING approval_id""",
                    (tenant_id, approval_id),
                ).fetchone()
                return updated is not None

    with ThreadPoolExecutor(max_workers=2) as pool:
        revoke_future = pool.submit(revoke)
        consume_future = pool.submit(consume)
        revoke_future.result(timeout=10)
        assert consume_future.result(timeout=10) is False

    with psycopg.connect(postgres_dsn, autocommit=True) as verify:
        row = verify.execute(
            """SELECT consumed_at,revoked_at FROM nexora.human_approvals
               WHERE tenant_id=%s AND approval_id=%s""",
            (tenant_id, approval_id),
        ).fetchone()
        assert row[0] is None
        assert row[1] is not None


def test_consumption_wins_race_and_revocation_cannot_revoke_consumed_approval(postgres_dsn):
    """Consumption locks first; a second connection must observe consumed state."""
    psycopg = pytest.importorskip("psycopg")
    with psycopg.connect(postgres_dsn, autocommit=True) as setup:
        tenant_id, approval_id = _seed_approval(setup)

    consume_locked = Event()
    revoke_started = Event()

    def consume():
        with psycopg.connect(postgres_dsn) as conn:
            with conn.transaction():
                row = conn.execute(
                    """SELECT consumed_at,revoked_at FROM nexora.human_approvals
                       WHERE tenant_id=%s AND approval_id=%s FOR UPDATE""",
                    (tenant_id, approval_id),
                ).fetchone()
                assert row == (None, None)
                updated = conn.execute(
                    """UPDATE nexora.human_approvals SET consumed_at=clock_timestamp()
                       WHERE tenant_id=%s AND approval_id=%s
                         AND consumed_at IS NULL AND revoked_at IS NULL
                       RETURNING approval_id""",
                    (tenant_id, approval_id),
                ).fetchone()
                assert updated is not None
                consume_locked.set()
                assert revoke_started.wait(timeout=5)

    def revoke():
        assert consume_locked.wait(timeout=5)
        revoke_started.set()
        with psycopg.connect(postgres_dsn) as conn:
            with conn.transaction():
                row = conn.execute(
                    """SELECT consumed_at,revoked_at FROM nexora.human_approvals
                       WHERE tenant_id=%s AND approval_id=%s FOR UPDATE""",
                    (tenant_id, approval_id),
                ).fetchone()
                assert row is not None
                if row[0] is not None or row[1] is not None:
                    return False
                updated = conn.execute(
                    """UPDATE nexora.human_approvals
                       SET revoked_at=clock_timestamp(),revoked_by='risk-admin',
                           revocation_reason='race test'
                       WHERE tenant_id=%s AND approval_id=%s
                         AND consumed_at IS NULL AND revoked_at IS NULL
                       RETURNING approval_id""",
                    (tenant_id, approval_id),
                ).fetchone()
                return updated is not None

    with ThreadPoolExecutor(max_workers=2) as pool:
        consume_future = pool.submit(consume)
        revoke_future = pool.submit(revoke)
        consume_future.result(timeout=10)
        assert revoke_future.result(timeout=10) is False

    with psycopg.connect(postgres_dsn, autocommit=True) as verify:
        row = verify.execute(
            """SELECT consumed_at,revoked_at FROM nexora.human_approvals
               WHERE tenant_id=%s AND approval_id=%s""",
            (tenant_id, approval_id),
        ).fetchone()
        assert row[0] is not None
        assert row[1] is None
