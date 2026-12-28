-- NEXORA migration 0038: database-backed, versioned public-series rights.
-- Keep migration 0037 immutable: this migration replaces its ingestion routine
-- with the exact series-rights approval gate and preserves checksum history.

-- Database-backed, versioned approval registry for exact public data series.
-- Global rights catalogue; tenant-specific data_entitlements remain a separate gate.
CREATE TABLE IF NOT EXISTS nexora.public_series_rights_approvals (
    provider_id text NOT NULL CHECK (provider_id=btrim(provider_id) AND length(provider_id) BETWEEN 1 AND 160),
    series_id text NOT NULL CHECK (series_id=btrim(series_id) AND length(series_id) BETWEEN 3 AND 240),
    rights_version integer NOT NULL CHECK (rights_version > 0),
    terms_sha256 char(64) NOT NULL CHECK (terms_sha256 ~ '^[0-9a-f]{64}$'),
    metadata_sha256 char(64) NOT NULL CHECK (metadata_sha256 ~ '^[0-9a-f]{64}$'),
    allowed_territories text[] NOT NULL CHECK (cardinality(allowed_territories) > 0),
    purpose_scope text[] NOT NULL CHECK (cardinality(purpose_scope) > 0),
    third_party_rights_verified boolean NOT NULL,
    decision text NOT NULL CHECK (decision IN ('approved','conditional','rejected','revoked')),
    allow_storage boolean NOT NULL DEFAULT false,
    valid_from timestamptz NOT NULL,
    valid_until timestamptz NOT NULL,
    revalidate_at timestamptz NOT NULL,
    retention_until timestamptz NOT NULL,
    approval_evidence_sha256 char(64) NOT NULL CHECK (approval_evidence_sha256 ~ '^[0-9a-f]{64}$'),
    approved_by text NOT NULL CHECK (approved_by=btrim(approved_by) AND length(approved_by) BETWEEN 1 AND 160),
    recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    PRIMARY KEY (provider_id,series_id,rights_version),
    CHECK (valid_from < revalidate_at AND revalidate_at < valid_until),
    CHECK (retention_until > valid_from AND retention_until <= valid_until)
);
ALTER TABLE nexora.public_series_rights_approvals OWNER TO nexora_security_owner;
REVOKE ALL ON nexora.public_series_rights_approvals FROM PUBLIC,
    nexora_runtime,nexora_operations_runtime,nexora_api_runtime,nexora_market_data_runtime;
GRANT SELECT ON nexora.public_series_rights_approvals TO nexora_market_data_owner;
GRANT INSERT ON nexora.public_series_rights_approvals TO nexora_security_owner;

CREATE OR REPLACE FUNCTION nexora.lock_public_series_rights_version()
RETURNS trigger
LANGUAGE plpgsql
SET search_path=pg_catalog,nexora
AS $function$
DECLARE
    v_latest_version integer;
BEGIN
    PERFORM pg_advisory_xact_lock(hashtextextended(NEW.provider_id || ':' || NEW.series_id,0));
    SELECT COALESCE(max(rights_version),0)
      INTO v_latest_version
      FROM nexora.public_series_rights_approvals
     WHERE provider_id=NEW.provider_id AND series_id=NEW.series_id;
    IF NEW.rights_version <> v_latest_version + 1 THEN
        RAISE EXCEPTION 'public series rights version must increase by exactly one'
            USING ERRCODE='23514';
    END IF;
    RETURN NEW;
END
$function$;
ALTER FUNCTION nexora.lock_public_series_rights_version() OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora.lock_public_series_rights_version() FROM PUBLIC;
DROP TRIGGER IF EXISTS public_series_rights_version_lock ON nexora.public_series_rights_approvals;
CREATE TRIGGER public_series_rights_version_lock
    BEFORE INSERT ON nexora.public_series_rights_approvals
    FOR EACH ROW EXECUTE FUNCTION nexora.lock_public_series_rights_version();

CREATE OR REPLACE FUNCTION nexora.reject_public_series_rights_mutation()
RETURNS trigger LANGUAGE plpgsql AS $function$
BEGIN
    RAISE EXCEPTION 'public series rights approvals are append-only; publish a new version'
        USING ERRCODE='42501';
