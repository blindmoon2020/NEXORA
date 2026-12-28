from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import os
from uuid import uuid4

import pytest

from nexora.data.models import Candle
from nexora.data.temporal_integrity import TemporalObservation, candle_payload_sha256
from nexora.data.postgres_temporal_store import PostgresTemporalMarketObservationWriter
from nexora.security.identity import (
    AuthenticationBoundary, TenantMembership, VerifiedTokenClaims,
)
from nexora.storage.postgres import PostgresTenantDatabase


TEST_CONTEXT_KEY = bytes.fromhex("99" * 32)
TEST_CONTEXT_KEY_ID = "temporal-market-test-v1"


class Verifier:
    def verify(self, token, *, issuer, audience, now_ts):
        assert token == "valid"
        return VerifiedTokenClaims(
            subject="user-1", issuer=issuer, audiences=(audience,),
            issued_at=now_ts - 1, not_before=now_ts - 1,
            expires_at=now_ts + 300, token_id="temporal-market-token",
        )


class NeverRevoked:
    def register_session_and_check(self, *, issuer, token_id, subject, tenant_id, expires_at):
        return False


class Result:
    def __init__(self, rows=()):
        self.rows = list(rows)

    def fetchone(self):
        return self.rows[0] if self.rows else None


class Connection:
    def __init__(self, function_results):
        self.function_results = list(function_results)
        self.function_calls = []
        self.function_attempts = []
        self.in_transaction = False

    @contextmanager
    def transaction(self):
        before = len(self.function_calls)
        self.in_transaction = True
        try:
            yield self
        except Exception:
            del self.function_calls[before:]
            raise
        finally:
            self.in_transaction = False

    def execute(self, query, params=()):
        assert self.in_transaction
        if "SELECT nexora.ingest_market_observation_with_temporal_provenance" in query:
            self.function_attempts.append((query, params))
            rows = self.function_results.pop(0) if self.function_results else []
            result = Result(rows)
            if result.fetchone() is not None:
                self.function_calls.append((query, params))
                return Result(rows)
            return result
        if "pg_backend_pid" in query:
            return Result([(123, "456")])
        return Result()


class Pool:
    def __init__(self, connection):
        self.connection_obj = connection

    @contextmanager
    def connection(self):
        yield self.connection_obj

    def close(self):
        pass


def make_writer(*, function_results, scopes=frozenset({"market_data:write"})):
    connection = Connection(function_results)

    class Memberships:
        def get_membership(self, *, subject, tenant_id):
            if subject != "user-1":
                return None
            return TenantMembership(
                subject, tenant_id, frozenset({"analyst"}), scopes, True,
            )

    authentication = AuthenticationBoundary(
        verifier=Verifier(), memberships=Memberships(),
        issuer="https://issuer.example", audience="nexora-api",
        revocations=NeverRevoked(),
    )
    database = PostgresTenantDatabase(
        pool=Pool(connection), authentication=authentication,
        tenant_context_signing_key=TEST_CONTEXT_KEY,
        tenant_context_key_id=TEST_CONTEXT_KEY_ID,
    )
    return PostgresTemporalMarketObservationWriter(database), connection


def candle_and_provenance(*, timestamp=100, revision_id="revision-1"):
    candle = Candle(timestamp, 100.0, 101.0, 99.0, 100.5, 12.0)
    metadata = TemporalObservation(
        source_id="licensed-feed",
        series_id="dataset-a:series-a",
        instrument_id="D.USD.EUR.SP00.A",
        event_ts=timestamp,
        published_ts=timestamp + 1,
        revision_ts=timestamp + 2,
        received_ts=timestamp + 3,
        ingested_ts=timestamp + 4,
        valuation_ts=timestamp,
        revision_id=revision_id,
        payload_sha256=candle_payload_sha256(candle),
    )
    return candle, metadata


def append(writer, candles, metadata, *, tenant_id=None, **overrides):
    args = dict(
        source="licensed-feed",
        fetched_at=150,
        tenant_id=tenant_id or str(uuid4()),
        bearer_token="valid",
        now_ts=200,
        temporal_observations=metadata,
    )
    args.update(overrides)
    return writer.append_with_provenance(
        "D.USD.EUR.SP00.A", "1m", candles, **args
    )


def test_temporal_writer_uses_atomic_database_function_and_persists_revision_fields():
    writer, connection = make_writer(function_results=[[(True,)], [(False,)]])
    first = candle_and_provenance()
    second = candle_and_provenance(timestamp=101, revision_id="revision-2")
    inserted = append(
        writer,
        (first[0], second[0]),
        (first[1], second[1]),
    )
    assert inserted == 1
    assert len(connection.function_calls) == 2
    query, params = connection.function_calls[0]
    assert "nexora.ingest_market_observation_with_temporal_provenance" in query
    assert len(params) == 20
    assert params[2:5] == ("D.USD.EUR.SP00.A", "1m", "licensed-feed")
    assert params[11:13] == ("dataset-a:series-a", 100)
    assert params[18] == "revision-1"
    assert params[19] == first[1].payload_sha256


def test_temporal_writer_rolls_back_entire_batch_when_later_entitlement_is_missing():
    writer, connection = make_writer(function_results=[[(True,)], [(None,)]])
    first = candle_and_provenance()
    second = candle_and_provenance(timestamp=101, revision_id="revision-2")
    with pytest.raises(PermissionError, match="no active storage entitlement"):
        append(writer, (first[0], second[0]), (first[1], second[1]))
    assert len(connection.function_attempts) == 2
    assert connection.function_calls == []


