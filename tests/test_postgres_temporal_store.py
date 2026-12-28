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
        rights_terms_sha256="a" * 64,
        rights_metadata_sha256="b" * 64,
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
    assert len(params) == 22
    assert params[2:5] == ("D.USD.EUR.SP00.A", "1m", "licensed-feed")
    assert params[11:15] == ("dataset-a:series-a", "a" * 64, "b" * 64, 100)
    assert params[20] == "revision-1"
    assert params[21] == first[1].payload_sha256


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
                    numeric,numeric,text,text,text,bigint,bigint,bigint,bigint,bigint,bigint,text,text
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
                     numeric,numeric,text,text,text,bigint,bigint,bigint,bigint,bigint,bigint,text,text
                   )','EXECUTE'),
                 has_table_privilege('nexora_market_data_owner',
                   'nexora.market_observations','SELECT'),
                 has_table_privilege('nexora_market_data_owner',
                   'nexora.market_observations','INSERT'),
                 has_table_privilege('nexora_market_data_owner',
                   'nexora.market_observations','UPDATE'),
                 has_table_privilege('nexora_market_data_owner',
                   'nexora.market_observations','DELETE'),
                 has_table_privilege('nexora_market_data_runtime',
                   'nexora.public_series_rights_approvals','SELECT'),
                 has_table_privilege('nexora_market_data_runtime',
                   'nexora.public_series_rights_approvals','INSERT'),
                 has_table_privilege('nexora_market_data_owner',
                   'nexora.public_series_rights_approvals','SELECT'),
                 has_table_privilege('nexora_security_owner',
                   'nexora.public_series_rights_approvals','INSERT')"""
        ).fetchone()
        assert grants == (
            False, False, False, False, True, True, True, False, False,
            False, False, True, True,
        )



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


@pytest.mark.skipif(
    not os.getenv("NEXORA_TEST_POSTGRES_DSN"),
    reason="NEXORA_TEST_POSTGRES_DSN is not configured",
)
def test_postgres16_public_series_write_is_durable_revision_aware_and_tenant_scoped():
    import hashlib
    import time
    import psycopg
    from psycopg_pool import ConnectionPool

    from nexora.data.entitlements import (
        DataEntitlement, DataUsePurpose, EntitlementStatus,
    )
    from nexora.data.public_series_rights import PublicSeriesRightsManifest, RightsDecision
    from nexora.data.postgres_temporal_store import build_public_series_postgres_store

    now_ts = int(time.time())
    tenant_a, tenant_b = str(uuid4()), str(uuid4())
    instrument = "NEXORA.TEMPORAL." + uuid4().hex.upper()
    key_id = "temporal-pg16-v1"
    agreement_hash = "a" * 64
    tenant_ids = (tenant_a, tenant_b)

    with psycopg.connect(os.environ["NEXORA_TEST_POSTGRES_DSN"], autocommit=True) as conn:
        for index, tenant_id in enumerate(tenant_ids):
            conn.execute(
                """INSERT INTO nexora.tenants
                   (tenant_id,tenant_key,display_name,territory_code)
                   VALUES (%s,%s,%s,'DE')""",
                (tenant_id, "temporal-" + tenant_id, "Temporal Integration Tenant"),
            )
            conn.execute(
                """INSERT INTO nexora.tenant_memberships
                   (tenant_id,subject_id,role_code,status,scopes)
                   VALUES (%s,'user-1','analyst','active',ARRAY['market_data:write'])""",
                (tenant_id,),
            )
            conn.execute(
                """INSERT INTO nexora_private.tenant_context_keys
                   (key_id,tenant_id,secret,active,revoked_at)
                   VALUES (%s,%s,%s,true,NULL)""",
                (
                    key_id,
                    tenant_id,
                    hashlib.sha256(TEST_CONTEXT_KEY + tenant_id.encode("utf-8")).digest(),
                ),
            )
        instrument_id = conn.execute(
            """INSERT INTO nexora.instruments
               (canonical_symbol,asset_class,quote_currency,active)
               VALUES (%s,'fx','EUR',true)
               RETURNING instrument_id""",
            (instrument,),
        ).fetchone()[0]
        conn.execute(
            """INSERT INTO nexora.data_entitlements(
                 tenant_id,provider_id,instrument_scope,purpose_scope,allow_storage,
                 territory_code,valid_from,valid_until,retention_until,agreement_hash,status
               ) VALUES (
                 %s,'licensed-feed',ARRAY[%s],ARRAY['research'],true,'DE',
                 to_timestamp(%s),to_timestamp(%s),to_timestamp(%s),%s,'active'
               )""",
            (
                tenant_a, instrument, now_ts - 60, now_ts + 3600,
                now_ts + 3600, agreement_hash,
            ),
        )

        conn.execute(
            """INSERT INTO nexora.public_series_rights_approvals(
                 provider_id,series_id,rights_version,terms_sha256,metadata_sha256,
                 allowed_territories,purpose_scope,third_party_rights_verified,
                 decision,allow_storage,valid_from,valid_until,revalidate_at,
                 retention_until,approval_evidence_sha256,approved_by
               ) VALUES (
                 'licensed-feed','dataset-a:series-a',1,%s,%s,ARRAY['DE'],
                 ARRAY['research'],true,'approved',true,to_timestamp(%s),
                 to_timestamp(%s),to_timestamp(%s),to_timestamp(%s),%s,'independent-reviewer'
               )""",
            (
                "b" * 64, "c" * 64, now_ts - 60, now_ts + 3600,
                now_ts + 1800, now_ts + 3600, "d" * 64,
            ),
        )

    class IntegrationVerifier:
        def verify(self, token, *, issuer, audience, now_ts):
            assert token == "valid"
            return VerifiedTokenClaims(
                subject="user-1", issuer=issuer, audiences=(audience,),
                issued_at=now_ts - 10, not_before=now_ts - 10,
                expires_at=now_ts + 300, token_id="temporal-pg16-token",
            )

    class IntegrationMemberships:
        def get_membership(self, *, subject, tenant_id):
            if subject != "user-1" or tenant_id not in tenant_ids:
                return None
            return TenantMembership(
                subject, tenant_id, frozenset({"analyst"}),
                frozenset({"market_data:write"}), True,
            )

    authentication = AuthenticationBoundary(
        verifier=IntegrationVerifier(),
        memberships=IntegrationMemberships(),
        issuer="https://issuer.example",
        audience="nexora-api",
        revocations=NeverRevoked(),
    )
    pool = ConnectionPool(
        conninfo=os.environ["NEXORA_TEST_POSTGRES_DSN"],
        min_size=1,
        max_size=3,
        open=True,
    )
    database = PostgresTenantDatabase(
        pool=pool,
        authentication=authentication,
        tenant_context_signing_key=TEST_CONTEXT_KEY,
        tenant_context_key_id=key_id,
    )

    class IntegrationResolver:
        def resolve(self, *, bearer_token, tenant_id, provider_id, instrument, purpose, will_store, now_ts):
            if bearer_token != "valid":
                return None
            return DataEntitlement(
                tenant_id=tenant_id,
                provider_id=provider_id,
                territory_code="DE",
                instrument_scope=frozenset({instrument}),
                purpose_scope=frozenset({DataUsePurpose.RESEARCH}),
                valid_from_ts=now_ts - 60,
                valid_until_ts=now_ts + 3600,
                agreement_hash=agreement_hash,
                status=EntitlementStatus.ACTIVE,
                allow_storage=True,
                retention_until_ts=now_ts + 3600,
            )

    manifest = PublicSeriesRightsManifest(
        provider_id="licensed-feed",
        dataset_id="dataset-a",
        series_key="series-a",
        source_owner="Synthetic PG16 Test Publisher",
        source_url="https://data.example/series-a",
        terms_url="https://data.example/terms",
        licence_id="synthetic-test-licence",
        licence_version="1",
        terms_sha256="b" * 64,
        metadata_sha256="c" * 64,
        attribution_text="Synthetic PG16 integration fixture",
        allowed_territories=frozenset({"DE"}),
        purpose_scope=frozenset({DataUsePurpose.RESEARCH}),
        valid_from_ts=now_ts - 60,
        valid_until_ts=now_ts + 3600,
        revalidate_at_ts=now_ts + 1800,
        third_party_rights_verified=True,
        decision=RightsDecision.APPROVED,
        allow_storage=True,
    )
    store = build_public_series_postgres_store(
        database=database,
        resolver=IntegrationResolver(),
        rights_manifest=manifest,
    )

    timestamp = now_ts - 30
    candle = Candle(timestamp, 100.0, 101.0, 99.0, 100.5, 12.0)
    metadata = TemporalObservation(
        source_id="licensed-feed",
        series_id="dataset-a:series-a",
        instrument_id=instrument,
        event_ts=timestamp,
        published_ts=timestamp + 5,
        revision_ts=timestamp + 10,
        received_ts=timestamp + 15,
        ingested_ts=timestamp + 20,
        valuation_ts=timestamp,
        revision_id="revision-pg16-1",
        payload_sha256=candle_payload_sha256(candle),
    )
    args = dict(
        dataset_id="dataset-a",
        series_key="series-a",
        territory="DE",
        source="licensed-feed",
        fetched_at=now_ts - 1,
        bearer_token="valid",
        now_ts=now_ts,
        temporal_observations=(metadata,),
    )
    try:
        assert store.append(
            instrument, "1m", (candle,), tenant_id=tenant_a, **args
        ) == 1
        assert store.append(
            instrument, "1m", (candle,), tenant_id=tenant_a, **args
        ) == 0

        with psycopg.connect(os.environ["NEXORA_TEST_POSTGRES_DSN"]) as conn:
            persisted = conn.execute(
                """SELECT m.series_id,m.revision_id,p.payload_sha256,
                          p.event_ts,p.published_ts,p.revision_ts,p.received_ts,
                          p.ingested_ts,p.valuation_ts
                     FROM nexora.market_observations m
                     JOIN nexora.market_observation_temporal_provenance p
                       ON p.tenant_id=m.tenant_id
                      AND p.observed_at=m.observed_at
                      AND p.observation_id=m.observation_id
                    WHERE m.tenant_id=%s AND m.instrument_id=%s
                      AND m.observed_at=to_timestamp(%s)
                      AND m.source_id='licensed-feed'""",
                (tenant_a, instrument_id, timestamp),
            ).fetchall()
        assert persisted == [(
            "dataset-a:series-a", "revision-pg16-1", metadata.payload_sha256,
            timestamp, timestamp + 5, timestamp + 10, timestamp + 15,
            timestamp + 20, timestamp,
        )]

        # Two independent pooled connections racing the same revision must
        # serialize to one durable insert and one exact-content idempotent retry.
        from concurrent.futures import ThreadPoolExecutor

        concurrent_timestamp = timestamp + 1
        concurrent_candle = Candle(
            concurrent_timestamp, 100.0, 101.0, 99.0, 100.7, 13.0,
        )
        concurrent_metadata = TemporalObservation(
            source_id="licensed-feed",
            series_id="dataset-a:series-a",
            instrument_id=instrument,
            event_ts=concurrent_timestamp,
            published_ts=concurrent_timestamp + 5,
            revision_ts=concurrent_timestamp + 10,
            received_ts=concurrent_timestamp + 15,
            ingested_ts=concurrent_timestamp + 20,
            valuation_ts=concurrent_timestamp,
            revision_id="revision-pg16-concurrent",
            payload_sha256=candle_payload_sha256(concurrent_candle),
        )

        def concurrent_append(_):
            return store.append(
                instrument, "1m", (concurrent_candle,),
                tenant_id=tenant_a,
                **{**args, "temporal_observations": (concurrent_metadata,)},
            )

        with ThreadPoolExecutor(max_workers=2) as executor:
            concurrent_results = list(executor.map(concurrent_append, range(2)))
        assert sorted(concurrent_results) == [0, 1]

        # Direct EXECUTE cannot bypass the exact series-rights approval stored in DB.
        with pytest.raises(psycopg.errors.InsufficientPrivilege, match="database-approved rights"):
            store.store.store.append_with_provenance(
                instrument, "1m", (candle,),
                source="licensed-feed", fetched_at=now_ts - 1,
                tenant_id=tenant_a, bearer_token="valid", now_ts=now_ts,
                temporal_observations=(metadata,),
                rights_terms_sha256="e" * 64,
                rights_metadata_sha256="c" * 64,
            )

        changed = Candle(timestamp, 100.0, 101.0, 99.0, 100.6, 12.0)
        changed_metadata = TemporalObservation(
            source_id=metadata.source_id,
            series_id=metadata.series_id,
            instrument_id=metadata.instrument_id,
            event_ts=metadata.event_ts,
            published_ts=metadata.published_ts,
            revision_ts=metadata.revision_ts,
            received_ts=metadata.received_ts,
            ingested_ts=metadata.ingested_ts,
            valuation_ts=metadata.valuation_ts,
            revision_id=metadata.revision_id,
            payload_sha256=candle_payload_sha256(changed),
        )
        with pytest.raises(psycopg.errors.UniqueViolation):
            store.append(
                instrument, "1m", (changed,), tenant_id=tenant_a,
                **{**args, "temporal_observations": (changed_metadata,)},
            )

        with pytest.raises(PermissionError, match="no active storage entitlement"):
            store.append(instrument, "1m", (candle,), tenant_id=tenant_b, **args)

        # A newer append-only revocation supersedes the older approved version.
        with psycopg.connect(os.environ["NEXORA_TEST_POSTGRES_DSN"], autocommit=True) as conn:
            conn.execute(
                """INSERT INTO nexora.public_series_rights_approvals(
                     provider_id,series_id,rights_version,terms_sha256,metadata_sha256,
                     allowed_territories,purpose_scope,third_party_rights_verified,
                     decision,allow_storage,valid_from,valid_until,revalidate_at,
                     retention_until,approval_evidence_sha256,approved_by
                   ) VALUES (
                     'licensed-feed','dataset-a:series-a',2,%s,%s,ARRAY['DE'],
                     ARRAY['research'],true,'revoked',false,to_timestamp(%s),
                     to_timestamp(%s),to_timestamp(%s),to_timestamp(%s),%s,'rights-steward'
                   )""",
                (
                    "b" * 64, "c" * 64, now_ts - 60, now_ts + 3600,
                    now_ts + 1800, now_ts + 3600, "e" * 64,
                ),
            )
        with pytest.raises(psycopg.errors.InsufficientPrivilege, match="database-approved rights"):
            store.store.store.append_with_provenance(
                instrument, "1m", (candle,),
                source="licensed-feed", fetched_at=now_ts - 1,
                tenant_id=tenant_a, bearer_token="valid", now_ts=now_ts,
                temporal_observations=(metadata,),
                rights_terms_sha256="b" * 64,
                rights_metadata_sha256="c" * 64,
            )

        # Registry versions are strictly sequential; gaps cannot silently supersede rights.
        with psycopg.connect(os.environ["NEXORA_TEST_POSTGRES_DSN"], autocommit=True) as conn:
            with pytest.raises(
                psycopg.errors.CheckViolation,
                match="rights version must increase by exactly one",
            ):
                conn.execute(
                    """INSERT INTO nexora.public_series_rights_approvals(
                         provider_id,series_id,rights_version,terms_sha256,metadata_sha256,
                         allowed_territories,purpose_scope,third_party_rights_verified,
                         decision,allow_storage,valid_from,valid_until,revalidate_at,
                         retention_until,approval_evidence_sha256,approved_by
                       ) VALUES (
                         'licensed-feed','dataset-a:series-a',4,%s,%s,ARRAY['DE'],
                         ARRAY['research'],true,'revoked',false,to_timestamp(%s),
                         to_timestamp(%s),to_timestamp(%s),to_timestamp(%s),%s,'rights-steward'
                       )""",
                    (
                        "b" * 64, "c" * 64, now_ts - 60, now_ts + 3600,
                        now_ts + 1800, now_ts + 3600, "f" * 64,
                    ),
                )
            with pytest.raises(
                psycopg.errors.InsufficientPrivilege,
                match="rights approvals are append-only",
            ):
                conn.execute(
                    """UPDATE nexora.public_series_rights_approvals
                          SET decision='approved'
                        WHERE provider_id='licensed-feed'
                          AND series_id='dataset-a:series-a' AND rights_version=2"""
                )
            with pytest.raises(
                psycopg.errors.InsufficientPrivilege,
                match="rights approvals are append-only",
            ):
                conn.execute(
                    """DELETE FROM nexora.public_series_rights_approvals
                        WHERE provider_id='licensed-feed'
                          AND series_id='dataset-a:series-a' AND rights_version=2"""
                )
            with pytest.raises(
                psycopg.errors.InsufficientPrivilege,
                match="rights approvals are append-only",
            ):
                conn.execute("TRUNCATE TABLE nexora.public_series_rights_approvals")

            privileges = conn.execute(
                """SELECT
                     has_table_privilege('nexora_security_owner',
                       'nexora.public_series_rights_approvals','INSERT'),
                     has_table_privilege('nexora_market_data_owner',
                       'nexora.public_series_rights_approvals','SELECT'),
                     has_table_privilege('nexora_market_data_owner',
                       'nexora.public_series_rights_approvals','INSERT'),
                     has_table_privilege('nexora_market_data_runtime',
                       'nexora.public_series_rights_approvals','SELECT'),
                     has_table_privilege('nexora_market_data_runtime',
                       'nexora.public_series_rights_approvals','INSERT'),
                     has_table_privilege('nexora_api_runtime',
                       'nexora.public_series_rights_approvals','SELECT'),
                     has_table_privilege('nexora_market_data_runtime',
                       'nexora.market_observations','SELECT'),
                     has_table_privilege('nexora_market_data_runtime',
                       'nexora.market_observation_temporal_provenance','SELECT'),
                     has_table_privilege('nexora_market_data_runtime',
                       'nexora.data_entitlements','SELECT'),
                     has_table_privilege('nexora_market_data_runtime',
                       'nexora.tenants','SELECT'),
                     has_table_privilege('nexora_market_data_runtime',
                       'nexora.instruments','SELECT'),
                     has_function_privilege('nexora_market_data_runtime',
                       'nexora.ingest_market_observation_with_temporal_provenance(timestamptz,uuid,text,text,text,timestamptz,numeric,numeric,numeric,numeric,numeric,text,text,text,bigint,bigint,bigint,bigint,bigint,bigint,text,text)','EXECUTE'),
                     has_function_privilege('nexora_api_runtime',
                       'nexora.ingest_market_observation_with_temporal_provenance(timestamptz,uuid,text,text,text,timestamptz,numeric,numeric,numeric,numeric,numeric,text,text,text,bigint,bigint,bigint,bigint,bigint,bigint,text,text)','EXECUTE')"""
            ).fetchone()
            assert privileges == (True, True, False, False, False, False,
                                  False, False, False, False, False, True, False)

            # The market-data runtime can invoke the ingestion API, but cannot read the global registry.
            conn.execute("SET ROLE nexora_market_data_runtime")
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                conn.execute("SELECT count(*) FROM nexora.public_series_rights_approvals")
            conn.execute("RESET ROLE")
    finally:
        database.close()