END
$function$;
ALTER FUNCTION nexora.reject_public_series_rights_mutation() OWNER TO nexora_security_owner;
REVOKE ALL ON FUNCTION nexora.reject_public_series_rights_mutation() FROM PUBLIC;
DROP TRIGGER IF EXISTS public_series_rights_immutable ON nexora.public_series_rights_approvals;
CREATE TRIGGER public_series_rights_immutable
    BEFORE UPDATE OR DELETE ON nexora.public_series_rights_approvals
    FOR EACH ROW EXECUTE FUNCTION nexora.reject_public_series_rights_mutation();
DROP TRIGGER IF EXISTS public_series_rights_no_truncate ON nexora.public_series_rights_approvals;
CREATE TRIGGER public_series_rights_no_truncate
    BEFORE TRUNCATE ON nexora.public_series_rights_approvals
    FOR EACH STATEMENT EXECUTE FUNCTION nexora.reject_public_series_rights_mutation();


DROP FUNCTION IF EXISTS nexora.ingest_market_observation_with_temporal_provenance(
    timestamptz,uuid,text,text,text,timestamptz,numeric,numeric,numeric,numeric,numeric,
    text,bigint,bigint,bigint,bigint,bigint,bigint,text,text
);

CREATE OR REPLACE FUNCTION nexora.ingest_market_observation_with_temporal_provenance(
    p_observed_at timestamptz,
    p_observation_id uuid,
    p_instrument_symbol text,
    p_interval_code text,
    p_source_id text,
    p_fetched_at timestamptz,
    p_open numeric,
    p_high numeric,
    p_low numeric,
    p_close numeric,
    p_volume numeric,
    p_series_id text,
    p_rights_terms_sha256 text,
    p_rights_metadata_sha256 text,
    p_event_ts bigint,
    p_published_ts bigint,
    p_revision_ts bigint,
    p_received_ts bigint,
    p_ingested_ts bigint,
    p_valuation_ts bigint,
    p_revision_id text,
    p_payload_sha256 text
)
RETURNS boolean
LANGUAGE plpgsql
VOLATILE
SECURITY DEFINER
SET search_path=pg_catalog,nexora,nexora_private
AS $function$
DECLARE
    v_tenant_text text;
    v_tenant_id uuid;
    v_now timestamptz := clock_timestamp();
    v_instrument_id uuid;
    v_entitlement_id uuid;
    v_agreement_hash char(64);
    v_rights nexora.public_series_rights_approvals%ROWTYPE;
    v_existing nexora.market_observations%ROWTYPE;
    v_existing_provenance nexora.market_observation_temporal_provenance%ROWTYPE;
    v_inserted_id uuid;
    v_rows integer;