def test_temporal_writer_rejects_identity_and_digest_mismatch_before_database_access():
    writer, connection = make_writer(function_results=[[(True,)]])
    candle, metadata = candle_and_provenance()
    wrong_instrument = TemporalObservation(
        source_id=metadata.source_id, series_id=metadata.series_id,
        instrument_id="OTHER.INSTRUMENT", event_ts=metadata.event_ts,
        published_ts=metadata.published_ts, revision_ts=metadata.revision_ts,
        received_ts=metadata.received_ts, ingested_ts=metadata.ingested_ts,
        valuation_ts=metadata.valuation_ts, revision_id=metadata.revision_id,
        payload_sha256=metadata.payload_sha256,
    )
    with pytest.raises(ValueError, match="identity"):
        append(writer, (candle,), (wrong_instrument,))
    wrong_digest = TemporalObservation(
        source_id=metadata.source_id, series_id=metadata.series_id,
        instrument_id=metadata.instrument_id, event_ts=metadata.event_ts,
        published_ts=metadata.published_ts, revision_ts=metadata.revision_ts,
        received_ts=metadata.received_ts, ingested_ts=metadata.ingested_ts,
        valuation_ts=metadata.valuation_ts, revision_id=metadata.revision_id,
        payload_sha256="f" * 64,
    )
    with pytest.raises(ValueError, match="digest"):
        append(writer, (candle,), (wrong_digest,))
    assert connection.function_calls == []


def test_temporal_writer_requires_dedicated_market_data_write_scope():
    writer, connection = make_writer(
        function_results=[[(True,)]], scopes=frozenset({"market_data:read"}),
    )
    candle, metadata = candle_and_provenance()
    with pytest.raises(PermissionError, match="market_data:write"):
        append(writer, (candle,), (metadata,))
    assert connection.function_calls == []


@pytest.mark.skipif(
    not os.getenv("NEXORA_TEST_POSTGRES_DSN"),
    reason="NEXORA_TEST_POSTGRES_DSN is not configured",
)
def test_postgres16_temporal_provenance_schema_is_forced_rls_and_execute_only():
    import psycopg

    with psycopg.connect(os.environ["NEXORA_TEST_POSTGRES_DSN"]) as connection:
        rls = connection.execute(
            """SELECT relrowsecurity, relforcerowsecurity
                 FROM pg_class
                WHERE oid='nexora.market_observation_temporal_provenance'::regclass"""
        ).fetchone()
        assert rls == (True, True)
        function = connection.execute(
            """SELECT p.prosecdef, owner.rolname
                 FROM pg_proc p
                 JOIN pg_roles owner ON owner.oid=p.proowner
                WHERE p.oid='nexora.ingest_market_observation_with_temporal_provenance(
                    timestamptz,uuid,text,text,text,timestamptz,numeric,numeric,numeric,
                    numeric,numeric,text,bigint,bigint,bigint,bigint,bigint,bigint,text,text
                )'::regprocedure"""
        ).fetchone()
        assert function == (True, "nexora_market_data_owner")
        grants = connection.execute(
            """SELECT
                 has_table_privilege('nexora_market_data_runtime',
                   'nexora.market_observation_temporal_provenance','SELECT'),
                 has_table_privilege('nexora_market_data_runtime',
                   'nexora.market_observation_temporal_provenance','INSERT'),
                 has_table_privilege('nexora_market_data_runtime',
                   'nexora.market_observation_temporal_provenance','UPDATE'),
                 has_table_privilege('nexora_market_data_runtime',
                   'nexora.market_observation_temporal_provenance','DELETE'),
                 has_function_privilege('nexora_market_data_runtime',
                   'nexora.ingest_market_observation_with_temporal_provenance(
                     timestamptz,uuid,text,text,text,timestamptz,numeric,numeric,numeric,
                     numeric,numeric,text,bigint,bigint,bigint,bigint,bigint,bigint,text,text
                   )','EXECUTE')"""
        ).fetchone()
        assert grants == (False, False, False, False, True)



def test_factory_wires_public_series_rights_entitlement_and_postgres_provenance():
    from nexora.data.entitlements import DataUsePurpose, EntitlementAwareCandleStore
    from nexora.data.public_series_rights import PublicSeriesRightsManifest, RightsDecision
    from nexora.data.public_series_store import PublicSeriesCandleStore
    from nexora.data.postgres_temporal_store import build_public_series_postgres_store

    writer, _ = make_writer(function_results=[])

    class Resolver:
        def resolve(self, **kwargs):
            return None

    manifest = PublicSeriesRightsManifest(
        provider_id="licensed-feed",
        dataset_id="dataset-a",
        series_key="series-a",
        source_owner="Official Statistical Publisher",
        source_url="https://data.example/series-a",
        terms_url="https://data.example/terms",
        licence_id="test-licence",
        licence_version="1",
        terms_sha256="a" * 64,
        metadata_sha256="b" * 64,
        attribution_text="Source: Official Statistical Publisher",
        allowed_territories=frozenset({"DE"}),
        purpose_scope=frozenset({DataUsePurpose.RESEARCH}),
        valid_from_ts=1,
        valid_until_ts=1000,
        revalidate_at_ts=900,
        third_party_rights_verified=True,
        decision=RightsDecision.APPROVED,
        allow_storage=True,
    )
    store = build_public_series_postgres_store(
        database=writer._database,
        resolver=Resolver(),
        rights_manifest=manifest,
    )
    assert isinstance(store, PublicSeriesCandleStore)
    assert isinstance(store.store, EntitlementAwareCandleStore)
    assert isinstance(store.store.store, PostgresTemporalMarketObservationWriter)