BEGIN
    v_tenant_text := nexora_private.current_tenant_id();
    IF v_tenant_text IS NULL THEN
        RAISE EXCEPTION 'authenticated tenant context is required'
            USING ERRCODE='42501';
    END IF;
    v_tenant_id := v_tenant_text::uuid;
    IF NOT nexora_private.current_has_scope('market_data:write') THEN
        RAISE EXCEPTION 'market_data:write scope is required'
            USING ERRCODE='42501';
    END IF;

    IF p_observed_at IS NULL OR p_observation_id IS NULL
       OR p_instrument_symbol IS NULL OR p_instrument_symbol<>btrim(p_instrument_symbol)
       OR length(p_instrument_symbol) NOT BETWEEN 1 AND 160
       OR p_interval_code IS NULL OR p_interval_code<>btrim(p_interval_code)
       OR length(p_interval_code) NOT BETWEEN 1 AND 32
       OR p_source_id IS NULL OR p_source_id<>btrim(p_source_id)
       OR length(p_source_id) NOT BETWEEN 1 AND 160
       OR p_fetched_at IS NULL OR p_fetched_at<p_observed_at OR p_fetched_at>v_now
       OR p_series_id IS NULL OR p_series_id<>btrim(p_series_id)
       OR length(p_series_id) NOT BETWEEN 1 AND 240
       OR p_event_ts IS NULL OR p_published_ts IS NULL OR p_revision_ts IS NULL
       OR p_received_ts IS NULL OR p_ingested_ts IS NULL OR p_valuation_ts IS NULL
       OR p_revision_id IS NULL OR p_revision_id<>btrim(p_revision_id)
       OR length(p_revision_id) NOT BETWEEN 1 AND 200
       OR p_payload_sha256 IS NULL OR p_payload_sha256 !~ '^[0-9a-f]{64}$'
       OR p_rights_terms_sha256 IS NULL OR p_rights_terms_sha256 !~ '^[0-9a-f]{64}$'
       OR p_rights_metadata_sha256 IS NULL OR p_rights_metadata_sha256 !~ '^[0-9a-f]{64}$'
       OR p_event_ts<>floor(extract(epoch FROM p_observed_at))::bigint
       OR p_event_ts<0 OR p_published_ts<p_event_ts
       OR p_revision_ts<p_published_ts OR p_received_ts<p_revision_ts
       OR p_ingested_ts<p_received_ts
       OR p_valuation_ts<p_event_ts OR p_valuation_ts>p_ingested_ts
       OR p_ingested_ts>floor(extract(epoch FROM v_now))::bigint THEN
        RAISE EXCEPTION 'temporal provenance identity or chronology is invalid'
            USING ERRCODE='22023';
    END IF;

    IF p_open IS NULL OR p_high IS NULL OR p_low IS NULL OR p_close IS NULL
       OR p_volume IS NULL
       OR p_open::text IN ('NaN','Infinity','-Infinity')
       OR p_high::text IN ('NaN','Infinity','-Infinity')
       OR p_low::text IN ('NaN','Infinity','-Infinity')
       OR p_close::text IN ('NaN','Infinity','-Infinity')
       OR p_volume::text IN ('NaN','Infinity','-Infinity')
       OR p_open<=0 OR p_high<=0 OR p_low<=0 OR p_close<=0 OR p_volume<0
       OR p_high<GREATEST(p_open,p_close,p_low)
       OR p_low>LEAST(p_open,p_close,p_high) THEN
        RAISE EXCEPTION 'market observation numeric values are invalid'
            USING ERRCODE='22023';
    END IF;

    SELECT i.instrument_id INTO v_instrument_id
      FROM nexora.instruments AS i
     WHERE i.canonical_symbol=p_instrument_symbol AND i.active;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'active instrument is not registered'
            USING ERRCODE='22023';
    END IF;

    SELECT e.entitlement_id,e.agreement_hash
      INTO v_entitlement_id,v_agreement_hash
      FROM nexora.data_entitlements AS e
      JOIN nexora.tenants AS t ON t.tenant_id=e.tenant_id
     WHERE e.tenant_id=v_tenant_id
       AND e.provider_id=p_source_id
       AND p_instrument_symbol=ANY(e.instrument_scope)
       AND e.purpose_scope @> ARRAY['research']::text[]
       AND e.allow_storage
       AND e.territory_code=t.territory_code
       AND e.status='active'
       AND e.valid_from<=v_now AND e.valid_until>v_now
       AND e.retention_until IS NOT NULL AND e.retention_until>v_now
       AND e.valid_from<=p_fetched_at AND e.valid_until>p_fetched_at
       AND e.retention_until>p_fetched_at
     ORDER BY e.valid_until DESC
     LIMIT 1
     FOR SHARE OF e;
    IF NOT FOUND THEN
        RETURN NULL;
    END IF;

    -- Serialize approval reads against concurrent approval/revocation inserts.
    -- The INSERT trigger takes this same transaction-scoped lock.
    PERFORM pg_advisory_xact_lock(hashtextextended(p_source_id || ':' || p_series_id,0));

    -- Latest database approval is authoritative. A newer revocation/rejection
    -- supersedes earlier approval; caller hashes must match reviewed snapshots.
    SELECT * INTO v_rights
      FROM nexora.public_series_rights_approvals
     WHERE provider_id=p_source_id AND series_id=p_series_id
     ORDER BY rights_version DESC
     LIMIT 1;
    IF NOT FOUND
       OR v_rights.terms_sha256<>p_rights_terms_sha256
       OR v_rights.metadata_sha256<>p_rights_metadata_sha256
       OR NOT (v_rights.allowed_territories @> ARRAY[(
            SELECT t.territory_code FROM nexora.tenants t WHERE t.tenant_id=v_tenant_id
       )]::text[])
       OR NOT (v_rights.purpose_scope @> ARRAY['research']::text[])
       OR NOT v_rights.third_party_rights_verified
       OR v_rights.decision<>'approved'
       OR NOT v_rights.allow_storage
       OR v_rights.valid_from>v_now OR v_rights.valid_until<=v_now
       OR v_rights.revalidate_at<=v_now
       OR v_rights.retention_until<=v_now
       OR v_rights.retention_until<=p_fetched_at THEN
        RAISE EXCEPTION 'no current database-approved rights for exact public series'
            USING ERRCODE='42501';
    END IF;

    -- Serialize retries for the exact tenant/source/series/revision identity.
    -- This keeps the SECURITY DEFINER owner INSERT/SELECT-only on market rows:
    -- SELECT FOR UPDATE would require UPDATE privilege on the market table.
    PERFORM pg_advisory_xact_lock(
        hashtextextended(
            jsonb_build_array(
                v_tenant_id, v_instrument_id, p_interval_code, p_observed_at,
                p_source_id, p_series_id, p_revision_id
            )::text,
            0
        )
    );

    SELECT * INTO v_existing
      FROM nexora.market_observations
     WHERE tenant_id=v_tenant_id AND instrument_id=v_instrument_id
       AND interval_code=p_interval_code AND observed_at=p_observed_at
       AND source_id=p_source_id AND series_id=p_series_id AND revision_id=p_revision_id
;
    IF FOUND THEN
        SELECT * INTO v_existing_provenance
          FROM nexora.market_observation_temporal_provenance
         WHERE tenant_id=v_tenant_id AND observed_at=p_observed_at
           AND observation_id=v_existing.observation_id;
        IF NOT FOUND
           OR ROW(v_existing.open,v_existing.high,v_existing.low,v_existing.close,
                  v_existing.volume,v_existing.series_id,v_existing.revision_id)
              IS DISTINCT FROM
              ROW(p_open,p_high,p_low,p_close,p_volume,p_series_id,p_revision_id)
           OR ROW(v_existing_provenance.source_id,v_existing_provenance.series_id,
                  v_existing_provenance.instrument_id,v_existing_provenance.event_ts,
                  v_existing_provenance.published_ts,v_existing_provenance.revision_ts,
                  v_existing_provenance.received_ts,v_existing_provenance.ingested_ts,
                  v_existing_provenance.valuation_ts,v_existing_provenance.revision_id,
                  btrim(v_existing_provenance.payload_sha256))
              IS DISTINCT FROM
              ROW(p_source_id,p_series_id,v_instrument_id,p_event_ts,p_published_ts,
                  p_revision_ts,p_received_ts,p_ingested_ts,p_valuation_ts,p_revision_id,
                  p_payload_sha256) THEN
            RAISE EXCEPTION 'temporal revision identity conflicts with persisted content'
                USING ERRCODE='23505';
        END IF;
        RETURN false;
    END IF;

    INSERT INTO nexora.market_observations(
        tenant_id,observed_at,observation_id,instrument_id,interval_code,
        source_id,fetched_at,open,high,low,close,volume,quality_status,
        provenance,series_id,revision_id
    ) VALUES (
        v_tenant_id,p_observed_at,p_observation_id,v_instrument_id,p_interval_code,
        p_source_id,p_fetched_at,p_open,p_high,p_low,p_close,p_volume,'accepted',
        jsonb_build_object('entitlement_id',v_entitlement_id::text,
          'agreement_hash',v_agreement_hash::text,'rights_checked_at',v_now,
          'purpose','research','series_id',p_series_id,'revision_id',p_revision_id),
        p_series_id,p_revision_id
    )
    ON CONFLICT DO NOTHING
    RETURNING observation_id INTO v_inserted_id;

    IF v_inserted_id IS NULL THEN
        SELECT * INTO v_existing
          FROM nexora.market_observations
         WHERE tenant_id=v_tenant_id AND instrument_id=v_instrument_id
           AND interval_code=p_interval_code AND observed_at=p_observed_at
           AND source_id=p_source_id AND series_id=p_series_id AND revision_id=p_revision_id
    ;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'market observation identity conflicts with another unique key'
                USING ERRCODE='23505';
        END IF;
        SELECT * INTO v_existing_provenance
          FROM nexora.market_observation_temporal_provenance
         WHERE tenant_id=v_tenant_id AND observed_at=p_observed_at
           AND observation_id=v_existing.observation_id;
        IF NOT FOUND
           OR ROW(v_existing.open,v_existing.high,v_existing.low,v_existing.close,
                  v_existing.volume,v_existing.series_id,v_existing.revision_id)
              IS DISTINCT FROM
              ROW(p_open,p_high,p_low,p_close,p_volume,p_series_id,p_revision_id)
           OR ROW(v_existing_provenance.source_id,v_existing_provenance.series_id,
                  v_existing_provenance.instrument_id,v_existing_provenance.event_ts,
                  v_existing_provenance.published_ts,v_existing_provenance.revision_ts,
                  v_existing_provenance.received_ts,v_existing_provenance.ingested_ts,
                  v_existing_provenance.valuation_ts,v_existing_provenance.revision_id,
                  btrim(v_existing_provenance.payload_sha256))
              IS DISTINCT FROM
              ROW(p_source_id,p_series_id,v_instrument_id,p_event_ts,p_published_ts,
                  p_revision_ts,p_received_ts,p_ingested_ts,p_valuation_ts,p_revision_id,
                  p_payload_sha256) THEN
            RAISE EXCEPTION 'concurrent temporal revision identity conflict'
                USING ERRCODE='23505';
        END IF;
        RETURN false;
    END IF;

    INSERT INTO nexora.market_observation_temporal_provenance(
        tenant_id,observed_at,observation_id,source_id,series_id,instrument_id,
        event_ts,published_ts,revision_ts,received_ts,ingested_ts,valuation_ts,
        revision_id,payload_sha256
    ) VALUES (
        v_tenant_id,p_observed_at,v_inserted_id,p_source_id,p_series_id,v_instrument_id,
        p_event_ts,p_published_ts,p_revision_ts,p_received_ts,p_ingested_ts,p_valuation_ts,
        p_revision_id,p_payload_sha256
    );
    GET DIAGNOSTICS v_rows=ROW_COUNT;
    IF v_rows<>1 THEN
        RAISE EXCEPTION 'temporal provenance insert did not affect exactly one row';
    END IF;
    RETURN true;
END
$function$;

GRANT CREATE ON SCHEMA nexora TO nexora_market_data_owner;
ALTER FUNCTION nexora.ingest_market_observation_with_temporal_provenance(
    timestamptz,uuid,text,text,text,timestamptz,numeric,numeric,numeric,numeric,numeric,
    text,text,text,bigint,bigint,bigint,bigint,bigint,bigint,text,text
) OWNER TO nexora_market_data_owner;
REVOKE CREATE ON SCHEMA nexora FROM nexora_market_data_owner;
REVOKE ALL ON FUNCTION nexora.ingest_market_observation_with_temporal_provenance(
    timestamptz,uuid,text,text,text,timestamptz,numeric,numeric,numeric,numeric,numeric,
    text,text,text,bigint,bigint,bigint,bigint,bigint,bigint,text,text
) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION nexora.ingest_market_observation_with_temporal_provenance(
    timestamptz,uuid,text,text,text,timestamptz,numeric,numeric,numeric,numeric,numeric,
    text,text,text,bigint,bigint,bigint,bigint,bigint,bigint,text,text
) TO nexora_market_data_runtime;

COMMENT ON FUNCTION nexora.ingest_market_observation_with_temporal_provenance(
    timestamptz,uuid,text,text,text,timestamptz,numeric,numeric,numeric,numeric,numeric,
    text,text,text,bigint,bigint,bigint,bigint,bigint,bigint,text,text
) IS 'Atomic tenant-scoped market observation and append-only temporal provenance insert; runtime role has EXECUTE only.';
